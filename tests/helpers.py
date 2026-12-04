"""Shared test helpers: import the program's package, find git, make temporary repositories."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from ghx import i18n  # noqa: E402,F401  (installs _ )
from ghx import gitcli  # noqa: E402
from ghx import machine  # noqa: E402

# Tests never touch the real values of the computer (data folder, Client ID): they use their own registry key,
# which is removed when the test ends
machine.KEY = r"Software\GitHubExplorerTest"
import atexit  # noqa: E402
atexit.register(machine.deleteKey)

if os.environ.get("TEST_LANG"):
    i18n.install(os.environ["TEST_LANG"], HERE.parent / "locale")

GIT = gitcli.findGit(os.environ.get("GIT_EXE", ""))
os.environ.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def git(cwd, *args):
    subprocess.run([str(GIT), *args], cwd=str(cwd), check=True, capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def makeRepos():
    """A bare remote with one commit, and clones 'local' and 'other'. Returns the base folder."""
    base = Path(tempfile.mkdtemp(prefix="gdx-test-"))
    git(base, "init", "-q", "--bare", "remote.git", "-b", "main")
    git(base, "clone", "-q", "remote.git", "work")
    work = base / "work"
    git(work, "checkout", "-q", "-b", "main")
    (work / "a.txt").write_text("a\n", encoding="utf-8")
    git(work, "add", ".")
    git(work, "commit", "-qm", "init")
    git(work, "push", "-q", "origin", "HEAD:main")
    git(base, "clone", "-q", "remote.git", "local")
    git(base, "clone", "-q", "remote.git", "other")
    return base


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    print("ok:", label)
