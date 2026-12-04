# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Contributing to someone else's repository: forks, pull requests from a fork, keeping a fork up to date.

The usual GitHub way, done in one step for the user:
1. the changes go to a branch of your fork (made when you have none; you may not write to the original);
2. a pull request asks the original repository's owner to take them.
When you may write to the repository yourself, the branch goes there and the pull request stays inside it.
No wx imports.
"""

import re
import time
from datetime import datetime
from urllib.parse import quote

from . import gitcli
from . import githubData as data
from . import repos as repoApi
from .githubApi import ApiError

FORK_REMOTE = "fork"
UPSTREAM_REMOTE = "upstream"


class Plan:
    """Where a contribution from a local repository goes.

    upstream: (owner, repo) that receives the pull request; base: its branch.
    target: (owner, repo) the branch is sent to (your fork, or upstream itself when you may write there).
    remote: the git remote name for target. needsFork: the fork must be made first.
    """

    def __init__(self, upstream, base, target, remote, needsFork, me):
        self.upstream, self.base, self.target, self.remote, self.needsFork, self.me = \
            upstream, base, target, remote, needsFork, me

    @property
    def viaFork(self):
        return self.target != self.upstream


def _canWrite(info):
    permissions = info.get("permissions") or {}
    return bool(permissions.get("push") or permissions.get("maintain") or permissions.get("admin"))


def findMyFork(api, owner, repo, me):
    """Your fork of owner/repo (its repository data), or None."""
    try:
        info = repoApi.getRepository(api, me, repo)
        if info and info.get("fork") and (info.get("parent") or {}).get("full_name", "").lower() == \
                f"{owner}/{repo}".lower():
            return info
    except ApiError as error:
        if error.status != 404:
            raise
    try:  # a fork with another name
        for fork in api.getAll(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/forks", limit=1000):
            if (fork.get("owner") or {}).get("login", "").lower() == me.lower():
                return fork
    except ApiError:
        pass
    return None


def ensureFork(api, owner, repo, me, waitSeconds=90, sleep=time.sleep):
    """Your fork of owner/repo; it is made when you have none. GitHub makes forks in the background,
    so this waits until the fork can be used."""
    found = findMyFork(api, owner, repo, me)
    if found:
        return found
    made = repoApi.fork(api, owner, repo) or {}
    forkOwner = (made.get("owner") or {}).get("login") or me
    forkName = made.get("name") or repo
    waited = 0
    while True:
        try:
            info = repoApi.getRepository(api, forkOwner, forkName)
            if info and info.get("default_branch"):
                return info
        except ApiError as error:
            if error.status != 404:
                raise
        if waited >= waitSeconds:
            raise ApiError("GitHub is still making your fork. Try again in a minute.")
        sleep(3)
        waited += 3


def plan(api, gitExe, path):
    """Work out where the changes of a local repository go. Contacts GitHub, so run it in the background."""
    origin = gitcli.remoteRepo(gitExe, path)
    if not origin:
        raise ApiError("This repository is not on GitHub yet. Use Publish to GitHub first.")
    me = api.currentUser()
    info = repoApi.getRepository(api, *origin)
    parent = info.get("parent") or {}
    if info.get("fork") and parent and info["owner"]["login"].lower() == me.lower():
        # a clone of your own fork: the pull request goes to the original
        upstream = tuple(parent["full_name"].split("/", 1))
        return Plan(upstream, parent.get("default_branch", "main"), origin, "origin", False, me)
    base = info.get("default_branch", "main")
    if _canWrite(info):
        return Plan(origin, base, origin, "origin", False, me)
    fork = findMyFork(api, *origin, me)
    if fork:
        return Plan(origin, base, (fork["owner"]["login"], fork["name"]), FORK_REMOTE, False, me)
    return Plan(origin, base, (me, origin[1]), FORK_REMOTE, True, me)


def suggestBranch(gitExe, path, plan_, title=""):
    """A branch name for the contribution: the current branch when it is already a separate branch,
    otherwise a new one made from the title (for example fix-typo-in-readme)."""
    current = gitcli.currentBranch(gitExe, path)
    if current and current != plan_.base and current not in ("main", "master"):
        return current
    words = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:40].strip("-")
    name = words or "patch-" + datetime.now().strftime("%Y%m%d-%H%M")
    candidate, n = name, 2
    while gitcli.branchExists(gitExe, path, candidate):
        candidate, n = f"{name}-{n}", n + 1
    return candidate


def send(api, gitExe, path, plan_, branch, commitMessage, title, body="", draft=False, token=None, paths=None):
    """Commit (when there are changes), put the work on its own branch, send it, and open the pull request.

    Returns the pull request data. The current branch afterwards is `branch`, so later Send changes
    to GitHub add commits to the same pull request.
    """
    status = gitcli.getStatus(gitExe, path)
    if status.error:
        raise gitcli.GitError(status.error)
    if not status.branch:
        raise gitcli.GitError("You are not on a branch (detached HEAD). Switch to a branch first.")
    target = plan_.target
    if plan_.needsFork:
        fork = ensureFork(api, *plan_.upstream, plan_.me)
        target = (fork["owner"]["login"], fork["name"])
        plan_.target, plan_.needsFork = target, False
    if plan_.viaFork:
        gitcli.setRemote(gitExe, path, plan_.remote, f"https://github.com/{target[0]}/{target[1]}.git")
    if branch != status.branch:
        if gitcli.branchExists(gitExe, path, branch):
            if status.hasChanges:
                raise gitcli.GitError(f"A branch named {branch} already exists. Choose another name.")
            gitcli.switchBranch(gitExe, path, branch)
        else:
            gitcli.createBranch(gitExe, path, branch)  # takes uncommitted changes and local commits along
    if status.hasChanges:
        gitcli.addAndCommit(gitExe, path, commitMessage, paths=paths)
    gitcli.pushBranchTo(gitExe, path, plan_.remote, branch, token)
    head = f"{target[0]}:{branch}" if plan_.viaFork else branch
    existing = openPullFor(api, *plan_.upstream, head)
    if existing:
        existing["alreadyOpen"] = True
        return existing
    return data.createPull(api, *plan_.upstream, title, head, plan_.base, body, draft=draft)


def commitsAhead(api, plan_, branch):
    """How many commits the branch of your fork has that the original's base branch has not (GitHub's compare),
    or None when it cannot be told."""
    if not plan_.viaFork or plan_.needsFork:
        return None
    up = plan_.upstream
    head = f"{plan_.target[0]}:{branch}"
    try:
        result, _ = api.request("GET", f"/repos/{quote(up[0], safe='')}/{quote(up[1], safe='')}/compare/"
                                       f"{quote(plan_.base, safe='')}...{quote(head, safe=':')}")
    except ApiError:
        return None
    return (result or {}).get("ahead_by")


def openPullFor(api, owner, repo, head):
    """An open pull request from head (owner:branch or branch) in owner/repo, or None."""
    if ":" not in head:
        head = f"{owner}:{head}"
    try:
        pulls = api.getAll(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pulls",
                           params={"state": "open", "head": head}, limit=10)
    except ApiError:
        return None
    return pulls[0] if pulls else None


def syncFork(api, owner, repo, branch):
    """Bring the original repository's new commits into a branch of your fork on GitHub. Returns a message."""
    try:
        result, _ = api.request("POST", f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/merge-upstream",
                                body={"branch": branch})
    except ApiError as error:
        if error.status == 409:
            raise ApiError(f"The branch {branch} of your fork has its own commits that differ from the original, "
                           "so GitHub cannot update it by itself. Keep your work on separate branches.", 409) from None
        if error.status == 422:
            raise ApiError("GitHub could not update this fork from the original repository.", 422) from None
        raise
    message = (result or {}).get("message", "")
    if (result or {}).get("merge_type") == "none" or "up to date" in message.lower() or "even" in message.lower():
        return "Your fork is already up to date with the original."
    return "Your fork now has the original repository's new commits."


def pullFromFork(api, upstreamOwner, upstreamRepo, forkOwner, branch, base, title, body="", draft=False):
    """A pull request from a branch of a fork (on GitHub only, no local repository needed)."""
    return data.createPull(api, upstreamOwner, upstreamRepo, title, f"{forkOwner}:{branch}", base, body, draft=draft)
