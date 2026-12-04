# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Background check for new GitHub notifications. No NVDA or wx imports.

Uses If-Modified-Since, so a check that finds nothing new is answered with
"not modified" and does not count against GitHub's request limit. GitHub's
X-Poll-Interval header is respected as the shortest interval.
"""

import threading

from .githubApi import ApiError, GitHubApi

INTERVALS = (0, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)


class NotificationWatcher:
    """Calls onNew(listOfNewNotifications) from its own thread when new unread notifications arrive."""

    def __init__(self, getToken, getOptions, onNew, apiFactory=GitHubApi, wait=None):
        self._getToken = getToken
        self._getOptions = getOptions  # returns dict: interval (seconds), involvedOnly (bool)
        self._onNew = onNew
        self._apiFactory = apiFactory
        self._stop = threading.Event()
        self._wakeEvent = threading.Event()
        self._wait = wait or self._sleep
        self._seen = None
        self._lastModified = ""
        self._token = None
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="GitHubNotificationWatcher", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wakeEvent.set()

    def wake(self):
        """Check again now, for example after the settings changed."""
        self._wakeEvent.set()

    def _sleep(self, seconds):
        self._wakeEvent.wait(seconds)
        self._wakeEvent.clear()

    def checkOnce(self):
        """One check. Returns the new notifications (empty on the first check, which only remembers)."""
        token = self._getToken()
        if not token:
            return []
        if token != self._token:
            self._token, self._seen, self._lastModified = token, None, ""
        api = self._apiFactory(token)
        headers = {"If-Modified-Since": self._lastModified} if self._lastModified else None
        items, responseHeaders = api.request("GET", "/notifications", params={"all": "false", "per_page": 50},
                                             extraHeaders=headers)
        lower = {k.lower(): v for k, v in (responseHeaders or {}).items()}
        self.pollInterval = int(lower.get("x-poll-interval", "0") or 0)
        if items is None:  # 304 Not Modified
            return []
        self._lastModified = lower.get("last-modified", "")
        keys = {(n.get("id"), n.get("updated_at")) for n in items}
        if self._seen is None:
            self._seen = keys
            return []
        new = [n for n in items if (n.get("id"), n.get("updated_at")) not in self._seen]
        self._seen |= keys
        if self._getOptions().get("involvedOnly"):
            from .users import INVOLVED_REASONS
            new = [n for n in new if n.get("reason") in INVOLVED_REASONS]
        return new

    pollInterval = 0

    def _loop(self):
        while not self._stop.is_set():
            interval = int(self._getOptions().get("interval") or 0)
            if interval <= 0:
                self._seen = None  # start fresh when switched on again
                self._wait(10)
                continue
            try:
                new = self.checkOnce()
                if new:
                    self._onNew(new)
            except ApiError:
                pass  # offline or signed out: try again next time
            except Exception:
                pass
            self._wait(max(interval, self.pollInterval if interval >= 60 else 0, 15))


def unreadCount(token, apiFactory=GitHubApi):
    api = apiFactory(token)
    return len(api.getAll("/notifications", params={"all": "false"}, limit=1000))
