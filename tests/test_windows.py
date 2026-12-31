"""Builds every window of the program with the real wxPython (hidden), with a fake GitHub, and checks:

- no buttons in the main, repository and item windows (everything is in menus);
- only two Tab stops in those windows: the list and the details (a group of views: each of its lists, then
  the details);
- no shortcut key used twice and no menu-bar letter used twice, in every view;
- every menu action of every view runs without an unexpected error (dialogs are answered with Cancel or No).

Run: python tests/test_windows.py      (TEST_LANG=kn runs it in Kannada)
"""
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from helpers import GIT, check, git, makeRepos

import wx  # noqa: E402

wx.Frame.Show = lambda self, show=True: True  # keep windows off the screen
problems, errorsShown, opened = [], [], []

# answer every question with Cancel or No; never open real programs or pages
wx.MessageBox = lambda message, *a, **k: (errorsShown.append(str(message)), wx.NO)[1]
for _cls in (wx.Dialog, wx.DirDialog, wx.FileDialog, wx.SingleChoiceDialog, wx.TextEntryDialog, wx.MessageDialog):
    _cls.ShowModal = lambda self: (opened.append(self.GetTitle()), wx.ID_CANCEL)[1]
wx.LaunchDefaultBrowser = lambda url, *a, **k: opened.append("browser " + str(url)) or True
os.startfile = lambda path, *a, **k: opened.append("startfile " + str(path))

from fake_github import *  # noqa: E402,F401,F403
from ghx.itemframes import (IssueFrame, LocalCommitFrame, ProfileFrame, PullFrame, RemoteCommitFrame,  # noqa: E402
                            RunFrame, SettingsFrame)
from ghx.mainframe import MainFrame  # noqa: E402
from ghx.orgframe import OrgFrame, TeamFrame  # noqa: E402
from ghx.repoframe import RepoFrame  # noqa: E402
from ghx.storeui import StoreFrame  # noqa: E402
from ghx.textwin import EditorFrame, TextFrame  # noqa: E402
from ghx import localwork  # noqa: E402

# "Open a command prompt here" would open a real cmd window on every test run: record it instead
localwork.LocalWorkMixin._commandPrompt = lambda self: opened.append("command prompt " + str(self.path))


def mnemonic(label):
    match = re.search(r"&([^&])", label or "")
    return match.group(1).lower() if match else None


def walkWindows(win):
    for child in win.GetChildren():
        if isinstance(child, wx.TopLevelWindow):
            continue
        yield child
        yield from walkWindows(child)


def menuItems(menu):
    for item in menu.GetMenuItems():
        yield item
        if item.GetSubMenu():
            yield from menuItems(item.GetSubMenu())


def auditFrame(frame, name, isBrowser=True):
    controls = list(walkWindows(frame))
    buttons = [c.GetLabel() for c in controls if isinstance(c, wx.Button)]
    if buttons:
        problems.append(f"{name}: buttons {buttons}")
    if isBrowser:
        stops = [c for c in controls if c.AcceptsFocusFromKeyboard() and c.IsShown()
                 and not isinstance(c, wx.Panel)]
        # a group of views shows one list per view (columns); then Tab goes through each list and the details
        group = getattr(getattr(frame, "view", None), "group", None)
        wanted = (len(frame.columns(group)) + 1) if group is not None else 2
        if group is not None and [type(c).__name__ for c in stops] != ["ListBox"] * (wanted - 1) + ["TextCtrl"]:
            problems.append(f"{name}: Tab order is not the lists, then the details: {[type(c).__name__ for c in stops]}")
        if len(stops) != wanted:
            problems.append(f"{name}: {len(stops)} Tab stops: {[type(c).__name__ for c in stops]}")
    bar = frame.GetMenuBar()
    titles = [bar.GetMenuLabel(i) for i in range(bar.GetMenuCount())]
    names = [re.sub(r"\s*\(&.\)", "", t).replace("&", "").strip().lower() for t in titles]
    for menuName in set(names):
        if names.count(menuName) > 1:
            problems.append(f"{name}: the menu {menuName!r} is in the menu bar twice: {titles}")
    # "File" and "Files" (Kannada ಕಡತ and ಕಡತಗಳು) sound like the same menu twice
    stems = [n.rstrip("s") if n.isascii() else n.removesuffix("ಗಳು") for n in names]
    for stem in set(stems):
        if stems.count(stem) > 1 and names.count(stem) <= 1:
            problems.append(f"{name}: two menus sound alike ({stem!r}): {titles}")
    keys = [mnemonic(t) for t in titles if mnemonic(t)]
    for key in set(keys):
        if keys.count(key) > 1:
            problems.append(f"{name}: menu letter {key!r} twice in {titles}")
    accels = {}
    for i in range(bar.GetMenuCount()):
        for item in menuItems(bar.GetMenu(i)):
            label = item.GetItemLabel()
            if "\t" in label:
                accel = label.split("\t", 1)[1].lower()
                accels.setdefault(accel, []).append(f"{titles[i]}: {label.split(chr(9))[0]}")
    for accel, where in accels.items():
        if len(where) > 1:
            problems.append(f"{name}: shortcut {accel} used by {where}")


