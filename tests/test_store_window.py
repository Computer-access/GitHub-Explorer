"""The Add-on Store menu and window, and Delete merged branches, with the real windows and a fake GitHub:

- nothing of the store is in any other menu, nor in a right-click menu;
- submitting from the menu shows what will be sent, sends it without a browser, and says what came of it;
- the browser is only offered when GitHub does not take it;
- merged branches: the list, the question and the report; No deletes nothing.

Run: python tests/test_store_window.py      (TEST_LANG=kn runs it in Kannada)
"""
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from helpers import check

import wx  # noqa: E402

wx.Frame.Show = lambda self, show=True: True  # keep windows off the screen
messages, dialogs, browsers, answers = [], [], [], []


def messageBox(message, caption="", style=0, *a, **k):
    messages.append(str(message))
    if style & wx.YES_NO:
        return answers.pop(0) if answers else wx.NO
    return wx.OK


def showModal(self):
    dialogs.append(self)
    step = script.pop(0) if script else None
    return step(self) if step else wx.ID_CANCEL


wx.MessageBox = messageBox
script = []
for _cls in (wx.Dialog, wx.DirDialog, wx.FileDialog, wx.SingleChoiceDialog, wx.TextEntryDialog, wx.MessageDialog):
    _cls.ShowModal = showModal
wx.LaunchDefaultBrowser = lambda url, *a, **k: browsers.append(url) or True

from fake_github import RELEASE, REPO, pump, repoPath  # noqa: E402
from ghx import addonStore as store, storeui  # noqa: E402
from ghx import mergedbranches as mb, winfocus  # noqa: E402
from ghx.mainframe import MainFrame  # noqa: E402
from ghx.repoframe import RepoFrame  # noqa: E402

# The windows here are never shown, so another program (the console of the test computer) can be in front at any moment,
# and then a message rightly waits (test_windows.py checks that). Here the program counts as the one in front.
reallyActive = winfocus.appActive
winfocus.appActive = lambda: True

REPO["private"] = False
main = MainFrame()
pump(1.0)
repoFrame = RepoFrame(main, path=str(repoPath))
pump(1.0)
STORE_MENU = _("Add-&on Store")


def labels(actions):
    for action in actions:
        if isinstance(action, tuple):
            yield action[0]
            yield from labels(action[1])
        elif action is not None:
            yield action.label


def ofTheStore(label):
    text = label.replace("&", "").lower()
    return any(word in text for word in ("add-on", "ಆಡ್‌ಆನ್", "ಸ್ಟೋರ್")) or re.search(r"\bstore\b", text)


# ----- one place -----
for frame, name in ((main, "main window"), (repoFrame, "repository window")):
    check([t for t, _a in frame._extraMenus].count(STORE_MENU) == 1, f"{name}: one Add-on Store menu")
    others = [l for t, actions in frame._extraMenus if t != STORE_MENU for l in labels(actions)]
    others += list(labels(frame._fileMenu)) + [v.title for v in frame.views]
    for view in frame.views:
        others += list(labels(view.actions))
    check(not [l for l in others if ofTheStore(l)], f"{name}: nothing of the store in another menu, right-click menu or "
                                                   f"view: {[l for l in others if ofTheStore(l)]}")
    index = [t for t, _a in frame._extraMenus].index(STORE_MENU)
    print("   ", " | ".join(l for l in labels(frame._extraMenus[index][1])))
bar = main.GetMenuBar()
views = [i.GetItemLabel() for i in bar.GetMenu(2).GetMenuItems()]
check(any(v == main.orgsView.title + "\tCtrl+9" for v in views), f"Organizations keeps Ctrl+9: {views[:9]}")
storeItems = [i.GetItemLabel() for i in bar.GetMenu(bar.FindMenu(STORE_MENU)).GetMenuItems()]
check(any(i.endswith("\tCtrl+8") for i in storeItems), "Ctrl+8 still opens my submissions, now from the store menu")

# ----- submitting -----
work = Path(tempfile.mkdtemp())


def package(version="1.2", tested="2026.3"):
    def download(api, owner, repo, asset):
        folder = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(folder / asset["name"], "w") as archive:
            archive.writestr("manifest.ini", f'name = demo\nsummary = "Demo"\nversion = {version}\nauthor = "Me <a@b>"\n'
                                             f'minimumNVDAVersion = 2024.1\nlastTestedNVDAVersion = {tested}\n')
        return str(folder / asset["name"])
    return download


