"""GitHub Desktop options for local repositories (localgit.py) with real git and temporary repositories:
discard (to a stand-in Recycle Bin), ignore, stash, switching with changes, undo and amend the last commit,
merge with conflicts (mine, theirs, mark fixed, finish, cancel), revert, cherry-pick, tags, branch rename and
delete, a pull request checked out, and the fork pull request offer helpers.

Run: python tests/test_localwork.py
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from helpers import GIT, check, git, makeRepos

from ghx import contribute as contrib
from ghx import gitcli as gc
from ghx import localgit as lg

root = makeRepos()
local, remote = root / "local", root / "remote.git"
bin_ = Path(tempfile.mkdtemp(prefix="gdx-bin-"))


def recycle(rootPath, relative):  # stand-in for the Recycle Bin
    source = Path(rootPath) / relative
    target = bin_ / relative.replace("/", "_")
    shutil.move(str(source), str(target))


def write(name, text):
    p = local / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def read(name):
    return (local / name).read_text(encoding="utf-8")


def commit(message, *names):
    git(local, "add", *(names or ["-A"]))
    git(local, "commit", "-qm", message)


def changes():
    return gc.localChanges(GIT, local)


# ----- discard -----
write("a.txt", "changed\n")
write("new.txt", "brand new\n")
lg.discardChanges(GIT, local, changes(), recycle=recycle)
check(read("a.txt") == "a\n", "discard puts a changed file back as committed")
check(not (local / "new.txt").exists(), "discard removes a new file")
check((bin_ / "a.txt").read_text(encoding="utf-8") == "changed\n" and (bin_ / "new.txt").exists(),
      "discarded versions are kept in the Recycle Bin")
check(not changes(), "no changes left after discard")
git(local, "mv", "a.txt", "b.txt")
lg.discardChanges(GIT, local, changes(), recycle=recycle)
check((local / "a.txt").exists() and not (local / "b.txt").exists() and not changes(), "discard undoes a rename")

# ----- ignore -----
write("build/out.log", "x\n")
tracked = lg.ignorePath(GIT, local, "build/")
check(not tracked and "build/" in read(".gitignore"), "ignore adds the folder to .gitignore")
check([c["path"] for c in changes()] == [".gitignore"], "the ignored folder is no longer a change")
lg.ignorePath(GIT, local, "build/")
check(read(".gitignore").count("build/") == 1, "ignoring twice adds the line once")
check(lg.ignorePath(GIT, local, "a.txt"), "ignoring a committed file says it is tracked")
lg.stopTracking(GIT, local, "a.txt")
check((local / "a.txt").exists(), "stop tracking keeps the file on this computer")
commit("ignore")

# ----- undo and amend the last commit -----
write("c.txt", "c\n")
commit("add c")
check(lg.undoLastCommit(GIT, local) == "add c", "undo returns the message")
check([c["path"] for c in changes()] == ["c.txt"], "undo keeps the changes in the files")
commit("add c again")
lg.amendLastCommit(GIT, local, "add c (better message)")
check(lg.lastCommitMessage(GIT, local) == "add c (better message)", "amend changes the message")
write("c.txt", "c2\n")
lg.amendLastCommit(GIT, local, "add c v2", includeChanges=True)
check(not changes() and lg.lastCommitMessage(GIT, local) == "add c v2", "amend takes the changes in")
git(local, "push", "-q", "origin", "main")
try:
    lg.undoLastCommit(GIT, local)
    check(False, "undo of a sent commit is refused")
except gc.GitError as e:
    check("already on GitHub" in str(e), "undo of a sent commit is refused")
try:
    lg.amendLastCommit(GIT, local, "x")
    check(False, "amend of a sent commit is refused")
except gc.GitError:
    check(True, "amend of a sent commit is refused")

# ----- stash and switching with changes -----
git(local, "branch", "other")
write("c.txt", "work on main\n")
lg.switchWithChanges(GIT, local, "other", leave=True)
check(gc.currentBranch(GIT, local) == "other" and read("c.txt") == "c2\n", "leave: changes stay behind")
check(lg.stashLeftOn(GIT, local, "main") is not None, "the left changes are found for main")
left = lg.switchWithChanges(GIT, local, "main", leave=True)
check(left is not None and left["branch"] == "main", "switching back offers the left changes")
lg.restoreStash(GIT, local, left["ref"])
check(read("c.txt") == "work on main\n" and not lg.listStashes(GIT, local), "restore brings them back")
lg.switchWithChanges(GIT, local, "other", leave=False)
check(gc.currentBranch(GIT, local) == "other" and read("c.txt") == "work on main\n", "bring: changes come along")
git(local, "switch", "-q", "main")
lg.stashChanges(GIT, local, "try later")
check(not changes() and lg.listStashes(GIT, local)[0]["message"] == "try later", "stash with a note")
lg.dropStash(GIT, local, lg.listStashes(GIT, local)[0]["ref"])
check(not lg.listStashes(GIT, local), "a stash can be deleted")
try:
    lg.restoreStash(GIT, local, "stash@{0}; rm")
    check(False, "a bad stash name is refused")
except gc.GitError:
    check(True, "a bad stash name is refused")

# ----- merge with a conflict: cancel, then mine/theirs/fix and finish -----
git(local, "switch", "-q", "other")
write("c.txt", "other side\n")
write("d.txt", "other d\n")
commit("other work")
git(local, "switch", "-q", "main")
write("c.txt", "main side\n")
write("d.txt", "main d\n")
commit("main work")
try:
    lg.mergeBranch(GIT, local, "other")
    check(False, "a conflict is reported")
except lg.ConflictError as e:
    check(sorted(e.files) == ["c.txt", "d.txt"], "a conflict lists the files")
check(lg.operationInProgress(GIT, local) == "merge", "the merge waits")
check({c["status"] for c in changes()} == {"conflict"}, "conflict files show as conflict")
lg.abortOperation(GIT, local)
check(not lg.operationInProgress(GIT, local) and read("c.txt") == "main side\n", "cancel goes back")
try:
    lg.mergeBranch(GIT, local, "other")
except lg.ConflictError:
    pass
lg.useVersion(GIT, local, "c.txt", mine=True)
try:
    lg.markResolved(GIT, local, "d.txt")
    check(False, "markers block marking as fixed")
except gc.GitError as e:
    check("conflict lines" in str(e), "markers block marking as fixed")
try:
    lg.finishOperation(GIT, local)
    check(False, "finish is refused while conflicts remain")
except lg.ConflictError as e:
    check(e.files == ["d.txt"], "finish is refused while conflicts remain")
write("d.txt", "fixed by hand\n")
lg.markResolved(GIT, local, "d.txt")
check(lg.finishOperation(GIT, local) == "merge", "finish makes the merge commit")
check(read("c.txt") == "main side\n" and read("d.txt") == "fixed by hand\n" and not lg.operationInProgress(GIT, local),
      "the merge result keeps the chosen versions")
check(lg.mergeBranch(GIT, local, "other").startswith("Already up to date"), "merging again: up to date")

# ----- revert, cherry-pick, tags -----
write("e.txt", "e\n")
commit("add e")
sha = gc.commitLog(GIT, local, limit=1)[0]["sha"]
lg.revertCommit(GIT, local, sha)
check(not (local / "e.txt").exists() and gc.commitLog(GIT, local, limit=1)[0]["subject"].startswith("Revert"),
      "revert makes a commit that takes it back")
git(local, "switch", "-q", "other")
lg.cherryPick(GIT, local, sha)
check(read("e.txt") == "e\n", "cherry-pick copies the commit to the current branch")
lg.createTag(GIT, local, "v1.0", sha, "first")
check("v1.0" in gc.listTags(GIT, local), "tag created on a commit")
lg.pushTag(GIT, local, "v1.0")
check("v1.0" in subprocess.run([str(GIT), "tag"], cwd=str(remote), capture_output=True, text=True).stdout,
      "tag sent to the remote")
try:
    lg.createTag(GIT, local, "bad name", sha)
    check(False, "a bad tag name is refused")
except gc.GitError:
    check(True, "a bad tag name is refused")
lg.deleteTag(GIT, local, "v1.0")
check("v1.0" not in gc.listTags(GIT, local), "tag deleted")

# ----- branches -----
git(local, "switch", "-q", "main")
lg.renameBranch(GIT, local, "other", "renamed")
check(gc.branchExists(GIT, local, "renamed") and not gc.branchExists(GIT, local, "other"), "branch renamed")
try:
    lg.deleteBranch(GIT, local, "main")
    check(False, "the current branch cannot be deleted")
except gc.GitError:
    check(True, "the current branch cannot be deleted")
try:
    lg.deleteBranch(GIT, local, "renamed")
    check(False, "an unmerged branch asks first")
except gc.GitError as e:
    check(getattr(e, "notMerged", False), "an unmerged branch asks first")
lg.deleteBranch(GIT, local, "renamed", force=True)
check(not gc.branchExists(GIT, local, "renamed"), "branch deleted when confirmed")

# ----- update from main (origin/main merged into a branch) -----
git(local, "push", "-q", "origin", "main")
git(local, "switch", "-q", "-c", "feature", "HEAD~1")
text = lg.updateFromBranch(GIT, local, "origin", "main")
check("merged" in text and gc.commitLog(GIT, local, limit=1)[0]["sha"] ==
      gc.commitLog(GIT, local, revision="origin/main", limit=1)[0]["sha"], "update from main brings main's commits")

# ----- a pull request checked out (pull/<n>/head on a bare repository standing in for GitHub) -----
git(local, "switch", "-q", "main")
git(local, "switch", "-q", "-c", "pr-work")
write("pr.txt", "pr\n")
commit("pr work")
git(local, "push", "-q", "origin", "pr-work:refs/pull/7/head")
git(local, "switch", "-q", "main")
git(local, "config", f"url.{remote.as_posix()}.insteadOf", "https://github.com/owner/proj.git")
branch = lg.checkoutPull(GIT, local, "owner", "proj", 7)
check(branch == "pr/7" and gc.currentBranch(GIT, local) == "pr/7" and read("pr.txt") == "pr\n",
      "pull request #7 checked out as pr/7")
check(lg.checkoutPull(GIT, local, "owner", "proj", 7) == "pr/7", "checking it out again updates it")


# ----- the fork offer: commits in the fork that the original has not -----
class Api:
    def request(self, method, path, **k):
        self.path = path
        return {"ahead_by": 2}, {}


api = Api()
p = contrib.Plan(("owner", "proj"), "main", ("me", "proj"), "origin", False, "me")
check(contrib.commitsAhead(api, p, "main") == 2 and api.path == "/repos/owner/proj/compare/main...me:main",
      "commits of the fork that the owner has not")
p2 = contrib.Plan(("owner", "proj"), "main", ("owner", "proj"), "origin", False, "me")
check(contrib.commitsAhead(api, p2, "main") is None, "no fork: nothing to compare")

print("all local work tests passed")