def exerciseBrowser(frame, name, runActions=True):
    for index, view in enumerate(frame.views):
        frame.showView(index)
        pump(0.8)
        label = f"{name} / {view.title}"
        auditFrame(frame, label)
        status = frame._listLabel.GetLabel()
        if "Unexpected error" in status or "Traceback" in status:
            problems.append(f"{label}: {status}")
        if not runActions:
            continue
        flat = []
        for action in frame.contextActions():  # the right-click menu: Open, the view's menu, copy and read
            if isinstance(action, tuple):
                flat += [a for a in action[1] if isinstance(a, browser.Action)]
            elif action is not None:
                flat.append(action)
        if not frame.contextActions()[0].label.startswith(_("Open (Enter)")):
            problems.append(f"{label}: the menu does not start with Open (Enter)")
        for action in flat:
            before = len(errorsShown)
            try:
                frame.runAction(action)
                pump(0.3)
            except Exception as error:  # an action crashed
                problems.append(f"{label} / {action.label}: {type(error).__name__}: {error}")
            for message in errorsShown[before:]:
                if "Unexpected error" in message:
                    problems.append(f"{label} / {action.label}: {message}")
    print(f"exercised {name}: {len(frame.views)} views")


main = MainFrame()
pump(1.5)
check(main.localView.items and "main" in main.localView.items[0]["summary"], "main window lists the repository")
main._offerGit()  # the start question about Git for Windows (answered Not now)
check(not appstate.settings.get("gitOfferOff", False), "Not now does not switch the question off")
exerciseBrowser(main, "main window")

# 2.10.0: the account's repositories, each organization's and the shared ones are columns beside the local list
saved = DATA["/user/repos"]
DATA["/user/repos"] = [dict(REPO, full_name="me/mine", name="mine", owner={"login": "me", "type": "User"}),
                       dict(REPO, full_name="Zeta/z", name="z", owner={"login": "Zeta", "type": "Organization"}),
                       dict(REPO, full_name="alpha/a", name="a", owner={"login": "alpha", "type": "Organization"}),
                       REPO]
main.showView(0, focus=True)
main.reloadView(main.myReposView)
pump(1.5)
titles = [v.title for v in main.columns("repos")]
check(titles[:2] == [main.localView.title, main.myReposView.title], "the local list and the account's list come first")
check(titles[2:] == ["Organization alpha", "Organization Zeta", "Shared with me"] or os.environ.get("TEST_LANG") == "kn",
      f"one column per organization, then the shared ones: {titles}")
check([r["full_name"] for r in main.myReposView.items] == ["me/mine"], "the account's column has only its own")
check(len(main.columns("repos")) == 5, "five columns")
lists = [main._columns[v][1] for v in main.columns("repos")]
order = [w for w in walkWindows(main) if isinstance(w, wx.ListBox) and w.IsShown()]
check(order == lists, "Tab goes local, account, organizations, shared, in that order")
orgView = main.columns("repos")[2]
main._onColumnFocus(orgView)
check(main.view is orgView and main.selectedItem()["full_name"] == "alpha/a", "focus in a column makes it current")
check("alpha/a" in main.detailsText(), "the details follow the column with the focus")
bar = main.GetMenuBar()
check(bar.GetMenuLabel(main._viewActionsIndex).replace("&", "") == orgView.menuTitle.replace("&", ""),
      "the item menu belongs to the column with the focus")
