"""Which branches count as merged, on GitHub and on this computer, and that only those are deleted.

GitHub is played by a small object with pull requests, branches and comparisons; the folder is a real git
repository. Nothing goes to GitHub.
Run: python tests/test_merged_branches.py
"""
import re
import sys
from urllib.parse import unquote

from helpers import GIT, check, git, makeRepos

from ghx import branchui, gitcli
from ghx import mergedbranches as mb
from ghx.githubApi import ApiError

base = makeRepos()
local = base / "local"


def commit(name, text):
    (local / name).write_text(text, encoding="utf-8")
    git(local, "add", name)
    git(local, "commit", "-qm", f"change {name}")


def sha(ref):
    return gitcli.runGit(GIT, ["rev-parse", ref], local).strip()


def branch(name, file=None, text="x"):
    git(local, "switch", "-q", "-c", name, "main")
    if file:
        commit(file, text)
    git(local, "push", "-q", "origin", name)
    git(local, "switch", "-q", "main")


# with a merge commit, squashed, squashed and then changed again, not merged, merged elsewhere, just made
branch("with-merge", "m.txt")
branch("squashed/one", "s.txt", "one")
branch("squashed-then-more", "t.txt", "one")
branch("not-merged", "n.txt")
branch("into-dev", "d.txt")
branch("open-pull", "o.txt")
branch("protected", "p.txt")
branch("release-base", "r.txt")
branch("only-here", "h.txt")
git(local, "push", "-q", "origin", "--delete", "only-here")
git(local, "merge", "-q", "--no-ff", "--no-edit", "with-merge")
for name in ("squashed/one", "squashed-then-more", "only-here"):
    git(local, "merge", "-q", "--squash", name)
    git(local, "commit", "-qm", f"{name} (#1)")
mergedAt = {n: sha(n) for n in ("squashed/one", "squashed-then-more", "only-here", "into-dev", "with-merge")}
git(local, "switch", "-q", "squashed-then-more")
commit("t.txt", "two")
git(local, "push", "-q", "origin", "squashed-then-more")
git(local, "switch", "-q", "main")
git(local, "push", "-q", "origin", "main")
branch("just-made")
git(local, "branch", "-D", "with-merge")            # only on GitHub now
git(local, "switch", "-q", "-c", "working-on-it")   # the branch the user is on: merged, but in use


def pull(number, head, end, target="main", merged=True, state="closed", home="o/r"):
    return {"number": number, "state": state, "merged_at": "2026" if merged else None,
            "head": {"ref": head, "sha": end, "repo": {"full_name": home}}, "base": {"ref": target}}


PULLS = [pull(1, "squashed/one", mergedAt["squashed/one"]), pull(2, "squashed-then-more", mergedAt["squashed-then-more"]),
         pull(3, "only-here", mergedAt["only-here"]), pull(4, "into-dev", mergedAt["into-dev"], target="dev"),
         pull(5, "open-pull", sha("open-pull"), merged=False, state="open"),
         pull(6, "other", "1" * 40, target="release-base", merged=False, state="open"),
         pull(7, "not-merged", sha("not-merged"), merged=False),                    # closed without merging
         pull(8, "not-merged", sha("not-merged"), home="stranger/r")]               # a fork's branch of that name


class GitHub:
    """The branches are those of the bare repository beside the folder."""

    def __init__(self):
        self.deleted, self.remote = [], base / "remote.git"

    def _git(self, *args):
        return gitcli.runGit(GIT, list(args), self.remote).strip()

    def getAll(self, path, params=None, limit=500):
        params = params or {}
        if path == "/repos/o/r/branches":
            lines = self._git("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads").splitlines()
            return [{"name": l.split(" refs/heads/")[1], "commit": {"sha": l.split()[0]},
                     "protected": l.endswith("/protected")} for l in lines]
        if path == "/repos/o/r/pulls":
            head = params.get("head", "o:").split(":", 1)[1]
            return [p for p in PULLS if params["state"] in ("all", p["state"]) and (not head or p["head"]["ref"] == head)]
        raise AssertionError(path)

    def request(self, method, path, body=None, params=None):
        match = re.fullmatch(r"/repos/o/r/compare/(.+?)\.\.\.(.+)", path)
        if match:
            behind, ahead = self._git("rev-list", "--left-right", "--count",
                                      f"{unquote(match[1])}...{unquote(match[2])}").split()
            return {"ahead_by": int(ahead), "behind_by": int(behind)}, {}
        name = unquote(path.split("/heads/", 1)[1])
        try:
            commitId = self._git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}")
        except gitcli.GitError:
            raise ApiError("Not found", 404) from None
        if method == "GET":
            return {"object": {"sha": commitId}}, {}
        assert method == "DELETE", method
        self._git("update-ref", "-d", f"refs/heads/{name}")
        self.deleted.append(name)
        return None, {}