storeui._downloadToTemp = package()
published = ["1.1.0"]
store.publishedVersions = lambda api, name: list(published)
store.publishedRecord = lambda api, name, version: {"publisher": "My Group", "sourceURL": "https://github.com/o/r",
                                                   "license": "GPL v2", "licenseURL": "https://x/l"}
store.nvdaVersions = lambda api: {(2024, 1, 0): True, (2026, 3, 0): True, (2027, 1, 0): False}
sent, outcome = [], {"result": "sent", "number": 77}
store.submit = lambda api, login, fields, manifest: (sent.append(dict(fields)), dict(outcome))[1]
store.withdraw = lambda api, number: sent.append(("closed", number))
opened = []
storeui.openSubmission = lambda parent, api, number: opened.append(number)


def press(code, change=None):
    def step(dlg):
        if change:
            change(dlg)
        return code
    return step


def until(done, seconds=8):
    """Wait for background work, longer on a slow computer, then a moment more for anything that should not come."""
    end = time.time() + seconds
    while not done() and time.time() < end:
        pump(0.1)
    pump(0.4)


def submit(*steps, yes=()):
    for box in (messages, dialogs, browsers, sent, script, answers):
        box.clear()
    script.extend(steps)
    answers.extend(yes)
    action = next(a for a in dict(repoFrame._extraMenus)[STORE_MENU] if a and a.key == "Ctrl+Shift+S")
    repoFrame.runAction(action)
    until(lambda: messages or opened or (dialogs and not sent and not script))


seen = []
submit(press(wx.ID_OK, lambda d: seen.append((d.getValue("info"), d.FindFocus()))))
check(len(dialogs) == 1 and len(sent) == 1, f"one window, one press of Submit: {messages}")
check(sent[0] == {"downloadUrl": RELEASE["assets"][0]["browser_download_url"], "sourceUrl": "https://github.com/o/r",
                  "publisher": "My Group", "channel": "stable", "licenseName": "GPL v2", "licenseUrl": "https://x/l"},
      "an update is sent with the store's own values, nothing typed")
check("1.1.0" in seen[0][0] and "My Group" in seen[0][0] and "me" in seen[0][0], "the window tells what will be sent")
check(not browsers and any("#77" in m for m in messages), f"sent without a browser, and said so: {messages}")
submit(press(wx.ID_CANCEL))
check(not sent and not browsers, "Cancel sends nothing")
submit(press(101), press(wx.ID_OK, lambda d: d.setValue("publisher", " Other ")), press(wx.ID_OK))
check(sent and sent[0]["publisher"] == "Other", "Change the values, then Submit")
outcome.update(result="refused", reason="OAuth App access restrictions")
submit(press(wx.ID_OK), yes=[wx.YES])
check(len(browsers) == 1 and "registerAddon.yml" in browsers[0] and "OAuth" in messages[0],
      "GitHub refuses: the reason, and on Yes the filled form in the browser")
submit(press(wx.ID_OK))
check(not browsers, "on No the browser stays closed")
outcome.update(result="noLabel", number=78)
submit(press(wx.ID_OK), yes=[wx.YES])
check(("closed", 78) in sent and len(browsers) == 1, "without the store's label: closed, then the form in the browser")
outcome.update(result="waiting", number=79)
submit(press(wx.ID_OK), yes=[wx.YES])
check(opened == [79] and not browsers, "already sent: the open submission is opened")
opened.clear()
outcome.update(result="unsure")
submit(press(wx.ID_OK))
print("    in front on this computer:", reallyActive())
check(len(messages) == 1 and len(sent) == 1 and not browsers, f"not certain: told, nothing sent again: {messages}")
outcome.update(result="sent", number=80)
published[:] = ["1.2.0"]
submit(press(wx.ID_OK))
check(not dialogs and not sent and "1.2" in messages[0], "a version that is in the store is stopped before anything is sent")
published[:] = []
storeui._downloadToTemp = package(tested="2027.1")
submit(press(wx.ID_OK))
check(sent and sent[0]["channel"] == "beta" and sent[0]["publisher"] == "Me",
      "a new add-on made for an NVDA version that is not final goes to beta")