main.setFilter("zzz")
main._onColumnFocus(main.localView)
check(main.localView.items and main.selectedItem() is not None, "the local column is not filtered by another's filter")
main._onColumnFocus(orgView)
check(main._filter == "zzz" and main.selectedItem() is None, "each column keeps its own filter")
main.setFilter("")
main.showView(2, focus=True)
check(not main._groupPanel.IsShown() and main._mainList.IsShown(), "another view shows the one list again")
main.showView(1, focus=True)
check(main._groupPanel.IsShown() and main.view is main.myReposView, "Ctrl+2 goes to the account's column")
DATA["/user/repos"] = [REPO]
main.reloadView(main.myReposView)
pump(1.5)
check([v.title for v in main.columns("repos")][2:] in (["Shared with me"], [main._ownerViews[main.SHARED].title]),
      "an organization that is gone loses its column")
main._onColumnFocus(main.columns("repos")[-1])
main._clearOwnerColumns()
check(len(main.columns("repos")) == 2, "sign out or another account: the organization columns go")
check(main.view is main.localView and main.GetMenuBar().GetMenuLabel(main._viewActionsIndex) == main.localView.menuTitle,
      "when the list with the focus goes, the first list takes its place")
main.myReposView.loaded = True
main._afterAccountChange()
check(main.myReposView.loaded is False or getattr(main.myReposView, "loading", False),
      "after a change of account the account's column loads again")
pump(1.0)
DATA["/user/repos"] = saved
main.reloadView(main.myReposView)
pump(1.0)
main.showView(0, focus=True)
for title, actions in main._extraMenus:
    for action in actions:
        if action is None or isinstance(action, tuple) or "Exit" in action.label:
            continue
        before = len(errorsShown)
        try:
            main.runAction(action)
            pump(0.3)
        except Exception as error:
            problems.append(f"main window menu {title} / {action.label}: {type(error).__name__}: {error}")
        for message in errorsShown[before:]:
            if "Unexpected error" in message:
                problems.append(f"main window menu {title} / {action.label}: {message}")

frames = []
repoFrame = RepoFrame(main, path=str(repoPath))
pump(1.0)
check(len(repoFrame.views) == 12, "repository window: 4 local views and 8 GitHub views (with Notifications)")
exerciseBrowser(repoFrame, "repository window")
for title, actions in repoFrame._extraMenus:
    for action in actions:
        if action is None or isinstance(action, tuple):
            continue
        if "Delete the repository" in action.label or "Open the folder" in action.label:
            continue
        try:
            repoFrame.runAction(action)
            pump(0.3)
        except Exception as error:
            problems.append(f"repository menu {title} / {action.label}: {type(error).__name__}: {error}")
remoteFrame = RepoFrame(main, slug=("o", "r"))
pump(1.0)
check(len(remoteFrame.views) == 8, "GitHub-only repository window: 8 views")
exerciseBrowser(remoteFrame, "GitHub repository window", runActions=False)

# one window per repository, issue and person: asking again brings the open window (no second download)
from ghx.repoframe import openRepository  # noqa: E402
from ghx.itemframes import openIssueFrame, openProfile  # noqa: E402
firstWindow = openRepository(main, path=str(repoPath))
pump(0.5)
again = openRepository(main, path=str(repoPath), startView=_("Releases"))
pump(0.5)
check(again is firstWindow, "the same local repository opens in one window")
check(again.view.title == _("Releases"), "asking for it at Releases switches the open window to Releases")
check(openRepository(main, slug=("O", "R")) is firstWindow, "the same repository from GitHub uses that window too")
index = firstWindow.views.index(firstWindow.view)
firstWindow.nextView(1)
check(firstWindow.views.index(firstWindow.view) == (index + 1) % len(firstWindow.views),
      "Ctrl+Page Down: the next part")
