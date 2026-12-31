# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Which branches are merged and can go, on GitHub and on this computer (2.15.0). No wx imports.

"Merged" is more than what git branch --merged says. A pull request merged with Squash or Rebase makes new commits,
so git finds the branch's own commits nowhere in main and warns that they would be lost. GitHub knows better: the
branch is merged when a merged pull request into the default branch ends at exactly the commit the branch is at.

A branch is never offered when it is the default branch, the branch you are on, protected, part of an open pull
request, or when it has any commit that is not in the default branch or in its merged pull request.
"""

from urllib.parse import quote

from . import gitcli
from .gitcli import GitError, authEnv, runGit
from .githubApi import ApiError

# why a branch is not offered
PROTECTED, OPEN_PULL, CURRENT, OTHER_FOLDER = "protected", "openPull", "current", "otherFolder"
NEW_COMMITS, OTHER_BASE, NOT_MERGED = "newCommits", "otherBase", "notMerged"


def _repo(owner, repo):
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


class Pulls:
    """The pull requests made from the branches of one repository (also those a fork sent to its original)."""

    def __init__(self, api, owner, repo, default, parent=None, everything=True):
        """parent: (owner, repo, default branch) of the original repository of a fork, or None.
        everything: False asks GitHub only about the branch that is looked at (for one branch)."""
        self.api, self.owner, self.repo, self.default, self.parent = api, owner, repo, default, parent
        self._asked = {}
        self.openHeads, self.openBases, self._closed = {}, {}, {}
        if not everything:
            return
        for pull in api.getAll(f"{_repo(owner, repo)}/pulls", params={"state": "open"}, limit=1000):
            if self._mine(pull):
                self.openHeads[pull["head"]["ref"]] = pull["number"]
            self.openBases[pull["base"]["ref"]] = pull["number"]
        for pull in api.getAll(f"{_repo(owner, repo)}/pulls", params={"state": "closed", "sort": "updated",
                                                                      "direction": "desc"}, limit=300):
            if self._mine(pull):
                self._closed.setdefault(pull["head"]["ref"], []).append(pull)

    def _mine(self, pull):
        """The pull request comes from a branch of this repository, not from a branch of that name in a fork."""
        home = ((pull.get("head") or {}).get("repo") or {}).get("full_name") or ""
        return home.lower() == f"{self.owner}/{self.repo}".lower()

    def _of(self, branch):
        """Every pull request from this branch: [(pull, the default branch of the repository it went to)]."""
        if branch not in self._asked:
            found = [(p, self.default) for p in self._closed.get(branch, [])]
            params = {"state": "all", "head": f"{self.owner}:{branch}"}
            if not found:       # an older one than the newest 300
                found = [(p, self.default) for p in self.api.getAll(f"{_repo(self.owner, self.repo)}/pulls",
                                                                    params=dict(params), limit=100) if self._mine(p)]
            if self.parent:
                owner, repo, default = self.parent
                found += [(p, default) for p in self.api.getAll(f"{_repo(owner, repo)}/pulls", params=dict(params),
                                                                limit=100) if self._mine(p)]
            self._asked[branch] = found
        return self._asked[branch]

    def openNumber(self, branch):
        """The open pull request that needs this branch, or None."""
        for table in (self.openHeads, self.openBases):
            if branch in table:
                return table[branch]
        return next((p["number"] for p, _default in self._of(branch) if p.get("state") == "open"), None)

    def merged(self, branch, sha, contains=None):
        """(number, None) when the branch at commit sha went into the default branch with a merged pull request;
        (number, reason) when a pull request was merged but the branch is not finished; (None, None) otherwise.
        contains(sha, end): is the commit part of what ends at commit end? (asked for a branch on this computer)."""
        almost = (None, None)
        for pull, default in self._of(branch):
            if not pull.get("merged_at"):
                continue
            end = (pull.get("head") or {}).get("sha")
            same = bool(end) and (end == sha or bool(contains and contains(sha, end)))
            if same and pull["base"]["ref"] == default:
                return pull["number"], None
            if almost[0] is None:
                almost = (pull["number"], OTHER_BASE if same else NEW_COMMITS)
        return almost


def onGitHub(api, owner, repo, default, pulls, progress=None):
    """Look at every branch on GitHub. Returns (merged, kept): dicts with name, sha, pull and reason or empty."""
    merged, kept = [], []
    branches = [b for b in api.getAll(f"{_repo(owner, repo)}/branches", limit=1000) if b.get("name") != default]
    for index, branch in enumerate(branches):
        name, sha = branch["name"], (branch.get("commit") or {}).get("sha", "")
        if progress:
            progress(index, len(branches))
        if branch.get("protected"):
            kept.append({"name": name, "reason": PROTECTED, "pull": None})
            continue
        number = pulls.openNumber(name)
        if number:
            kept.append({"name": name, "reason": OPEN_PULL, "pull": number})
            continue
        number, reason = pulls.merged(name, sha)
        if number and not reason:
            merged.append({"name": name, "sha": sha, "pull": number, "empty": False})
            continue
        data, _headers = api.request("GET", f"{_repo(owner, repo)}/compare/{quote(default, safe='')}..."
                                            f"{quote(name, safe='')}", params={"per_page": 1})
        if (data or {}).get("ahead_by") == 0:
            # every commit is in the default branch; at the very same commit it may be a branch made just now
            merged.append({"name": name, "sha": sha, "pull": number,
                           "empty": not number and data.get("behind_by") == 0})
        else:
            kept.append({"name": name, "reason": reason or NOT_MERGED, "pull": number})
    return merged, kept


def contains(git, path, whole, part):
    """Are all commits of part also in whole? False too when one of them is not on this computer."""
    return _isAncestor(git, path, part, whole)


def _isAncestor(git, path, old, new):
    try:
        runGit(git, ["merge-base", "--is-ancestor", old, new], path)
        return True
    except GitError:
        return False        # not contained, or the commit is not on this computer


def _commit(git, path, ref):
    try:
        return runGit(git, ["rev-parse", "--verify", "--quiet", ref + "^{commit}"], path).strip()
    except GitError:
        return ""


def onComputer(git, path, default, remote="origin", pulls=None):
    """The same for the branches of the repository folder on this computer."""
    merged, kept = [], []
    current = gitcli.currentBranch(git, path)
    mains = [m for m in (_commit(git, path, ref) for ref in (
        f"refs/remotes/{remote}/{default}", f"refs/remotes/upstream/{default}", f"refs/heads/{default}")) if m]
    output = runGit(git, ["for-each-ref", "--format=%(objectname)%09%(worktreepath)%09%(refname)", "refs/heads"], path)
    for line in output.splitlines():
        sha, folder, name = line.split("\t", 2)
        name = name[len("refs/heads/"):]
        if name == default:
            continue
        if name == current:
            kept.append({"name": name, "reason": CURRENT, "pull": None})
            continue
        if folder:
            kept.append({"name": name, "reason": OTHER_FOLDER, "pull": None})
            continue
        number = pulls.openNumber(name) if pulls else None
        if number:
            kept.append({"name": name, "reason": OPEN_PULL, "pull": number})
            continue
        number, reason = pulls.merged(name, sha, lambda a, b: _isAncestor(git, path, a, b)) if pulls else (None, None)
        if (number and not reason) or any(_isAncestor(git, path, sha, main) for main in mains):
            merged.append({"name": name, "sha": sha, "pull": number, "empty": not number and sha in mains})
        else:
            kept.append({"name": name, "reason": reason or NOT_MERGED, "pull": number})
    return merged, kept


def find(api=None, slug=None, info=None, git=None, path=None, token=None, progress=None):
    """Everything together, one row per branch name.

    Returns {default, rows, kept, mayDelete}. A row: name, github (commit or ""), local (commit or ""), pull, empty.
    kept: name, reason, pull, where ("github", "local"), without the default branch.
    """
    info = info or {}
    default = info.get("default_branch") or (localDefault(git, path) if path else "main")
    remote = "origin"
    pulls = None
    parts, kept = {}, []
    if api and slug:
        slug = _nowCalled(slug, info)
        pulls = Pulls(api, slug[0], slug[1], default, _original(info))
    mayDelete = bool((info.get("permissions") or {}).get("push"))
    if pulls and mayDelete:
        merged, others = onGitHub(api, slug[0], slug[1], default, pulls, progress)
        parts["github"] = merged
        kept += [dict(k, where="github") for k in others]
    if path and git:
        if slug:
            try:    # branches deleted on GitHub go from the list, and the default branch is the newest one
                runGit(git, ["fetch", "--prune", remote], path, extraEnv=authEnv(token), timeout=300)
            except GitError:
                pass        # offline or another address: what is known on this computer is used
        merged, others = onComputer(git, path, default, remote, pulls)
        parts["local"] = merged
        kept += [dict(k, where="local") for k in others]
    rows = {}
    for where, merged in parts.items():
        for branch in merged:
            row = rows.setdefault(branch["name"], {"name": branch["name"], "github": "", "local": "", "pull": None,
                                                   "empty": True})
            row[where] = branch["sha"]
            row["pull"] = row["pull"] or branch["pull"]
            row["empty"] = row["empty"] and branch["empty"]
    return {"default": default, "rows": sorted(rows.values(), key=lambda r: r["name"].lower()),
            "kept": sorted(kept, key=lambda k: k["name"].lower()), "mayDelete": mayDelete}


def _nowCalled(slug, info):
    """The repository's name today: after a rename the address on this computer still has the old one."""
    parts = str(info.get("full_name") or "").split("/", 1)
    return tuple(parts) if len(parts) == 2 else tuple(slug)


