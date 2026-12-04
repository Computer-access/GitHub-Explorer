"""Add-on store submission logic: manifest reading, defaults, checks, the form text and address, store versions.

The headings must match what nvaccess/addon-datastore's getData.js reads from the issue.
Run: python tests/test_addon_store.py
"""
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from helpers import check

from ghx import addonStore as store
from ghx.githubApi import ApiError

folder = Path(tempfile.mkdtemp())
addon = folder / "demo-1.2.nvda-addon"
with zipfile.ZipFile(addon, "w") as archive:
    archive.writestr("manifest.ini", 'name = "demoAddon"\nsummary = "Demo Add-on"\n'
                     'description = """Line one.\nLine two."""\nauthor = "Some Body <someone@example.com>"\n'
                     'version = 1.2\nminimumNVDAVersion = 2024.1\n')
manifest = store.readManifest(addon)
check(manifest["name"] == "demoAddon" and manifest["version"] == "1.2" and manifest["description"] ==
      "Line one.\nLine two.", "manifest read, with quotes and a multi-line description")
check("Minimum NVDA version: 2024.1" in store.describeManifest(manifest), "manifest description")
bad = folder / "bad.nvda-addon"
bad.write_bytes(b"not a zip")
try:
    store.readManifest(bad)
    raise AssertionError("bad file accepted")
except store.StoreError:
    print("ok: a file that is not an add-on is refused")

release = {"prerelease": True, "draft": False, "assets": [
    {"name": "demo-1.2.nvda-addon", "browser_download_url": "https://github.com/me/demo/releases/download/v1.2/demo-1.2.nvda-addon"},
    {"name": "notes.txt"}]}
check([a["name"] for a in store.addonAssets(release)] == ["demo-1.2.nvda-addon"], "only .nvda-addon files offered")
repoInfo = {"html_url": "https://github.com/me/demo", "owner": {"login": "me"}, "license": {"spdx_id": "GPL-2.0"}}
fields = store.defaultFields(release, release["assets"][0], repoInfo, manifest)
check(fields == {"downloadUrl": release["assets"][0]["browser_download_url"], "sourceUrl": "https://github.com/me/demo",
                 "publisher": "Some Body", "channel": "beta", "licenseName": "GPL v2",
                 "licenseUrl": "https://www.gnu.org/licenses/gpl-2.0.html"},
      "defaults: pre-release goes to beta, email removed from publisher, GPL v2")
mit = store.defaultFields({"prerelease": False}, release["assets"][0],
                          dict(repoInfo, license={"spdx_id": "MIT"}), None)
check(mit["channel"] == "stable" and mit["licenseName"] == "MIT" and mit["publisher"] == "me"
      and mit["licenseUrl"].endswith("/LICENSE"), "defaults for another license")
check(store.validate(fields, release) == [], "a correct submission passes")
problems = store.validate(dict(fields, downloadUrl="http://x/a.zip", publisher=" ", channel="nightly"),
                          dict(release, draft=True))
check(len(problems) == 4, f"bad values found: {problems}")

text = store.submissionText(fields)
for heading in ("Download URL", "Source URL", "Publisher", "Channel", "License Name", "License URL"):
    value = text.split("### " + heading)[1].split("###")[0].strip()
    check(value, f"getData.js can read {heading}: {value}")
url = store.submissionUrl(fields, manifest)
query = parse_qs(urlparse(url).query)
check(url.startswith("https://github.com/nvaccess/addon-datastore/issues/new?")
      and query["template"] == ["registerAddon.yml"] and query["download-url"] == [fields["downloadUrl"]]
      and query["channel"] == ["beta"] and query["license-name"] == ["GPL v2"]
      and query["title"] == ["[Submit add-on]: Demo Add-on 1.2"], "form address with every field")


class FakeApi:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def request(self, method, path, body=None, params=None):
        self.calls.append((path, params))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer, {}


api = FakeApi([{"name": "1.10.0.json"}, {"name": "1.2.0.json"}, {"name": "readme.md"}])
check(store.publishedVersions(api, "demoAddon") == ["1.2.0", "1.10.0"], "store versions sorted by number")
check(api.calls[0][0] == "/repos/nvaccess/addon-datastore/contents/addons/demoAddon", "store path")
check(store.publishedVersions(FakeApi(ApiError("x", 404)), "demoAddon") == [], "never published")
check(store.publishedVersions(api, "../x") == [], "odd add-on ids are not looked up")
search = FakeApi({"items": [{"number": 5}]})
check(store.mySubmissions(search, "me") == [{"number": 5}]
      and re.search(r"author:me", search.calls[0][1]["q"]), "your submissions")
print("ALL STORE TESTS RAN")