firstWindow.nextView(-1)
check(firstWindow.views.index(firstWindow.view) == index, "Ctrl+Page Up: the previous part")
issueWindow = openIssueFrame(main, FakeApi(), "o", "r", ISSUE)
check(openIssueFrame(main, FakeApi(), "O", "r", ISSUE) is issueWindow, "an issue opens in one window")
profileWindow = openProfile(main, FakeApi(), "someone")
check(openProfile(main, FakeApi(), "Someone") is profileWindow, "a person's profile opens in one window")
pump(0.5)

# one window (2.8.0), moved through like a web browser (2.9.0): every window is a page shown in the place of the
# one before (wx.Frame.Show is switched off in this test, so the current page is asked, not IsShown)
from ghx import pages as _pages  # noqa: E402
check(_pages.currentPage() is profileWindow, "the newest page is the one shown")
check(_pages.openPages()[0] is main and len(_pages.openPages()) >= 4, "the pages are listed, main first")
check(all(p.GetParent() is main for p in _pages.openPages()[1:]),
      "every page belongs to the main window, so closing one does not take others along")
menu = wx.Menu()
profileWindow.fillWindowMenu(menu)
labels = [m.GetItemLabelText() for m in menu.GetMenuItems() if not m.IsSeparator()]
check(any(main.GetTitle() in l for l in labels) and any(issueWindow.GetTitle() in l for l in labels),
      f"the Window menu lists the open pages: {labels}")
check(any("Alt+Left" in l for l in labels) and any("Ctrl+Tab" in l for l in labels),
      "the Window menu names the keys for back and the list of windows")
# Shift+F1: every key of the window, the current view's menu included
firstWindow.showView(firstWindow.views.index([v for v in firstWindow.views if v.title == _("Releases")][0]))
keyList = _pages.keysText(firstWindow)
check("Ctrl+Shift+B" in keyList and "Ctrl+N" in keyList and "Alt+Left" in keyList and "Ctrl+Tab" in keyList,
      "Shift+F1 lists the keys of the window and the keys of every window")
check(keyList.count(_("New release...")) >= 1, "the keys of the current view are in the list")
# Back and Forward: the path the user took
_pages.goBack(-1)                                          # Alt+Left
pump(0.2)
check(_pages.currentPage() is issueWindow, "Alt+Left goes back to the page opened before")
_pages.goBack(1)                                           # Alt+Right
pump(0.2)
check(_pages.currentPage() is profileWindow, "Alt+Right goes forward again")
_pages.goBack(1)
check(_pages.currentPage() is profileWindow, "Alt+Right on the last page stays there")
_pages.showMain()                                          # Alt+Home
pump(0.2)
check(_pages.currentPage() is main, "Alt+Home shows the main window")
_pages.goBack(-1)
pump(0.2)
check(_pages.currentPage() is profileWindow, "Alt+Left after Alt+Home comes back to the page left")
# Ctrl+Tab: the list of open windows, the most recently used first, the page used before selected
listDialog = _pages.WindowList(profileWindow)
check(listDialog._pages[0] is profileWindow and listDialog._list.GetSelection() == 1
      and listDialog._pages[1] is main, "Ctrl+Tab lists the windows, the one used before selected")
check(profileWindow.GetTitle() in listDialog._list.GetString(0) and listDialog._list.GetString(0) != profileWindow.GetTitle(),
      "the list marks this window")
listDialog._move(1)
check(listDialog._list.GetSelection() == 2, "Ctrl+Tab again moves down the list")
listDialog._move(-1)
listDialog.EndModal = lambda code: None
listDialog._go()
check(listDialog.chosen is main, "Enter chooses the window")
listDialog.Destroy()
listDialog = _pages.WindowList(profileWindow)
listDialog.EndModal = lambda code: None
listDialog._list.SetSelection(listDialog._pages.index(main))
listDialog._closeChosen()
check(_pages.alive(main) and main in _pages.openPages(), "Delete in the list never closes the main window")
listDialog.Destroy()
issueWindow.bringToFront()
pump(0.2)
check(_pages.currentPage() is issueWindow, "a page asked for again comes to the front")
before = _pages._history[_pages._history.index(issueWindow) - 1]
issueWindow.Close()                                        # Ctrl+W: the page before comes back
pump(0.5)
check(_pages.currentPage() is before, f"after closing, the page before is shown: "
      f"{getattr(_pages.currentPage(), 'GetTitle', lambda: None)()}")
