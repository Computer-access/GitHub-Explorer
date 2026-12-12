# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Runs git: the copy bundled with GitHub Desktop, Git for Windows, or a path from settings.

No wx or NVDA imports here, so this module can be tested outside NVDA.
When a GitHub token is given, it goes to git through GIT_CONFIG_* environment
variables, never on the command line.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT_SECONDS = 180
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BRANCH_NAME_PATTERN = r"[A-Za-z0-9._/-]{1,100}"


class GitError(Exception):
    """A git step failed. The message is safe to show to the user."""


@dataclass
class RepoStatus:
    path: str
    name: str
    branch: str = ""
    hasChanges: bool = False
    ahead: int = 0
    behind: int = 0
    hasUpstream: bool = False
    error: str = ""

    def summary(self):
        if self.error:
            return self.error
        parts = [self.branch or "detached HEAD"]
        if not self.hasUpstream:
            parts.append("no remote branch")
        if self.hasChanges:
            parts.append("local changes")
        if self.behind:
            parts.append(f"{self.behind} new commit(s) on GitHub")
        if self.ahead:
            parts.append(f"{self.ahead} commit(s) not pushed")
        if self.hasUpstream and not (self.behind or self.ahead or self.hasChanges):
            parts.append("matches last check with GitHub")
        return ", ".join(parts)


# ----- finding git -----

def findGitHubDesktopGit(localAppData=None):
    """Return the path of the git.exe bundled with the newest GitHub Desktop."""
    base = localAppData or os.environ.get("LOCALAPPDATA")
    if not base:
        raise GitError("GitHub Desktop was not found on this computer.")
    root = Path(base) / "GitHubDesktop"
    if not root.is_dir():
        raise GitError("GitHub Desktop is not installed. Install it and sign in, then try again.")

    def versionKey(folder):
        numbers = re.findall(r"\d+", folder.name)
        return tuple(int(n) for n in numbers)

    candidates = sorted(root.glob("app-*"), key=versionKey, reverse=True)
    for folder in candidates:
        gitExe = folder / "resources" / "app" / "git" / "cmd" / "git.exe"
        if gitExe.is_file():
            return gitExe
    raise GitError("The git tool bundled with GitHub Desktop was not found. Reinstall GitHub Desktop.")


def findGit(customPath="", localAppData=None, which=shutil.which):
    """Find git in this order: path from settings, GitHub Desktop, PATH, usual Git for Windows folders
    (for all users, or for this user only)."""
    if customPath:
        custom = Path(customPath)
        if custom.is_file():
            return custom
        raise GitError("The git path set in the settings was not found. Set it again or clear it.")
    try:
        return findGitHubDesktopGit(localAppData)
    except GitError:
        pass
    onPath = which("git")
    if onPath:
        return Path(onPath)
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base and (Path(base) / "Git" / "cmd" / "git.exe").is_file():
            return Path(base) / "Git" / "cmd" / "git.exe"
    base = localAppData or os.environ.get("LOCALAPPDATA")
    if base and (Path(base) / "Programs" / "Git" / "cmd" / "git.exe").is_file():
        return Path(base) / "Programs" / "Git" / "cmd" / "git.exe"
    raise GitError("Git was not found. Install it: Tools menu, Download and install Git for Windows. "
                   "Or set the path of git.exe: Tools menu, Set the git path.")


def authEnv(token):
    """Environment variables that give git the token for github.com only.

    GitHub's git servers take a token as Basic authentication with the user name x-access-token
    (the same way GitHub Actions does it); a Bearer header is not accepted for git.
    The variables also stop any credential window from opening.
    """
    if not token:
        return None
    import base64
    basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
    return {
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
        "GIT_CONFIG_KEY_1": "credential.interactive",
        "GIT_CONFIG_VALUE_1": "never",
    }


def runGit(gitExe, args, cwd, timeout=GIT_TIMEOUT_SECONDS, extraEnv=None):
    """Run git and return stdout. Raises GitError with the first line of stderr."""
    env = os.environ.copy()
    # Never let git open a prompt; a hidden prompt would hang the program.
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    env["GCM_INTERACTIVE"] = "never"  # Git for Windows' credential manager must not open a sign-in window
    # reading the status must not lock the repository for another program (an editor, GitHub Desktop)
    env.setdefault("GIT_OPTIONAL_LOCKS", "0")
    if extraEnv:
        env.update(extraEnv)
    args = _literalPaths(list(args))
    if args and args[0] in _NETWORK_COMMANDS:
        # talking to GitHub can take long: the windows keep answering meanwhile (winfocus.waitInBackground)
        try:
            from .winfocus import waitInBackground
        except ImportError:
            waitInBackground = None
        if waitInBackground is not None:
            return waitInBackground(lambda: _run(gitExe, args, cwd, timeout, env))
    return _run(gitExe, args, cwd, timeout, env)


