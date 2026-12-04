# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Download and install Git for Windows when no git is on the computer.

The newest installer is taken from the Git for Windows releases on GitHub, checked against the SHA-256 that
GitHub publishes for it, and run silently. Windows may ask for permission (the administrator question).
No sign-in and nothing about the user is sent. No wx imports.
"""

import ctypes
import hashlib
import json
import os
import re
import tempfile
import urllib.request
from ctypes import wintypes
from pathlib import Path

from .gitcli import GitError

RELEASE_API = "https://api.github.com/repos/git-for-windows/git/releases/latest"
RELEASES_PAGE = "https://gitforwindows.org"
HEADERS = {"User-Agent": "GitHubExplorer", "Accept": "application/vnd.github+json"}
# silent install with the installer's normal choices; no restart, no questions
INSTALL_ARGUMENTS = "/VERYSILENT /NORESTART /NOCANCEL /SP- /SUPPRESSMSGBOXES"
ERROR_CANCELLED = 1223


def _fetch(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as response:
        return response.read()


def architecture():
    machine = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or "").upper()
    return "arm64" if machine == "ARM64" else "64-bit"


def latestRelease(fetch=_fetch):
    try:
        return json.loads(fetch(RELEASE_API).decode("utf-8"))
    except OSError as error:
        raise GitError("The Git for Windows download page could not be reached. Check the internet connection.") \
            from error


def chooseInstaller(release, arch=None):
    """The installer file (asset) of the release for this computer."""
    arch = arch or architecture()
    pattern = re.compile(r"^Git-[\d.]+(?:\.windows\.\d+)?-" + re.escape(arch) + r"\.exe$")
    for asset in release.get("assets", []):
        if pattern.match(asset.get("name", "")):
            return asset
    raise GitError("No Git for Windows installer for this computer was found in the newest release.")


def expectedHash(release, asset):
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:"):
        return digest.split(":", 1)[1].lower()
    match = re.search(re.escape(asset["name"]) + r"\s*\|\s*([0-9a-fA-F]{64})", release.get("body") or "")
    if match:
        return match.group(1).lower()
    raise GitError("GitHub published no checksum for the Git for Windows installer, so it was not used.")


def download(release, asset, folder=None, progress=None, opener=None):
    """Download the installer into folder (a new temporary folder by default) and check its SHA-256.
    progress(percent) is called while downloading. Returns the file path."""
    wanted = expectedHash(release, asset)
    folder = Path(folder or tempfile.mkdtemp(prefix="GitHubExplorer-git-"))
    target = folder / asset["name"]
    opener = opener or (lambda url: urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS),
                                                           timeout=120))
    digest = hashlib.sha256()
    total = int(asset.get("size") or 0)
    done = 0
    try:
        with opener(asset["browser_download_url"]) as response, open(target, "wb") as out:
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(100, done * 100 // total))
    except OSError as error:
        target.unlink(missing_ok=True)
        raise GitError("The Git for Windows download stopped. Check the internet connection and try again.") \
            from error
    if digest.hexdigest() != wanted:
        target.unlink(missing_ok=True)
        raise GitError("The downloaded Git for Windows installer does not match its published checksum. "
                       "It was deleted and not run.")
    return target


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def runInstaller(path, arguments=INSTALL_ARGUMENTS):
    """Run the installer and wait for it. ShellExecute lets Windows ask for administrator permission.
    Returns the installer's exit code (0 = installed)."""
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000400  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI
    info.lpVerb = "open"
    info.lpFile = str(path)
    info.lpParameters = arguments
    info.nShow = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == ERROR_CANCELLED:
            raise GitError("Windows asked for permission and the answer was No, so Git for Windows was not "
                           "installed.")
        raise GitError("The Git for Windows installer could not be started.")
    if not info.hProcess:
        return 0
    try:
        kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return code.value
    finally:
        kernel32.CloseHandle(info.hProcess)


def installLatest(progress=None, fetch=_fetch, opener=None, run=runInstaller):
    """Download, check and install the newest Git for Windows. Returns the version name (for example 2.56.1)."""
    release = latestRelease(fetch)
    asset = chooseInstaller(release)
    path = download(release, asset, progress=progress, opener=opener)
    try:
        code = run(path)
    finally:
        try:
            path.unlink()
            path.parent.rmdir()
        except OSError:
            pass
    if code != 0:
        raise GitError(f"The Git for Windows installer stopped with code {code}. You can install it yourself from "
                       f"{RELEASES_PAGE}.")
    return re.sub(r"^v|\.windows\.\d+$", "", release.get("tag_name", ""))
