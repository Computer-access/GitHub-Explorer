# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Local repository work as GitHub Desktop offers it: discard and ignore changes, stash, undo or change the
last commit, merge with conflict help, branch rename and delete, revert, cherry-pick, tags, and checking out
a pull request.

Safety rules (same as GitHub Desktop): discarded files go to the Recycle Bin, nothing is ever forced to GitHub,
a commit that is already on GitHub is never undone or changed, a conflict is never resolved without the user.
No wx imports.
"""

import re
from pathlib import Path

from .gitcli import BRANCH_NAME_PATTERN, GitError, authEnv, currentBranch, getStatus, hasCommits, runGit

LEFT_ON = "GitHub Explorer: changes left on "  # the stash message when changes stay behind on a branch
CONFLICT_MARKER = re.compile(r"^(<{7}|>{7})( |$)", re.MULTILINE)


class ConflictError(GitError):
    """The step stopped because both sides changed the same lines. files: the files with conflicts."""

    def __init__(self, message, files=()):
        super().__init__(message)
        self.files = list(files)


def _checkName(name, what="branch"):
    if not re.fullmatch(BRANCH_NAME_PATTERN, name) or ".." in name or name.endswith((".", "/", ".lock")) \
            or name.startswith(("-", "/")):
        raise GitError(f"The {what} name contains characters that Git does not allow.")


def _needClean(gitExe, path, what):
    if getStatus(gitExe, path).hasChanges:
        raise GitError(f"This repository has changes that are not committed. Commit them, or leave them aside "
                       f"(stash), then {what}.")
    if operationInProgress(gitExe, path):
        raise GitError("A merge or another step is not finished yet. Finish it or cancel it first "
                       "(Repository menu).")


# ----- what is going on -----

def gitDir(gitExe, path):
    folder = runGit(gitExe, ["rev-parse", "--git-dir"], path).strip()
    return Path(folder) if Path(folder).is_absolute() else Path(path) / folder


def operationInProgress(gitExe, path):
    """"merge", "revert", "cherry-pick", "rebase" while such a step waits for the user, else ""."""
    try:
        folder = gitDir(gitExe, path)
    except GitError:
        return ""
    if (folder / "rebase-merge").is_dir() or (folder / "rebase-apply").is_dir():
        return "rebase"
    for name, op in (("MERGE_HEAD", "merge"), ("REVERT_HEAD", "revert"), ("CHERRY_PICK_HEAD", "cherry-pick")):
        if (folder / name).is_file():
            return op
    return ""


def conflictFiles(gitExe, path):
    output = runGit(gitExe, ["diff", "--name-only", "--diff-filter=U", "-z"], path)
    return [name for name in output.split("\0") if name]


def _conflictOr(error, gitExe, path, what):
    files = conflictFiles(gitExe, path)
    if files:
        return ConflictError(f"{what} stopped: both sides changed the same lines in {len(files)} file(s). "
                             "Fix them in the Changes view, then use Finish in the Repository menu "
                             "(or Cancel to go back).", files)
    return error


# ----- the last commit -----

def lastCommitIsSent(gitExe, path):
    """True when the current commit is already on a remote (GitHub) branch."""
    return bool(runGit(gitExe, ["branch", "-r", "--contains", "HEAD"], path).strip())


def lastCommitMessage(gitExe, path):
    return runGit(gitExe, ["log", "-1", "--format=%B"], path).strip()


def _checkLastCommitLocal(gitExe, path):
    if not hasCommits(gitExe, path):
        raise GitError("This repository has no commits yet.")
    if operationInProgress(gitExe, path):
        raise GitError("A merge or another step is not finished yet. Finish it or cancel it first.")
    if lastCommitIsSent(gitExe, path):
        raise GitError("The last commit is already on GitHub, so it cannot be undone or changed here. "
                       "Use Revert this commit in the Commits view instead.")


def undoLastCommit(gitExe, path):
    """Take back the last commit; its changes stay in the files. Returns its message."""
    _checkLastCommitLocal(gitExe, path)
    message = lastCommitMessage(gitExe, path)
    parents = runGit(gitExe, ["rev-list", "--parents", "-n1", "HEAD"], path).split()[1:]
    if len(parents) > 1:
        raise GitError("The last commit is a merge; it cannot be undone here.")
    if parents:
        runGit(gitExe, ["reset", "--soft", "HEAD~1"], path)
    else:  # the very first commit
        runGit(gitExe, ["update-ref", "-d", "HEAD"], path)
    return message


def amendLastCommit(gitExe, path, message, includeChanges=True):
    """Change the last commit's message, and add the current changes to it."""
    _checkLastCommitLocal(gitExe, path)
    if not message.strip():
        raise GitError("The commit message cannot be empty.")
    if includeChanges:
        left = conflictFiles(gitExe, path)
        if left:  # "add -A" would put the conflict lines into the commit
            raise GitError(f"{len(left)} file(s) still have conflicts: " + ", ".join(left[:5]))
        runGit(gitExe, ["add", "-A"], path)
    runGit(gitExe, ["commit", "--amend", "-m", message.strip()], path)


