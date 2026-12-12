# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Files of a repository on GitHub, without cloning: browse, read, edit, create, rename, move,
duplicate and delete (each change is one normal commit), history, branches, downloads.

No NVDA or wx imports.
"""

import base64
import io
import zipfile
from pathlib import Path
from urllib.parse import quote

from .githubApi import ApiError, downloadPlain

MAX_TEXT_BYTES = 5_000_000
MAX_ZIP_FILES = 2000


def _repo(owner, repo):
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


def _path(path):
    clean = (path or "").replace("\\", "/").strip("/")
    if any(part in ("..", ".git") for part in clean.split("/")):
        raise ApiError("The path in the repository is not valid.")
    return clean


def listDirectory(api, owner, repo, path="", ref=""):
    """Entries of a folder on GitHub: dicts with type (dir or file), name, path, size, sha. Folders first."""
    url = f"{_repo(owner, repo)}/contents/{quote(_path(path), safe='/')}"
    data, _ = api.request("GET", url, params={"ref": ref} if ref else None)
    if isinstance(data, dict):
        raise ApiError("This is a file, not a folder.")
    entries = [e for e in data or [] if e.get("type") in ("dir", "file", "symlink", "submodule")]
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
    return entries


def readFile(api, owner, repo, path, ref=""):
    """Return (bytes, sha) of one file."""
    url = f"{_repo(owner, repo)}/contents/{quote(_path(path), safe='/')}"
    data, _ = api.request("GET", url, params={"ref": ref} if ref else None)
    if not isinstance(data, dict) or data.get("type") != "file":
        raise ApiError("This is not a file.")
    if data.get("size", 0) > MAX_TEXT_BYTES:
        raise ApiError("This file is too large to open here. Download it instead.")
    if data.get("content"):
        raw = base64.b64decode(data["content"])
    else:  # files over 1 MB come without content
        raw = api.requestBytes(url, params={"ref": ref} if ref else None)
    return raw, data.get("sha", "")


def decodeText(raw):
    """Return (text, editable). Only UTF-8 text is editable, so other encodings are never damaged."""
    if b"\0" in raw[:8000]:
        raise ApiError("This is a binary file and cannot be shown as text. Download it instead.")
    try:
        return raw.decode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"), True
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), False


def saveFile(api, owner, repo, path, content, message, branch, sha=None):
    """Create or replace one file (content is bytes). Returns the new commit."""
    if not message.strip():
        raise ApiError("The commit message cannot be empty.")
    payload = {"message": message, "content": base64.b64encode(content).decode("ascii")}
    if branch:
        payload["branch"] = branch
    if sha:
        payload["sha"] = sha
    data, _ = api.request("PUT", f"{_repo(owner, repo)}/contents/{quote(_path(path), safe='/')}", body=payload)
    return (data or {}).get("commit", {})


def deleteFile(api, owner, repo, path, message, branch, sha):
    if not message.strip():
        raise ApiError("The commit message cannot be empty.")
    payload = {"message": message, "sha": sha}
    if branch:
        payload["branch"] = branch
    api.request("DELETE", f"{_repo(owner, repo)}/contents/{quote(_path(path), safe='/')}", body=payload)


def _head(api, owner, repo, branch):
    ref, _ = api.request("GET", f"{_repo(owner, repo)}/git/ref/heads/{quote(branch, safe='/')}")
    headSha = ref["object"]["sha"]
    commit, _ = api.request("GET", f"{_repo(owner, repo)}/git/commits/{headSha}")
    return headSha, commit["tree"]["sha"]


def treeEntries(api, owner, repo, treeSha):
    data, _ = api.request("GET", f"{_repo(owner, repo)}/git/trees/{treeSha}", params={"recursive": "1"})
    if (data or {}).get("truncated"):
        raise ApiError("This repository is too large for this action. Use a local clone instead.")
    return [e for e in (data or {}).get("tree", []) if e.get("type") == "blob"]


def _commitChanges(api, owner, repo, branch, changes, message):
    """One commit with tree changes: list of dicts path, sha (None deletes), mode. Fast-forward only."""
    if not message.strip():
        raise ApiError("The commit message cannot be empty.")
    headSha, treeSha = _head(api, owner, repo, branch)
    base = _repo(owner, repo)
    newTree, _ = api.request("POST", f"{base}/git/trees", body={"base_tree": treeSha, "tree": [
        {"path": c["path"], "mode": c.get("mode", "100644"), "type": "blob", "sha": c["sha"]} for c in changes]})
    newCommit, _ = api.request("POST", f"{base}/git/commits",
                               body={"message": message, "tree": newTree["sha"], "parents": [headSha]})
    api.request("PATCH", f"{base}/git/refs/heads/{quote(branch, safe='/')}",
                body={"sha": newCommit["sha"], "force": False})
    return newCommit


def _itemsUnder(api, owner, repo, branch, path):
    _headSha, treeSha = _head(api, owner, repo, branch)
    path = _path(path)
    entries = treeEntries(api, owner, repo, treeSha)
    exact = [e for e in entries if e["path"] == path]
    if exact:
        return exact, False
    inside = [e for e in entries if e["path"].startswith(path + "/")]
    if not inside:
        raise ApiError("The file or folder was not found on this branch.")
    return inside, True


def moveItem(api, owner, repo, branch, path, newPath, message, keepOld=False):
    """Rename or move (keepOld False) or duplicate (keepOld True) a file or folder in one commit."""
    path, newPath = _path(path), _path(newPath)
    if not newPath or newPath == path:
        raise ApiError("Type a different path.")
    if newPath.startswith(path + "/"):
        raise ApiError("A folder cannot be moved into itself.")
    items, isFolder = _itemsUnder(api, owner, repo, branch, path)
    # never write over what is already at the new place (before 2.9.0 a file there was replaced without a word)
    _headSha, treeSha = _head(api, owner, repo, branch)
    taken = {e["path"] for e in treeEntries(api, owner, repo, treeSha)}
    if newPath in taken or any(p.startswith(newPath + "/") for p in taken):
        raise ApiError("Something with that name is already there. Choose another name, or delete it first.")
    changes = []
    for e in items:
        target = newPath + e["path"][len(path):] if isFolder else newPath
        changes.append({"path": target, "sha": e["sha"], "mode": e.get("mode", "100644")})
        if not keepOld:
            changes.append({"path": e["path"], "sha": None, "mode": e.get("mode", "100644")})
    return _commitChanges(api, owner, repo, branch, changes, message)


def deleteItem(api, owner, repo, branch, path, message):
    """Delete a file or a whole folder in one commit."""
    items, _isFolder = _itemsUnder(api, owner, repo, branch, path)
    return _commitChanges(api, owner, repo, branch,
                          [{"path": e["path"], "sha": None, "mode": e.get("mode", "100644")} for e in items], message)


def createFolder(api, owner, repo, branch, folder, message):
    """Git cannot store empty folders, so a .gitkeep placeholder file is added."""
    return saveFile(api, owner, repo, f"{_path(folder)}/.gitkeep", b"", message, branch)


def history(api, owner, repo, path="", ref="", limit=100):
    params = {}
    if path:
        params["path"] = _path(path)
    if ref:
        params["sha"] = ref
    return api.getAll(f"{_repo(owner, repo)}/commits", params=params, limit=limit)


def getCommit(api, owner, repo, sha):
    data, _ = api.request("GET", f"{_repo(owner, repo)}/commits/{quote(sha, safe='')}")
    return data or {}


def commitText(commit):
    info = commit.get("commit") or {}
    author = info.get("author") or {}
    lines = [f"Commit {commit.get('sha', '')}",
             f"Author: {author.get('name', '')} <{author.get('email', '')}>",
             f"Date: {(author.get('date') or '').replace('T', ' ')[:16]}", "", info.get("message", ""), ""]
    stats = commit.get("stats") or {}
    if stats:
        lines.append(f"{stats.get('additions', 0)} added and {stats.get('deletions', 0)} removed lines")
    for f in commit.get("files") or []:
        lines.append("")
        lines.append(f"===== {f.get('filename', '')} ({f.get('status', '')}) =====")
        lines.append(f.get("patch") or "(no text diff)")
    return "\n".join(lines)


def createBranch(api, owner, repo, name, fromBranch):
    import re
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", name) or ".." in name or name.endswith((".", "/", ".lock")):
        raise ApiError("The branch name contains characters that Git does not allow.")
    headSha, _tree = _head(api, owner, repo, fromBranch)
    api.request("POST", f"{_repo(owner, repo)}/git/refs", body={"ref": f"refs/heads/{name}", "sha": headSha})


def deleteBranch(api, owner, repo, name, defaultBranch):
    if name == defaultBranch:
        raise ApiError("The default branch cannot be deleted. Change the default branch first.")
    api.request("DELETE", f"{_repo(owner, repo)}/git/refs/heads/{quote(name, safe='/')}")


def rawUrl(owner, repo, ref, path):
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{quote(ref, safe='')}/{quote(_path(path), safe='/')}"


def webUrl(owner, repo, ref, path, folder=False):
    kind = "tree" if folder else "blob"
    if not path:
        return f"https://github.com/{owner}/{repo}/tree/{quote(ref, safe='')}"
    return f"https://github.com/{owner}/{repo}/{kind}/{quote(ref, safe='')}/{quote(_path(path), safe='/')}"


def zipUrl(owner, repo, ref):
    return f"https://github.com/{owner}/{repo}/archive/refs/heads/{quote(ref, safe='/')}.zip"


def downloadFile(api, owner, repo, path, ref, destination):
    """Any size GitHub serves through the API (up to 100 MB); the 5 MB limit of the text window does not apply."""
    url = f"{_repo(owner, repo)}/contents/{quote(_path(path), safe='/')}"
    raw = api.requestBytes(url, params={"ref": ref} if ref else None)
    Path(destination).write_bytes(raw)
    return destination


def downloadRepositoryZip(api, owner, repo, ref, destination, progress=None):
    """The whole repository at ref as a ZIP file (GitHub's archive, fetched without the token)."""
    url = api.redirectTarget(f"{_repo(owner, repo)}/zipball/{quote(ref, safe='')}")
    return downloadPlain(url, destination, progress=progress)


def downloadFolderZip(api, owner, repo, branch, folder, destination, progress=None):
    """One folder as a ZIP file, built on this computer from the folder's files."""
    items, isFolder = _itemsUnder(api, owner, repo, branch, folder)
    if not isFolder:
        raise ApiError("Choose a folder.")
    if len(items) > MAX_ZIP_FILES:
        raise ApiError("This folder has too many files. Download the whole repository instead.")
    prefix = _path(folder).rsplit("/", 1)[0] + "/" if "/" in _path(folder) else ""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, e in enumerate(items, 1):
            blob, _ = api.request("GET", f"{_repo(owner, repo)}/git/blobs/{e['sha']}")
            archive.writestr(e["path"][len(prefix):], base64.b64decode(blob.get("content", "")))
            if progress:
                progress(index, len(items))
    Path(destination).write_bytes(buffer.getvalue())
    return destination
