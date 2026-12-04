# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""State of the running program: data folder, settings, repository list, accounts and git.

Portable: data is kept in a "data" folder next to the program. When that folder
cannot be written (for example under Program Files), %APPDATA%\\GitHubExplorer is used.
Sign-ins are never kept in files; they live in Windows Credential Manager.
"""

import os
import sys
from pathlib import Path

from .accounts import AccountManager
from .auth import AuthError
from .gitcli import GitError, findGit
from .githubApi import GitHubApi
from .store import AddonSettings, RepoStore, StoreError

dataDir = None
settings = None
repoStore = None
accounts = None
gitExe = None
gitError = ""


def programDir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _writable(folder):
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def chooseDataDir(override=None):
    if override:
        return Path(override)
    portable = programDir() / "data"
    if _writable(portable):
        return portable
    return Path(os.environ.get("APPDATA") or Path.home()) / "GitHubExplorer"


def init(dataFolder=None, credentialBackend=None):
    """Set everything up. dataFolder and credentialBackend are for tests."""
    global dataDir, settings, repoStore, accounts
    dataDir = chooseDataDir(dataFolder)
    dataDir.mkdir(parents=True, exist_ok=True)
    if dataFolder is None:
        carryOver(dataDir)
    settings = AddonSettings(dataDir)
    repoStore = RepoStore(dataDir)
    accounts = AccountManager(settings, backend=credentialBackend)
    findGitNow()


CARRIED_FILES = ("settings.json", "repos.json")


def carryOver(folder):
    """A copy of the program that starts with an empty data folder (another folder, a new installation, an update
    into another place) takes the settings and the repository list of the copy used last on this computer. The
    folder in use is remembered for the next copy. Sign-ins are in Credential Manager and found there."""
    from . import machine
    import shutil
    folder = Path(folder)
    previous = machine.read("DataFolder")
    try:
        if previous and Path(previous).resolve() != folder.resolve() and not (folder / "settings.json").exists():
            for name in CARRIED_FILES:
                source = Path(previous) / name
                if source.is_file() and not (folder / name).exists():
                    shutil.copy2(source, folder / name)
    except OSError:
        pass  # nothing to take over; the program starts with defaults
    machine.write("DataFolder", str(folder))


def findGitNow():
    global gitExe, gitError
    try:
        gitExe = findGit(settings.gitPath())
        gitError = ""
    except (GitError, StoreError) as error:
        gitExe = None
        gitError = str(error)
    return gitExe


def token():
    try:
        return accounts.loadToken() or None
    except (AuthError, OSError, ValueError):
        return None


apiFactory = GitHubApi
signInHandler = None  # set by the main window: signInHandler(parent) starts signing in


def api():
    """A GitHub API client for the active account, or None when nobody is signed in."""
    t = token()
    return apiFactory(t) if t else None


def option(key):
    return settings.option(key)
