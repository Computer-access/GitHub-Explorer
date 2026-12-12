# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Signing in, made simple.

signIn(parent) asks how to sign in:
- Quick (recommended): GitHub's "new token" page opens with every permission already ticked. The user presses
  Generate token and the copy button; this window notices the copied token by itself, checks it with GitHub,
  stores it in Windows Credential Manager and clears the clipboard. Pasting also works.
- Device code: with the user's own OAuth app. If no Client ID is set yet, the setup page opens and the Client ID
  is picked up from the clipboard the same way.
"""

import time
import datetime
import threading

import ui
import wx

from . import appstate
from .auth import (DEVICE_PAGE_URL, OAUTH_APP_SETUP_URL, SCOPE, AuthError, findClientId, findToken, pollForToken,
                   startDeviceFlow, tokenPageUrl)
from .common import clipboardText, copyToClipboard
from .forms import pickOne, showError, showInfo
from .githubApi import ApiError, GitHubApi


def keyFingerprint(token):
    """A short, harmless name for a key, for the error log (never the key itself)."""
    import hashlib
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()[:8] if token else "none"


def logSignIn(text, token=None):
    """Sign-in events in errors.log: when a key was saved or refused, by which copy of the program. If GitHub ever
    drops a sign-in again, the log shows when and helps find out why."""
    import sys
    from .common import logError
    logError(f"Sign-in: {text}; key {keyFingerprint(token)}; program {sys.executable}")


def stillSignedIn():
    """The login when the saved key still works, else None. Signing in again would make GitHub issue one more key,
    and GitHub keeps only ten per person and app: extra sign-ins push older keys out."""
    token = appstate.token()
    if not token:
        return None
    try:
        with wx.BusyCursor():
            return GitHubApi(token).currentUser() or None
    except ApiError as error:
        if error.status == 401:
            logSignIn("GitHub refused the saved key", token)
        return None


def _clearClipboard():
    if wx.TheClipboard.Open():
        try:
            wx.TheClipboard.Clear()
        finally:
            wx.TheClipboard.Close()


class _WatchDialog(wx.Dialog):
    """Explains the steps, watches the clipboard for something (a token or a Client ID), and has a paste box."""

    def __init__(self, parent, title, steps, fieldLabel, finder, password=True):
        super().__init__(parent, title=title, size=(620, 380))
        self._finder = finder
        self._last = clipboardText()  # what was there before is never taken
        self.found = ""
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label=_("What to do")), 0, wx.LEFT | wx.TOP, 10)
        info = wx.TextCtrl(self, value=steps, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 150))
        sizer.Add(info, 1, wx.EXPAND | wx.ALL, 10)
        sizer.Add(wx.StaticText(self, label=fieldLabel), 0, wx.LEFT | wx.RIGHT, 10)
        self._field = wx.TextCtrl(self, style=wx.TE_PASSWORD if password else 0)
        sizer.Add(self._field, 0, wx.EXPAND | wx.ALL, 10)
        self._status = wx.StaticText(self, label=_("Waiting..."))
        sizer.Add(self._status, 0, wx.LEFT | wx.RIGHT, 10)
        buttons = wx.StdDialogButtonSizer()
        ok = wx.Button(self, wx.ID_OK, label=_("OK"))
        ok.SetDefault()
        buttons.AddButton(ok)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, label=_("Cancel")))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.ALL | wx.EXPAND, 10)
        self.SetSizer(sizer)
        ok.Bind(wx.EVT_BUTTON, lambda e: self._accept(self._field.GetValue()))
        self.SetEscapeId(wx.ID_CANCEL)
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._poll, self._timer)
        self._timer.Start(700)
        self.Bind(wx.EVT_WINDOW_DESTROY, lambda e: self._timer.Stop())
        info.SetFocus()

    def _poll(self, event):
        text = clipboardText()
        if text and text != self._last:
            self._last = text
            if self._finder(text):
                self._accept(text, fromClipboard=True)

    def _accept(self, text, fromClipboard=False):
        value = self._finder(text)
        if not value:
            ui.message(_("That does not look right. Copy it again."))
            return
        self._timer.Stop()
        self.found = value
        self.fromClipboard = fromClipboard
        self.EndModal(wx.ID_OK)


def signInWithToken(parent):
    """Quick sign-in. Returns the login, or None."""
    today = datetime.date.today().isoformat()
    steps = _("1. The GitHub page opens now, with every permission already ticked.\n"
              "2. Under Expiration choose how long the key works, for example No expiration.\n"
              "3. Press the Generate token button at the end of the page.\n"
              "4. Press the Copy button next to the new token (or select it and press Ctrl+C).\n"
              "This window notices the copied token by itself and signs you in. "
              "The token is kept only in Windows Credential Manager, and the clipboard is cleared.")
    wx.LaunchDefaultBrowser(tokenPageUrl(today))
    ui.message(_("The GitHub page is open. Generate the token and copy it."))
    with _WatchDialog(parent, _("Quick sign-in"), steps, _("&Or paste the token here"), findToken) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        token, fromClipboard = dlg.found, getattr(dlg, "fromClipboard", False)
    if fromClipboard:
        _clearClipboard()
    return _finishToken(parent, token)


def _finishToken(parent, token):
    ui.message(_("Checking the token with GitHub..."))
    try:
        api = GitHubApi(token)
        login = api.currentUser()
        scopes = api.tokenScopes()
    except ApiError as error:
        showError(parent, _("GitHub did not accept this token: {err}").format(err=error))
        return None
    appstate.accounts.addAccount(login, token)
    logSignIn(f"saved a token key for {login}", token)
    missing =[s for s in SCOPE.split() if s not in scopes]
    message = _("Signed in as {user}.").format(user=login)
    if missing and scopes:
        message += " " + _("Some features may not work, because the token does not allow: {list}").format(
            list=", ".join(missing))
    ui.message(message)
    showInfo(parent, message, _("Signed in"))
    return login


def askClientId(parent):
    """Guide through creating the OAuth app; the Client ID is picked up from the clipboard. Returns it or None."""
    steps = _("1. The GitHub page for a new OAuth app opens now.\n"
              "2. Application name: GitHub Explorer. Homepage URL and Authorization callback URL: https://github.com\n"
              "3. Tick Enable Device Flow, then press Register application.\n"
              "4. Copy the Client ID shown on the next page.\n"
              "This window notices the copied Client ID by itself.")
    wx.LaunchDefaultBrowser(OAUTH_APP_SETUP_URL)
    with _WatchDialog(parent, _("Your OAuth app"), steps, _("&Or paste the Client ID here"), findClientId,
                      password=False) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        clientId = dlg.found
    appstate.settings.setClientId(clientId)
    ui.message(_("Client ID saved."))
    return clientId


def signIn(parent, another=False):
    """Ask how to sign in and do it. Returns the login, or None."""
    if another:
        showInfo(parent, _("Sign in on the GitHub page with the other account. If the browser is already signed in to "
                           "GitHub, sign out there first, or use a private browser window."), _("Another account"))
    else:
        login = stillSignedIn()
        if login:
            # no new key: the saved one works (another copy of the program may have signed in meanwhile)
            message = _("You are signed in as {user}, and GitHub accepts the saved sign-in. There is no need to sign "
                        "in again; it stays until you sign out.").format(user=login)
            ui.message(message)
            showInfo(parent, message, _("Signed in"))
            return login
    clientId = appstate.settings.clientId()
    choices = [_("Quick: GitHub makes a sign-in key that this program picks up"),
               _("Device code: enter a short code on GitHub's page (recommended; nothing to set up, works for "
                 "organizations that allow GitHub Explorer)")]
    index = pickOne(parent, _("How do you want to sign in? You sign in once: every copy of the program on this "
                              "computer uses it, also after an update."), choices, 1 if clientId else 0)
    if index is None:
        return None
    if index == 0:
        return signInWithToken(parent)
    if not clientId:
        clientId = askClientId(parent)
        if not clientId:
            return None
    with SignInDialog(parent, clientId, appstate.accounts) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.login


class SignInDialog(wx.Dialog):
    """Device code: shows the code in a read-only box (already copied). Escape or Cancel stops waiting."""

    def __init__(self, parent, clientId, accounts):
        super().__init__(parent, title=_("Sign in to GitHub"), size=(520, 260))
        self._clientId, self._accounts = clientId, accounts
        self._cancelled = False
        self.login = None
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._status = wx.StaticText(self, label=_("Requesting a sign-in code from GitHub..."))
        sizer.Add(self._status, 0, wx.ALL | wx.EXPAND, 10)
        sizer.Add(wx.StaticText(self, label=_("Co&de to enter on GitHub (already copied)")), 0, wx.LEFT | wx.RIGHT, 10)
        self._code = wx.TextCtrl(self, style=wx.TE_READONLY)
        sizer.Add(self._code, 0, wx.EXPAND | wx.ALL, 10)
        cancel = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))
        sizer.Add(cancel, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        self.SetSizer(sizer)
        cancel.Bind(wx.EVT_BUTTON, lambda e: self._cancel())
        self.Bind(wx.EVT_CLOSE, lambda e: self._cancel())
        self.SetEscapeId(wx.ID_CANCEL)
        self._code.SetFocus()
        threading.Thread(target=self._run, daemon=True).start()

    def _cancel(self):
        self._cancelled = True
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)

    def _run(self):
        try:
            userCode, uri, deviceCode, interval, expires = startDeviceFlow(self._clientId)
            wx.CallAfter(self._showCode, userCode, uri)
            token = pollForToken(self._clientId, deviceCode, interval, expires, cancelled=lambda: self._cancelled)
            if self._cancelled:
                return
            login = ""
            for attempt in range(3):  # the account name names the saved sign-in: never save one without it
                try:
                    login = GitHubApi(token).currentUser()
                    break
                except ApiError:
                    if attempt == 2:
                        raise
                    time.sleep(2)
            if not login:
                raise ApiError("GitHub did not say which account signed in. Try signing in again.")
            self._accounts.addAccount(login, token)
            logSignIn(f"saved a device-code key for {login or '(unknown)'}", token)
            wx.CallAfter(self._done, login)
        except (AuthError, ApiError) as error:
            if not self._cancelled:
                text = str(error)
                if "device" in text.lower() and "flow" in text.lower():
                    text += " " + _("On the OAuth app's page on GitHub, tick Enable Device Flow and save.")
                wx.CallAfter(self._fail, text)

    def _showCode(self, userCode, uri):
        if self._cancelled:
            return
        self._code.SetValue(userCode)
        self._status.SetLabel(_("Enter this code on the GitHub page. Waiting for approval..."))
        copyToClipboard(userCode)
        wx.LaunchDefaultBrowser(uri or DEVICE_PAGE_URL)
        ui.message(_("Code {code} copied. Enter it on the GitHub page.").format(code=userCode))

    def _done(self, login):
        self.login = login or "GitHub"
        ui.message(_("Signed in as {user}.").format(user=self.login))
        if self.IsModal():
            self.EndModal(wx.ID_OK)

    def _fail(self, message):
        self._status.SetLabel(message)
        ui.message(message)