check(issueWindow not in _pages.openPages(), "the closed page is no longer listed")
# a dialog asked for by a page that is not shown belongs to the page shown now (the freeze of other programs)
from ghx import forms as _forms  # noqa: E402
hidden = firstWindow if _pages.currentPage() is not firstWindow else profileWindow
hidden.IsShown = lambda: False
shownNow = _pages.currentPage()
shownNow.IsShown = lambda: True
check(_forms.owner(hidden) is shownNow, "a message from a hidden window belongs to the window shown now")
check(_forms.owner(shownNow) is shownNow, "a message from the window shown stays there")
del hidden.IsShown, shownNow.IsShown
# a message that only informs waits while another program is in front, and comes when the program is active again
from ghx import winfocus as _winfocus  # noqa: E402
shownMessages = []
savedActive = _winfocus.appActive
_winfocus.appActive = lambda: False
_winfocus.later(lambda: shownMessages.append(1))
check(shownMessages == [], "a message waits while another program is in front")
_winfocus.appActive = lambda: True
_winfocus._afterActivate()
pump(0.2)
check(shownMessages == [1], "the waiting message comes when you return")
_winfocus.appActive = savedActive
# closing the main window asks every page first; an editor with changes can say no
from ghx.textwin import EditorFrame  # noqa: E402
editor = EditorFrame(main, "notes.txt", "one", lambda text: True)
editor.Show()
pump(0.2)
editor._text.SetValue("one two")
savedBox = wx.MessageBox
wx.MessageBox = lambda *a, **k: wx.CANCEL
check(not editor.Close(), "Cancel in an editor with changes keeps it open (closing the program stops there too)")
check(_pages.alive(editor), "the editor with changes stays open")
wx.MessageBox = savedBox
editor._text.SetValue("one")
editor.Close()
pump(0.3)
for window in (firstWindow, issueWindow, profileWindow):
    if window and _pages.alive(window):
        window.Destroy()
pump(0.3)
check(openProfile(main, FakeApi(), "someone") is not profileWindow, "after closing, it opens again")

# a reload keeps the selected item even when its line now reads differently (state after sending)
view = repoFrame.view
saved = (view.items, view.describe)
view.describe = lambda item: f"{item['path']}: {item['state']}"
view.items = [{"path": "a", "state": "same"}, {"path": "b", "state": "local changes"}, {"path": "c", "state": "x"}]
repoFrame._fill()
repoFrame._list.SetSelection(1)
view.items = [{"path": "a", "state": "same"}, {"path": "b", "state": "matches GitHub"}, {"path": "c", "state": "x"}]
repoFrame._fill(keep=True)
check(repoFrame._list.GetSelection() == 1, "after a reload the same item stays selected, though its line changed")
# the selection moved by the program while the list loads (seen after Send changes): the item comes back
savedLoader = view.loader
view.loader = lambda: (__import__("time").sleep(0.3),
                       [{"path": "a", "state": "same"}, {"path": "b", "state": "sent"}, {"path": "c", "state": "x"}])[1]
repoFrame._list.SetSelection(1)
repoFrame.reload()
repoFrame._list.SetSelection(0)                        # jumps to the first line during loading
pump(1.0)
check(repoFrame._list.GetSelection() == 1, "after loading, the item selected before is selected again")
# after an action (Sync...) the item it was done on comes back, even when the selection was elsewhere at the start
repoFrame._list.SetSelection(2)
repoFrame.reloadView(view, select={"path": "b"})
pump(1.0)
check(repoFrame._list.GetSelection() == 1, "after an action the item it was done on is selected again (2.9.2)")
# a view not shown keeps the wish until it is loaded
# (2.12.0: every view of the repository window is shown side by side, so a hidden view of the main window is used)
otherView = next(v for v in main.views if v is not main.view and v not in main._columns)
main.reloadView(otherView, select={"path": "b"})
check(getattr(otherView, "pendingSelect", None) == ("path", "b"), "a hidden view remembers the item to select")
otherView.pendingSelect = None
view.loader = savedLoader
view.items, view.describe = saved
repoFrame._fill()

