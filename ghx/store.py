# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Keeps the list of repository folders and the settings in the program's data folder."""

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

_settingsLock = threading.RLock()


class StoreError(ValueError):
    pass


class RepoStore:
    def __init__(self, configPath):
        self.directory = Path(configPath)
        self.path = self.directory / "repos.json"

    def load(self):
        """Return the saved repository paths. A missing file means an empty list."""
        if not self.path.exists():
            return []
        try:
            with self.path.open(encoding="utf-8") as stream:
                data = json.load(stream)
        except (ValueError, UnicodeError) as error:
            raise StoreError("The saved repository list is damaged.") from error
        if not isinstance(data, dict) or data.get("schemaVersion") != 1:
            raise StoreError("Unsupported repository list format.")
        repos = data.get("repos")
        if not isinstance(repos, list) or not all(isinstance(item, str) for item in repos):
            raise StoreError("The saved repository list is damaged.")
        return repos

    def save(self, repos):
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"schemaVersion": 1, "repos": list(dict.fromkeys(repos))}
        path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.directory,
                prefix="repos-", suffix=".tmp", delete=False,
            ) as stream:
                path = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(path, self.path)
        finally:
            if path is not None:
                path.unlink(missing_ok=True)

    def add(self, repoPath):
        repos = self.load()
        normalized = str(Path(repoPath).resolve())
        if normalized not in repos:
            repos.append(normalized)
            self.save(repos)
        return normalized

    def remove(self, repoPath):
        repos = [item for item in self.load() if item != repoPath]
        self.save(repos)


class AddonSettings:
    """Stores settings in <data folder>/settings.json.

    Keys: clientId (the user's own OAuth app), gitPath (optional git.exe),
    accounts (list of GitHub logins), activeAccount, cloneFolder.
    Tokens are never stored here; they live in Windows Credential Manager.
    """

    def __init__(self, configPath):
        self.directory = Path(configPath)
        self.path = self.directory / "settings.json"

    def get(self, key, default=None):
        value = self._read().get(key, default)
        if default is not None and not isinstance(value, type(default)):
            return default
        return value

    def set(self, key, value):
        # background work (notification checks) and the windows both save: one at a time, so neither loses
        # the other's change (2.9.0)
        with _settingsLock:
            data = self._read()
            data[key] = value
            self._write(data)

    def _write(self, data):
        self.directory.mkdir(parents=True, exist_ok=True)
        stream = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.directory, prefix="settings-",
                                             suffix=".tmp", delete=False)
        try:
            with stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            for attempt in range(5):  # an antivirus or search indexer may hold the file for a moment (Windows)
                try:
                    os.replace(stream.name, self.path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.1)
        finally:
            if os.path.exists(stream.name):
                os.remove(stream.name)

    # Options shown in NVDA's settings panel, with their defaults.
    DEFAULTS = {
        "notifyInterval": 0,          # seconds between background notification checks; 0 = off
        "notifyInvolvedOnly": False,  # announce only notifications that involve you directly
        "notifySound": True,
        "notifySpeakTitles": True,
        "markReadOnOpen": True,
        "downloadFolder": "",
        "previewPagesStyle": True,    # preview at /<repository>/ like GitHub Pages (2.13.0)
        "previewFixedPort": True,     # the same port every time
        "previewPort": 8000,
        "previewReload": True,        # reload the page when a file of the site changes
    }

    def option(self, key):
        return self.get(key, self.DEFAULTS[key])

    # ----- bookmarks (owner/repo, kept on this computer) -----

    def bookmarks(self):
        return [b for b in self.get("bookmarks", []) if isinstance(b, str) and "/" in b]

    def toggleBookmark(self, fullName):
        """Add or remove a bookmark. Returns True when it is now bookmarked."""
        marks = self.bookmarks()
        if fullName in marks:
            marks.remove(fullName)
            added = False
        else:
            marks.append(fullName)
            added = True
        self.set("bookmarks", sorted(marks, key=str.lower))
        return added

    def renameBookmark(self, old, new):
        marks = self.bookmarks()
        if old in marks:
            marks[marks.index(old)] = new
            self.set("bookmarks", sorted(set(marks), key=str.lower))

    def gitPath(self):
        return self.get("gitPath", "")

    def setGitPath(self, value):
        value = (value or "").strip().strip('"')
        if value and not Path(value).is_file():
            raise StoreError("This file was not found. Choose git.exe again.")
        if value and Path(value).name.lower() not in ("git.exe", "git"):
            raise StoreError("Choose the file named git.exe.")
        self.set("gitPath", value)

    def _read(self):
        if not self.path.exists():
            return {"schemaVersion": 1}
        try:
            with self.path.open(encoding="utf-8") as stream:
                data = json.load(stream)
        except (ValueError, UnicodeError) as error:
            raise StoreError("The saved settings are damaged.") from error
        if not isinstance(data, dict) or data.get("schemaVersion") != 1:
            raise StoreError("Unsupported settings format.")
        return data

    def clientId(self):
        """The OAuth app for the device code sign-in: the one set here, else the one set in any copy of the program
        on this computer, else GitHub Explorer's own app. So nobody has to create an OAuth app."""
        from . import machine
        from .auth import DEFAULT_CLIENT_ID
        value = self._read().get("clientId", "")
        if isinstance(value, str) and value:
            return value
        return machine.read("ClientId") or DEFAULT_CLIENT_ID

    def setClientId(self, value):
        from . import machine
        value = (value or "").strip()
        if value and not re.fullmatch(r"[A-Za-z0-9._-]{8,80}", value):
            raise StoreError("The client ID looks wrong. Copy it again from the GitHub OAuth app page.")
        self.set("clientId", value)
        machine.write("ClientId", value)
