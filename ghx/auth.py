# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""GitHub sign-in with the device code flow, and token storage in Windows Credential Manager."""

import ctypes
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from ctypes import wintypes

DEVICE_CODE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
# repo: code, issues, releases. notifications: notifications. delete_repo: delete repositories.
# admin:org: organizations, their members, invitations and teams. workflow: Actions and files under
# .github/workflows. gist: gists. user: profile, status, emails, followers, blocks. admin:public_key, admin:gpg_key,
# admin:ssh_signing_key: the keys sections of GitHub settings.
SCOPE = ("repo notifications delete_repo admin:org workflow gist user "
         "admin:public_key admin:gpg_key admin:ssh_signing_key")
CREDENTIAL_TARGET = "GitHubExplorer/token"
# Sign-ins of the earlier NVDA add-on "GitHub Desktop Explorer" (taken over when GitHub Explorer has none)
ADDON_CREDENTIAL_TARGET = "GitHubDesktopExplorer/token"
# GitHub Explorer's own OAuth app (device flow enabled). A Client ID is public; with it nobody has to create an app,
# and an organization approves it once for everyone who uses GitHub Explorer.
DEFAULT_CLIENT_ID = "Ov23liqZmuCYZ1RUcOXR"
# Pages the user visits to create the OAuth app and to enter the device code.
OAUTH_APP_SETUP_URL = "https://github.com/settings/applications/new"
DEVICE_PAGE_URL = "https://github.com/login/device"

TOKEN_PATTERN = re.compile(r"\b(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,}|gho_[A-Za-z0-9]{30,})\b")
CLIENT_ID_PATTERN = re.compile(r"\b(Ov2[0-9][A-Za-z0-9]{16}|Iv1\.[0-9a-f]{16}|Iv2[0-9][A-Za-z0-9]{16})\b")


def tokenPageUrl(today):
    """GitHub's 'new personal access token' page with every permission the program uses already ticked."""
    from urllib.parse import quote
    scopes = ",".join(SCOPE.split())
    return (f"https://github.com/settings/tokens/new?scopes={quote(scopes, safe=',:')}"
            f"&description={quote('GitHub Explorer ' + today)}")


def findToken(text):
    """A GitHub token inside text (for example the clipboard), or ''."""
    match = TOKEN_PATTERN.search(text or "")
    return match.group(1) if match else ""


def findClientId(text):
    """An OAuth app Client ID inside text, or ''."""
    match = CLIENT_ID_PATTERN.search(text or "")
    return match.group(1) if match else ""


class AuthError(Exception):
    pass


def postForm(url, fields, opener=None):
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Accept": "application/json", "User-Agent": "GitHubExplorer-App"})
    try:
        with (opener or urllib.request.build_opener()).open(req, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except OSError as error:
        raise AuthError("GitHub could not be reached. Check your internet connection.") from error
    except ValueError as error:
        raise AuthError("GitHub sent an unexpected response.") from error


def startDeviceFlow(clientId, deviceUrl=DEVICE_CODE_URL, opener=None):
    """Returns (userCode, verificationUri, deviceCode, intervalSeconds)."""
    if not clientId:
        raise AuthError("No GitHub client ID is set. Open Settings and enter the client ID first.")
    data = postForm(deviceUrl, {"client_id": clientId, "scope": SCOPE}, opener)
    if "error" in data:
        raise AuthError(data.get("error_description", "GitHub refused the sign-in request."))
    return (data["user_code"], data["verification_uri"], data["device_code"],
            int(data.get("interval", 5)), int(data.get("expires_in", 900)))


def pollForToken(clientId, deviceCode, intervalSeconds, expiresIn, tokenUrl=TOKEN_URL,
                 opener=None, sleep=time.sleep, cancelled=lambda: False):
    """Wait until the user approves the code. Returns the access token."""
    interval = max(intervalSeconds, 1)
    deadline = time.monotonic() + expiresIn
    while time.monotonic() < deadline:
        if cancelled():
            raise AuthError("Sign-in was cancelled.")
        sleep(interval)
        data = postForm(tokenUrl, {
            "client_id": clientId,
            "device_code": deviceCode,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        }, opener)
        if "access_token" in data:
            return data["access_token"]
        error = data.get("error", "")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval += 5
            continue
        if error == "access_denied":
            raise AuthError("Sign-in was refused on GitHub.")
        if error == "expired_token":
            break
        raise AuthError(data.get("error_description", "Sign-in failed."))
    raise AuthError("The sign-in code expired. Start the sign-in again.")


class CredentialStore:
    """Stores the token in Windows Credential Manager. Never writes it to a plain file."""

    def __init__(self, target=CREDENTIAL_TARGET, backend=None):
        self._target = target
        self._backend = backend or (_WindowsCredentialBackend() if sys.platform == "win32" else None)

    def _require(self):
        if self._backend is None:
            raise AuthError("Secure token storage is only available on Windows.")
        return self._backend

    def saveToken(self, token):
        self._require().write(self._target, token)

    def loadToken(self):
        return self._require().read(self._target)

    def deleteToken(self):
        self._require().delete(self._target)

    def storedLogins(self):
        """The logins that have a sign-in stored under this target ("<target>/<login>")."""
        backend = self._backend
        if backend is None or not hasattr(backend, "listTargets"):
            return []
        prefix = self._target + "/"
        return [name[len(prefix):] for name in backend.listTargets(prefix) if len(name) > len(prefix)]


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


class _WindowsCredentialBackend:
    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self):
        self._api = ctypes.WinDLL("Advapi32.dll")
        self._api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        self._api.CredWriteW.restype = wintypes.BOOL
        self._api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                        ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
        self._api.CredReadW.restype = wintypes.BOOL
        self._api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._api.CredDeleteW.restype = wintypes.BOOL
        self._api.CredFree.argtypes = [ctypes.c_void_p]
        self._api.CredEnumerateW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                             ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(_CREDENTIAL)))]
        self._api.CredEnumerateW.restype = wintypes.BOOL

    def listTargets(self, prefix):
        """Names of the stored entries that start with prefix (no secrets are read)."""
        count = wintypes.DWORD(0)
        items = ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))()
        if not self._api.CredEnumerateW(prefix + "*", 0, ctypes.byref(count), ctypes.byref(items)):
            return []
        try:
            return [items[i].contents.TargetName for i in range(count.value)
                    if items[i].contents.Type == self.CRED_TYPE_GENERIC]
        finally:
            self._api.CredFree(items)

    def write(self, target, token):
        blob = token.encode("utf-16-le")
        buffer = (ctypes.c_byte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIAL()
        cred.Type = self.CRED_TYPE_GENERIC
        cred.TargetName = target
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
        cred.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = "token"
        if not self._api.CredWriteW(ctypes.byref(cred), 0):
            raise AuthError("The sign-in could not be saved to Windows Credential Manager.")

    def read(self, target):
        pointer = ctypes.POINTER(_CREDENTIAL)()
        if not self._api.CredReadW(target, self.CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            return None
        try:
            cred = pointer.contents
            raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return raw.decode("utf-16-le")
        finally:
            self._api.CredFree(pointer)

    def delete(self, target):
        self._api.CredDeleteW(target, self.CRED_TYPE_GENERIC, 0)