api = FakeApi()
items = [
    ("issue window", IssueFrame(main, api, "o", "r", ISSUE)),
    ("pull request window", PullFrame(main, api, "o", "r", PULL)),
    ("run window", RunFrame(main, api, "o", "r", DATA["/repos/o/r/actions/runs"]["workflow_runs"][0])),
    ("profile window", ProfileFrame(main, api)),
    ("other profile window", ProfileFrame(main, api, "someone")),
    ("settings window", SettingsFrame(main, api)),
    ("remote commit window", RemoteCommitFrame(main, api, "o", "r", "abcdef1234")),
    ("organization window", OrgFrame(main, api, "org", DATA["/user/memberships/orgs"][0])),
    ("team window", TeamFrame(main, api, "org", DATA["/orgs/org/teams"][0])),
]
storeWindow = StoreFrame(main, api)
check(len(items[-2][1].views) == 6 and len(items[-1][1].views) == 2, "organization window 6 views, team window 2")
from ghx.gitcli import commitLog  # noqa: E402
items.append(("add-on store window", storeWindow))
items.append(("local commit window", LocalCommitFrame(main, GIT, str(repoPath), commitLog(GIT, str(repoPath))[0])))
pump(1.0)
for name, frame in items:
    exerciseBrowser(frame, name, runActions=name in ("issue window", "pull request window", "run window",
                                                     "organization window", "team window"))
    for title, actions in (frame._extraMenus if "organization" in name or "team" in name else ()):
        for action in actions:
            if action is None or isinstance(action, tuple):
                continue
            before = len(errorsShown)
            try:
                frame.runAction(action)
                pump(0.3)
            except Exception as error:
                problems.append(f"{name} menu {title} / {action.label}: {type(error).__name__}: {error}")
            for message in errorsShown[before:]:
                if "Unexpected error" in message:
                    problems.append(f"{name} menu {title} / {action.label}: {message}")

viewer = TextFrame(main, "t", pager=lambda p: ("x" * 10, p, 3))
auditFrame(viewer, "text viewer", isBrowser=False)
editor = EditorFrame(main, "README.md", "text", commit=lambda t, m: None, remote=True)
auditFrame(editor, "remote editor", isBrowser=False)
localEditor = EditorFrame(main, "a.txt", "text", save=lambda t: None, commit=lambda t, m: None)
auditFrame(localEditor, "local editor", isBrowser=False)
check(viewer.GetStatusBar().GetStatusText() == _("Part {n} of {count}").format(n=1, count=3), "viewer shows parts")

print("dialogs opened during the test:", len(opened))
for frame in [viewer, editor, localEditor] + [f for _n, f in items] + [repoFrame, remoteFrame]:
    try:
        frame.Destroy()
    except RuntimeError:
        pass
main.Destroy()
pump(0.3)
for window in wx.GetTopLevelWindows():  # windows that actions opened (viewers, web pages)
    try:
        window.Destroy()
    except RuntimeError:
        pass
pump(0.3)
if problems:
    print("PROBLEMS:")
    for p in problems:
        print("  " + p)
    sys.stdout.flush()
    os._exit(1)
# at start the program says which saved sign-in it uses: a box when this copy took it from Credential Manager
import ghx.mainframe as _mf
_shown, _said = [], []
_oldInfo, _oldSay = _mf.showInfo, main.say
_mf.showInfo = lambda parent, text, title=None: _shown.append(text)
main.say = lambda text: _said.append(text)
try:
    appstate.accounts.foundOnComputer = []
    main._welcome()
    check(_said and "me" in _said[-1] and not _shown, "a normal start says the account in one line")
    appstate.accounts.foundOnComputer = ["me"]
    main._welcome()
    check(_shown and "me" in _shown[-1] and "Credential Manager" in _shown[-1],
          "a copy that found a saved sign-in says so in a message")
finally:
    _mf.showInfo, main.say = _oldInfo, _oldSay
    appstate.accounts.foundOnComputer = []
print("WINDOW TEST PASSED")
sys.stdout.flush()
os._exit(0)  # web view windows can delay a normal exit
