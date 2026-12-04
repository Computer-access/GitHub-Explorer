"""Contributing to someone else's repository: the fork is made, the work goes to a branch of the fork,
a pull request goes to the original; later sends go to the fork; a clone of your own fork; write access;
updating a fork; bringing the original's commits to this computer.

Real git with local bare repositories standing in for GitHub (url.insteadOf), and a fake GitHub API.
Run: python tests/test_contribute.py
"""
import subprocess
import sys

from helpers import GIT, check, git, makeRepos

from ghx import contribute as contrib
from ghx import gitcli as gc
from ghx.githubApi import ApiError


def branches(bare):
    out = subprocess.run([str(GIT), "branch", "--format=%(refname:short)"], cwd=str(bare), capture_output=True,
                         text=True).stdout
    return set(out.split())


def subjects(bare, ref):
    return subprocess.run([str(GIT), "log", "--format=%s", ref], cwd=str(bare), capture_output=True,
                          text=True).stdout.split("\n")


class FakeApi:
    def __init__(self, canWrite=False):
        self.calls, self.forked, self.openPulls, self.canWrite = [], False, [], canWrite
        self.forkChecks = 0

    def currentUser(self):
        return "me"

    def request(self, method, path, body=None, params=None, **k):
        self.calls.append((method, path, body))
        if path == "/repos/owner/proj" and method == "GET":
            return {"full_name": "owner/proj", "name": "proj", "owner": {"login": "owner"}, "fork": False,
                    "default_branch": "main", "permissions": {"pull": True, "push": self.canWrite}}, {}
        if path == "/repos/me/proj" and method == "GET":
            if not self.forked:
                raise ApiError("Not Found", 404)
            self.forkChecks += 1
            if self.forkChecks == 1:  # GitHub is still making it
                raise ApiError("Not Found", 404)
            return {"full_name": "me/proj", "name": "proj", "owner": {"login": "me"}, "fork": True,
                    "default_branch": "main", "parent": {"full_name": "owner/proj", "default_branch": "main"},
                    "permissions": {"push": True}}, {}
        if path == "/repos/owner/proj/forks" and method == "POST":
            self.forked = True
            return {"owner": {"login": "me"}, "name": "proj", "full_name": "me/proj"}, {}
        if path == "/repos/owner/proj/pulls" and method == "POST":
            return {"number": 5, "head": body["head"]}, {}
        if path.endswith("/merge-upstream"):
            if body["branch"] == "conflict":
                raise ApiError("conflict", 409)
            if body["branch"] == "even":
                return {"message": "This branch is not behind the upstream owner:main.", "merge_type": "none"}, {}
            return {"message": "Successfully fetched and fast-forwarded from upstream owner:main.",
                    "merge_type": "fast-forward"}, {}
        raise ApiError("Not Found", 404)

    def getAll(self, path, params=None, limit=500):
        self.calls.append(("GETALL", path, params))
        if path == "/repos/owner/proj/pulls":
            return [p for p in self.openPulls if p["head"] == (params or {}).get("head")]
        return []


root = makeRepos()
local, remote = root / "local", root / "remote.git"
fork = root / "fork.git"
git(root, "clone", "-q", "--bare", "remote.git", "fork.git")  # what GitHub's fork would be
for repo in (local,):
    git(repo, "remote", "set-url", "origin", "https://github.com/owner/proj.git")
    git(repo, "config", f"url.{remote.as_posix()}.insteadOf", "https://github.com/owner/proj.git")
    git(repo, "config", f"url.{fork.as_posix()}.insteadOf", "https://github.com/me/proj.git")

# 1. someone else's repository, no fork yet
api = FakeApi()
p = contrib.plan(api, GIT, local)
check(p.upstream == ("owner", "proj") and p.needsFork and p.viaFork and p.remote == "fork" and p.base == "main",
      "no write access and no fork: the fork will be made")

# 2. send: fork made (waited for), branch made from the title, sent to the fork, pull request to the original
(local / "a.txt").write_text("a fixed\n", encoding="utf-8")
branch = contrib.suggestBranch(GIT, local, p, "Fix typo in a.txt!")
check(branch == "fix-typo-in-a-txt", f"branch name from the title: {branch}")
pull = contrib.send(api, GIT, local, p, branch, "Fix typo in a.txt", "Fix typo in a.txt", "Because.",
                    token=None)
check(pull["number"] == 5 and pull["head"] == "me:fix-typo-in-a-txt", "pull request from me:branch")
posted = [c for c in api.calls if c[0] == "POST" and c[1] == "/repos/owner/proj/pulls"][0][2]
check(posted["base"] == "main" and posted["body"] == "Because." and posted["title"] == "Fix typo in a.txt",
      "pull request goes to the original's main branch")
