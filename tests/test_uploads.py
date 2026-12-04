"""Release uploads: replacing a file with the same name, folders zipped, one failed file does not stop
the others; GitHub's detailed error reasons in messages; the files-and-folders mix for repository uploads.

Run: python tests/test_uploads.py
"""
import json
import tempfile
import zipfile
from pathlib import Path

from helpers import check

from ghx import flows
from ghx import githubData as gd
from ghx.githubApi import ApiError, _errorMessage

# GitHub's detailed reasons are now in the message
body = json.dumps({"message": "Validation Failed",
                   "errors": [{"resource": "ReleaseAsset", "code": "already_exists", "field": "name"}]}).encode()
check(_errorMessage(422, body) == "GitHub rejected the data. Validation Failed: name already exists",
      "422 explains what is wrong")
body = json.dumps({"message": "Validation Failed", "errors": [{"message": "tag_name is not a valid tag"}]}).encode()
check("tag_name is not a valid tag" in _errorMessage(422, body), "custom error text shown")

calls = []
existing = {"demo.nvda-addon": 50}


def fakeList(api, owner, repo, releaseId):
    return [{"name": n, "id": i} for n, i in existing.items()]


def fakeDelete(api, owner, repo, assetId):
    calls.append(("delete", assetId))


def fakeUpload(api, owner, repo, releaseId, path, progress=None):
    name = Path(path).name
    if name == "broken.txt":
        raise ApiError("GitHub could not be reached. Check your internet connection.")
    if name.endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            calls.append(("zip", name, sorted(n for n in archive.namelist() if not n.endswith("/"))))
    calls.append(("upload", name))


flows.rel.listAssets = fakeList
flows.data.deleteAsset = fakeDelete
flows.data.uploadAsset = fakeUpload

work = Path(tempfile.mkdtemp())
addon = work / "demo.nvda-addon"
addon.write_bytes(b"PK")
notes = work / "notes.txt"
notes.write_text("n", encoding="utf-8")
broken = work / "broken.txt"
broken.write_text("b", encoding="utf-8")
folder = work / "extras"
(folder / "sub").mkdir(parents=True)
(folder / "a.txt").write_text("a", encoding="utf-8")
(folder / "sub" / "b.txt").write_text("b", encoding="utf-8")

uploaded, failed = flows._uploadAssets(None, "o", "r", 1, [str(addon), str(notes), str(folder), str(broken)],
                                       {"demo.nvda-addon"}, None)
check(("delete", 50) in calls and ("upload", "demo.nvda-addon") in calls, "same name: old file replaced")
check(("zip", "extras.zip", ["a.txt", "sub/b.txt"]) in calls, "a folder is zipped with its sub folders")
check(uploaded == ["demo.nvda-addon", "notes.txt", "extras.zip"], "files and a folder uploaded together")
check(failed and failed[0][0] == "broken.txt", "one failed file is reported, the others still upload")
calls.clear()
uploaded, failed = flows._uploadAssets(None, "o", "r", 1, [str(addon)], set(), None)
check(not uploaded and "already in the release" in failed[0][1] and not calls, "not replaced unless agreed")
check("Not attached: broken.txt" in flows._uploadReport((["x"], [("broken.txt", "offline")])), "report text")

pairs = gd.collectUploads([str(folder), str(notes), str(work / "extras")], "docs")
check(sorted(p for _l, p in pairs) == ["docs/extras/a.txt", "docs/extras/sub/b.txt", "docs/notes.txt"],
      "repository upload: files and folders together, no duplicates of the same file")
print("UPLOAD TESTS PASSED")