# ----- changes -----

def _inHead(gitExe, path, filePath):
    try:
        runGit(gitExe, ["cat-file", "-e", f"HEAD:{filePath}"], path)
        return True
    except GitError:
        return False


def discardChanges(gitExe, path, changes, recycle=None):
    """Put files back as they are in the last commit. The changed files go to the Recycle Bin first, so
    nothing is lost. changes: dicts from gitcli.localChanges. Returns the number of files."""
    if recycle is None:
        from .fileops import moveToRecycleBin as recycle
    if any(c["status"] == "conflict" for c in changes):
        raise GitError("A file with a conflict cannot be discarded. Use my version or their version instead.")
    head = hasCommits(gitExe, path)
    for change in changes:
        name = change["path"]
        if (Path(path) / name).exists():
            recycle(path, name)
        if change["code"] == "??":
            continue
        if head and _inHead(gitExe, path, name):
            runGit(gitExe, ["restore", "--source=HEAD", "--staged", "--worktree", "--", name], path)
        else:  # added in the index only
            runGit(gitExe, ["rm", "--cached", "--quiet", "--ignore-unmatch", "--", name], path)
        old = change.get("oldPath")
        if old and head and _inHead(gitExe, path, old):
            runGit(gitExe, ["restore", "--source=HEAD", "--staged", "--worktree", "--", old], path)
    return len(changes)


def ignorePath(gitExe, path, pattern):
    """Add a line to .gitignore. Returns True when the file is already committed (it stays tracked until it
    is deleted from the repository)."""
    pattern = pattern.strip().replace("\\", "/")
    if not pattern or "\n" in pattern:
        raise GitError("Type one file name or pattern.")
    ignore = Path(path) / ".gitignore"
    text = ignore.read_text(encoding="utf-8", errors="replace") if ignore.exists() else ""
    if pattern not in text.splitlines():
        if text and not text.endswith("\n"):
            text += "\n"
        ignore.write_text(text + pattern + "\n", encoding="utf-8", newline="\n")
    try:
        runGit(gitExe, ["ls-files", "--error-unmatch", "--", pattern.lstrip("/")], path)
        return True
    except GitError:
        return False


def stopTracking(gitExe, path, filePath):
    """Remove a file from the repository but keep it on this computer (after it was added to .gitignore)."""
    runGit(gitExe, ["rm", "--cached", "-r", "--quiet", "--", filePath], path)


# ----- stash: changes left aside -----

def stashChanges(gitExe, path, message=""):
    if not getStatus(gitExe, path).hasChanges:
        raise GitError("There are no changes to leave aside.")
    args = ["stash", "push", "--include-untracked"]
    if message.strip():
        args += ["-m", message.strip()]
    runGit(gitExe, args, path)


def listStashes(gitExe, path):
    """Dicts ref (stash@{0}), message, when, branch (for changes left on a branch by switching)."""
    output = runGit(gitExe, ["stash", "list", "--format=%gd%x1f%gs%x1f%cr"], path)
    result = []
    for line in output.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 3:
            continue
        ref, subject, when = parts
        message = subject.split(": ", 1)[1] if ": " in subject else subject
        branch = message[len(LEFT_ON):] if message.startswith(LEFT_ON) else ""
        result.append({"ref": ref, "message": message, "when": when, "branch": branch})
    return result


def _checkStashRef(ref):
    if not re.fullmatch(r"stash@\{\d+\}", ref):
        raise GitError("This is not a stash.")


def restoreStash(gitExe, path, ref):
    """Put changes left aside back into the files, and remove them from the stash list."""
    _checkStashRef(ref)
    if getStatus(gitExe, path).hasChanges:
        raise GitError("Commit or leave aside the current changes first; then restore these.")
    try:
        runGit(gitExe, ["stash", "pop", ref], path)
    except GitError as error:
        raise _conflictOr(GitError(f"The changes could not be put back: {error}. They are still in the "
                                   "stash list."), gitExe, path, "Restoring") from None


