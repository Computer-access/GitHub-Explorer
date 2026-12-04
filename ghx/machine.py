# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Values kept for the Windows user, not in the program folder, so that every copy of the program, a new installation
folder and an update find them: the data folder used last and the OAuth app Client ID. Nothing secret is kept here
(a Client ID is public); sign-ins stay in Windows Credential Manager. No NVDA or wx imports."""

import sys

KEY = r"Software\GitHubExplorer"   # under HKEY_CURRENT_USER; tests use another key


def read(name):
    if sys.platform != "win32":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            value, _kind = winreg.QueryValueEx(key, name)
        return value if isinstance(value, str) else ""
    except OSError:
        return ""


def write(name, value):
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value or "")
        return True
    except OSError:
        return False


def deleteKey():
    """Only for tests: remove the whole key."""
    if sys.platform == "win32":
        try:
            import winreg
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        except OSError:
            pass
