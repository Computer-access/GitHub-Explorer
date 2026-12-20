"""Sending local work to GitHub: commit and push, sync when both sides changed, a conflict that is put back,
a new branch, uncommitted files kept during sync, identity, publish helpers, and the git sign-in header.

Uses real git with a local bare repository standing in for GitHub. Run: python tests/test_send.py
"""
import base64
import subprocess
from pathlib import Path

from helpers import GIT, check, git, makeRepos

from ghx import gitcli as gc


def log(path):
    return subprocess.run([str(GIT), "log", "--format=%s", "origin/main" if (path / ".git").exists() else "main"],
                          cwd=str(path), capture_output=True, text=True).stdout.split()


env = gc.authEnv("TOKEN123")
header = env["GIT_CONFIG_VALUE_0"]
check(header == "Authorization: Basic " + base64.b64encode(b"x-access-token:TOKEN123").decode(),
      "git gets the token as Basic x-access-token (GitHub's git servers accept this)")
check(env["GIT_CONFIG_KEY_1"] == "credential.interactive", "no credential window can open")
check(gc._isSignInRefusal("fatal: cannot prompt because user interactivity has been disabled."),
      "git's 'cannot prompt' (no usable sign-in) is explained as a sign-in refusal")

root = makeRepos()
local, other, remote = root / "local", root / "other", root / "remote.git"

# 1. send: commit and push
(local / "a.txt").write_text("changed\n", encoding="utf-8")
result = gc.sendChanges(GIT, local, "Change a")
check("sent" in result and gc.getStatus(GIT, local).ahead == 0, f"changes sent: {result}")
git(other, "pull", "-q")
check((other / "a.txt").read_text(encoding="utf-8") == "changed\n", "the other copy receives the change")

# 2. both sides changed different files: sync gets and sends
(other / "b.txt").write_text("from other\n", encoding="utf-8")
gc.sendChanges(GIT, other, "Add b")
(local / "c.txt").write_text("from local\n", encoding="utf-8")
gc.addAndCommit(GIT, local, "Add c")
result = gc.sync(GIT, local)
check("received" in result and "sent" in result, f"sync both ways: {result}")
check((local / "b.txt").exists() and gc.getStatus(GIT, local).ahead == 0, "local has b and nothing waiting")

# 3. uncommitted files are kept during sync
git(other, "pull", "-q")
(other / "d.txt").write_text("d\n", encoding="utf-8")
gc.sendChanges(GIT, other, "Add d")
(local / "notes.txt").write_text("work in progress\n", encoding="utf-8")
(local / "a.txt").write_text("changed\nmore\n", encoding="utf-8")
result = gc.sync(GIT, local)
check((local / "d.txt").exists() and (local / "notes.txt").read_text(encoding="utf-8") == "work in progress\n"
      and "more" in (local / "a.txt").read_text(encoding="utf-8"), "uncommitted work survives the sync")

# 4. send only one file
gc.sendChanges(GIT, local, "Notes only", paths=["notes.txt"])
changes = {c["path"] for c in gc.localChanges(GIT, local)}
check(changes == {"a.txt"}, "only the chosen file was sent; the other change waits")
gc.sendChanges(GIT, local, "More a")

# 5. conflict: both change the same line; everything is put back, nothing lost
git(other, "pull", "-q")
(other / "a.txt").write_text("other line\n", encoding="utf-8")
gc.sendChanges(GIT, other, "Other edits a")
(local / "a.txt").write_text("local line\n", encoding="utf-8")
gc.addAndCommit(GIT, local, "Local edits a")
try:
    gc.sync(GIT, local)
    raise AssertionError("conflict not reported")
except gc.GitError as error:
    check("Nothing was lost" in str(error), "conflict explained")
status = gc.getStatus(GIT, local)
check((local / "a.txt").read_text(encoding="utf-8") == "local line\n" and status.ahead == 1
      and not (local / ".git" / "rebase-merge").exists(), "after the conflict the local commit is still there")

# 6. push refused nicely when GitHub is ahead (never forced)
try:
    gc.push(GIT, local)
    raise AssertionError("push should be refused")
except gc.GitError as error:
    check("newer commits" in str(error), "push without force is refused with an explanation")

# 7. a new branch goes to GitHub with tracking
gc.createBranch(GIT, other, "feature/x")
(other / "x.txt").write_text("x\n", encoding="utf-8")
gc.addAndCommit(GIT, other, "X")
check(gc.sync(GIT, other) == "Branch feature/x is now on GitHub.", "new branch published")
check(gc.getStatus(GIT, other).hasUpstream, "the new branch follows GitHub")

# 8. identity, init, origin
fresh = root / "fresh"
fresh.mkdir()
check(gc.initRepository(GIT, fresh) and not gc.initRepository(GIT, fresh), "folder made a repository once")
gc.setIdentity(GIT, fresh, "Test Person", "1+test@users.noreply.github.com")
check(gc.identity(GIT, fresh) == ("Test Person", "1+test@users.noreply.github.com"), "commit identity set")
check(not gc.hasCommits(GIT, fresh), "a new repository has no commits")
# 2.9.2: Sync or Send in a repository with no remote offers Publish instead of git's "'origin' does not appear..."
from ghx import appstate as _appstate, flows as _flows  # noqa: E402
_appstate.gitExe = GIT
_asked = []
_savedFlows = (_flows.confirm, _flows.publish)
_flows.confirm = lambda parent, text: _asked.append(text) or True
_flows.publish = lambda parent, path, onDone=None: _asked.append(("publish", str(path)))
check(_flows.offerPublishWhenNotOnGitHub(None, fresh) and _asked[-1] == ("publish", str(fresh))
      and "not on GitHub yet" in _asked[0], "no remote: Publish is offered")
_flows.confirm, _flows.publish = _savedFlows
try:
    gc.setOrigin(GIT, fresh, "https://example.com/x.git")
    raise AssertionError("non-GitHub origin")
except gc.GitError:
    print("ok: only github.com origins")
gc.setOrigin(GIT, fresh, "https://github.com/me/fresh.git")
check(gc.remoteRepo(GIT, fresh) == ("me", "fresh"), "origin set")
check(not _flows.offerPublishWhenNotOnGitHub(None, fresh), "with a remote, Sync goes on as before")

# 9. sign-in helpers: the token and the Client ID are recognised in copied text
from ghx import auth  # noqa: E402
token = "ghp_" + "A1b2C3d4" * 5
check(auth.findToken(f"Make sure to copy your token now. {token} ") == token, "classic token found in copied text")
check(auth.findToken("github_pat_" + "x" * 70) and not auth.findToken("ghp_short"), "fine-grained token, short refused")
check(auth.findClientId("Client ID Ov23liAbCdEfGh123456 Client secrets") == "Ov23liAbCdEfGh123456", "client ID found")
url = auth.tokenPageUrl("2026-12-02")
check(url.startswith("https://github.com/settings/tokens/new?scopes=repo,notifications,")
      and "admin:ssh_signing_key" in url and "description=GitHub%20Explorer%202026-12-02" in url,
      "token page opens with every permission ticked")
print("SEND TESTS PASSED")