api = GitHub()
info = {"full_name": "o/r", "default_branch": "main", "permissions": {"push": True}}
state = mb.find(api, ("o", "old-name"), info, GIT, str(local))
rows = {r["name"]: r for r in state["rows"]}
kept = {(k["name"], k["where"]): k["reason"] for k in state["kept"]}
check(set(rows) == {"with-merge", "squashed/one", "only-here", "just-made"}, f"the merged branches: {sorted(rows)}")
check(rows["squashed/one"]["github"] and rows["squashed/one"]["local"] and rows["squashed/one"]["pull"] == 1,
      "a squashed branch is merged, in both places, by its pull request")
check(rows["with-merge"]["github"] and not rows["with-merge"]["local"], "merged with a merge commit, only on GitHub")
check(rows["only-here"]["local"] and not rows["only-here"]["github"], "deleted on GitHub before, still here")
check(rows["just-made"]["empty"] and not rows["squashed/one"]["empty"], "a branch made just now is marked")
check("main" not in rows and not any(n == "main" for n, _w in kept), "the default branch is never in the list")
check(kept[("squashed-then-more", "github")] == mb.NEW_COMMITS and kept[("squashed-then-more", "local")] ==
      mb.NEW_COMMITS, "commits made after the merge: it stays")
check(kept[("not-merged", "github")] == mb.NOT_MERGED, "closed without merging, and a fork's branch of that name: it stays")
check(kept[("into-dev", "github")] == mb.OTHER_BASE, "merged into another branch: it stays")
check(kept[("open-pull", "github")] == mb.OPEN_PULL and kept[("release-base", "github")] == mb.OPEN_PULL,
      "an open pull request comes from it or goes into it: it stays")
check(kept[("protected", "github")] == mb.PROTECTED, "a protected branch stays")
check(kept[("working-on-it", "local")] == mb.CURRENT, "the branch you are on stays")
for entry in state["kept"]:
    check(entry["name"] in branchui.keptText(entry, "main"), branchui.keptText(entry, "main"))
for row in state["rows"]:
    check(row["name"] in branchui.rowText(row, "main"), branchui.rowText(row, "main"))

# a branch that moved after the list was made stays
other = base / "other"
git(other, "fetch", "-q")
git(other, "switch", "-q", "-c", "with-merge", "origin/with-merge")
(other / "late.txt").write_text("late", encoding="utf-8")
git(other, "add", ".")
git(other, "commit", "-qm", "late")
git(other, "push", "-q", "origin", "with-merge")
deleted, failed = mb.delete(state["rows"], "main", api, ("o", "r"), GIT, str(local))
check(sorted(n for n, _c in deleted) == ["just-made", "only-here", "squashed/one"], f"deleted: {deleted}")
check(failed == [("with-merge", "")], f"a branch with new commits meanwhile is not deleted: {failed}")
check(sorted(api.deleted) == ["just-made", "squashed/one"], "on GitHub only what was there")
left = [n for n, _c in gitcli.listBranches(GIT, local)]
check("squashed/one" not in left and "only-here" not in left and "not-merged" in left and "main" in left,
      f"on this computer the rest is still there: {left}")
check("origin/squashed/one" not in gitcli.listRemoteBranches(GIT, local), "it is gone from the remote branches here too")
deleted, failed = mb.delete([{"name": "main", "github": sha("main"), "local": sha("main")}], "main", api, ("o", "r"),
                            GIT, str(local))
check(not deleted and failed and "main" not in api.deleted, "the default branch is refused, whatever the list says")

# without the right to write on GitHub, and without GitHub at all, only this computer is looked at
state = mb.find(api, ("o", "r"), dict(info, permissions={"push": False}), GIT, str(local))
check(not any(r["github"] for r in state["rows"]) and not state["mayDelete"], "no right to write: nothing of GitHub offered")
state = mb.find(None, None, {}, GIT, str(local))
check(not any(r["github"] for r in state["rows"]) and "not-merged" not in [r["name"] for r in state["rows"]],
      "without GitHub: only what git itself knows to be merged")
check(mb.mergedPull(api, ("o", "r"), info, "squashed-then-more", mergedAt["squashed-then-more"]) == 2 and
      mb.mergedPull(api, ("o", "r"), info, "squashed-then-more", sha("squashed-then-more")) is None,
      "one branch: merged only at the commit the pull request ended at")

# a fork: its branch went into the original with a pull request
PULLS[:] = []


class Fork(GitHub):
    def getAll(self, path, params=None, limit=500):
        if path == "/repos/up/r/pulls":
            return [pull(9, "not-merged", sha("not-merged"))] if params["head"] == "o:not-merged" else []
        return super().getAll(path, params, limit)


state = mb.find(Fork(), ("o", "r"), dict(info, fork=True, parent={"owner": {"login": "up"}, "name": "r",
                                                                  "default_branch": "main"}), GIT, str(local))
row = next(r for r in state["rows"] if r["name"] == "not-merged")
check(row["pull"] == 9 and row["github"], "a fork's branch merged into the original repository")
print("ALL MERGED-BRANCH TESTS RAN")
sys.exit(0)
