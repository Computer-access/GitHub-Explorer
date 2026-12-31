# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Small helpers shared by the windows: background work, clipboard, browser, sign-in check."""

import threading

import ui
import wx

from .addonStore import StoreError
from .fileops import FileOpError
from .forms import showError
from .gitcli import GitError
from .githubApi import ApiError

KNOWN_ERRORS = (GitError, ApiError, FileOpError, StoreError)


def logError(text, withTrace=False):
    """Append to errors.log in the data folder (Tools, Open the error log)."""
    try:
        import datetime
        import traceback
        from . import appstate
        if appstate.dataDir is None:
            return
        entry = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {text}\n"
        if withTrace:
            entry += traceback.format_exc() + "\n"
        path = appstate.dataDir / "errors.log"
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix(".old.log"))
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(entry)
    except Exception:
        pass


def runAsync(window, work, done):
    """Run work() in a thread, then call done(result, error) on the UI thread (skipped if the window closed)."""
    def worker():
        try:
            result, error = work(), None
        except KNOWN_ERRORS as exc:
            result, error = None, str(exc)
            # git's whole output goes to the log too (the message keeps only its main line)
            details = getattr(exc, "details", "")
            logError(f"{type(exc).__name__}: {exc}" + (f"\nGit output:\n{details.strip()}" if details else ""),
                     withTrace=True)
        except Exception as exc:  # keep the program alive; show the problem
            result, error = None, _("Unexpected error: {err}").format(err=exc)
            logError(f"Unexpected {type(exc).__name__}: {exc}", withTrace=True)
        wx.CallAfter(_deliver, window, done, result, error)
    threading.Thread(target=worker, daemon=True).start()


def _deliver(window, done, result, error):
    try:
        if window and not window.IsBeingDeleted():
            done(result, error)
    except RuntimeError:
        pass  # the window closed while the work ran


def afterWork(parent, okText, onDone=None):
    """A done(result, error) callback that reports the outcome."""
    def done(result, error):
        if error:
            # onDone is for success only: before 2.9.0 a failed delete still closed the window as if done
            showError(parent, error)
            return
        ui.message(okText(result) if callable(okText) else okText)
        if onDone:
            onDone()
    return done


def openInBrowser(url):
    if url:
        wx.LaunchDefaultBrowser(url)
    else:
        ui.message(_("No web address is known for this item."))


def copyToClipboard(text):
    if text and wx.TheClipboard.Open():
        try:
            wx.TheClipboard.SetData(wx.TextDataObject(text))
        finally:
            wx.TheClipboard.Close()
        return True
    return False


def copyAndSay(text):
    if copyToClipboard(text):
        ui.message(_("Copied."))


def clipboardText():
    text = ""
    if wx.TheClipboard.Open():
        try:
            data = wx.TextDataObject()
            if wx.TheClipboard.GetData(data):
                text = data.GetText()
        finally:
            wx.TheClipboard.Close()
    return text


def requireApi(parent):
    """The GitHub API client, or None after telling the user to sign in."""
    from . import appstate
    api = appstate.api()
    if api is None:
        showError(parent, _("Sign in to GitHub first: Account menu, Sign in to GitHub."))
    return api


def when(stamp):
    return (stamp or "").replace("T", " ").replace("Z", "")[:16]
