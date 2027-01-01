# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""The window every screen of the program is built on.

A window shows one list and a details box. Everything you can do is in the menu bar:
- File, Edit and View menus, and the window's own menus;
- one menu that belongs to the current view (Issue, Release, File and so on). The same
  items open with the Applications key (Shift+F10, right click) on the list. The details
  box has such a menu too: copy, read in a window, and the item's menu.
There are no buttons to tab through: Tab moves only between the list and the details. Views of one group
(View.group) are shown side by side as columns of lists (three to a row); then Tab goes through each list of
the group and then to the details, and the menu follows the list that has the focus.
Enter runs the view's main action, F5 refreshes, Ctrl+F filters the list.
"""

from contextlib import contextmanager

import ui
import wx

from . import ctxmenu, keys, winfocus
from .common import KNOWN_ERRORS, copyAndSay, runAsync
from .forms import askText, showError


class Action:
    """A menu item. handler(item) gets the selected item (or None); returning True reloads the view.

    key: accelerator text such as "Ctrl+N" or "Del". needsItem: disabled without a selection.
    """

    def __init__(self, label, handler, key="", needsItem=True, enabled=None):
        self.label, self.handler, self.key, self.needsItem, self.enabled = label, handler, key, needsItem, enabled


SEPARATOR = None


class _Recorder(set):
    """A set of taken keys that also notes the keys given out from the key table."""

    def __init__(self, taken, given):
        super().__init__(taken)
        self._given = given

    def add(self, key):
        super().add(key)
        self._given.add(key)

# One window per repository, issue, pull request, commit, run, person or organization: opening it again brings the
# open window to the front instead of making a second window that downloads everything again.
_openWindows = {}


def _alive(frame):
    try:
        return bool(frame) and not frame.IsBeingDeleted()
    except RuntimeError:
        return False


def findOpen(match):
    """The open window for which match(frame) is True, or None."""
    for frame in list(_openWindows.values()):
        if _alive(frame) and match(frame):
            return frame
    return None


def showOpen(key, onExisting=None):
    """Bring the open window for key to the front and return it; None when it is not open."""
    frame = _openWindows.get(key)
    if not _alive(frame):
        _openWindows.pop(key, None)
        return None
    if onExisting:
        onExisting(frame)
    frame.bringToFront()
    return frame


def remember(key, frame):
    """Register a window that was made without openOnce (for example after a download)."""
    if frame is not None:
        _openWindows[key] = frame
    return frame


def windowKey(*parts):
    """A key for openOnce: GitHub names are not case-sensitive."""
    return tuple(str(part).lower() for part in parts)


def openOnce(key, create, onExisting=None):
    """Open the window for key with create(), or bring the open one to the front (onExisting(frame) can switch it
    to another view). Returns the window."""
    frame = showOpen(key, onExisting)
    if frame is not None:
        return frame
    frame = create()
    if frame is not None:
        _openWindows[key] = frame
    return frame


# ----- one window (2.9.0): see pages.py -----
from .pages import (PageMixin, alive as _pageAlive, currentPage, mainPage, openPages,  # noqa: E402,F401
                    recentPages)


def _itemKey(item):
    """What an item is, independent of how its line reads: a local path, a GitHub id, a commit, a name."""
    if isinstance(item, dict):
        for field in ("path", "node_id", "id", "sha", "full_name", "number", "name"):
            if item.get(field) not in (None, ""):
                return (field, str(item[field]))
        return None
    return item if isinstance(item, (str, int, tuple)) else None


class View:
    """One list of things: what to load, how to say each item, its details and its menu."""

    def __init__(self, title, menuTitle, loader, describe, detail=None, actions=(), onActivate=None,
                 emptyText="", asyncDetail=False, moreLoader=None, statusText=None, autoLoad=True, group=None,
                 key=None):
        self.title = title
        self.menuTitle = menuTitle
        self.loader = loader
        self.describe = describe
        self.detail = detail or (lambda item: describe(item))
        self.actions = list(actions)
        self.onActivate = onActivate
        self.emptyText = emptyText
        self.asyncDetail = asyncDetail
        self.moreLoader = moreLoader
        self.statusText = statusText
        self.autoLoad = autoLoad
        self.items = []
        self.loaded = False
        self.selection = 0
        self.group = group      # views of one group are shown together, each in its own list (a column)
        self.key = key          # its key in the View menu, when it is not simply the next one of Ctrl+1 to Ctrl+0
        self.shown = []         # the items in the list (after the filter)
        self.filter = ""
        self.loadSeq = 0
        self.userMoved = False


class BrowserFrame(PageMixin, wx.Frame):
    """A window with a menu bar, a list and a details box.

    views: the View objects (View menu, Ctrl+1 to Ctrl+0).
    fileMenu: Action list for the File menu (Close or Exit is added at the end).
    extraMenus: list of (title, [Action or SEPARATOR]) placed after the view's menu.
    """

    def __init__(self, parent, title, views, fileMenu=(), extraMenus=(), helpMenu=(), size=(1000, 700),
                 escapeCloses=True, exitLabel=None):
        owner = self._initPage(parent)
        super().__init__(owner, title=title, size=size)
        self.views = views
        self.view = None
        self._fileMenu = list(fileMenu)
        self._extraMenus = list(extraMenus)
        self._helpMenu = list(helpMenu)
        self._exitLabel = exitLabel or _("&Close\tCtrl+W")
        self._noView = View("", "", lambda: [], str)   # stands in before the first view is shown
        self._columns = {}                             # view -> (label, list) of the views shown as columns
        self._groupShown = None
        self._background = False
        self._detailSeq = 0
        self._menuHandlers = {}
        self._viewMenuIds = []

        panel = self._panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._mainLabel = wx.StaticText(panel, label="")
        sizer.Add(self._mainLabel, 0, wx.LEFT | wx.TOP, 8)
        # WANTS_CHARS: without it the panel takes Enter before the list sees it.
        self._mainList = wx.ListBox(panel, style=wx.LB_SINGLE | wx.WANTS_CHARS)
        sizer.Add(self._mainList, 3, wx.EXPAND | wx.ALL, 8)
        # the columns of a group of views: made before the details so that Tab reaches them first
        self._groupPanel = wx.Panel(panel)
        self._groupSizer = wx.GridSizer(0, 3, 4, 8)
        self._groupPanel.SetSizer(self._groupSizer)
        self._groupPanel.Hide()
        sizer.Add(self._groupPanel, 3, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(panel, label=_("Details")), 0, wx.LEFT, 8)
        self._text = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        winfocus.fastRichText(self._text)
        sizer.Add(self._text, 2, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        self.CreateStatusBar()

        self._bindList(self._mainList)
        ctxmenu.bind(self._text, self._detailsMenu)
        self.Bind(wx.EVT_MENU_OPEN, self._onMenuOpen)
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self._buildMenus()
        self._pageReady()
        self.Bind(wx.EVT_CLOSE, self._onPageClose)
        for view in views:
            if view.group is not None:
                self._makeColumn(view)
        if views:
            self.showView(0)

    # ----- the list of the current view: the one list, or the view's column -----

    @property
    def _list(self):
        column = self._columns.get(self.view)
        return column[1] if column else self._mainList

    @property
    def _listLabel(self):
        column = self._columns.get(self.view)
        return column[0] if column else self._mainLabel

    @property
    def _shown(self):
        return (self.view or self._noView).shown

    @_shown.setter
    def _shown(self, items):
        (self.view or self._noView).shown = items

    @property
    def _filter(self):
        return (self.view or self._noView).filter

    @_filter.setter
    def _filter(self, text):
        (self.view or self._noView).filter = text

    def _bindList(self, listBox):
        listBox.Bind(wx.EVT_LISTBOX, self._onUserSelect)
        listBox.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.activate())
        listBox.Bind(wx.EVT_KEY_DOWN, self._onListKey)
        listBox.Bind(wx.EVT_CONTEXT_MENU, self._onContextMenu)

    def _makeColumn(self, view):
        """A list of its own for a view of a group, in the next free cell (three to a row)."""
        box = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(self._groupPanel, label=view.title)
        listBox = wx.ListBox(self._groupPanel, style=wx.LB_SINGLE | wx.WANTS_CHARS)
        box.Add(label, 0, wx.BOTTOM, 2)
        box.Add(listBox, 1, wx.EXPAND)
        self._groupSizer.Add(box, 1, wx.EXPAND)
        self._bindList(listBox)
        listBox.Bind(wx.EVT_SET_FOCUS, lambda e, v=view: (self._onColumnFocus(v), e.Skip()))
        self._columns[view] = (label, listBox)
        visible = view.group is not None and view.group == self._groupShown
        label.Show(visible)
        listBox.Show(visible)
        return listBox

    def addColumn(self, view):
        """Add a view to a group while the window is open (for example one list per organization). It goes after
        the other columns, also for Tab. The view is not in the View menu; Tab reaches it."""
        if view in self._columns:
            return self._columns[view][1]
        listBox = self._makeColumn(view)
        self._groupPanel.Layout()
        self._panel.Layout()
        return listBox

    def orderColumns(self, views):
        """Put the columns of these views in this order, on screen and for Tab (the others keep their place before
        them)."""
        cells = {}
        for item in list(self._groupSizer.GetChildren()):
            sizer = item.GetSizer()
            for view, (label, listBox) in self._columns.items():
                if sizer and listBox in [c.GetWindow() for c in sizer.GetChildren()]:
                    cells[view] = sizer
        wanted = [v for v in views if v in cells]
        if [v for v in self._columns if v in wanted] == wanted:
            return
        for view in wanted:
            self._groupSizer.Detach(cells[view])
        previous = next((self._columns[v][1] for v in reversed(list(self._columns)) if v not in wanted), None)
        for view in wanted:
            self._groupSizer.Add(cells[view], 1, wx.EXPAND)
            label, listBox = self._columns.pop(view)
            self._columns[view] = (label, listBox)        # the dict keeps the order of the columns too
            if previous is not None:
                label.MoveAfterInTabOrder(previous)
            listBox.MoveAfterInTabOrder(label)
            previous = listBox
        self._groupPanel.Layout()

    def removeColumn(self, view):
        column = self._columns.pop(view, None)
        if column is None:
            return
        label, listBox = column
        if self.view is view:
            # the list with the focus goes: the first list of its group takes its place (menu, details, status)
            hadFocus = self.FindFocus() is listBox
            group = [v for v in self._columns if v.group == view.group]
            if group:
                self._onColumnFocus(group[0])
            else:
                self.showView(0)
            if hadFocus:
                wx.CallAfter(lambda: self._alive() and self._list.SetFocus())
        for item in list(self._groupSizer.GetChildren()):
            sizer = item.GetSizer()
            if sizer and listBox in [c.GetWindow() for c in sizer.GetChildren()]:
                self._groupSizer.Detach(sizer)
                sizer.Clear(delete_windows=True)
                break
        self._groupPanel.Layout()

    def _alive(self):
        try:
            return not self.IsBeingDeleted()
        except RuntimeError:
            return False

    def columns(self, group=None):
        """The views shown as columns (of one group)."""
        return [v for v in self._columns if group is None or v.group == group]

    def _showGroup(self, group):
        self._groupShown = group
        for view, (label, listBox) in self._columns.items():
            visible = group is not None and view.group == group
            label.Show(visible)
            listBox.Show(visible)
        self._groupPanel.Show(group is not None)
        self._mainLabel.Show(group is None)
        self._mainList.Show(group is None)
        self._panel.Layout()

    def _onColumnFocus(self, view):
        """Tab into another column: the menu, details and status follow it."""
        if view is self.view or view not in self._columns:
            return
        self.view = view
        if view in self.views:
            self.GetMenuBar().Check(self._viewMenuIds[self.views.index(view)], True)
        self._rebuildViewMenu()
        if not view.loaded and view.autoLoad and not getattr(view, "loading", False):
            self.reload()
        else:
            self._showDetail()
            self._setStatus()

    @contextmanager
    def _asView(self, view):
        """Work on another view's column for a moment without touching the details or the status bar.
        Gives True when view is the current one."""
        if view is self.view:
            yield True
            return
        real, quiet = self.view, self._background
        self.view, self._background = view, True
        try:
            yield False
        finally:
            self.view, self._background = real, quiet

    def setViewItems(self, view, items):
        """Give a view new items made elsewhere (one download that fills several columns)."""
        view.items, view.loaded = list(items or []), True
        if view is self.view or (view in self._columns and view.group == self._groupShown):
            with self._asView(view):
                self._fill(keep=True)
                self._setStatus()

    # ----- opening: every window is a page of one window (pages.py) -----

    def Show(self, show=True):
        """Every window comes to the front with the focus on its list, also when it opens after a download."""
        return self._showPage(show, super().Show)

    def _isSeen(self):
        """True when this window is the one shown (a page in the background must not speak)."""
        try:
            return self.IsShown() and (not getattr(self, "_inPlace", False) or currentPage() in (None, self))
        except RuntimeError:
            return False

    def pageFocus(self):
        return self._list

    def _onPageClose(self, event):
        """Ctrl+W, Alt+F4: the page closes and the page used before it comes back in its place."""
        if event.CanVeto() and not self.closeOwnedPages():
            event.Veto()
            return
        self.leavePage()
        event.Skip()

    # ----- menus -----

    def _keyFor(self, action):
        """The action's own key, else the key table's (keys.py) when that key is still free in this window."""
        if action.key:
            return action.key
        scope = getattr(self, "_keyScope", None)
        key = keys.defaultKey(action.label)
        if not key or scope is None or keys.normal(key) in scope:
            return ""
        scope.add(keys.normal(key))
        return key

    def _viewKeyScope(self):
        """Keys taken while the current view's menu is built: the window's own menus and the view's own keys."""
        return set(getattr(self, "_staticKeys", keys.FIXED)) | keys.explicitKeys(self.viewMenuActions())

    def _bindAction(self, menu, action):
        key = self._keyFor(action)
        label = action.label + (f"\t{key}" if key else "")
        item = menu.Append(wx.ID_ANY, label)
        self._menuHandlers[item.GetId()] = action
        self.Bind(wx.EVT_MENU, lambda e, a=action: self.runAction(a), item)
        return item

    def _fillMenu(self, menu, actions):
        for action in actions:
            if action is SEPARATOR:
                menu.AppendSeparator()
            elif isinstance(action, tuple):  # (title, [actions]) is a submenu
                sub = wx.Menu()
                self._fillMenu(sub, action[1])
                menu.AppendSubMenu(sub, action[0])
            else:
                self._bindAction(menu, action)
        return menu

    def _buildMenus(self):
        # keys from the table (keys.py) go only where no key written in the code is: in the window's menus no key
        # of any view, in a view's menu no key of the window's menus
        staticActions = list(self._fileMenu) + [a for _title, actions in self._extraMenus for a in actions] + \
            list(self._helpMenu or [])
        allViews = set()
        for view in self.views:
            allViews |= keys.explicitKeys(view.actions)
        taken = set(keys.FIXED) | keys.explicitKeys(staticActions) | allViews
        if "\t" in self._exitLabel:
            taken.add(keys.normal(self._exitLabel.split("\t")[1]))
        staticDefaults = set()
        self._keyScope = _Recorder(taken, staticDefaults)
        bar = wx.MenuBar()
        fileMenu = self._fillMenu(wx.Menu(), self._fileMenu)
        if self._fileMenu:
            fileMenu.AppendSeparator()
        self._bindAction(fileMenu, Action(self._exitLabel.split("\t")[0], lambda item: self.Close(),
                                          key=self._exitLabel.split("\t")[1] if "\t" in self._exitLabel else "",
                                          needsItem=False))
        bar.Append(fileMenu, _("&File"))
        bar.Append(self._fillMenu(wx.Menu(), [
            Action(_("Filter the list..."), lambda item: self.askFilter(), "Ctrl+F", needsItem=False),
            Action(_("Clear the filter"), lambda item: self.setFilter(""), "Ctrl+Shift+F", needsItem=False),
            SEPARATOR,
            Action(_("Copy the selected line"), lambda item: copyAndSay(self.view.describe(item)), "Ctrl+Shift+C"),
            Action(_("Copy the details"), lambda item: copyAndSay(self._text.GetValue()), "Ctrl+Shift+D",
                   needsItem=False),
            Action(_("Read the details in a window"), lambda item: self.readDetails(), "F4", needsItem=False),
        ]), _("&Edit"))
        viewMenu = wx.Menu()
        self._viewMenuIds = []
        viewKeys = ["Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6", "Ctrl+7", "Ctrl+8", "Ctrl+9", "Ctrl+0"]
        for index, view in enumerate(self.views):
            viewKey = view.key or (viewKeys[index] if index < len(viewKeys) else "")
            label = view.title + (f"\t{viewKey}" if viewKey else "")
            item = viewMenu.AppendRadioItem(wx.ID_ANY, label)
            self._viewMenuIds.append(item.GetId())
            self.Bind(wx.EVT_MENU, lambda e, i=index: self.showView(i, focus=True), item)
        if self.views:
            viewMenu.AppendSeparator()
        if len(self.views) > 1:
            # shown in the menu for reference; the keys are handled in _onCharHook (Ctrl+Tab is for windows)
            self._bindAction(viewMenu, Action(_("Next view (Ctrl+Page Down)"), lambda item: self.nextView(1),
                                              needsItem=False))
            self._bindAction(viewMenu, Action(_("Previous view (Ctrl+Page Up)"), lambda item: self.nextView(-1),
                                              needsItem=False))
        self._bindAction(viewMenu, Action(_("Refresh"), lambda item: self.reload(announce=True), "F5", needsItem=False))
        self._moreAction = Action(_("Load more"), lambda item: self.loadMore(), "Ctrl+Shift+M", needsItem=False,
                                  enabled=lambda: bool(self.view and self.view.moreLoader))
        self._bindAction(viewMenu, self._moreAction)
        bar.Append(viewMenu, _("&View"))
        self._viewActionsIndex = bar.GetMenuCount()
        bar.Append(wx.Menu(), _("&Item"))  # replaced by the current view's menu
        for title, actions in self._extraMenus:
            bar.Append(self._fillMenu(wx.Menu(), actions), title)
        self._windowMenu = wx.Menu()  # filled each time it opens
        bar.Append(self._windowMenu, _("&Window"))  # Alt+W as in other Windows programs
        if self._helpMenu:
            bar.Append(self._fillMenu(wx.Menu(), self._helpMenu), _("&Help"))
        self.SetMenuBar(bar)
        self._staticKeys = set(keys.FIXED) | keys.explicitKeys(staticActions) | staticDefaults
        if "\t" in self._exitLabel:
            self._staticKeys.add(keys.normal(self._exitLabel.split("\t")[1]))
        self._keyScope = None

    def _rebuildViewMenu(self):
        bar = self.GetMenuBar()
        self._keyScope = self._viewKeyScope()
        try:
            menu = self._fillMenu(wx.Menu(), self.viewMenuActions())
        finally:
            self._keyScope = None
        old = bar.Replace(self._viewActionsIndex, menu, self.view.menuTitle)
        if old:
            old.Destroy()

    def _onMenuOpen(self, event):
        menu = event.GetMenu()
        if not menu:
            return
        if menu is getattr(self, "_windowMenu", None):
            self.fillWindowMenu(menu)
        hasItem = self.selectedItem() is not None
        for menuItem in self._walk(menu):
            action = self._menuHandlers.get(menuItem.GetId())
            if action is not None:
                enabled = (hasItem or not action.needsItem) and (action.enabled() if action.enabled else True)
                menuItem.Enable(bool(enabled))

    def _walk(self, menu):
        for menuItem in menu.GetMenuItems():
            yield menuItem
            if menuItem.GetSubMenu():
                yield from self._walk(menuItem.GetSubMenu())

    def runAction(self, action):
        item = self.selectedItem()
        if action.needsItem and item is None:
            ui.message(_("Select an item first."))
            return
        if action.enabled and not action.enabled():
            ui.message(_("Not available here."))
            return
        try:
            again = action.handler(item)
        except KNOWN_ERRORS as error:
            showError(self, str(error))
            return
        except Exception as error:  # never fail silently
            from .common import logError
            logError(f"Unexpected {type(error).__name__} in {action.label}: {error}", withTrace=True)
            showError(self, _("Unexpected error: {err}").format(err=error))
            return
        if again:
            self.reload()

    def _openAction(self):
        return Action(_("Open (Enter)"), lambda item: self.activate())

    def viewMenuActions(self):
        """The view's menu: Open first, then the view's own actions."""
        return [self._openAction(), SEPARATOR] + list(self.view.actions)

    def contextActions(self):
        """The right-click / Applications-key menu: the view's menu plus copy and read items."""
        return self.viewMenuActions() + [
            SEPARATOR,
            Action(_("Copy the selected line"), lambda item: copyAndSay(self.view.describe(item)), "Ctrl+Shift+C"),
            Action(_("Copy the details"), lambda item: copyAndSay(self._text.GetValue()), "Ctrl+Shift+D",
                   needsItem=False),
            Action(_("Read the details in a window"), lambda item: self.readDetails(), "F4", needsItem=False),
            SEPARATOR,
            Action(_("Filter the list..."), lambda item: self.askFilter(), "Ctrl+F", needsItem=False),
            Action(_("Load more"), lambda item: self.loadMore(), "Ctrl+Shift+M", needsItem=False,
                   enabled=lambda: bool(self.view and self.view.moreLoader)),
            Action(_("Refresh"), lambda item: self.reload(announce=True), "F5", needsItem=False),
        ]

    def _onContextMenu(self, event):
        if not self.view:
            return
        view = next((v for v, (_label, box) in self._columns.items() if box is event.GetEventObject()), None)
        if view is not None:
            self._onColumnFocus(view)            # a right click in another column: that column's menu
        ctxmenu.show(self._list, event, lambda: self._menuEntries(self.contextActions()),
                     onSelect=lambda: self._onUserSelect(None))

    def _menuEntries(self, actions):
        """Actions as the entries of a menu of the Applications key, with the keys they have in the menu bar."""
        hasItem = self.selectedItem() is not None

        def entries(some):
            result = []
            for action in some:
                if action is SEPARATOR:
                    result.append(None)
                elif isinstance(action, tuple):
                    result.append((action[0], entries(action[1])))
                else:
                    key = self._keyFor(action)
                    result.append((action.label + (f"\t{key}" if key else ""), lambda a=action: self.runAction(a),
                                   (hasItem or not action.needsItem) and
                                   bool(action.enabled() if action.enabled else True)))
            return result
        self._keyScope = self._viewKeyScope()
        try:
            return entries(actions)
        finally:
            self._keyScope = None

    def _detailsMenu(self):
        """The menu of the details box: its text, and the menu of the item it is about."""
        selected, whole = self._text.GetStringSelection(), self._text.GetValue()
        entries = [(_("Copy the selected text") + "\tCtrl+C", lambda: copyAndSay(selected), bool(selected)),
                   (_("Copy the details") + "\tCtrl+Shift+D", lambda: copyAndSay(whole), bool(whole)),
                   (_("Select all") + "\tCtrl+A", self._text.SelectAll, bool(whole)),
                   (_("Read the details in a window") + "\tF4", self.readDetails, bool(whole))]
        if self.view and self.selectedItem() is not None:
            entries += [None, (self.view.menuTitle, self._menuEntries(self.viewMenuActions()))]
        return entries

    # ----- keys -----

    def _onListKey(self, event):
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and not event.HasAnyModifiers():
            self.activate()
            return
        if event.GetKeyCode() == wx.WXK_TAB and not (event.ControlDown() or event.AltDown()):
            # WANTS_CHARS (needed for Enter) makes Windows give Tab to the list instead of moving on: move ourselves
            flags = wx.NavigationKeyEvent.IsBackward if event.ShiftDown() else wx.NavigationKeyEvent.IsForward
            event.GetEventObject().Navigate(flags)
            return
        event.Skip()

    def _onCharHook(self, event):
        key = event.GetKeyCode()
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and not event.HasAnyModifiers() \
                and wx.Window.FindFocus() is self._list:
            self.activate()
            return
        if key == wx.WXK_ESCAPE and not event.HasAnyModifiers() and self._filter:
            self.setFilter("")  # Escape never closes the window; Ctrl+W does
            return
        if self.handlePageKey(event):  # Ctrl+Tab, Alt+Left, Alt+Right, Alt+Home (pages.py)
            return
        if key in (wx.WXK_PAGEDOWN, wx.WXK_PAGEUP, wx.WXK_NUMPAD_PAGEDOWN, wx.WXK_NUMPAD_PAGEUP) \
                and event.ControlDown() and not event.AltDown() and not event.ShiftDown() and len(self.views) > 1:
            # Ctrl+Page Down / Ctrl+Page Up: the next or previous part of this window (Changes, Commits...)
            self.nextView(-1 if key in (wx.WXK_PAGEUP, wx.WXK_NUMPAD_PAGEUP) else 1)
            return
        event.Skip()

    def nextView(self, step=1):
        current = self.view
        if current not in self.views and current is not None:
            # a column added later (an organization): count from the first view of its group
            current = next((v for v in self.views if v.group == current.group), None)
        index = (self.views.index(current) + step) % len(self.views) if current in self.views else 0
        self.showView(index, focus=True)
        ui.message(self.view.title)

    def activate(self):
        """Enter: open the selected item. Views without an Open action show the details in a window."""
        item = self.selectedItem()
        if item is None:
            ui.message(_("Select an item first."))
            return
        if not self.view.onActivate:
            self.readDetails()
            return
        self.runAction(Action("", self.view.onActivate))

    # ----- views and items -----

    def showView(self, index, focus=False):
        if self.view is not None and self.view not in self._columns:
            self.view.selection = self._list.GetSelection()
        self.view = self.views[index]
        self.GetMenuBar().Check(self._viewMenuIds[index], True)
        self._rebuildViewMenu()
        if self.view.group is not None:
            # a group: every column keeps its items, selection and filter; the ones not loaded load now
            self._showGroup(self.view.group)
            for view in self.columns(self.view.group):
                if view is not self.view and not view.loaded and view.autoLoad \
                        and not getattr(view, "loading", False):
                    self.reload(view=view)
            if self.view.loaded:
                self._showDetail()
                self._setStatus()
            elif self.view.autoLoad:
                if not getattr(self.view, "loading", False):
                    self.reload()
            else:
                self._fill()
                self._setStatus()
            if focus:
                self._list.SetFocus()
            return
        if self._groupShown is not None:
            self._showGroup(None)
        self._filter = ""
        if self.view.loaded:
            self._fill(self.view.selection)
            self._setStatus()
        elif self.view.autoLoad:
            self.reload()
        else:
            self._fill()
            self._setStatus()
        if focus:
            self._list.SetFocus()

    def showViewByTitle(self, title, focus=True):
        for index, view in enumerate(self.views):
            if view.title == title or view is title:
                self.showView(index, focus)
                return view
        return None

    def selectedItem(self):
        index = self._list.GetSelection()
        return self._shown[index] if 0 <= index < len(self._shown) else None

    def items(self):
        return list(self.view.items) if self.view else []

    def _onUserSelect(self, event):
        # only the user's own moves come here (wx sends no event for SetSelection by the program)
        if self.view is not None:
            self.view.userMoved = True
        self._showDetail()

    def reload(self, announce=False, select=None, view=None):
        """Load the items of a view (the current one, or another column of the group shown)."""
        view = view or self.view
        view.loadSeq += 1
        seq = view.loadSeq
        view.loading = True
        # The item selected when loading starts is selected again when the list is filled, unless the user moves
        # meanwhile: after Send changes the selection once jumped to the first line while the list was loading.
        # After an action (Sync, Send, Publish...) the item it was done on is selected again (select=item):
        # on 2026-12-14 the selection still moved to another repository after a Sync that sent commits.
        with self._asView(view) as current:
            selected = self.selectedItem()
            startKey = _itemKey(select) if select is not None else (_itemKey(selected) if selected is not None
                                                                     else None)
            pending = getattr(view, "pendingSelect", None)
            if select is None and pending is not None:
                startKey = pending
            view.pendingSelect = None
            view.userMoved = False
            self._listLabel.SetLabel(f"{view.title}: " + _("loading..."))
            if current:
                self.SetStatusText(_("Loading..."))

        def done(items, error):
            if seq != view.loadSeq:
                return
            view.loading = False
            shownAsColumn = view in self._columns and view.group == self._groupShown
            if view is not self.view and not shownAsColumn:
                view.loaded = False
                return
            with self._asView(view) as current:
                if error:
                    view.items, view.loaded = [], False
                    self._fill()
                    self._listLabel.SetLabel(f"{view.title}: {error}")
                    if current:
                        self.SetStatusText(error)
                        from .forms import offerSignIn
                        if not offerSignIn(self, error) and self._isSeen():
                            ui.message(error)  # a page that is not shown stays quiet; its list says what went wrong
                    return
                view.items, view.loaded = list(items or []), True
                userMoved = view.userMoved
                self._fill(keep=True, prefer=None if userMoved else startKey)
                if not userMoved and startKey is not None:
                    chosen = self.selectedItem()
                    if chosen is not None and _itemKey(chosen) != startKey \
                            and any(_itemKey(item) == startKey for item in self._shown):
                        from .common import logError
                        logError(f"Selection moved after a reload in {view.title}: wanted {startKey}, "
                                 f"got {_itemKey(chosen)}")
                        self._selectKey(startKey)
                self._setStatus()
                if current:
                    firstTime = not getattr(view, "spoken", False)
                    view.spoken = True
                    if announce or (firstTime and self.IsActive()):
                        # A list that fills in after a download is otherwise silent.
                        ui.message(self.GetStatusBar().GetStatusText())
        runAsync(self, view.loader, done)

    def reloadView(self, view, select=None):
        """Mark another view out of date (it reloads when shown) or reload it now if it is shown.
        select: the item an action was done on; it is selected again after the reload."""
        view.loaded = False
        if view is self.view or (view in self._columns and view.group == self._groupShown):
            self.reload(select=select, view=view)
        elif select is not None:
            view.pendingSelect = _itemKey(select)

    def _selectKey(self, key):
        index = next((i for i, item in enumerate(self._shown) if _itemKey(item) == key), wx.NOT_FOUND)
        if index != wx.NOT_FOUND:
            self._list.SetSelection(index)
            self._showDetail()

    def loadMore(self):
        view = self.view
        if not view.moreLoader:
            ui.message(_("Not available here."))
            return
        count = len(view.items)
        self.SetStatusText(_("Loading..."))

        def done(items, error):
            if error:
                showError(self, error)
                return
            items = items or []
            if not items:
                ui.message(_("No more items."))
                self._setStatus()
                return
            first = len(self._shown)
            view.items.extend(items)
            self._fill(keep=False)
            self._setStatus()
            if first < len(self._shown):
                self._list.SetSelection(first)
                self._showDetail()
            self._list.SetFocus()
            ui.message(_("{count} more loaded.").format(count=len(items)))
        runAsync(self, lambda: view.moreLoader(count), done)

    def _matches(self, item):
        words = self._filter.lower().split()
        if not words:
            return True
        text = self.view.describe(item).lower()
        return all(w in text for w in words)

    def _fill(self, selection=None, keep=False, prefer=None):
        previous = self._list.GetStringSelection() if keep else ""
        # The line text can change on reload (a repository's state after sending), so find the item by what it is
        oldIndex = self._list.GetSelection() if keep else wx.NOT_FOUND
        oldShown = getattr(self, "_shown", None) or []
        oldKey = _itemKey(oldShown[oldIndex]) if 0 <= oldIndex < len(oldShown) else None
        if keep and prefer is not None:
            oldKey = prefer                      # the item selected when the reload started
        self._shown = [item for item in self.view.items if self._matches(item)]
        self._list.Set([self.view.describe(item) for item in self._shown])
        if self._shown:
            index = wx.NOT_FOUND
            if oldKey is not None:
                index = next((i for i, item in enumerate(self._shown) if _itemKey(item) == oldKey), wx.NOT_FOUND)
            if index == wx.NOT_FOUND and previous:
                index = self._list.FindString(previous)
            if index == wx.NOT_FOUND and 0 <= oldIndex < len(self._shown):
                index = oldIndex
            if index == wx.NOT_FOUND and selection is not None and 0 <= selection < len(self._shown):
                index = selection
            self._list.SetSelection(index if index != wx.NOT_FOUND else 0)
        self._showDetail()

    def _setStatus(self):
        view = self.view
        if view.statusText:
            text = view.statusText(view.items)
        elif view.items:
            text = _("{count} item(s)").format(count=len(view.items))
        else:
            text = view.emptyText or _("Nothing to show.")
        if self._filter:
            text += " " + _("(filter {words}: {count} shown)").format(words=self._filter, count=len(self._shown))
        self._listLabel.SetLabel(f"{view.title}: {text}")
        if not self._background:
            self.SetStatusText(text)

    def _showDetail(self):
        if self._background:
            return                  # another column: the details belong to the list with the focus
        item = self.selectedItem()
        self._detailSeq += 1
        if item is None:
            self._text.SetValue("")
            return
        if not self.view.asyncDetail:
            try:
                self._text.SetValue(self.view.detail(item) or "")
            except KNOWN_ERRORS as error:
                self._text.SetValue(str(error))
            return
        seq = self._detailSeq
        self._text.SetValue(_("Loading..."))
        view = self.view

        def done(text, error):
            if seq == self._detailSeq and view is self.view:
                self._text.SetValue(text if text is not None else (error or ""))
        runAsync(self, lambda: view.detail(item), done)

    # ----- filter and details -----

    def askFilter(self):
        text = askText(self, _("Show only lines that contain all these words"), _("Filter the list"),
                       default=self._filter)
        if text is not None:
            self.setFilter(text.strip())

    def setFilter(self, text):
        self._filter = text
        self._fill()
        self._setStatus()
        self._list.SetFocus()
        ui.message(_("{count} shown.").format(count=len(self._shown)) if text else _("Filter cleared."))

    def readDetails(self):
        from .textwin import TextFrame
        TextFrame(self, self.view.title, self._text.GetValue())

    def detailsText(self):
        return self._text.GetValue()

    def say(self, text):
        self.SetStatusText(text)
        ui.message(text)