# ----- the store window -----
entry = {"id": "demo", "name": "Demo", "version": "1.1", "slug": ("o", "r"), "release": RELEASE, "number": None,
         "record": {"publisher": "My Group", "URL": "https://x/y.nvda-addon"}, "state": "update"}
store.myAddons = lambda api, login: [entry, dict(entry, id="b", name="Same", state="same"),
                                     dict(entry, id="c", name="Sent", state="sent", number=5),
                                     dict(entry, id="d", name="None", state="none", release=None)]
store.mySubmissions = lambda api, login, limit=100: [{"number": 5, "title": "[Submit add-on]: Demo 1.1", "state": "open",
                                                     "created_at": "2026-12-30T10:00:00Z", "comments": 2}]
window = storeui.openStore(main)
pump(1.0)
check([v.title for v in window.views] == [_("My add-ons in the store"), _("My submissions")], "the store window: two lists")
check(window._list.GetCount() == 4 and "v1" in window._list.GetString(0), f"my add-ons: {window._list.GetString(0)}")
check(storeui.openStore(main, submissions=True) is window and window.view is window.submissionsView,
      "asked for the submissions, the same window goes to that list")
pump(0.8)
check("#5" in window._list.GetString(0), f"my submissions: {window._list.GetString(0)}")
window.showView(0, focus=True)
window._list.SetSelection(0)
for box in (messages, dialogs, sent, script):
    box.clear()
published[:] = ["1.1.0"]
storeui._downloadToTemp = package()
script.append(press(wx.ID_OK))
window.activate()
until(lambda: messages)
check(len(sent) == 1 and not browsers, "Enter on an add-on, then Submit: the update is sent")
store.addonRepositories = lambda api: [("o/r", "v1")]
sent.clear()
script.extend([press(wx.ID_OK), press(wx.ID_OK)])
messages.clear()
storeui.submitNew(main)
until(lambda: messages)
check(len(sent) == 1, "Submit a new add-on: choose it, then Submit")

# ----- merged branches -----
state = {"default": "main", "mayDelete": True,
         "rows": [{"name": "done", "github": "a" * 40, "local": "a" * 40, "pull": 4, "empty": False},
                  {"name": "fresh", "github": "", "local": "b" * 40, "pull": None, "empty": True}],
         "kept": [{"name": "work", "reason": mb.NOT_MERGED, "pull": None, "where": "github"},
                  {"name": "work", "reason": mb.NOT_MERGED, "pull": None, "where": "local"}]}
mb.find = lambda *a, **k: state
gone = []
mb.delete = lambda rows, *a, **k: (gone.append([r["name"] for r in rows]), ([(r["name"], "a" * 40) for r in rows], []))[1]
everywhere = [list(labels(dict(repoFrame._extraMenus)[_("&Repository")])), list(labels(repoFrame.refsView.actions)),
              list(labels(repoFrame.remoteFilesView.actions)), list(labels(main.localView.actions)),
              list(labels(main.myReposView.actions))]
check(all(_("Delete merged branches...") in some for some in everywhere),
      "Delete merged branches is in the Repository menu and in the menus of the branches and repository lists")
seen.clear()
messages.clear()
answers[:] = [wx.NO]
script[:] = [press(wx.ID_OK, lambda d: seen.append((d.getValue("rows"), d.getValue("kept"))))]
repoFrame._deleteMerged()
until(lambda: messages)
check(len(seen[0][0]) == 1 and seen[0][0][0].startswith("done"), f"checked at first: only what is surely merged: {seen}")
check(seen[0][1].count("work") == 1, "a branch that stays has one line with the reason")
check("done" in messages[0] and not gone, "the question names the branches, and No deletes nothing")
answers[:] = [wx.YES]
script[:] = [press(wx.ID_OK)]
messages.clear()
repoFrame._deleteMerged()
until(lambda: len(messages) > 1)
check(gone == [["done"]] and any("aaaaaaaaaa" in m for m in messages), "Yes deletes the checked ones and reports them")
state["rows"] = []
messages.clear()
repoFrame._deleteMerged()
until(lambda: messages)
check(len(messages) == 1 and "work" in messages[0], "nothing merged: said so, with the reasons")
check(not [m for m in messages if "Unexpected" in m], "no unexpected error")
print("ALL STORE WINDOW TESTS RAN")
sys.stdout.flush()
import os  # noqa: E402
os._exit(0)
