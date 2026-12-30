"""A fake GitHub and a small repository on this computer, for the tests of the windows. Nothing goes to GitHub."""
import re
import tempfile
import time
from pathlib import Path

from helpers import check, git, makeRepos

import wx

app = wx.App(False)

from ghx import appstate, browser, flows  # noqa: E402

REPO = {"full_name": "o/r", "name": "r", "default_branch": "main", "html_url": "https://github.com/o/r",
        "clone_url": "https://github.com/o/r.git", "topics": ["nvda"], "private": True, "stargazers_count": 3,
        "permissions": {"push": True}, "owner": {"login": "o"}}
PULL = {"number": 4, "title": "Feature", "state": "open", "head": {"ref": "dev", "sha": "abc"}, "base": {"ref": "main"},
        "user": {"login": "me"}, "body": "text", "mergeable": True, "html_url": "h"}
ISSUE = {"number": 1, "title": "Bug", "state": "open", "user": {"login": "a"}, "labels": [{"name": "bug"}],
         "comments": 1, "body": "body", "html_url": "h"}
RELEASE = {"id": 1, "name": "v1", "tag_name": "v1", "body": "notes", "html_url": "h",
           "assets": [{"id": 5, "name": "demo.nvda-addon", "size": 2048,
                       "browser_download_url": "https://github.com/o/r/releases/download/v1/demo.nvda-addon"}]}
DATA = {
    "/user": {"login": "me", "followers": 1, "html_url": "h"},
    "/users/someone": {"login": "someone", "html_url": "h"},
    "/repos/o/r": REPO,
    "/repos/o/r/branches": [{"name": "main"}, {"name": "dev"}],
    "/repos/o/r/releases": [RELEASE],
    "/repos/o/r/tags": [{"name": "v1"}],
    "/repos/o/r/issues": [ISSUE],
    "/repos/o/r/issues/1": ISSUE,
    "/repos/o/r/issues/1/comments": [{"id": 11, "user": {"login": "me"}, "body": "hello", "created_at": "2026"}],
    "/repos/o/r/issues/4/comments": [],
    "/repos/o/r/pulls": [PULL],
    "/repos/o/r/pulls/4": PULL,
    "/repos/o/r/pulls/4/files": [{"filename": "a.py", "status": "modified", "additions": 1, "deletions": 0,
                                  "patch": "@@"}],
    "/repos/o/r/pulls/4/reviews": [{"user": {"login": "x"}, "state": "APPROVED"}],
    "/repos/o/r/pulls/4/comments": [],
    "/repos/o/r/commits/abc/check-runs": {"check_runs": []},
    "/repos/o/r/commits/abc/status": {"statuses": []},
    "/repos/o/r/labels": [{"name": "bug"}],
    "/repos/o/r/assignees": [{"login": "me"}],
    "/repos/o/r/contents/": [{"type": "dir", "name": "docs", "path": "docs", "sha": "1"},
                             {"type": "file", "name": "README.md", "path": "README.md", "size": 10, "sha": "2"}],
    "/repos/o/r/contents/README.md": {"type": "file", "content": "IyBIaQo=", "sha": "2", "size": 5},
    "/repos/o/r/commits": [{"sha": "abcdef1234", "html_url": "h",
                            "commit": {"message": "Fix it", "author": {"name": "me", "date": "2026-11-30T10:00:00Z"}}}],
    "/repos/o/r/commits/abcdef1234": {"sha": "abcdef1234", "commit": {"message": "Fix it"}, "files": []},
    "/repos/o/r/actions/runs": {"total_count": 1, "workflow_runs": [
        {"id": 3, "name": "CI", "status": "completed", "conclusion": "failure", "run_number": 7, "head_branch": "main",
         "event": "push", "created_at": "2026-11-30T10:00:00Z", "html_url": "h"}]},
    "/repos/o/r/actions/runs/3/jobs": {"total_count": 1, "jobs": [
        {"id": 8, "name": "build", "status": "completed", "conclusion": "failure",
         "steps": [{"number": 1, "name": "Checkout", "status": "completed", "conclusion": "success"}]}]},
    "/repos/o/r/actions/workflows": {"total_count": 1, "workflows": [{"id": 2, "name": "CI"}]},
    "/notifications": [{"id": "7", "reason": "mention", "updated_at": "2026", "unread": True,
                        "subject": {"title": "T", "type": "Issue", "url": "https://api.github.com/repos/o/r/issues/1"},
                        "repository": {"full_name": "o/r", "html_url": "h"}}],
    "/repos/o/r/notifications": [{"id": "7", "reason": "mention", "updated_at": "2026", "unread": True,
                                  "subject": {"title": "T", "type": "Issue",
                                              "url": "https://api.github.com/repos/o/r/issues/1"},
                                  "repository": {"full_name": "o/r", "html_url": "h"}}],
    "/user/repos": [REPO],
    "/user/orgs": [],
    "/user/emails": [{"email": "a@b.c", "primary": True, "verified": True}],
    "/user/keys": [{"id": 1, "title": "pc", "key": "ssh-ed25519 AAAA", "created_at": "2026"}],
    "/user/memberships/orgs": [{"organization": {"login": "org"}, "role": "admin", "state": "active",
                                "user": {"login": "me"}},
                               {"organization": {"login": "club"}, "role": "member", "state": "pending"}],
    "/orgs/org": {"login": "org", "name": "Org", "public_repos": 1, "default_repository_permission": "read",
                  "html_url": "https://github.com/org", "created_at": "2026-01-01T00:00:00Z"},
    "/orgs/org/members": [{"login": "me", "html_url": "h"}, {"login": "pal", "html_url": "h"}],
    "/orgs/org/invitations": [{"id": 21, "login": "newbie", "role": "direct_member", "inviter": {"login": "me"},
                               "created_at": "2026-11-30T10:00:00Z"}],
    "/orgs/org/outside_collaborators": [{"login": "helper", "html_url": "h"}],
    "/orgs/org/teams": [{"id": 31, "name": "Core", "slug": "core", "privacy": "closed", "html_url": "h"}],
    "/orgs/org/repos": [dict(REPO, full_name="org/tool", name="tool")],
    "/orgs/org/teams/core/members": [{"login": "pal", "html_url": "h"}],
    "/orgs/org/teams/core/repos": [dict(REPO, full_name="org/tool", name="tool", permissions={"push": True})],
    "/user/subscriptions": [REPO],
    "/user/followers": [{"login": "f"}],
    "/gists": [{"id": "g1", "description": "Notes", "public": False, "files": {"a.md": {}}, "html_url": "h"}],
    "/gists/g1": {"id": "g1", "description": "Notes", "files": {"a.md": {"content": "x"}}, "html_url": "h"},
    "/search/issues": {"items": [dict(ISSUE, repository_url="https://api.github.com/repos/o/r")]},
}


