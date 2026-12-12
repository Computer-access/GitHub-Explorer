# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Keeping the program reachable (2.9.0).

The freeze seen in other programs of the same author, and possible here too: work that runs in the background
(sending, a download, a list loading) finishes while you are in another program or on another page, and its message
box opens behind, owned by a hidden page. The box locks the window you can see, so it seems frozen and cannot even be
closed. Here:

- owner(parent): a dialog never belongs to a hidden or closed page; it goes to the page you are on;
- later(show): a message that only informs waits while another program is in front, and comes up when you return
  (the taskbar button flashes meanwhile);
- when you come back with Alt+Tab, an open dialog or message box of the program is brought to the front;
- fastRichText: rich text boxes with Kannada text no longer look for fonts letter by letter (that made long texts
  take a very long time, the window seeming frozen);
- the watchdog (watchdog.py) writes to the error log where the program is stuck when it stops answering.
"""

import sys

import wx

_pending = []
_installed = [False]
_showing = [False]


def _top(window):
    try:
        return wx.GetTopLevelParent(window) if window else None
    except RuntimeError:
        return None


def _usable(window):
    try:
        return bool(window) and not window.IsBeingDeleted() and window.IsShown()
    except RuntimeError:
        return False


def owner(parent):
    """The window a dialog should belong to: parent, unless it is a hidden or closed page (then the page shown now)."""
    top = _top(parent)
    if _usable(top):
        return parent
    from .pages import currentPage, mainPage
    page = currentPage() or mainPage()
    if _usable(page):
        return page
    return parent if top is not None and not top.IsBeingDeleted() else None


def appActive():
    """False only when we know another program is in front (Windows)."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        foreground = ctypes.windll.user32.GetForegroundWindow()
        if not foreground:
            return True
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(foreground, ctypes.byref(pid))
        import os
        return pid.value == os.getpid()
    except Exception:
        return True


def install():
    """Watch for the program becoming active again (once; safe to call many times)."""
    if _installed[0]:
        return
    app = wx.GetApp()
    if app is None:
        return
    _installed[0] = True
    app.Bind(wx.EVT_ACTIVATE_APP, _onActivateApp)


def later(show):
    """Run show() now, or when the program is active again if another program is in front."""
    install()
    if appActive() and not _showing[0]:
        _run(show)
        return
    _pending.append(show)
    _attention()


def _run(show):
    _showing[0] = True
    try:
        show()
    finally:
        _showing[0] = False
    if _pending and appActive():
        wx.CallAfter(_showNext)


def _showNext():
    if _pending and not _showing[0] and appActive():
        _run(_pending.pop(0))


def _attention():
    """Flash the taskbar button (Windows: the only place where a message waits)."""
    if sys.platform != "win32":
        return
    from .pages import currentPage, mainPage
    page = currentPage() or mainPage()
    try:
        if page is not None:
            page.RequestUserAttention(wx.USER_ATTENTION_INFO)
    except RuntimeError:
        pass


def _onActivateApp(event):
    event.Skip()
    if event.GetActive():
        # after the activation is over: a dialog opened from inside the activation event can hang
        wx.CallLater(150, _afterActivate)


def _afterActivate():
    if _pending:
        _showNext()
    else:
        raiseOpenDialog()


def raiseOpenDialog():
    """Bring an open dialog or message box of the program to the front, so it can be answered."""
    for window in wx.GetTopLevelWindows():
        try:
            if isinstance(window, wx.Dialog) and window.IsShown():
                window.Raise()
                _foreground(window.GetHandle())
                return True
        except RuntimeError:
            continue
    # wx.MessageBox is a Windows message box, which wx does not list: find it among this thread's windows
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            found = []

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def each(hwnd, lparam):
                name = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, name, 64)
                if name.value == "#32770" and user32.IsWindowVisible(hwnd):
                    found.append(hwnd)
                    return False
                return True
            user32.EnumThreadWindows(ctypes.windll.kernel32.GetCurrentThreadId(), each, 0)
            if found:
                _foreground(found[0])
                return True
        except Exception:
            pass
    return False


def _foreground(hwnd):
    if sys.platform != "win32" or not hwnd:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


# ----- rich text boxes -----

EM_SETLANGOPTIONS = 0x0400 + 120
EM_GETLANGOPTIONS = 0x0400 + 121
IMF_AUTOFONT = 0x0002
IMF_AUTOFONTSIZEADJUST = 0x0010
_fontName = [None]


def _indicFont():
    if _fontName[0] is None:
        _fontName[0] = ""
        try:
            for name in ("Nirmala UI", "Nirmala Text"):
                if wx.FontEnumerator.IsValidFacename(name):
                    _fontName[0] = name
                    break
        except Exception:
            pass
    return _fontName[0]


def fastRichText(ctrl):
    """Windows rich text boxes look for a font for every letter of a script the box font lacks (Kannada in Segoe
    UI); with long texts this takes so long that the window seems frozen. Use a font that has the Indian scripts
    and switch that search off. Windows only; nothing changes elsewhere."""
    if sys.platform != "win32":
        return
    try:
        name = _indicFont()
        if name:
            font = ctrl.GetFont()
            font.SetFaceName(name)
            ctrl.SetFont(font)
        import ctypes
        hwnd = ctrl.GetHandle()
        send = ctypes.windll.user32.SendMessageW
        options = send(hwnd, EM_GETLANGOPTIONS, 0, 0)
        send(hwnd, EM_SETLANGOPTIONS, 0, options & ~(IMF_AUTOFONT | IMF_AUTOFONTSIZEADJUST))
    except Exception:
        pass


# ----- waiting for GitHub without freezing -----

_waiting = [0]


def _canWait():
    try:
        app = wx.GetApp()
        return app is not None and wx.IsMainThread() and app.IsMainLoopRunning()
    except Exception:
        return False


def waitInBackground(work, sayAfter=2.0):
    """Run work() (a call to GitHub) in a background thread while the window thread keeps answering.

    Some commands still ask GitHub directly from the window thread; while GitHub was slow, the program then did not
    answer at all (Windows: "Not responding", NVDA silent) for up to half a minute. Now the windows keep being drawn
    and read, keys wait until the answer comes (so nothing runs twice), and after two seconds NVDA says that the
    program waits for GitHub. Outside the window thread, or without a running program (tests), work() simply runs.
    """
    if not _canWait():
        return work()
    import threading
    import time
    box = {}

    def run():
        try:
            box["result"] = work()
        except BaseException as error:  # handed to the caller below
            box["error"] = error
    thread = threading.Thread(target=run, daemon=True, name="github-call")
    thread.start()
    thread.join(0.15)  # most answers come at once: no change at all then
    if thread.is_alive():
        started = time.monotonic()
        said = False
        _waiting[0] += 1
        try:
            while thread.is_alive():
                # only drawing and the like: keys and clicks wait until the answer is there (nothing runs twice),
                # and no other work starts in between; the focus stays where it is
                try:
                    loop = wx.EventLoopBase.GetActive()
                    if loop is not None:
                        loop.YieldFor(wx.EVT_CATEGORY_UI)
                except Exception:
                    pass
                thread.join(0.05)
                if not said and time.monotonic() - started > sayAfter:
                    said = True
                    try:
                        import ui
                        ui.message(_("Waiting for GitHub..."))
                    except Exception:
                        pass
        finally:
            _waiting[0] -= 1
    if "error" in box:
        raise box["error"]
    return box.get("result")
