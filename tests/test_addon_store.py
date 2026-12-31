"""Add-on store submission logic: manifest reading, defaults, checks, the form text and address, store versions.

The headings must match what nvaccess/addon-datastore's getData.js reads from the issue. Submissions go only to a
small server on this computer.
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


# ----- 2.15.0: updates, checks before sending, and sending from the program -----
check(store.isPublished("1.2", ["1.2.0"]) and not store.isPublished("1.3", ["1.2.0"]), "1.2 and 1.2.0 are one version")
record = {"URL": "https://github.com/me/demo/releases/download/v1.1/demo-1.1.nvda-addon", "publisher": "My Group",
          "sourceURL": "https://github.com/me/demo", "license": "GPL v3", "licenseURL": "https://x/l",
          "channel": "stable", "displayName": "Demo Add-on", "addonVersionName": "1.1"}
update = store.defaultFields(dict(release, prerelease=False), release["assets"][0], repoInfo, manifest, record)
check(update == {"downloadUrl": fields["downloadUrl"], "sourceUrl": "https://github.com/me/demo",
                 "publisher": "My Group", "channel": "stable", "licenseName": "GPL v3", "licenseUrl": "https://x/l"},
      "an update takes publisher, source and license from the store")
check(store.packageProblems(manifest, ["1.1.0"]) == [], "a new version can go")
check(len(store.packageProblems(manifest, ["1.2.0"])) == 1, "a version that is in the store is stopped")
check(len(store.packageProblems(dict(manifest, version="1.2-beta", name="ಡೆಮೊ"), [], private=True)) == 3,
      "private repository, odd version and odd name are stopped")
known = {(2026, 3, 0): True, (2027, 1, 0): False}
check(store.nvdaVersionProblems({"lastTestedNVDAVersion": "2026.3"}, "stable", known) == [], "a final NVDA version")
check(len(store.nvdaVersionProblems({"lastTestedNVDAVersion": "2027.1"}, "stable", known)) == 1 and
      store.nvdaVersionProblems({"lastTestedNVDAVersion": "2027.1.0"}, "beta", known) == [],
      "an NVDA version that is not final: beta or dev only")
check(len(store.nvdaVersionProblems({"minimumNVDAVersion": "2025.9"}, "dev", known)) == 1, "an unknown NVDA version")
check(len(store.validate(dict(fields, publisher="a ### b"), release)) == 1, "a value cannot break the store's form")

# The real client talks to a small server on this computer that plays GitHub.
import json  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, HTTPServer  # noqa: E402

from ghx import githubApi  # noqa: E402

FORM = """name: Add-on registration
description: Add an NVDA add-on to add-ons datastore
title: "[Submit add-on]: "
labels: [autoSubmissionFromIssue]
assignees:
- nvaccess
body:
# a comment
- type: markdown
  attributes:
    value: |
      Submit an NVDA add-on to datastore.
""" + "".join(f"""- type: {"dropdown" if key == "channel" else "input"}
  id: {fieldId}
  attributes:
    label: {heading}
    description: The URL. It must start with 'https' and so on.
  validations:
    required: true