class _NoNetwork:
    def open(self, *a, **k):
        raise OSError("no network in the test")


class FakeApi:
    _base = "https://api.github.com"
    _token = "fake"
    _opener = _NoNetwork()

    def request(self, method, path, body=None, params=None, rawAccept=None, extraHeaders=None):
        return DATA.get(path, {} if method == "GET" else {"id": 1, "number": 9, "full_name": "o/x"}), {}

    def getAll(self, path, params=None, limit=500):
        value = DATA.get(path, [])
        return value if isinstance(value, list) else []

    def getPages(self, path, key, params=None, limit=300):
        value = DATA.get(path, {})
        return value.get(key, []) if isinstance(value, dict) else []

    def currentUser(self):
        return "me"

    def check(self, path):
        return False

    def requestBytes(self, path, params=None, accept=None):
        return b"# Hello\n"

    def graphql(self, query, variables=None):
        return {"user": {"status": {"message": "Working"}, "pinnedItems": {"nodes": []},
                         "contributionsCollection": {"contributionCalendar": {"totalContributions": 2, "weeks": [
                             {"contributionDays": [{"date": "2026-11-29", "contributionCount": 2}]}]}}}}

    def rateLimit(self):
        return {"remaining": 4999, "limit": 5000, "reset": 0}

    def redirectTarget(self, path, params=None):
        raise flows.ApiError("no downloads in the test")


class Mem:
    def __init__(self): self.d = {"GitHubExplorer/token/me": "fake-token"}
    def write(self, t, v): self.d[t] = v
    def read(self, t): return self.d.get(t)
    def delete(self, t): self.d.pop(t, None)


def pump(seconds=1.5):
    end = time.time() + seconds
    while time.time() < end:
        wx.SafeYield(None, True)
        app.ProcessPendingEvents()
        time.sleep(0.02)


data = Path(tempfile.mkdtemp())
appstate.init(data, credentialBackend=Mem())
appstate.settings.set("accounts", ["me"])
appstate.settings.set("activeAccount", "me")
appstate.apiFactory = lambda token: FakeApi()
appstate.settings.toggleBookmark("o/r")
check(appstate.api() is not None and appstate.gitExe, "signed in (fake) and git found")

base = makeRepos()
repoPath = base / "local"
git(repoPath, "remote", "set-url", "origin", "https://github.com/o/r.git")
(repoPath / "notes.md").write_text("# Notes\n", encoding="utf-8")
appstate.repoStore.save([str(repoPath)])
