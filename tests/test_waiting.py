"""2.9.0: a slow answer from GitHub no longer stops the windows (winfocus.waitInBackground), and a message that
only informs waits while another program is in front.

Run: python tests/test_waiting.py
"""
import time

import wx

from helpers import check

from ghx import winfocus

app = wx.App(False)
frame = wx.Frame(None, title="test")
frame.Show()
results = {}


def steps():
    ticks = []
    timer = wx.Timer(frame)
    frame.Bind(wx.EVT_TIMER, lambda e: ticks.append(1), timer)
    started = time.monotonic()
    results["value"] = winfocus.waitInBackground(lambda: (time.sleep(1.0), 42)[1], sayAfter=0.3)
    results["seconds"] = time.monotonic() - started
    try:
        winfocus.waitInBackground(lambda: 1 / 0)
    except ZeroDivisionError:
        results["error"] = True
    results["direct"] = winfocus.waitInBackground(lambda: "now")
    frame.Close()


wx.CallLater(100, steps)
app.MainLoop()
check(results.get("value") == 42 and results["seconds"] >= 0.9, "the answer of a slow call comes back")
check(results.get("error"), "an error in the call reaches the caller")
check(results.get("direct") == "now", "a quick call simply runs")
check(winfocus.waitInBackground(lambda: "outside") == "outside", "outside the program's loop the call just runs")
print("WAITING TESTS PASSED")