""" for key, fieldId, heading in store.FIELDS)
ISSUES, REQUESTS = [], []
mode = {"answer": "ok", "form": FORM}


class Server(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, value, status=200):
        raw = value.encode() if isinstance(value, str) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?")[0]
        contents = "/repos/nvaccess/addon-datastore/contents/"
        if path == "/repos/nvaccess/addon-datastore/issues":
            check("creator=me" in self.path and "state=all" in self.path, "only my submissions are asked for")
            self._send(ISSUES)
        elif path == contents + ".github/ISSUE_TEMPLATE/registerAddon.yml":
            self._send(mode["form"])
        elif path == contents + "submitters.json":
            self._send({"7": {"githubName": "me", "addons": ["demoAddon", "gone"]}, "8": {"addons": ["x"]}})
        elif path == contents + "addons/demoAddon":
            self._send([{"name": "1.0.0.json"}, {"name": "1.1.0.json"}])
        elif path == contents + "addons/demoAddon/1.1.0.json":
            self._send(record)
        elif path == "/repos/me/demo/releases":
            self._send([{"id": 2, "tag_name": "v1.3", "draft": True, "assets": release["assets"]},
                        dict(release, id=1, tag_name="v1.2")])
        elif path == "/repos/nvaccess/addon-datastore":
            self._send({"node_id": "R_store"})
        elif path == "/user":
            self._send({"login": "me", "id": 7})
        else:
            self._send({"message": "Not Found"}, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append(body)
        answer = mode["answer"]
        if answer == "restricted":
            self._send({"data": {"createIssue": None}, "errors": [{"type": "FORBIDDEN", "message":
                        "the nvaccess organization has enabled OAuth App access restrictions"}]})
            return
        if answer == "lost":            # the answer never comes, nothing was made
            self._send({"message": "Server Error"}, 502)
            return
        v = body["variables"]
        labels = [] if answer == "noLabel" else ["autoSubmissionFromIssue"]
        ISSUES.insert(0, {"number": 100 + len(ISSUES), "title": v["title"], "body": v["body"].replace("\n", "\r\n"),
                          "state": "open", "html_url": "https://x/issue", "labels": [{"name": n} for n in labels]})
        if answer == "lostAnswer":      # it was made, but the answer never comes
            self._send({"message": "Server Error"}, 502)
            return
        self._send({"data": {"createIssue": {"issue": {"number": ISSUES[0]["number"], "url": "https://x/issue",
                                                      "labels": {"nodes": [{"name": n} for n in labels]}}}}})

    def do_PATCH(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        next(i for i in ISSUES if self.path.endswith(f"/{i['number']}"))["state"] = body["state"]
        self._send({})


server = HTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
api = githubApi.GitHubApi("t", apiBase=f"http://127.0.0.1:{server.server_port}")

check(store.formName(api) == "Add-on registration", "the store's form is read and known")
mine = store.myAddons(api, "me")
check([(a["id"], a["state"], a["version"]) for a in mine] == [("demoAddon", "update", "1.1"), ("gone", "none", "")],
      f"my add-ons in the store, with a release that can be sent (drafts are not): {mine}")
result = store.submit(api, "me", update, manifest)
check(result == {"result": "sent", "number": 100, "url": "https://x/issue"}, f"sent from the program: {result}")
sent = REQUESTS[-1]["variables"]
check(sent["form"] == "Add-on registration" and sent["repo"] == "R_store" and "issueTemplate: $form" in
      REQUESTS[-1]["query"], "the request names the store's form, so GitHub puts the label")
check(sent["body"] == store.submissionText(update) and sent["title"] == "[Submit add-on]: Demo Add-on 1.2",
      "title and text are those of the web form")
check(store.myAddons(api, "me")[0]["state"] == "sent", "the add-on then reads as already sent")
count = len(REQUESTS)
check(store.submit(api, "me", update, manifest)["result"] == "waiting" and len(REQUESTS) == count,
      "the same file is not sent twice while its submission is open")
ISSUES[0]["state"] = "closed"
check(store.submit(api, "me", update, manifest)["result"] == "sent", "after the first was closed it can be sent again")
ISSUES.clear()
mode["answer"] = "restricted"
result = store.submit(api, "me", update, manifest)
check(result["result"] == "refused" and "OAuth App access restrictions" in result["reason"] and not ISSUES,
      "GitHub says no: nothing was sent, and the reason is told")
mode["answer"] = "lost"
check(store.submit(api, "me", update, manifest)["result"] == "unsure", "no answer and nothing found: not certain")
mode["answer"] = "lostAnswer"
check(store.submit(api, "me", update, manifest)["result"] == "sent" and len(ISSUES) == 1,
      "the answer was lost, but the submission is there: sent, once")
ISSUES.clear()
mode["answer"] = "noLabel"
result = store.submit(api, "me", update, manifest)
check(result["result"] == "noLabel" and ISSUES[0]["state"] == "open", "made without the label: told apart from sent")
store.withdraw(api, result["number"])
check(ISSUES[0]["state"] == "closed", "it can be closed again")
count = len(REQUESTS)
for changed in (FORM.replace("Source URL", "Source"), FORM.replace("autoSubmissionFromIssue", "other"), "nonsense",
                FORM + "- type: checkboxes\n  id: terms\n  attributes:\n    label: I agree\n"):
    mode["form"] = changed
    check(store.submit(api, "me", update, manifest)["result"] == "refused" and len(REQUESTS) == count,
          "a form that NV Access changed is never sent from the program")
server.shutdown()
print("ALL STORE TESTS RAN")
