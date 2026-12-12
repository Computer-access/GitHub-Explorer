# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Local file work inside a repository folder: list, read in parts, edit, new, rename, copy, delete.

No wx or NVDA imports. Every path is checked to stay inside the repository and
outside its .git folder. Delete moves to the Windows Recycle Bin, so it can be undone.
"""

import ctypes
import os
import re
import shutil
import sys
from pathlib import Path

PAGE_CHARS = 100_000
MAX_VIEW_BYTES = 50_000_000
MAX_EDIT_BYTES = 2_000_000
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tif", ".tiff", ".svg"}
MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdown"}
_INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class FileOpError(Exception):
    """A file step failed. The message is safe to show to the user."""


def checkName(name):
    """A single file or folder name, valid on Windows."""
    name = (name or "").strip()
    if not name or name in (".", ".."):
        raise FileOpError("Type a name first.")
    if _INVALID_NAME.search(name) or name.endswith((".", " ")):
        raise FileOpError('The name cannot contain these characters: < > : " / \\ | ? *')
    if name.split(".")[0].lower() in _RESERVED:
        raise FileOpError("Windows does not allow this name.")
    if name.lower() == ".git":
        raise FileOpError("This name is reserved by Git.")
    return name


def resolveInside(root, relative):
    """Return the absolute path of relative inside root. Refuses paths that leave root or enter .git."""
    rootPath = Path(root).resolve()
    relative = (relative or "").replace("\\", "/").strip("/")
    parts = [p for p in relative.split("/") if p not in ("", ".")]
    for part in parts:
        if part == "..":
            raise FileOpError("The path must stay inside the repository.")
        checkName(part)
    target = rootPath.joinpath(*parts) if parts else rootPath
    resolved = target.resolve()
    if resolved != rootPath and rootPath not in resolved.parents:
        raise FileOpError("The path must stay inside the repository.")
    return target


def relativeOf(root, path):
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()


def listDirectory(root, subdir=""):
    """Return (kind, name, relativePath) for the children of subdir on disk, folders first. .git is hidden."""
    folder = resolveInside(root, subdir)
    if not folder.is_dir():
        raise FileOpError("This folder no longer exists.")
    entries = []
    try:
        children = list(folder.iterdir())
    except OSError as error:
        raise FileOpError("The folder could not be read.") from error
    for child in children:
        if child.name == ".git":
            continue
        kind = "folder" if child.is_dir() else "file"
        rel = f"{subdir.strip('/')}/{child.name}" if subdir.strip("/") else child.name
        entries.append((kind, child.name, rel))
    entries.sort(key=lambda e: (e[0] != "folder", e[1].lower()))
    return entries


def fileKind(path):
    suffix = Path(path).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in MARKDOWN_EXTENSIONS:
        return "markdown"
    return "text"


def formatSize(size):
    size = int(size or 0)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _decode(data):
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16"
    if b"\0" in data[:8000]:
        raise FileOpError("This is a binary file and cannot be shown as text.")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def readPage(root, relative, page=0, pageChars=PAGE_CHARS):
    """Return (text, pageIndex, pageCount) of a text file, in parts so large files stay usable."""
    path = resolveInside(root, relative)
    if not path.is_file():
        raise FileOpError("The file was not found.")
    size = path.stat().st_size
    if fileKind(path) == "image":
        raise FileOpError(f"This is an image file ({formatSize(size)}). Use Open in default app to view it.")
    if size > MAX_VIEW_BYTES:
        raise FileOpError(f"This file is too large to show here ({formatSize(size)}).")
    text, _encoding = _decode(path.read_bytes())
    pageCount = max(1, -(-len(text) // pageChars))
    page = min(max(page, 0), pageCount - 1)
    return text[page * pageChars:(page + 1) * pageChars], page, pageCount


def readForEdit(root, relative):
    """Return (text, info) where info keeps the encoding and line ending for saving."""
    path = resolveInside(root, relative)
    if not path.is_file():
        raise FileOpError("The file was not found.")
    if path.stat().st_size > MAX_EDIT_BYTES:
        raise FileOpError("This file is too large to edit here. Open it in your editor instead.")
    if fileKind(path) == "image":
        raise FileOpError("Image files cannot be edited as text.")
    data = path.read_bytes()
    text, encoding = _decode(data)
    newline = "\r\n" if b"\r\n" in data else "\n"
    return text.replace("\r\n", "\n"), {"encoding": encoding, "newline": newline}


def writeText(root, relative, text, info=None):
    """Save text, keeping the file's encoding and line endings. Writes to a temporary file first."""
    info = info or {"encoding": "utf-8", "newline": "\n"}
    path = resolveInside(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = text.replace("\r\n", "\n").replace("\n", info.get("newline", "\n"))
    tmp = path.with_name(path.name + ".gdx-tmp")
    try:
        with open(tmp, "w", encoding=info.get("encoding", "utf-8"), newline="") as stream:
            stream.write(content)
        os.replace(tmp, path)
    except OSError as error:
        raise FileOpError("The file could not be saved.") from error
    finally:
        if tmp.exists():
            tmp.unlink()


def newFile(root, subdir, name, text=""):
    name = checkName(name)
    rel = f"{subdir.strip('/')}/{name}" if subdir.strip("/") else name
    path = resolveInside(root, rel)
    if path.exists():
        raise FileOpError("A file or folder with this name already exists.")
    writeText(root, rel, text)
    return rel


def newFolder(root, subdir, name):
    name = checkName(name)
    rel = f"{subdir.strip('/')}/{name}" if subdir.strip("/") else name
    path = resolveInside(root, rel)
    if path.exists():
        raise FileOpError("A file or folder with this name already exists.")
    try:
        path.mkdir(parents=True)
    except OSError as error:
        raise FileOpError("The folder could not be created.") from error
    return rel


def renameOrMove(root, relative, newRelative):
    """Rename or move inside the repository. newRelative is a path such as docs/new-name.txt."""
    source = resolveInside(root, relative)
    target = resolveInside(root, newRelative)
    if not source.exists():
        raise FileOpError("The file or folder was not found.")
    if target.exists() and target.resolve() != source.resolve():
        raise FileOpError("Something with the new name already exists.")
    if source.is_dir() and source.resolve() in target.resolve().parents:
        raise FileOpError("A folder cannot be moved into itself.")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if str(source) != str(target) and source.resolve() == target.resolve():
            # Only the letter case changes (Windows). Rename in two steps.
            temp = source.with_name(source.name + ".gdx-rename")
            source.rename(temp)
            temp.rename(target)
        else:
            shutil.move(str(source), str(target))
    except OSError as error:
        raise FileOpError("The file or folder could not be renamed or moved.") from error
    return relativeOf(root, target)


def copyItem(root, relative, newRelative):
    source = resolveInside(root, relative)
    target = resolveInside(root, newRelative)
    if not source.exists():
        raise FileOpError("The file or folder was not found.")
    if target.exists():
        raise FileOpError("Something with this name already exists.")
    if source.is_dir() and source.resolve() in target.resolve().parents:
        raise FileOpError("A folder cannot be copied into itself.")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    except OSError as error:
        raise FileOpError("The copy could not be made.") from error
    return relativeOf(root, target)


def copyFromOutside(root, subdir, sourcePath):
    """Copy a file or folder from anywhere on the computer into subdir of the repository."""
    source = Path(sourcePath)
    if not source.exists():
        raise FileOpError("The file or folder was not found.")
    rel = f"{subdir.strip('/')}/{source.name}" if subdir.strip("/") else source.name
    target = resolveInside(root, rel)
    if target.exists():
        raise FileOpError("Something with this name already exists in this folder.")
    try:
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git"))
        else:
            shutil.copy2(source, target)
    except OSError as error:
        raise FileOpError("The copy could not be made.") from error
    return rel


# ----- Recycle Bin -----

class _SHFILEOPSTRUCTW(ctypes.Structure):
    # shellapi.h packs this structure to 1 byte on 32-bit Windows only.
    _pack_ = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8
    _fields_ = [
        ("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint),
        ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p),
    ]


_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400
_FOF_WANTNUKEWARNING = 0x4000  # ask first when Windows would delete for good (no Recycle Bin on that drive, too big)


def moveToRecycleBin(root, relative):
    """Delete a file or folder by moving it to the Recycle Bin."""
    path = resolveInside(root, relative)
    if path.resolve() == Path(root).resolve():
        raise FileOpError("The repository folder itself cannot be deleted here.")
    if not path.exists():
        raise FileOpError("The file or folder was not found.")
    if sys.platform != "win32":
        raise FileOpError("Moving to the Recycle Bin is only available on Windows.")
    op = _SHFILEOPSTRUCTW()
    op.wFunc = _FO_DELETE
    op.pFrom = str(path.resolve()) + "\0"  # ctypes adds the second terminating zero
    op.pTo = None
    op.fFlags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI | _FOF_WANTNUKEWARNING
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0 or op.fAnyOperationsAborted or path.exists():
        raise FileOpError("The file or folder could not be moved to the Recycle Bin.")