_NETWORK_COMMANDS = {"fetch", "pull", "push", "clone", "ls-remote"}


def _run(gitExe, args, cwd, timeout, env):
    try:
        result = subprocess.run(
            [str(gitExe), *args],
            stdin=subprocess.DEVNULL,  # nothing may wait for typing that nobody can see
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as error:
        raise GitError("Git did not finish in time. Check your internet connection and try again.") from error
    except OSError as error:
        raise GitError("The git tool could not be started.") from error
    if result.returncode != 0:
        error = GitError(_meaningfulLine(result.stderr or result.stdout or ""))
        error.details = (result.stderr or "") + (result.stdout or "")
        raise error
    return result.stdout


_PATHSPEC_COMMANDS = {"add", "commit", "restore", "rm", "checkout", "diff", "show", "log", "reset", "stash"}


def _literalPaths(args):
    """File names after "--" are names, not patterns: a file called [draft].txt or *.md must touch only itself
    (before 2.9.0 discarding the changes of "*.md" discarded every .md file)."""
    if not args or args[0] not in _PATHSPEC_COMMANDS or "--" not in args:
        return args
    cut = args.index("--") + 1
    return args[:cut] + [a if a.startswith(":(") else ":(literal)" + a for a in args[cut:]]


def _meaningfulLine(text):
    """The line of git's output that says what went wrong (not "To https://..." or progress lines)."""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    for prefix in ("fatal:", "error:", "! [rejected]", "! [remote rejected]", "remote: error", "CONFLICT"):
        for line in lines:
            if line.startswith(prefix):
                return line
    return lines[0] if lines else "git stopped with an error."


def isRepository(path):
    return (Path(path) / ".git").exists()


# ----- status and update -----

def getStatus(gitExe, path):
    """Read local state only. Does not contact GitHub.

    "Behind" counts are relative to the last fetch, so they can lag behind GitHub
    until the user updates the repository.
    """
    status = RepoStatus(path=str(path), name=Path(path).name)
    if not isRepository(path):
        status.error = "This folder is not a Git repository."
        return status
    try:
        # symbolic-ref also works in a new repository without commits; it is empty on a detached HEAD
        try:
            status.branch = runGit(gitExe, ["symbolic-ref", "--short", "-q", "HEAD"], path).strip()
        except GitError:
            status.branch = ""
        status.hasChanges = bool(runGit(gitExe, ["status", "--porcelain"], path).strip())
        try:
            counts = runGit(
                gitExe, ["rev-list", "--left-right", "--count", "HEAD...@{u}"], path
            ).split()
            status.ahead, status.behind = int(counts[0]), int(counts[1])
            status.hasUpstream = True
        except (GitError, IndexError, ValueError):
            status.hasUpstream = False
    except GitError as error:
        status.error = str(error)
    return status


def updateRepository(gitExe, path, token=None):
    """Fetch and fast-forward. Never merges, never discards local work.

    With a token, fetch and pull also work for private repositories without
    GitHub Desktop's stored credentials. Returns a short message.
    """
    current = getStatus(gitExe, path)
    if current.error:
        raise GitError(current.error)
    if current.hasChanges:
        raise GitError("This repository has local changes. Commit or stash them first, then update.")
    if not current.hasUpstream:
        raise GitError("This branch has no remote branch to update from.")
    env = authEnv(token)
    _fetch(gitExe, path, env)
    after = getStatus(gitExe, path)
    if after.error:
        raise GitError(after.error)
    if after.behind == 0:
        return "Already up to date."
    if after.ahead:
        raise GitError(
            "The branch has commits that are not on GitHub, and GitHub has new commits too. "
            "Use Sync with GitHub to combine them."
        )
    runGit(gitExe, ["pull", "--ff-only"], path, extraEnv=env)
    return f"Updated. {after.behind} new commit(s) received."


# ----- sending local work to GitHub -----

def identity(gitExe, path):
    """(name, email) that git uses for commits here, empty strings when not set."""
    def value(key):
        try:
            return runGit(gitExe, ["config", key], path).strip()
        except GitError:
            return ""
    return value("user.name"), value("user.email")


def setIdentity(gitExe, path, name, email):
    """Set the commit name and email for this repository only."""
    if not name.strip() or not email.strip():
        raise GitError("A name and an email are needed for commits.")
    runGit(gitExe, ["config", "user.name", name.strip()], path)
    runGit(gitExe, ["config", "user.email", email.strip()], path)


def push(gitExe, path, token=None):
    """Send the current branch to GitHub. Never forces. A new branch is created on GitHub."""
    status = getStatus(gitExe, path)
    if status.error:
        raise GitError(status.error)
    if not status.branch:
        raise GitError("You are not on a branch (detached HEAD). Switch to a branch first.")
    env = authEnv(token)
    # A branch that tracks another remote (for example your fork) is sent there, not to origin.
    remote = trackingRemote(gitExe, path, status.branch) if status.hasUpstream else ""
    try:
        if status.hasUpstream:
            runGit(gitExe, ["push", remote or "origin", status.branch], path, extraEnv=env, timeout=900)
        else:
            runGit(gitExe, ["push", "-u", "origin", status.branch], path, extraEnv=env, timeout=900)
    except GitError as error:
        text = (str(error) + getattr(error, "details", "")).lower()
        if "remote rejected" in text or "declined" in text:
            # refused by GitHub itself (a protected branch, a rule or a hook), not because of newer commits
            raise _withGitText(GitError("GitHub refused to take the commits: " + _remoteReason(error)),
                               error) from None
        if "rejected" in text or "fetch first" in text or "non-fast-forward" in text:
            raise _withGitText(GitError("GitHub has newer commits. Use Sync with GitHub, which gets them first."),
                               error) from None
        if _isSignInRefusal(text):
            raise _withGitText(GitError(SIGNIN_REFUSED), error) from None
        raise
    return status.branch


# The windows recognise this text and explain organization approval (flows.explainSignInRefusal)
SIGNIN_REFUSED = ("GitHub did not accept the sign-in for git. Sign in again (Account menu), "
                  "and check that the sign-in may write to this repository.")


def _isSignInRefusal(text):
    # "cannot prompt": git found no usable sign-in and may not ask for one (GCM_INTERACTIVE=never)
    return any(word in text for word in ("could not read username", "authentication failed", "403", "cannot prompt",
                                         "permission to", "oauth app access restrictions", "denied to"))


def _fetch(gitExe, path, env):
    try:
        runGit(gitExe, ["fetch", "--prune"], path, extraEnv=env)
    except GitError as error:
        if _isSignInRefusal((str(error) + getattr(error, "details", "")).lower()):
            raise _withGitText(GitError(SIGNIN_REFUSED), error) from None
        raise


def _remoteReason(error):
    """GitHub's own reason for refusing a push, from git's output."""
    lines = (str(error) + "\n" + getattr(error, "details", "")).splitlines()
    for line in lines:
        line = line.strip()
        if "[remote rejected]" in line and "(" in line:
            return line[line.find("(") + 1:].rstrip(")")
    for line in lines:
        if line.strip().lower().startswith("remote: error"):
            return line.strip()[len("remote:"):].strip()
    return str(error)


def _withGitText(new, original):
    """A clearer message that still says what git itself reported (and keeps git's whole output for the log)."""
    gitLine = str(original).strip()
    if gitLine and gitLine not in str(new):
        new = GitError(f"{new}\n\nGit: {gitLine}")
    new.details = getattr(original, "details", "")
    return new


def sync(gitExe, path, token=None):
    """Get new commits from GitHub, put local commits on top, and send them. Never forces, never loses work.

    Returns a short message. On a conflict everything is put back as it was before.
    """
    status = getStatus(gitExe, path)
    if status.error:
        raise GitError(status.error)
    if not status.branch:
        raise GitError("You are not on a branch (detached HEAD). Switch to a branch first.")
    env = authEnv(token)
    if not status.hasUpstream:
        push(gitExe, path, token)
        return f"Branch {status.branch} is now on GitHub."
    _fetch(gitExe, path, env)
    after = getStatus(gitExe, path)
    if not after.hasUpstream:
        # the branch was deleted on GitHub (for example after its pull request was merged): send it again
        # (before 2.9.0 this said "Already the same as GitHub" and sent nothing)
        push(gitExe, path, token)
        return f"Branch {status.branch} was no longer on GitHub; it is there again now."
    received = after.behind
    if after.behind:
        # --autostash parks uncommitted files during the pull and puts them back afterwards.
        args = ["pull", "--rebase=merges", "--autostash"] if after.ahead else ["pull", "--ff-only", "--autostash"]
        try:
            runGit(gitExe, args, path, extraEnv=env)
        except GitError as error:
            text = (str(error) + getattr(error, "details", "")).lower()
            try:
                runGit(gitExe, ["rebase", "--abort"], path)
            except GitError:
                pass
            if "conflict" in text or "could not apply" in text:
                raise GitError("Your work and the new commits on GitHub change the same lines. Nothing was lost "
                               "and nothing was sent. They can be combined with a merge instead.") from None
            raise
        if _unresolved(gitExe, path):
            # the commits came, but putting the uncommitted changes back clashed with them
            raise GitError("The new commits arrived, but your uncommitted changes clash with them. The files with "
                           "conflicts are in Changes; your changes are also kept in Changes left aside (stashes).")
    final = getStatus(gitExe, path)
    sent = final.ahead
    if final.ahead:
        push(gitExe, path, token)
    if not received and not sent:
        return "Already the same as GitHub."
    parts = []
    if received:
        parts.append(f"{received} commit(s) received from GitHub")
    if sent:
        parts.append(f"{sent} commit(s) sent to GitHub")
    return ", ".join(parts) + "."


def sendChanges(gitExe, path, message, token=None, paths=None):
    """Commit the changes (all, or the given paths), then sync with GitHub. Returns a short message."""
    status = getStatus(gitExe, path)
    if status.error:
        raise GitError(status.error)
    committed = False
    if status.hasChanges:
        addAndCommit(gitExe, path, message, paths=paths)
        committed = True
    try:
        return sync(gitExe, path, token)
    except GitError as error:
        if not committed:
            raise
        # the commit is made; only the sending failed. Say so, so that nobody commits the same work twice
        new = GitError("Your changes were committed on this computer, but they were not sent to GitHub. "
                       "After fixing the problem, use Sync with GitHub (Ctrl+Shift+Y) to send them.\n\n" + str(error))
        new.details = getattr(error, "details", "")
        raise new from None


def initRepository(gitExe, path, branch="main"):
    """Make a folder a git repository (when it is not one yet)."""
    if isRepository(path):
        return False
    runGit(gitExe, ["init", "-b", branch], path)
    return True


def setOrigin(gitExe, path, url):
    if not url.startswith("https://github.com/"):
        raise GitError("Only github.com addresses can be used here.")
    try:
        runGit(gitExe, ["remote", "set-url", "origin", url], path)
    except GitError:
        runGit(gitExe, ["remote", "add", "origin", url], path)


def trackingRemote(gitExe, path, branch):
    """The remote a branch is tracked on (origin, fork, upstream...), or "" when it has none."""
    try:
        return runGit(gitExe, ["config", f"branch.{branch}.remote"], path).strip()
    except GitError:
        return ""


def remotes(gitExe, path):
    """{remote name: address} of this repository."""
    result = {}
    try:
        output = runGit(gitExe, ["config", "--get-regexp", r"^remote\..*\.url$"], path)
    except GitError:
        return result  # no remotes
    for line in output.splitlines():
        key, _sep, url = line.partition(" ")
        name = key[len("remote."):-len(".url")]
        if name and name not in result:
            result[name] = url.strip()
    return result


def setRemote(gitExe, path, name, url):
    """Add a remote, or change its address. Only github.com addresses."""
    if not url.startswith("https://github.com/"):
        raise GitError("Only github.com addresses can be used here.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise GitError("The remote name is not valid.")
    if name in remotes(gitExe, path):
        runGit(gitExe, ["remote", "set-url", name, url], path)
    else:
        runGit(gitExe, ["remote", "add", name, url], path)


def pushBranchTo(gitExe, path, remote, branch, token=None):
    """Send a branch to a remote and make the branch track it there. Never forces."""
    try:
        runGit(gitExe, ["push", "-u", remote, branch], path, extraEnv=authEnv(token), timeout=900)
    except GitError as error:
        text = (str(error) + getattr(error, "details", "")).lower()
        if "remote rejected" in text or "declined" in text:
            # refused by GitHub itself (a protected branch, a rule or a hook), not because of newer commits
            raise _withGitText(GitError("GitHub refused to take the commits: " + _remoteReason(error)),
                               error) from None
        if "rejected" in text or "fetch first" in text or "non-fast-forward" in text:
            raise _withGitText(GitError(f"The branch {branch} on GitHub has commits that are not here. Use another "
                                        "branch name, or Sync with GitHub first."), error) from None
        if _isSignInRefusal(text):
            raise _withGitText(GitError(SIGNIN_REFUSED), error) from None
        raise


def currentBranch(gitExe, path):
    try:  # also in a new repository without commits; "" on a detached HEAD
        return runGit(gitExe, ["symbolic-ref", "--short", "-q", "HEAD"], path).strip()
    except GitError:
        return ""


def branchExists(gitExe, path, name):
    try:
        runGit(gitExe, ["rev-parse", "--verify", "--quiet", f"refs/heads/{name}"], path)
        return True
    except GitError:
        return False


def getFromRemote(gitExe, path, remote, branch, token=None):
    """Bring new commits of remote/branch into the current branch, only when no merge is needed.

    Returns the number of commits received."""
    if getStatus(gitExe, path).hasChanges:
        raise GitError("This repository has local changes. Send or commit them first.")
    runGit(gitExe, ["fetch", remote], path, extraEnv=authEnv(token))
    counts = runGit(gitExe, ["rev-list", "--left-right", "--count", f"HEAD...{remote}/{branch}"], path).split()
    ahead, behind = int(counts[0]), int(counts[1])
    if not behind:
        return 0
    if ahead:
        raise GitError(f"This branch has its own commits, and {remote} has new ones too. Nothing was changed. "
                       "Work on a new branch for each contribution to avoid this.")
    runGit(gitExe, ["merge", "--ff-only", f"{remote}/{branch}"], path)
    return behind


def hasCommits(gitExe, path):
    try:
        runGit(gitExe, ["rev-parse", "--verify", "HEAD"], path)
        return True
    except GitError:
        return False


# ----- read-only local browsing -----

def listTree(gitExe, path, revision="HEAD", subdir=""):
    """Return (kind, name, fullPath) for the direct children of subdir at revision."""
    spec = f"{revision}:{subdir}" if subdir else revision
    output = runGit(gitExe, ["ls-tree", "-z", "--name-only", "-d", spec], path)
    dirs = {item for item in output.split("\0") if item}
    output = runGit(gitExe, ["ls-tree", "-z", "--name-only", spec], path)
    entries = []
    for item in output.split("\0"):
        if not item:
            continue
        name = item.rsplit("/", 1)[-1]
        full = f"{subdir}/{name}" if subdir else name
        kind = "folder" if item in dirs else "file"
        entries.append((kind, name, full))
    entries.sort(key=lambda e: (e[0] != "folder", e[1].lower()))
    return entries


def showFile(gitExe, path, filePath, revision="HEAD", maxBytes=1_000_000):
    """Return the text of a file at a revision. Binary or very large files are refused."""
    data = subprocess.run(
        [str(gitExe), "show", f"{revision}:{filePath}"],
        cwd=str(path), capture_output=True, creationflags=_NO_WINDOW,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=GIT_TIMEOUT_SECONDS,
    )
    if data.returncode != 0:
        raise GitError("The file could not be read.")
    if len(data.stdout) > maxBytes:
        raise GitError("This file is too large to show here.")
    if b"\0" in data.stdout[:8000]:
        raise GitError("This is a binary file and cannot be shown as text.")
    return data.stdout.decode("utf-8", errors="replace")


def commitLog(gitExe, path, limit=50, revision="HEAD", skip=0, author="", filePath=""):
    """Return a list of dicts: sha, short, author, date, subject.

    skip pages through history; author and filePath filter it.
    """
    fmt = "%H%x1f%h%x1f%an%x1f%ad%x1f%s"
    args = ["log", f"-n{int(limit)}", f"--format={fmt}", "--date=short"]
    if skip:
        args.append(f"--skip={int(skip)}")
    if author.strip():
        args.append(f"--author={author.strip()}")
    args.append(revision)
    if filePath.strip():
        args += ["--", filePath.strip()]
    try:
        output = runGit(gitExe, args, path)
    except GitError as error:
        if "does not have any commits" in str(error) or "unknown revision" in str(error):
            return []
        raise
    commits = []
    for line in output.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 5:
            commits.append({"sha": parts[0], "short": parts[1], "author": parts[2],
                            "date": parts[3], "subject": parts[4]})
    return commits


def commitDiff(gitExe, path, sha, maxChars=200_000):
    """Return the patch text of one commit, truncated if very large."""
    text = runGit(gitExe, ["show", "--stat", "--patch", "--format=medium", sha], path)
    if len(text) > maxChars:
        text = text[:maxChars] + "\n\n[Output truncated.]"
    return text


def commitMessage(gitExe, path, sha):
    """Full header of a commit: author, dates and the whole message."""
    return runGit(gitExe, ["show", "-s", "--format=fuller", sha], path)


def _parents(gitExe, path, sha):
    return runGit(gitExe, ["rev-list", "--parents", "-n1", sha], path).split()[1:]


_STATUS_NAMES = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed",
                 "C": "copied", "T": "type changed", "U": "unmerged"}


def commitFiles(gitExe, path, sha):
    """Files changed by a commit: list of dicts status, path, oldPath.

    A merge commit is compared with its first parent.
    """
    parents = _parents(gitExe, path, sha)
    args = ["diff-tree", "-r", "-z", "--no-commit-id", "--name-status", "-M"]
    args += [parents[0], sha] if len(parents) > 1 else ["--root", sha]
    output = runGit(gitExe, args, path)
    fields = [f for f in output.split("\0")]
    files = []
    i = 0
    while i < len(fields):
        code = fields[i]
        if not code:
            i += 1
            continue
        letter = code[0]
        if letter in "RC" and i + 2 < len(fields):
            files.append({"status": _STATUS_NAMES.get(letter, code), "oldPath": fields[i + 1],
                          "path": fields[i + 2]})
            i += 3
        elif i + 1 < len(fields):
            files.append({"status": _STATUS_NAMES.get(letter, code), "oldPath": "", "path": fields[i + 1]})
            i += 2
        else:
            break
    return files


def fileDiff(gitExe, path, sha, filePath, maxChars=200_000):
    """Patch of one file in one commit."""
    parents = _parents(gitExe, path, sha)
    if len(parents) > 1:
        text = runGit(gitExe, ["diff", "-M", parents[0], sha, "--", filePath], path)
    else:
        text = runGit(gitExe, ["show", "-M", "--format=", sha, "--", filePath], path)
    if len(text) > maxChars:
        text = text[:maxChars] + "\n\n[Output truncated.]"
    return text or "(no text changes)"


def localChanges(gitExe, path):
    """Changed files in the working tree: list of dicts code, status, path, oldPath (renames only)."""
    output = runGit(gitExe, ["status", "--porcelain=v1", "-z", "--untracked-files=all"], path)
    fields = output.split("\0")
    changes = []
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        code, name = entry[:2], entry[3:]
        oldPath = ""
        if code[0] in "RC":
            oldPath = fields[i] if i < len(fields) else ""
            i += 1  # the next field is the old name
        if code == "??":
            status = "new file"
        elif code in ("DD", "AU", "UD", "UA", "DU", "AA", "UU"):
            status = "conflict"  # both sides changed it during a merge, revert or cherry-pick
        elif "D" in code:
            status = "deleted"
        elif "R" in code:
            status = "renamed"
        elif "A" in code:
            status = "added"
        elif "U" in code:
            status = "conflict"
        else:
            status = "modified"
        changes.append({"code": code, "status": status, "path": name, "oldPath": oldPath})
    return changes


def workingDiff(gitExe, path, filePath, maxChars=200_000):
    """What changed in one file compared with the last commit."""
    try:
        text = runGit(gitExe, ["diff", "HEAD", "--", filePath], path)
    except GitError:
        text = ""
    if not text:
        full = Path(path) / filePath
        if full.is_file():
            data = full.read_bytes()[:maxChars]
            if b"\0" in data[:8000]:
                return "New binary file."
            return "New file:\n\n" + data.decode("utf-8", errors="replace")
        return "(no text changes)"
    if len(text) > maxChars:
        text = text[:maxChars] + "\n\n[Output truncated.]"
    return text


def listBranches(gitExe, path):
    """Return (name, isCurrent) for local branches."""
    output = runGit(gitExe, ["branch", "--format=%(HEAD)%(refname:short)"], path)
    result = []
    for line in output.splitlines():
        if line.strip():
            current = line.startswith("*")
            result.append((line[1:], current))
    return result


def listRemoteBranches(gitExe, path):
    """Remote-tracking branches such as origin/main (as of the last fetch)."""
    output = runGit(gitExe, ["branch", "-r", "--format=%(refname:short)"], path)
    result = []
    for line in output.splitlines():
        name = line.strip()
        if name and "/" in name and not name.endswith("/HEAD"):
            result.append(name)
    return result


def listTags(gitExe, path):
    output = runGit(gitExe, ["tag", "--sort=-creatordate"], path)
    return [line for line in output.splitlines() if line.strip()]


def cloneRepository(gitExe, cloneUrl, destinationParent, token=None, timeout=900):
    """Clone into destinationParent. The token goes through environment variables, not the command line."""
    parent = Path(destinationParent)
    if not parent.is_dir():
        raise GitError("The destination folder does not exist.")
    if not cloneUrl.startswith("https://github.com/"):
        raise GitError("Only github.com repositories can be cloned here.")
    name = cloneUrl.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    if (parent / name).exists():
        raise GitError("A folder with this name already exists in the destination.")
    runGit(gitExe, ["clone", "--", cloneUrl, str(parent / name)], parent, timeout=timeout,
           extraEnv=authEnv(token))
    return str(parent / name)


def remoteRepo(gitExe, path, remote="origin"):
    """Return (owner, repo) for a remote (origin by default) on github.com, or None."""
    try:
        # the address as configured (get-url would show it after url.insteadOf rewriting)
        url = runGit(gitExe, ["config", "--get", f"remote.{remote}.url"], path).strip()
    except GitError:
        return None
    match = re.search(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?/?$", url)
    return (match.group(1), match.group(2)) if match else None


def switchBranch(gitExe, path, name):
    """Switch branches only when nothing is changed locally."""
    if getStatus(gitExe, path).hasChanges:
        raise GitError("This repository has local changes. Commit or stash them first.")
    runGit(gitExe, ["switch", name], path)


def createBranch(gitExe, path, name, startPoint=""):
    """Create a branch and switch to it. startPoint may be a branch, remote branch, tag or commit."""
    if not re.fullmatch(BRANCH_NAME_PATTERN, name) or ".." in name or name.endswith((".", "/", ".lock")):
        raise GitError("The branch name contains characters that Git does not allow.")
    # --no-track: a branch started from a GitHub branch is a new branch of its own; it must not send to and get
    # from the branch it started from (2.9.0)
    args = ["switch", "--no-track", "-c", name]
    if startPoint.strip():
        start = startPoint.strip()
        if start.startswith("-"):
            raise GitError("The starting point is not valid.")
        args.append(start)
    runGit(gitExe, args, path)


def _unresolved(gitExe, path):
    """Files that still have conflicts (not yet marked as fixed)."""
    try:
        text = runGit(gitExe, ["diff", "--name-only", "--diff-filter=U"], path)
    except GitError:
        return []
    return [line for line in text.splitlines() if line.strip()]


def addAndCommit(gitExe, path, message, paths=None):
    """Stage and commit all changes, or only the given paths. Never pushes."""
    if not message.strip():
        raise GitError("The commit message cannot be empty.")
    unresolved = _unresolved(gitExe, path)
    if unresolved:
        # "add -A" would commit the conflict markers (<<<<<<<) as if they were the file's text
        raise GitError("These files still have conflicts: {names}. Fix them, then use Conflict: mark as fixed, or "
                       "choose my or their version.".format(names=", ".join(unresolved[:5])))
    try:
        if paths:
            runGit(gitExe, ["add", "-A", "--", *paths], path)
            runGit(gitExe, ["commit", "-m", message, "--", *paths], path)
        else:
            runGit(gitExe, ["add", "-A"], path)
            runGit(gitExe, ["commit", "-m", message], path)
    except GitError as error:
        text = str(error).lower()
        if "who you are" in text or "empty ident" in text or "auto-detect" in text:
            raise GitError("Git does not know your name and email for commits yet. Sign in to GitHub, then try "
                           "again: the program fills them in from your GitHub account.") from None
        raise
