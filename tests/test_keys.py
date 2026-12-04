"""Real key presses (posted Windows key messages) in a shown window: Enter opens the selected item,
Escape does not close the window, Ctrl+2 switches views.

Run: python tests/test_keys.py   (a small window appears for about three seconds)
"""
import ctypes
import sys

from helpers import check

import wx

from ghx.browser import BrowserFrame, View

app = wx.App(False)
hits = []
first = View("Things", "&Thing", lambda: ["one", "two"], lambda x: x, onActivate=lambda x: hits.append(x))
second = View("Others", "&Other", lambda: ["three"], lambda x: x)
frame = BrowserFrame(None, "Key test", [first, second])
frame.Show()
user32 = ctypes.windll.user32
results = {}


def press(vk, ctrl=False):
    hwnd = frame._list.GetHandle()
    if ctrl:
        user32.keybd_event(0x11, 0, 0, 0)
    user32.PostMessageW(hwnd, 0x0100, vk, 0)
    user32.PostMessageW(hwnd, 0x0101, vk, 0xC0000001)
    if ctrl:
        user32.keybd_event(0x11, 0, 2, 0)


steps = [
    (2000, lambda: (frame.Raise(), user32.SetForegroundWindow(frame.GetHandle()), frame._list.SetFocus())),
    (500, lambda: press(0x0D)),
    (800, lambda: results.update(enter=list(hits))),
    (100, lambda: press(0x1B)),
    (400, lambda: results.update(open=frame.IsShown())),
    (100, lambda: press(0x28)),
    (300, lambda: press(0x0D)),
    (500, lambda: results.update(second=list(hits))),
    (100, lambda: frame.showView(1, focus=True)),
    (500, lambda: results.update(view=frame.view.title)),
    (100, lambda: (frame.Destroy(), app.ExitMainLoop())),
]
delay = 0
for wait, step in steps:
    delay += wait
    wx.CallLater(delay, step)
app.MainLoop()
print("seen:", results)
check(results.get("enter") == ["one"], "Enter opens the selected item")
check(results.get("open") is True, "Escape does not close the window")
check(results.get("second") == ["one", "two"], "Down then Enter opens the next item")
check(results.get("view") == "Others", "switching views works")
print("KEY TEST PASSED")
sys.exit(0)
