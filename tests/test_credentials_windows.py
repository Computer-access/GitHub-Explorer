"""Real Windows Credential Manager round trip with a throwaway entry (deleted at the end).

Run on Windows: python tests/test_credentials_windows.py
"""
import sys

from helpers import check

from ghx.auth import CredentialStore

if sys.platform != "win32":
    print("SKIPPED: not Windows")
    sys.exit(0)
store = CredentialStore("GitHubExplorer/selftest-delete-me")
store.deleteToken()
check(store.loadToken() is None, "no entry before the test")
token = "gho_" + "x" * 36 + "ಕನ್ನಡ"
store.saveToken(token)
check(store.loadToken() == token, "saved and read back, including non-English letters")
store.saveToken("second")
check(store.loadToken() == "second", "overwrite")
store.deleteToken()
check(store.loadToken() is None, "deleted")
store.deleteToken()
print("ok: deleting twice is harmless")
print("CREDENTIAL MANAGER TEST RAN")
