# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Several GitHub accounts. No NVDA or wx imports.

Account names (logins) and the active one are kept in settings.json. Each token is
kept in Windows Credential Manager under its own entry, never in a file.
The single token of earlier versions (target GitHubExplorer/token) keeps working
until it is moved to a named account with migrateLegacy().
"""

from .auth import ADDON_CREDENTIAL_TARGET, CREDENTIAL_TARGET, AuthError, CredentialStore


class AccountManager:
    """Has the same loadToken / saveToken / deleteToken methods as CredentialStore, for the active account."""

    def __init__(self, settings, backend=None):
        self._settings = settings
        self._backend = backend
        self._legacy = CredentialStore(CREDENTIAL_TARGET, backend=backend)
        self._discovered = False
        self.foundOnComputer = []  # accounts this copy took from Credential Manager at this start (no list of its own)

    def _store(self, login):
        return CredentialStore(f"{CREDENTIAL_TARGET}/{login}", backend=self._backend)

    # ----- names -----

    def accounts(self):
        names = self._settings.get("accounts", [])
        names = [n for n in names if isinstance(n, str) and n]
        if not names and not self._discovered:
            self._discovered = True
            names = self.discover()
        return names

    def discover(self):
        """A copy of the program that has no account list yet (another folder, a new installation, an update) uses
        the sign-ins already stored in Windows Credential Manager, so nobody signs in again. Sign-ins of the earlier
        add-on are taken over when there is none of the program's own. Returns the account names."""
        try:
            names = CredentialStore(CREDENTIAL_TARGET, backend=self._backend).storedLogins()
            if not names:
                addon = CredentialStore(ADDON_CREDENTIAL_TARGET, backend=self._backend)
                for login in addon.storedLogins():
                    token = CredentialStore(f"{ADDON_CREDENTIAL_TARGET}/{login}", backend=self._backend).loadToken()
                    if token:
                        self._store(login).saveToken(token)
                        names.append(login)
        except (AuthError, OSError, ValueError):
            return []
        names = sorted(set(n for n in names if n and "/" not in n), key=str.lower)
        if names:
            self.foundOnComputer = list(names)
            self._settings.set("accounts", names)
            if self._settings.get("activeAccount", "") not in names:
                self._settings.set("activeAccount", names[0])
        return names

    def activeLogin(self):
        names = self.accounts()  # first: finding saved sign-ins also sets the active account
        active = self._settings.get("activeAccount", "")
        return active if active in names else ""

    def setActive(self, login):
        if login not in self.accounts():
            raise AuthError("This account is not in the list.")
        self._settings.set("activeAccount", login)

    # ----- tokens of the active account -----

    def loadToken(self):
        login = self.activeLogin()
        if login:
            return self._store(login).loadToken()
        return self._legacy.loadToken()

    def saveToken(self, token):
        """Saves without a name (used only when the login is not known)."""
        self._legacy.saveToken(token)

    def deleteToken(self):
        """Sign out of the active account."""
        login = self.activeLogin()
        if login:
            self.removeAccount(login)
        else:
            self._legacy.deleteToken()

    # ----- adding and removing -----

    def addAccount(self, login, token):
        """Save a token under its login and make it the active account."""
        if not login:
            self.saveToken(token)
            return
        self._store(login).saveToken(token)
        names = self.accounts()
        if login not in names:
            names.append(login)
            self._settings.set("accounts", names)
        self._settings.set("activeAccount", login)

    def removeAccount(self, login):
        self._store(login).deleteToken()
        names = [n for n in self.accounts() if n != login]
        self._settings.set("accounts", names)
        if self._settings.get("activeAccount", "") == login:
            self._settings.set("activeAccount", names[0] if names else "")

    def hasLegacyToken(self):
        try:
            return bool(self._legacy.loadToken())
        except AuthError:
            return False

    def migrateLegacy(self, fetchLogin):
        """Move the unnamed token of earlier versions to a named account. fetchLogin(token) returns the login.

        Returns the login, or '' when there was nothing to move.
        """
        token = self._legacy.loadToken()
        if not token:
            return ""
        login = fetchLogin(token)
        if not login:
            return ""
        self._store(login).saveToken(token)
        names = self.accounts()
        if login not in names:
            names.append(login)
            self._settings.set("accounts", names)
        if not self.activeLogin():
            self._settings.set("activeAccount", login)
        self._legacy.deleteToken()
        return login