def dropStash(gitExe, path, ref):
    _checkStashRef(ref)
    runGit(gitExe, ["stash", "drop", ref], path)


def stashLeftOn(gitExe, path, branch):
    """The stash with changes that were left on this branch by switching, or None."""
    for stash in listStashes(gitExe, path):
        if stash["branch"] == branch:
            return stash
    return None


# ----- branches -----

def switchWithChanges(gitExe, path, name, leave=True):
    """Switch branch when there are changes: leave them on the current branch (stash) or bring them along.
    Returns the stash that was left earlier on the new branch (to offer restoring it), or None."""
    current = currentBranch(gitExe, path)
    if operationInProgress(gitExe, path):
        raise GitError("A merge or another step is not finished yet. Finish it or cancel it first.")
    if leave and getStatus(gitExe, path).hasChanges:
        runGit(gitExe, ["stash", "push", "--include-untracked", "-m", LEFT_ON + current], path)
    try:
        runGit(gitExe, ["switch", name], path)
    except GitError as error:
        if not leave and ("overwritten" in getattr(error, "details", "") or "overwritten" in str(error)):
            raise GitError(f"Your changes cannot go to {name}, because it changed the same files. Choose to "
                           "leave them on the current branch instead.") from None
        if leave and stashLeftOn(gitExe, path, current):  # put them back where they were
            restoreStash(gitExe, path, stashLeftOn(gitExe, path, current)["ref"])
        raise
    return stashLeftOn(gitExe, path, currentBranch(gitExe, path))


def renameBranch(gitExe, path, old, new):
    _checkName(new)
    runGit(gitExe, ["branch", "-m", old, new], path)


def deleteBranch(gitExe, path, name, force=False):
    """Delete a local branch. Raises GitError with notMerged=True when its commits are on no other branch."""
    if name == currentBranch(gitExe, path):
        raise GitError("You cannot delete the branch you are on. Switch to another branch first.")
    try:
        runGit(gitExe, ["branch", "-D" if force else "-d", name], path)
    except GitError as error:
        if "not fully merged" in (str(error) + getattr(error, "details", "")):
            failure = GitError(f"The branch {name} has commits that are on no other branch.")
            failure.notMerged = True
            raise failure from None
        raise


def deleteRemoteBranch(gitExe, path, remote, branch, token=None):
    runGit(gitExe, ["push", remote, "--delete", branch], path, extraEnv=authEnv(token), timeout=300)


def mergeBranch(gitExe, path, name):
    """Merge a branch (local or remote, for example origin/main) into the current branch.
    Returns a message; raises ConflictError when the user must fix files."""
    _needClean(gitExe, path, "merge")
    try:
        output = runGit(gitExe, ["merge", "--no-edit", name], path)
    except GitError as error:
        raise _conflictOr(error, gitExe, path, "The merge") from None
    if "Already up to date" in output or "Already up-to-date" in output:
        return f"Already up to date with {name}."
    return f"{name} merged into {currentBranch(gitExe, path)}."


def updateFromBranch(gitExe, path, remote, branch, token=None):
    """GitHub Desktop's "Update from main": get remote/branch and merge it into the current branch."""
    _needClean(gitExe, path, "update")
    runGit(gitExe, ["fetch", remote], path, extraEnv=authEnv(token))
    return mergeBranch(gitExe, path, f"{remote}/{branch}")


def pullWithMerge(gitExe, path, token=None):
    """Get GitHub's new commits and merge them (instead of putting local commits on top)."""
    _needClean(gitExe, path, "get changes")
    try:
        runGit(gitExe, ["pull", "--no-rebase", "--no-edit"], path, extraEnv=authEnv(token))
    except GitError as error:
        raise _conflictOr(error, gitExe, path, "Combining") from None
    return "GitHub's new commits are combined with yours. Send them with Send changes to GitHub."


# ----- conflicts -----

def useVersion(gitExe, path, filePath, mine=True):
    """Resolve a conflict in one file with my version (the current branch) or theirs (what came in)."""
    side = "--ours" if mine else "--theirs"
    try:
        runGit(gitExe, ["checkout", side, "--", filePath], path)
        runGit(gitExe, ["add", "--", filePath], path)
    except GitError:
        # the chosen side deleted the file
        runGit(gitExe, ["rm", "--quiet", "--", filePath], path)


