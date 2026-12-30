"""Opens the menus of the Applications key, Shift+F10 and the right click, reads their lines and chooses some.

Run on Windows:  python tests/test_context_menus.py
"""
import os

from fake_github import FakeApi, ISSUE, appstate, repoPath

import wx  # noqa: E402

import menuprobe  # noqa: E402
from ghx import browser, forms, pages, textwin  # noqa: E402
from ghx.itemframes import openIssueFrame  # noqa: E402
from ghx.mainframe import MainFrame  # noqa: E402
from ghx.repoframe import RepoFrame  # noqa: E402
menuprobe.orLeaveOut()

failures, copied = [], []
browser.copyAndSay = textwin.copyAndSay = copied.append
appstate.settings.set("gitOfferOff", True)
wx.LaunchDefaultBrowser = lambda url, *a, **k: True


def check(condition, name):
    print(("ok   " if condition else "FAIL ") + name, flush=True)
    if not condition:
        failures.append(name)


main = MainFrame()
main.Show()


def steps():
    yield 2.0
    wx.TheClipboard.Open()
    wx.TheClipboard.SetData(wx.TextDataObject("text to paste"))
    wx.TheClipboard.Close()
    main.Raise()
    three = menuprobe.threeWays
    main._list.SetSelection(0)
    common = ["Copy the details", "Filter the list", "Load more", "Refresh"]
    yield from three(check, "main window, list", main._list, ["Open"] + common[:2] + ["Refresh"])
    yield from three(check, "main window, details", main._text, ["Copy the details", "Select all",
                                                                "Read the details in a window"])
    boxes = [box for _label, box in main._columns.values() if box.IsShown() and box.GetCount()]
    print("lists side by side:", len(boxes), flush=True)
    if len(boxes) > 1:
        yield from menuprobe.openMenu("click", boxes[1].ClientToScreen(wx.Point(30, 8)))
        check(main._list is boxes[1], "a right click in another list is about that list")

    repo = RepoFrame(main, path=str(repoPath))
    repo.Show()
    yield 1.5
    for index, view in enumerate(repo.views):
        repo.showView(index, focus=True)
        yield 0.3
        menu = yield from menuprobe.openMenu("apps" if index % 2 else "shift+f10")
        check(menu is not None and menu.has("Copy the details", "Refresh"), f"{view.title}: {menu!r}")
    files = next((v for v in repo.views if len(v.items) > 1), None)
    if files:
        repo.showView(repo.views.index(files), focus=True)
        yield 0.3
        yield from menuprobe.openMenu("click", repo._list.ClientToScreen(wx.Point(30, 26)))
        check(repo._list.GetSelection() == 1, "a right click selects the line under the pointer")
        yield from menuprobe.openMenu("apps", choose="Copy the selected line")
        check(copied and copied[-1] == files.describe(files.items[1]), f"Copy the selected line: {copied[-1:]}")

    issue = openIssueFrame(main, FakeApi(), "o", "r", ISSUE)
    yield 1.0
    yield from three(check, "issue, list", issue._list, ["Copy the details", "Refresh"])
    yield from three(check, "issue, details", issue._text, ["Copy the details", "Select all"])
    issue._text.SelectAll()
    whole = issue._text.GetValue()
    yield from menuprobe.openMenu("apps", choose="Copy the selected text")
    check(copied and copied[-1].split() == whole.split(), "Copy the selected text")

    window = textwin.TextFrame(main, "Details", "one\ntwo\nthree")
    yield 0.6
    yield from three(check, "reading window", window._text, ["Copy all", "Select all", "Find...", "Go to line",
                                                             "Save as text file", "Close"])
    editor = textwin.EditorFrame(main, "Edit", "one\ntwo", save=lambda text: None)
    yield 0.6
    yield from three(check, "editor", editor._text, ["Paste", "Select all", "Find...", "Save", "Close"])
    editor._text.SelectAll()
    menu = yield from menuprobe.openMenu("apps")
    check(menu is not None and menu.has("Cut", "Copy the selected text"), f"editor with a selection: {menu!r}")

    windows = pages.WindowList(main)
    windows.Show()
    yield 0.4
    yield from three(check, "open windows", windows._list, ["Go to this window", "Close this window"])
    windows.Destroy()
    yield 0.3

    results = []
    wx.CallLater(100, lambda: results.append(forms.pickOne(main, "Which?", ["one", "two", "three"], 1)))
    yield 0.8
    menu = yield from menuprobe.openMenu("apps", choose="Choose this one")
    yield 0.5
    check(menu is not None and results == [1], f"a list to choose from: {menu!r} {results}")


def done(error):
    if error:
        print(error, flush=True)
        failures.append("stopped with an error")
    print("FAILURES:", len(failures), failures, flush=True)
    os._exit(1 if failures else 0)


wx.CallLater(200, lambda: menuprobe.run(steps(), done))
wx.CallLater(240000, lambda: done("the time ran out"))
wx.GetApp().MainLoop()
os._exit(1)
