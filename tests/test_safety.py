"""Safety fixes of 2.9.0 with real git and a stand-in GitHub:
file names are names (not patterns), no commit with conflict lines, a new repository without commits, a branch
deleted on GitHub, a refused push, a new branch that does not follow the one it started from, changes sent to a
moved repository, no token for download servers, and safe links in rendered text.

Run: python tests/test_safety.py
"""
import io
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from helpers import GIT, check, git, makeRepos

from ghx import gitcli as gc
from ghx import localgit as lg
from ghx.githubApi import ApiError, GitHubApi, _SafeRedirect
from ghx.mdrender import toHtml

root = makeRepos()
local = root / "local"
git(local, "config", "user.name", "T")
git(local, "config", "user.email", "t@example.com")

# file names with pattern characters: discarding one file touches only that file
(local / "a.md").write_text("a\n", encoding="utf-8")
(local / "b.md").write_text("b\n", encoding="utf-8")
git(local, "add", ".")
git(local, "commit", "-qm", "two md files")
(local / "a.md").write_text("a changed\n", encoding="utf-8")
(local / "b.md").write_text("b changed\n", encoding="utf-8")
star = local / "*.md"
try:
    star.write_text("a file really called *.md\n", encoding="utf-8")
    starOk = True
except OSError:  # Windows does not allow * in file names
    starOk = False
if starOk:
    gc.addAndCommit(GIT, local, "only the star file", paths=["*.md"])
    status = subprocess.run([str(GIT), "status", "--porcelain"], cwd=local, capture_output=True, text=True).stdout
    check(" M a.md" in status and " M b.md" in status, "committing the file *.md does not commit a.md and b.md")
git(local, "checkout", "--", "a.md", "b.md")

# a commit while files still have conflicts is refused
git(local, "checkout", "-q", "-b", "side")
(local / "a.txt").write_text("side\n", encoding="utf-8")
git(local, "commit", "-qam", "side")
git(local, "checkout", "-q", "main")
(local / "a.txt").write_text("main\n", encoding="utf-8")
git(local, "commit", "-qam", "main")
subprocess.run([str(GIT), "merge", "side"], cwd=local, capture_output=True)
try:
    gc.addAndCommit(GIT, local, "with conflict lines")
    check(False, "a commit with conflict lines is refused")
except gc.GitError as error:
    check("conflicts" in str(error), "a commit with conflict lines is refused")
try:
    lg.amendLastCommit(GIT, local, "amend")
    refused = False
except gc.GitError:
    refused = True
check(refused, "changing the last commit with conflict lines is refused")
git(local, "merge", "--abort")

# a new repository without commits still has a branch name
fresh = root / "fresh"
fresh.mkdir()
git(fresh, "init", "-q", "-b", "start")
status = gc.getStatus(GIT, fresh)
check(not status.error and status.branch == "start", f"a repository without commits works: {status.error}")
check(gc.currentBranch(GIT, fresh) == "start", "its current branch is known")

# a new branch made from a GitHub branch does not follow it
git(local, "fetch", "-q")
gc.createBranch(GIT, local, "mine", "origin/main")
check(not gc.getStatus(GIT, local).hasUpstream, "a new branch from a GitHub branch is a branch of its own")
git(local, "checkout", "-q", "main")

# a branch deleted on GitHub is sent again by Sync (it said "Already the same as GitHub")
git(local, "checkout", "-q", "-b", "feature")
(local / "f.txt").write_text("f\n", encoding="utf-8")
git(local, "add", ".")
git(local, "commit", "-qm", "feature")
git(local, "push", "-q", "-u", "origin", "feature")
git(root / "remote.git", "branch", "-D", "feature")
message = gc.sync(GIT, local)
branches = subprocess.run([str(GIT), "branch"], cwd=root / "remote.git", capture_output=True, text=True).stdout
check("feature" in branches, f"Sync puts a branch deleted on GitHub back: {message}")

# a push refused by GitHub itself is not called "newer commits"
hook = root / "remote.git" / "hooks" / "pre-receive"
hook.write_text("#!/bin/sh\necho 'protected branch' >&2\nexit 1\n", encoding="utf-8")
hook.chmod(0o755)
(local / "g.txt").write_text("g\n", encoding="utf-8")
git(local, "add", ".")
git(local, "commit", "-qm", "g")
try:
    gc.push(GIT, local)
    check(False, "a refused push is reported")
except gc.GitError as error:
    check("refused" in str(error) and "newer commits" not in str(error), f"a refused push says so: {error}")
hook.unlink()


# ----- GitHub -----

class FakeResponse(io.BytesIO):
    def __init__(self, body=b"{}", status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = _Headers(headers or {})

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Headers(dict):
    def items(self):
        return list(super().items())

    def get(self, key, default=None):
        for k, v in super().items():
            if k.lower() == key.lower():
                return v
        return default


class MovedOpener:
    """GitHub answers a change to a renamed repository with 307 and the new address."""

    def __init__(self):
        self.calls = []

    def open(self, req, timeout=None):
        self.calls.append((req.get_method(), req.full_url))
        if "/repos/old/" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 307, "Temporary Redirect",
                                         {"Location": req.full_url.replace("/repos/old/", "/repos/new/")}, None)
        return FakeResponse(b'{"ok": true}')


opener = MovedOpener()
api = GitHubApi("secret", opener=opener)
data, _h = api.request("PATCH", "/repos/old/r/issues/1", body={"state": "closed"})
check(data == {"ok": True} and opener.calls[-1] == ("PATCH", "https://api.github.com/repos/new/r/issues/1"),
      "a change to a moved repository is sent again to the new address")


class AwayOpener(MovedOpener):
    def open(self, req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 301, "Moved", {"Location": "https://example.com/x"}, None)


try:
    GitHubApi("secret", opener=AwayOpener()).request("POST", "/repos/o/r/issues", body={})
    check(False, "a change that is redirected elsewhere is not counted as done")
except ApiError as error:
    check("moved" in str(error), "a change that is redirected elsewhere is not counted as done")

# the token never goes to another server with a redirect
handler = _SafeRedirect()
req = urllib.request.Request("https://api.github.com/repos/o/r/releases/assets/1",
                             headers={"Authorization": "Bearer secret"})
new = handler.redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/file")
check(new is not None and not any(k.lower() == "authorization" for k in new.header_items()),
      "a download redirected to a storage server goes without the token")
post = urllib.request.Request("https://api.github.com/x", data=b"{}", method="POST")
check(handler.redirect_request(post, None, 301, "Moved", {}, "https://api.github.com/y") is None,
      "a change is never turned into a reading by a redirect")

# links in rendered text cannot carry extra HTML
rendered = toHtml('see https://x.com/a"onmouseover=alert(1)')
check('onmouseover' not in rendered.split("</a>")[0], "a quote ends a web address in rendered text")

print("SAFETY TESTS PASSED")
