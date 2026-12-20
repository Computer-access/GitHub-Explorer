"""Tab through a group of views shown as columns (2.10.0): Tab goes from list to list and then to the
details, Shift+Tab goes back, the menu follows the list with the focus, and Enter (a posted key message) opens
the item of that list. Tab is done the way Windows' Tab key does it in wx (Navigate), because a posted Tab
message does not move the focus, not even in the one list of other windows.

Run: python tests/test_column_keys.py   (a small window appears for about four seconds)
"""
import ctypes
import sys

from helpers import check

import wx

from ghx.browser import BrowserFrame, View

app = wx.App(False)
hits = []
local = View("Local", "&Local", lambda: ["here"], lambda x: x, onActivate=lambda x: hits.append(x), group="g")
mine = View("Mine", "&Mine", lambda: ["my repo"], lambda x: x, onActivate=lambda x: hits.append(x), group="g")
other = View("Other", "&Other", lambda: ["x"], lambda x: x)
frame = BrowserFrame(None, "Column key test", [local, mine, other])
org = View("Org", "O&rg", lambda: ["org repo"], lambda x: x, onActivate=lambda x: hits.append(x), group="g")
frame.addColumn(org)
frame.Show()
user32 = ctypes.windll.user32
seen = []
menus = []


def press(vk, shift=False):
    """A key message to the focused window. Shift is set in this thread's keyboard state (what wx reads), so the
    test works also when Windows does not let its window come to the front."""
    hwnd = wx.Window.FindFocus().GetHandle()
    state = (ctypes.c_ubyte * 256)()
    user32.GetKeyboardState(state)
    if shift:
        state[0x10] = state[0xA0] = 0x80
        user32.SetKeyboardState(state)
    user32.PostMessageW(hwnd, 0x0100, vk, 0)
    user32.PostMessageW(hwnd, 0x0101, vk, 0xC0000001)
    if shift:  # Shift up again once the message was handled
        def release():
            state[0x10] = state[0xA0] = 0
            user32.SetKeyboardState(state)
        wx.CallLater(120, release)


def tab(forward=True):
    # 2.11.0: the Tab key message itself. Before, Tab was done with Navigate and so the test missed that WANTS_CHARS
    # lists kept the Tab key (the user found it with NVDA)
    if isinstance(wx.Window.FindFocus(), wx.ListBox):
        press(0x09, shift=not forward)
    else:
        wx.Window.FindFocus().Navigate(wx.NavigationKeyEvent.IsForward if forward else wx.NavigationKeyEvent.IsBackward)


def where():
    focus = wx.Window.FindFocus()
    for view, (label, listBox) in frame._columns.items():
        if focus is listBox:
            return view.title
    return "details" if focus is frame._text else type(focus).__name__


def note():
    seen.append(where())
    bar = frame.GetMenuBar()
    menus.append(bar.GetMenuLabel(frame._viewActionsIndex).replace("&", ""))


steps = [(2000, lambda: (frame.Raise(), user32.SetForegroundWindow(frame.GetHandle()), frame._list.SetFocus())),
         (300, note)]
for _ in range(3):
    steps += [(150, tab), (300, note)]
steps += [(150, lambda: tab(False)), (300, note), (150, lambda: tab(False)), (300, note),
          (150, lambda: press(0x0D)), (400, lambda: None),
          (100, lambda: (frame.Destroy(), app.ExitMainLoop()))]
delay = 0
for wait, step in steps:
    delay += wait
    wx.CallLater(delay, step)
app.MainLoop()
print("focus:", seen)
print("menus:", menus)
check(seen == ["Local", "Mine", "Org", "details", "Org", "Mine"],
      "Tab key: Local, Mine, Org, details; Shift+Tab back to Org, then Mine")
check(menus[:3] == ["Local", "Mine", "Org"], "the item menu follows the list with the focus")
check(hits == ["my repo"], "Enter opens the item of the list with the focus")
print("COLUMN KEY TEST PASSED")
sys.exit(0)
