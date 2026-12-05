"""Signing in once is enough: a copy of the program with an empty data folder finds the stored sign-in, the
Client ID and the settings of the copy used before. Uses a test registry key and a fake Credential Manager."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import builtins  # noqa: E402
builtins.__dict__.setdefault("_", lambda s: s)

from helpers import check  # noqa: E402
from ghx import appstate, machine  # noqa: E402
from ghx.accounts import AccountManager  # noqa: E402
from ghx.auth import DEFAULT_CLIENT_ID  # noqa: E402
from ghx.store import AddonSettings  # noqa: E402

machine.deleteKey()   # helpers set the test key


class FakeCredentials:
    def __init__(self):
        self.d = {}

    def write(self, t, v): self.d[t] = v
    def read(self, t): return self.d.get(t)
    def delete(self, t): self.d.pop(t, None)

    def listTargets(self, prefix):
        return [t for t in self.d if t.startswith(prefix)]


try:
    root = Path(tempfile.mkdtemp())
    creds = FakeCredentials()

    # 1. a new copy with an empty data folder, while a sign-in is stored in Credential Manager
    creds.write("GitHubExplorer/token/someone", "tok1")
    settings = AddonSettings(root / "copy1")
    accounts = AccountManager(settings, backend=creds)
    check(accounts.accounts() == ["someone"], "the stored sign-in is found without signing in again")
    check(accounts.activeLogin() == "someone" and accounts.loadToken() == "tok1", "and it is the active account")
    check(settings.get("accounts") == ["someone"], "and the account list is saved")

    # 2. only the earlier add-on's sign-in is stored: it is taken over
    creds2 = FakeCredentials()
    creds2.write("GitHubDesktopExplorer/token/old", "tok2")
    accounts2 = AccountManager(AddonSettings(root / "copy2"), backend=creds2)
    check(accounts2.accounts() == ["old"] and accounts2.loadToken() == "tok2", "the add-on's sign-in is taken over")
    check(creds2.read("GitHubExplorer/token/old") == "tok2", "and stored under the program's own name")

    # 3. nothing stored: not signed in, nothing invented
    accounts3 = AccountManager(AddonSettings(root / "copy3"), backend=FakeCredentials())
    check(accounts3.accounts() == [] and accounts3.loadToken() is None, "nothing stored: not signed in")

    # 4. signing out removes the sign-in, so it is not found again
    accounts.removeAccount("someone")
    fresh = AccountManager(AddonSettings(root / "copy4"), backend=creds)
    check(fresh.accounts() == [], "after signing out, a new copy is not signed in")

    # 5. Client ID: built in, and one set in any copy is used by every copy
    check(AddonSettings(root / "copy5").clientId() == DEFAULT_CLIENT_ID, "GitHub Explorer's own app is built in")
    AddonSettings(root / "copy6").setClientId("Ov23liAAAAAAAAAAAAAA")
    check(AddonSettings(root / "copy7").clientId() == "Ov23liAAAAAAAAAAAAAA",
          "a Client ID set in one copy is used by a new copy")

    # 6. settings and the repository list of the copy used last are taken over by a new copy
    first = root / "first"
    first.mkdir()
    (first / "settings.json").write_text('{"schemaVersion": 1, "language": "kn"}', encoding="utf-8")
    (first / "repos.json").write_text('{"schemaVersion": 1, "repos": ["D:\\\\x"]}', encoding="utf-8")
    appstate.carryOver(first)
    check(machine.read("DataFolder") == str(first), "the folder in use is remembered")
    second = root / "second"
    second.mkdir()
    appstate.carryOver(second)
    check((second / "settings.json").read_text(encoding="utf-8").find('"kn"') > 0, "settings are taken over")
    check((second / "repos.json").is_file(), "the repository list is taken over")
    check(machine.read("DataFolder") == str(second), "the new folder is remembered")
    (second / "settings.json").write_text('{"schemaVersion": 1, "language": "en"}', encoding="utf-8")
    appstate.carryOver(first)
    check('"kn"' in (first / "settings.json").read_text(encoding="utf-8"),
          "a copy that has its own settings keeps them")

    # 7. Sign in while the saved key still works: no new key from GitHub (GitHub keeps only ten per person and app)
    import wx  # noqa: E402
    from ghx import signin  # noqa: E402
    from ghx.githubApi import ApiError  # noqa: E402
    wxApp = wx.App(False)
    shown, deviceFlows, logged = [], [], []
    signin.showInfo = lambda parent, message, title=None: shown.append(message)
    signin.startDeviceFlow = lambda *a, **k: deviceFlows.append(1) or (_ for _ in ()).throw(RuntimeError("no"))
    signin.logSignIn = lambda text, token=None: logged.append((text, signin.keyFingerprint(token)))

    class WorkingApi:
        def __init__(self, token): self.token = token
        def currentUser(self): return "someone"

    class RefusingApi(WorkingApi):
        def currentUser(self): raise ApiError("GitHub no longer accepts your sign-in.", 401)

    savedAccounts = appstate.accounts
    try:
        appstate.accounts = accounts
        accounts.addAccount("someone", "tok-good")
        signin.GitHubApi = WorkingApi
        check(signin.signIn(None) == "someone" and not deviceFlows and shown,
              "Sign in with a working saved key: says so and asks GitHub for no new key")
        signin.GitHubApi = RefusingApi
        check(signin.stillSignedIn() is None and logged and logged[-1][1] == signin.keyFingerprint("tok-good"),
              "a refused key is not used, and the refusal is logged with the key's fingerprint")
        check("tok-good" not in repr(logged), "the log never holds the key itself")
    finally:
        appstate.accounts = savedAccounts
        wxApp.Destroy()
finally:
    machine.deleteKey()

print("SIGN-IN KEPT TESTS PASSED")