def _original(info):
    original = info.get("parent") if info.get("fork") else None
    return (original["owner"]["login"], original["name"], original.get("default_branch", "main")) if original else None


def localDefault(git, path):
    """The default branch as this computer knows it (without GitHub)."""
    try:
        return runGit(git, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], path).strip().split("/", 1)[1]
    except (GitError, IndexError):
        names = [n for n, _current in gitcli.listBranches(git, path)]
        return "main" if "main" in names or "master" not in names else "master"


def delete(rows, default, api=None, slug=None, git=None, path=None):
    """Delete the branches of these rows. Each is looked at once more: when it moved since the list was made, it
    stays. Returns (deleted, failed): deleted rows as (name, commit), failed as (name, error text or "" = moved)."""
    deleted, failed = [], []
    for row in rows:
        name, done, commit = row["name"], False, row["github"] or row["local"]
        if name == default:
            failed.append((name, "The default branch cannot be deleted."))
            continue
        try:
            if row["github"]:
                done = _deleteOnGitHub(api, slug, name, row["github"])
                if not done:
                    failed.append((name, ""))
                    continue
                if path and git:
                    _forget(git, path, name)
            if row["local"]:
                if _commit(git, path, f"refs/heads/{name}") != row["local"] or \
                        name == gitcli.currentBranch(git, path):
                    failed.append((name, ""))
                    continue
                runGit(git, ["branch", "-D", name], path)
                done = True
        except (ApiError, GitError) as error:
            failed.append((name, str(error)))
            continue
        if done:
            deleted.append((name, commit))
    return deleted, failed


def _deleteOnGitHub(api, slug, name, sha):
    base = _repo(*slug)
    try:
        data, _headers = api.request("GET", f"{base}/git/ref/heads/{quote(name, safe='/')}")
    except ApiError as error:
        if error.status == 404:
            return True         # somebody deleted it meanwhile
        raise
    if ((data or {}).get("object") or {}).get("sha") != sha:
        return False
    api.request("DELETE", f"{base}/git/refs/heads/{quote(name, safe='/')}")
    return True


def _forget(git, path, name, remote="origin"):
    """origin/<name> goes from the list on this computer too (git learns it only at the next fetch)."""
    try:
        runGit(git, ["update-ref", "-d", f"refs/remotes/{remote}/{name}"], path)
    except GitError:
        pass


def mergedPull(api, slug, info, name, sha):
    """The number of the merged pull request that holds this branch as it is now, or None."""
    info = info or {}
    slug = _nowCalled(slug, info)
    pulls = Pulls(api, slug[0], slug[1], info.get("default_branch", "main"), _original(info), everything=False)
    number, reason = pulls.merged(name, sha)
    return number if not reason else None