def markResolved(gitExe, path, filePath):
    """After editing a conflicted file by hand. Refused while conflict markers are still in it."""
    full = Path(path) / filePath
    if full.is_file():
        text = full.read_bytes()[:5_000_000].decode("utf-8", errors="replace")
        if CONFLICT_MARKER.search(text):
            raise GitError("The file still has conflict lines (<<<<<<< and >>>>>>>). Edit them away first, or "
                           "choose my version or their version.")
        runGit(gitExe, ["add", "--", filePath], path)
    else:
        runGit(gitExe, ["rm", "--quiet", "--cached", "--ignore-unmatch", "--", filePath], path)


def finishOperation(gitExe, path):
    op = operationInProgress(gitExe, path)
    if not op:
        raise GitError("Nothing is waiting to be finished.")
    left = conflictFiles(gitExe, path)
    if left:
        raise ConflictError(f"{len(left)} file(s) still have conflicts: " + ", ".join(left[:5]), left)
    env = {"GIT_EDITOR": "true"}
    if op == "merge":
        runGit(gitExe, ["commit", "--no-edit"], path, extraEnv=env)
    else:
        try:
            runGit(gitExe, [op, "--continue"], path, extraEnv=env)
        except GitError as error:
            raise _conflictOr(error, gitExe, path, "The next step") from None
    return op


def abortOperation(gitExe, path):
    op = operationInProgress(gitExe, path)
    if not op:
        raise GitError("Nothing is waiting to be cancelled.")
    runGit(gitExe, [op, "--abort"], path)
    return op


# ----- commits -----

def _isMerge(gitExe, path, sha):
    return len(runGit(gitExe, ["rev-list", "--parents", "-n1", sha], path).split()) > 2


def revertCommit(gitExe, path, sha):
    """A new commit that takes back what sha did (the safe way to undo a commit that is on GitHub)."""
    _needClean(gitExe, path, "revert")
    args = ["revert", "--no-edit"] + (["-m", "1"] if _isMerge(gitExe, path, sha) else []) + [sha]
    try:
        runGit(gitExe, args, path)
    except GitError as error:
        raise _conflictOr(error, gitExe, path, "Reverting") from None


def cherryPick(gitExe, path, sha):
    """Copy a commit onto the current branch."""
    _needClean(gitExe, path, "copy the commit")
    args = ["cherry-pick"] + (["-m", "1"] if _isMerge(gitExe, path, sha) else []) + [sha]
    try:
        runGit(gitExe, args, path)
    except GitError as error:
        raise _conflictOr(error, gitExe, path, "Copying the commit") from None


# ----- tags -----

def createTag(gitExe, path, name, sha="HEAD", message=""):
    _checkName(name, "tag")
    args = ["tag"] + (["-a", name, "-m", message.strip()] if message.strip() else [name]) + [sha]
    runGit(gitExe, args, path)


def pushTag(gitExe, path, name, remote="origin", token=None):
    runGit(gitExe, ["push", remote, f"refs/tags/{name}"], path, extraEnv=authEnv(token), timeout=300)


def deleteTag(gitExe, path, name):
    runGit(gitExe, ["tag", "-d", name], path)


def deleteRemoteTag(gitExe, path, name, remote="origin", token=None):
    runGit(gitExe, ["push", remote, "--delete", f"refs/tags/{name}"], path, extraEnv=authEnv(token), timeout=300)


# ----- pull requests -----

def checkoutPull(gitExe, path, owner, repo, number, token=None):
    """Bring a pull request's branch to this computer as pr/<number> and switch to it (to try it out).
    Returns the branch name."""
    number = int(number)
    branch = f"pr/{number}"
    if getStatus(gitExe, path).hasChanges:
        raise GitError("Commit or leave aside your changes first, then check out the pull request.")
    url = f"https://github.com/{owner}/{repo}.git"
    env = authEnv(token)
    if currentBranch(gitExe, path) == branch:
        runGit(gitExe, ["pull", "--ff-only", url, f"pull/{number}/head"], path, extraEnv=env)
        return branch
    try:
        runGit(gitExe, ["fetch", url, f"pull/{number}/head:{branch}"], path, extraEnv=env)
    except GitError as error:
        if "non-fast-forward" in (str(error) + getattr(error, "details", "")) or "rejected" in str(error):
            raise GitError(f"The local branch {branch} has commits that are not in the pull request. Rename or "
                           "delete it first.") from None
        raise
    runGit(gitExe, ["switch", branch], path)
    return branch


def compareCount(gitExe, path, base, head="HEAD"):
    """(commits only in head, commits only in base)."""
    counts = runGit(gitExe, ["rev-list", "--left-right", "--count", f"{head}...{base}"], path).split()
    return int(counts[0]), int(counts[1])
