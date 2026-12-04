"""Git for Windows download and install (ghx/gitsetup.py) with a fake release, a fake download and a fake
installer run: the right file is chosen, the checksum is enforced, the downloaded file is removed,
errors are explained. Nothing is downloaded or installed. Run: python tests/test_gitsetup.py
"""
import hashlib
import io
import json
import sys

from helpers import check

from ghx import gitsetup
from ghx.gitcli import GitError

PAYLOAD = b"pretend installer" * 1000
GOOD = hashlib.sha256(PAYLOAD).hexdigest()


def release(digest="sha256:" + GOOD, body=""):
    return {"tag_name": "v2.56.1.windows.2", "body": body, "assets": [
        {"name": "Git-2.56.1.2-32-bit.exe", "size": 1, "browser_download_url": "x32"},
        {"name": "MinGit-2.56.1.2-64-bit.zip", "size": 1, "browser_download_url": "zip"},
        {"name": "Git-2.56.1.2-64-bit.exe", "size": len(PAYLOAD), "digest": digest,
         "browser_download_url": "https://github.com/git-for-windows/git/releases/download/x/Git-64.exe"},
        {"name": "Git-2.56.1.2-arm64.exe", "size": 1, "browser_download_url": "arm"},
    ]}


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


opener = lambda url: Response(PAYLOAD)  # noqa: E731
check(gitsetup.chooseInstaller(release(), "64-bit")["name"] == "Git-2.56.1.2-64-bit.exe", "64-bit installer chosen")
check(gitsetup.chooseInstaller(release(), "arm64")["name"] == "Git-2.56.1.2-arm64.exe", "ARM installer chosen")

seen, ran, percents = [], [], []
version = gitsetup.installLatest(progress=percents.append, fetch=lambda url: json.dumps(release()).encode(),
                                 opener=opener, run=lambda path: (ran.append(path), seen.append(path.read_bytes()),
                                                                  0)[2])
check(version == "2.56.1" and seen == [PAYLOAD], "the checked installer is run, version reported")
check(not ran[0].exists() and not ran[0].parent.exists(), "the downloaded installer is removed afterwards")
check(percents and percents[-1] == 100, "download progress is reported")

# the checksum from the release notes table is used when the asset has none
body = "| Git-2.56.1.2-64-bit.exe | " + GOOD + " |"
check(gitsetup.expectedHash(release(digest="", body=body), release()["assets"][2]) == GOOD, "checksum from notes")

for label, rel, run, words in [
    ("wrong checksum", release(digest="sha256:" + "0" * 64), lambda p: 0, "does not match"),
    ("no checksum", release(digest=""), lambda p: 0, "no checksum"),
    ("installer failed", release(), lambda p: 5, "code 5"),
]:
    try:
        gitsetup.installLatest(fetch=lambda url, r=rel: json.dumps(r).encode(), opener=opener, run=run)
        raise AssertionError(label)
    except GitError as error:
        check(words in str(error), f"{label}: {error}")


def offline(url):
    raise OSError("no network")


try:
    gitsetup.installLatest(fetch=offline)
    raise AssertionError("offline")
except GitError as error:
    check("internet" in str(error), "no internet is explained")
print("GIT SETUP TESTS PASSED")
sys.exit(0)
