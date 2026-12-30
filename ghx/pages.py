# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""One window with pages, used like a web browser (2.9.0).

Every window of the program (the main list, a repository, an issue, a text or an editor) is a page shown in the same
place, so the taskbar and Alt+Tab show one GitHub Explorer window. Moving between pages works like in a web browser:

- Alt+Left goes back to the page you came from, Alt+Right forward again (the pages stay open);
- Ctrl+Tab opens the list of open pages, most recently used first, with the page used before this one selected:
  Ctrl+Tab and Enter goes back and forth between two pages; arrows (or Ctrl+Tab again) choose another one,
  Delete closes the chosen page;
- Alt+Home is the main window; Ctrl+W closes the page and goes back.

Each page is still its own frame; only the current one is shown. Pages are owned by the main window (not by the page
they were opened from), so closing a repository does not take the pages opened from it along. Closing asks every
page that would go with it first (an editor with changes asks to save), and stops when one says no.
"""

import ui
import wx

from . import ctxmenu

_pages = []        # open pages in the order they were opened; the first is the main window
_history = []      # back and forward: the path the user took (no page twice)
_pos = [-1]        # the current place in _history
_current = [None]
_counter = [0]     # for "most recently used" order
_navigating = [False]


def alive(frame):
    try:
        return bool(frame) and not frame.IsBeingDeleted()
    except RuntimeError:
        return False


def openPages():
    """The open pages, in the order they were opened (the main window first)."""
    _pages[:] = [page for page in _pages if alive(page)]
    return list(_pages)


def recentPages():
    """The open pages, the most recently used first."""
    return sorted(openPages(), key=lambda page: -getattr(page, "_usedAt", 0))


def currentPage():
    page = _current[0]
    return page if alive(page) else None


def mainPage():
    pages = openPages()
    return pages[0] if pages else None


def modalOpen():
    """True while a dialog of the program waits for an answer: a page must not open in place then, because hiding
    the page that owns the dialog would leave the dialog out of reach."""
    for window in wx.GetTopLevelWindows():
        try:
            if isinstance(window, wx.Dialog) and window.IsShown() and window.IsModal():
                return True
        except RuntimeError:
            continue
    return False


def _clean():
    _history[:] = [page for page in _history if alive(page)]
    current = currentPage()
    _pos[0] = _history.index(current) if current in _history else len(_history) - 1


def _visit(page):
    """Remember that page is shown now. Back and forward only move the place in the path; any other way of coming
    to a page (opening it, the list of pages, the Window menu) puts it at the end of the path, after the page it
    was opened from."""
    _counter[0] += 1
    page._usedAt = _counter[0]
    if _navigating[0] and page in _history:
        _pos[0] = _history.index(page)
        return
    before = _history[_pos[0]] if 0 <= _pos[0] < len(_history) else None
    for p in (before, page):
        while p in _history:
            _history.remove(p)
    if alive(before) and before is not page:
        _history.append(before)
    _history.append(page)
    _pos[0] = len(_history) - 1


def _forget(page):
    for pages in (_pages, _history):
        while page in pages:
            pages.remove(page)
    if _current[0] is page:
        _current[0] = None


def goBack(step=-1):
    """Alt+Left (step -1) and Alt+Right (step 1)."""
    _clean()
    index = _pos[0] + step
    while 0 <= index < len(_history) and not alive(_history[index]):
        index += step
    if not 0 <= index < len(_history):
        ui.message(_("This is the first page.") if step < 0 else _("There is no next page."))
        return None
    page = _history[index]
    _navigating[0] = True
    try:
        page.bringToFront()
    finally:
        _navigating[0] = False
    return page


def showMain():
    page = mainPage()
    if page is None:
        return
    if page is currentPage():
        ui.message(_("This is the main window."))
        return
    page.bringToFront()


class PageMixin:
    """Makes a wx.Frame a page of the one window. Call _initPage(parent) before wx.Frame.__init__ with the parent
    it returns, and _pageReady() after the frame is built."""

    @staticmethod
    def pageOwner(parent):
        """Pages are owned by the main window. A window opened from a dialog stays a window of that dialog."""
        try:
            top = wx.GetTopLevelParent(parent) if parent else None
        except RuntimeError:
            top = None
        if isinstance(top, wx.Dialog) or modalOpen():
            return parent, False
        main = mainPage()
        return (main if main is not None else parent), True

    def _initPage(self, parent):
        owner, self._inPlace = self.pageOwner(parent)
        return owner

    def _pageReady(self):
        if self._inPlace:
            _pages.append(self)

    # ----- showing -----

    def _showPage(self, show, superShow):
        """Showing a page puts it in the place of the page shown before, which is hidden (one window)."""
        if not show:
            return superShow(False)
        if not getattr(self, "_inPlace", False):
            result = superShow(True)
            wx.CallAfter(self._focusPage)
            return result
        old = currentPage()
        if old is not None and old is not self:
            maximized = old.IsMaximized()
            if not maximized:
                if self.IsMaximized():
                    self.Maximize(False)
                self.SetRect(old.GetRect())
            result = superShow(True)
            if maximized:
                self.Maximize(True)
            if not modalOpen():  # a page that owns an open dialog stays, or the dialog would be locked away
                old.Hide()  # after the new page is shown, so the focus never leaves the program
        else:
            result = superShow(True)
        _current[0] = self
        _visit(self)
        wx.CallAfter(self._focusPage)
        return result

    def bringToFront(self):
        """An open page that is asked for again: show it (also when minimized) with the focus inside it."""
        if not getattr(self, "_inPlace", False):
            self._focusPage()
            return
        if not self.IsShown() or currentPage() is not self:
            self.Show()
        else:
            _visit(self)
        self._focusPage()

    def _focusPage(self):
        try:
            if self.IsIconized():
                self.Iconize(False)
            self.Raise()
            target = self.pageFocus()
            if target is not None:
                target.SetFocus()
        except RuntimeError:
            pass  # closed meanwhile

    def pageFocus(self):
        """The control that gets the focus when the page is shown."""
        return None

    # ----- closing -----

    def closeOwnedPages(self):
        """Close the windows this one owns (the main window owns every page). False when one of them refused."""
        for child in list(self.GetChildren()):
            if isinstance(child, wx.TopLevelWindow) and child is not self and alive(child) \
                    and not isinstance(child, wx.Dialog):
                if not child.Close():
                    if alive(child):
                        child.bringToFront() if hasattr(child, "bringToFront") else child.Raise()
                        return False
        return True

    def leavePage(self):
        """The page is closing: forget it and show the page before it in its place."""
        wasCurrent = currentPage() is self
        isMain = mainPage() is self
        _clean()
        index = _history.index(self) if self in _history else -1
        _forget(self)
        if wasCurrent and not isMain:
            candidates = [p for p in _history[:max(index, 0)][::-1] if alive(p)] or \
                         [p for p in recentPages() if p is not self]
            back = candidates[0] if candidates else None
            if back is not None:
                if not back.IsMaximized():
                    back.SetRect(self.GetRect())
                _navigating[0] = True
                try:
                    back.Show()
                finally:
                    _navigating[0] = False

    # ----- keys and menus -----

    def handlePageKey(self, event):
        """Keys that work on every page. True when the key was used."""
        key = event.GetKeyCode()
        ctrl, alt, shift = event.ControlDown(), event.AltDown(), event.ShiftDown()
        if key == wx.WXK_TAB and ctrl and not alt:
            self.chooseWindow(backwards=shift)
            return True
        if key in (wx.WXK_LEFT, wx.WXK_NUMPAD_LEFT) and alt and not ctrl and not shift:
            goBack(-1)
            return True
        if key in (wx.WXK_RIGHT, wx.WXK_NUMPAD_RIGHT) and alt and not ctrl and not shift:
            goBack(1)
            return True
        if key in (wx.WXK_HOME, wx.WXK_NUMPAD_HOME) and alt and not ctrl and not shift:
            showMain()
            return True
        if key == wx.WXK_F1 and shift and not ctrl and not alt:
            showKeys(self)
            return True
        return False

    def chooseWindow(self, backwards=False):
        pages = recentPages()
        if len(pages) < 2:
            ui.message(_("Only this window is open."))
            return
        with WindowList(self, backwards) as dlg:
            dlg.ShowModal()
            chosen = dlg.chosen
        if chosen is not None and alive(chosen):
            chosen.bringToFront()

    def windowMenuItems(self):
        """(label, handler, enabled) entries of the Window menu, then the open pages."""
        return [
            (_("Back to the previous page (Alt+Left)"), lambda: goBack(-1), True),
            (_("Forward (Alt+Right)"), lambda: goBack(1), True),
            (_("Open windows... (Ctrl+Tab)"), lambda: self.chooseWindow(), True),
            (_("The main window (Alt+Home)"), showMain, mainPage() is not self),
            (_("Close this window (Ctrl+W)"), lambda: self.Close(), True),
            (_("Keys of this window (Shift+F1)"), lambda: showKeys(self), True),
        ]

    def fillWindowMenu(self, menu):
        """The Window menu lists the open pages, the most recently used first; it is filled each time it opens."""
        for menuItem in list(menu.GetMenuItems()):
            self.Unbind(wx.EVT_MENU, id=menuItem.GetId())
            menu.Delete(menuItem)
        for label, handler, enabled in self.windowMenuItems():
            item = menu.Append(wx.ID_ANY, label)
            item.Enable(bool(enabled))
            self.Bind(wx.EVT_MENU, lambda e, h=handler: wx.CallAfter(h), item)
        menu.AppendSeparator()
        for number, page in enumerate(recentPages(), start=1):
            title = page.GetTitle().replace("\t", " ").replace("&", "&&")
            label = f"&{number} {title}" if number < 10 else title
            item = menu.AppendCheckItem(wx.ID_ANY, label)
            item.Check(page is self)
            self.Bind(wx.EVT_MENU, lambda e, p=page: wx.CallAfter(lambda: p.bringToFront() if alive(p) else None),
                      item)


def keysText(frame):
    """Every key of a window: the menus as they are now (the current view's menu included), then the keys that
    work in every window."""
    lines = []
    bar = frame.GetMenuBar()

    def walk(menu, path):
        for item in menu.GetMenuItems():
            if item.IsSeparator():
                continue
            text, _tab, key = item.GetItemLabel().partition("\t")
            text = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
            if item.GetSubMenu():
                walk(item.GetSubMenu(), path + [text])
            elif key:
                lines.append(_("{key}: {command} ({menu})").format(key=key, command=text, menu=" > ".join(path)))
    if bar is not None:
        for index in range(bar.GetMenuCount()):
            title = bar.GetMenuLabelText(index)
            if title.replace("&", "") in (_("&Window").replace("&", ""),):
                continue
            walk(bar.GetMenu(index), [title])
    lines.append("")
    lines.append(_("In every window:"))
    lines += [
        _("Alt+Left: back to the page you came from"),
        _("Alt+Right: forward again"),
        _("Ctrl+Tab: the list of open windows (Enter goes there, Delete closes the chosen one)"),
        _("Alt+Home: the main window"),
        _("Ctrl+W: close this window and go back"),
        _("Applications key, Shift+F10 or a right click: the menu of the selected item, of the details or of the text"),
        _("Shift+F1: this list"),
    ]
    return "\n".join(lines)


def showKeys(frame):
    from .textwin import TextFrame
    TextFrame(frame, _("Keys: {title}").format(title=frame.GetTitle()), keysText(frame)).Show()


def describePage(page, number, count):
    title = page.GetTitle()
    if page is currentPage():
        return _("{title} (this window)").format(title=title)
    if page is mainPage():
        return _("{title} (main window)").format(title=title)
    return title


class WindowList(wx.Dialog):
    """Ctrl+Tab: the open pages, the most recently used first. Enter goes there, Delete closes the chosen page,
    Escape stays. Ctrl+Tab and Ctrl+Shift+Tab move in the list too."""

    def __init__(self, parent, backwards=False):
        super().__init__(parent, title=_("Open windows"), size=(560, 380),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.chosen = None
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._label = wx.StaticText(self, label=_("&Open windows (Enter goes there, Delete closes it)"))
        sizer.Add(self._label, 0, wx.ALL, 8)
        self._list = wx.ListBox(self, style=wx.LB_SINGLE | wx.WANTS_CHARS)
        sizer.Add(self._list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(sizer)
        self._fill(len(recentPages()) - 1 if backwards else 1)
        self.Bind(wx.EVT_CHAR_HOOK, self._onKey)
        self._list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self._go())
        ctxmenu.bind(self._list, lambda: [(_("Go to this window") + "\tEnter", self._go),
                                          (_("Close this window") + "\tDel", self._closeChosen)])
        self.SetEscapeId(wx.ID_CANCEL)
        self._list.SetFocus()
        self.CentreOnParent()

    def _fill(self, selection):
        self._pages = recentPages()
        count = len(self._pages)
        self._list.Set([describePage(p, i + 1, count) for i, p in enumerate(self._pages)])
        if self._pages:
            self._list.SetSelection(max(0, min(selection, count - 1)))

    def _move(self, step):
        count = self._list.GetCount()
        if count:
            self._list.SetSelection((self._list.GetSelection() + step) % count)

    def _onKey(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_TAB and event.ControlDown():
            self._move(-1 if event.ShiftDown() else 1)
            return
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._go()
            return
        if key in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
            self._closeChosen()
            return
        event.Skip()

    def _go(self):
        index = self._list.GetSelection()
        if 0 <= index < len(self._pages):
            self.chosen = self._pages[index]
        self.EndModal(wx.ID_OK)

    def _closeChosen(self):
        index = self._list.GetSelection()
        if not 0 <= index < len(self._pages):
            return
        page = self._pages[index]
        if page is mainPage():
            ui.message(_("The main window stays open. Alt+F4 there ends the program."))
            return
        if page is currentPage():
            ui.message(_("To close this window, press Escape, then Ctrl+W."))
            return
        title = page.GetTitle()
        if not page.Close():
            ui.message(_("{title} stays open.").format(title=title))
            return
        wx.SafeYield(self, True)
        self._fill(index)
        ui.message(_("{title} closed.").format(title=title))
        if len(self._pages) < 2:
            self.EndModal(wx.ID_CANCEL)