check(api.forked and api.forkChecks >= 2, "the fork was made and the program waited until it was ready")
check("fix-typo-in-a-txt" in branches(fork) and "fix-typo-in-a-txt" not in branches(remote),
      "the branch went to the fork, not to the original")
check(gc.currentBranch(GIT, local) == "fix-typo-in-a-txt" and gc.remotes(GIT, local)["fork"] ==
      "https://github.com/me/proj.git", "local is on the new branch with a fork remote")
check(gc.getStatus(GIT, local).hasUpstream and gc.trackingRemote(GIT, local, "fix-typo-in-a-txt") == "fork",
      "the branch follows the fork")

# 3. later changes with the normal Send changes go to the fork branch (the same pull request)
(local / "b.txt").write_text("more\n", encoding="utf-8")
result = gc.sendChanges(GIT, local, "Also add b")
check("sent" in result and "Also add b" in subjects(fork, "fix-typo-in-a-txt"), f"later send updates the fork: {result}")
check("Also add b" not in subjects(remote, "main"), "the original is never written to")

# 4. sending again while the pull request is open adds to it instead of making a second one
api.openPulls = [{"number": 5, "head": "me:fix-typo-in-a-txt"}]
p2 = contrib.plan(api, GIT, local)
check(not p2.needsFork and p2.target == ("me", "proj"), "the existing fork is found")
(local / "c.txt").write_text("c\n", encoding="utf-8")
again = contrib.send(api, GIT, local, p2, "fix-typo-in-a-txt", "Add c", "Add c")
check(again.get("alreadyOpen") and again["number"] == 5, "commits added to the open pull request")

# 5. an existing branch name with uncommitted changes is refused (nothing lost)
git(local, "switch", "-q", "main")
(local / "d.txt").write_text("d\n", encoding="utf-8")
try:
    contrib.send(api, GIT, local, p2, "fix-typo-in-a-txt", "D", "D")
    raise AssertionError("existing branch should be refused")
except gc.GitError as error:
    check("already exists" in str(error) and (local / "d.txt").exists(), "existing branch name refused, file kept")
check(contrib.suggestBranch(GIT, local, p2, "Fix typo in a.txt") == "fix-typo-in-a-txt-2", "a free name is chosen")
(local / "d.txt").unlink()

# 6. a clone of your own fork: the pull request goes to the fork's parent through origin
mine = root / "mine"
git(root, "clone", "-q", "fork.git", "mine")
git(mine, "remote", "set-url", "origin", "https://github.com/me/proj.git")
p3 = contrib.plan(api, GIT, mine)
check(p3.upstream == ("owner", "proj") and p3.target == ("me", "proj") and p3.remote == "origin" and p3.viaFork,
      "own fork: send to origin, pull request to the original")

# 7. write access: the branch goes to the repository itself, pull request inside it
writer = FakeApi(canWrite=True)
p4 = contrib.plan(writer, GIT, local)
check(not p4.viaFork and p4.remote == "origin" and p4.target == ("owner", "proj"), "with write access no fork is used")
git(local, "switch", "-q", "main")
(local / "e.txt").write_text("e\n", encoding="utf-8")
pull = contrib.send(writer, GIT, local, p4, "add-e", "Add e", "Add e")
check(pull["head"] == "add-e" and "add-e" in branches(remote), "branch in the same repository, head without owner")

# 8. updating a fork on GitHub
check("now has" in contrib.syncFork(api, "me", "proj", "main"), "fork updated")
check("already up to date" in contrib.syncFork(api, "me", "proj", "even"), "fork already up to date")
try:
    contrib.syncFork(api, "me", "proj", "conflict")
    raise AssertionError("conflict should be explained")
except ApiError as error:
    check("separate branches" in str(error), "a fork branch with its own commits is explained")

# 9. bringing the original's new commits to this computer: fast-forward only
other = root / "other"
(other / "new.txt").write_text("new\n", encoding="utf-8")
gc.sendChanges(GIT, other, "Upstream news")  # the original moves on
git(mine, "config", f"url.{remote.as_posix()}.insteadOf", "https://github.com/owner/proj.git")
gc.setRemote(GIT, mine, "upstream", "https://github.com/owner/proj.git")
check(gc.getFromRemote(GIT, mine, "upstream", "main") >= 1 and (mine / "new.txt").exists(),
      "the original's new commits reach the clone of the fork")
check(gc.getFromRemote(GIT, mine, "upstream", "main") == 0, "nothing new the second time")
try:
    gc.setRemote(GIT, mine, "x", "https://example.com/x.git")
    raise AssertionError("non-GitHub remote")
except gc.GitError:
    print("ok: only github.com remotes")
print("CONTRIBUTE TESTS PASSED")
sys.exit(0)
