# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""When the program stops answering, write down where (2.9.0).

A small background thread asks the window thread for a sign of life every few seconds. When none comes for 15
seconds, it writes what the window thread is doing to data/errors.log, once per hang. That turns "it froze" into a
line that shows the cause. It changes nothing in how the program works.
"""

import sys
import threading
import time
import traceback

import wx

STUCK_AFTER = 15.0
_state = {"beat": time.monotonic(), "reported": False, "stop": False}


def _beat():
    _state["beat"] = time.monotonic()
    _state["reported"] = False


def _watch(mainThreadId):
    while not _state["stop"]:
        time.sleep(3)
        if _state["stop"]:
            return
        try:
            wx.CallAfter(_beat)
        except Exception:  # the program is closing
            return
        waited = time.monotonic() - _state["beat"]
        if waited > STUCK_AFTER and not _state["reported"]:
            _state["reported"] = True
            frame = sys._current_frames().get(mainThreadId)
            where = "".join(traceback.format_stack(frame)) if frame else "(unknown)"
            lastLines = where.strip().splitlines()[-2:]
            if any(name in line for line in lastLines for name in ("MessageBox", "ShowModal", "MainLoop")):
                continue  # waiting for the user to answer a question is not a hang
            try:
                from .common import logError
                logError(f"The program did not answer for {int(waited)} seconds. The window thread was here:\n{where}")
            except Exception:
                pass


def start():
    _state["stop"] = False
    _state["beat"] = time.monotonic()
    thread = threading.Thread(target=_watch, args=(threading.get_ident(),), daemon=True, name="watchdog")
    thread.start()
    return thread


def stop():
    _state["stop"] = True
