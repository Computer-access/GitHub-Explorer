"""Actions, gists, people and settings, files on GitHub, issue templates and forms, the YAML reader,
the background notification check, bookmarks. Run: python tests/test_more_features.py
"""
import json
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

from helpers import check

from ghx import actions as act
from ghx import gists, miniyaml, notifier, repos, users
from ghx import githubData as gd
from ghx import remoteFiles as rf
from ghx.githubApi import ApiError, GitHubApi
from ghx.store import AddonSettings

PORT = 8791
seen = {"logAuth": "unset", "notifications": 0}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, obj=None, headers=None):
        body = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/repos/o/r/actions/jobs/8/logs":
            return self._send(302, headers={"Location": f"http://127.0.0.1:{PORT}/blob/log.txt"})
        if p == "/blob/log.txt":
            seen["logAuth"] = self.headers.get("Authorization")
            body = b"line 1\nline 2\n"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if p == "/notifications":
            seen["notifications"] += 1
            if self.headers.get("If-Modified-Since") == "T1" and seen["notifications"] == 2:
                return self._send(304, headers={"X-Poll-Interval": "60"})
            items = [{"id": "1", "updated_at": "a", "reason": "subscribed", "subject": {"title": "Old"}}]
            if seen["notifications"] >= 3:
                items += [{"id": "2", "updated_at": "b", "reason": "mention", "subject": {"title": "New"}},
                          {"id": "3", "updated_at": "c", "reason": "subscribed", "subject": {"title": "Other"}}]
            return self._send(200, items, {"Last-Modified": "T1"})
        if p == "/user/starred/o/r":
            return self._send(404, {"message": "Not Found"})
        self._send(404, {"message": "nope"})


srv = HTTPServer(("127.0.0.1", PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
A = GitHubApi("secret-token", apiBase=f"http://127.0.0.1:{PORT}")

# ----- Actions -----
check(act.jobLog(A, "o", "r", 8) == "line 1\nline 2\n", "job log follows the redirect")
check(seen["logAuth"] is None, "the token is NOT sent to the log download server")
run = {"name": "CI", "status": "completed", "conclusion": "failure", "run_number": 4, "event": "push",
       "head_branch": "main", "head_sha": "abcdef12"}
jobs = [{"name": "build", "status": "completed", "conclusion": "failure",
         "steps": [{"number": 1, "name": "Checkout", "status": "completed", "conclusion": "success"},
                   {"number": 2, "name": "Test", "status": "completed", "conclusion": "failure"}]},
        {"name": "lint", "status": "in_progress", "steps": []}]
summary = act.runSummary(run, jobs)
check("CI: failure" in summary and "Step 2 Test: failure" in summary and "Job lint: in progress" in summary,
      "run summary lists every job and step")
check(not A.check("/user/starred/o/r"), "star check: 404 means not starred")


class Rec:
    """A fake API that records calls and answers from a table."""

    def __init__(self, answers=None):
        self.calls = []
        self.answers = answers or {}

    def request(self, method, path, body=None, params=None, rawAccept=None, extraHeaders=None):
        self.calls.append((method, path, body, params))
        answer = self.answers.get((method, path), self.answers.get(path))
        if isinstance(answer, Exception):
            raise answer
        return answer, {}

    def getAll(self, path, params=None, limit=500):
        self.calls.append(("GETALL", path, None, params))
        return self.answers.get(path, [])

    def getPages(self, path, key, params=None, limit=300):
        self.calls.append(("PAGES", path, None, params))
        return (self.answers.get(path) or {}).get(key, [])

    def requestBytes(self, path, params=None, accept=None):
        self.calls.append(("BYTES", path, None, params))
        return self.answers.get(("BYTES", path), b"")

    def graphql(self, query, variables=None):
        self.calls.append(("GRAPHQL", query, variables, None))
        return self.answers.get("graphql", {})


r = Rec()
act.listRuns(r, "o", "r", branch="main", status="failure")
check(r.calls[-1] == ("PAGES", "/repos/o/r/actions/runs", None, {"branch": "main", "status": "failure"}),
      "runs filtered by branch and result")
act.rerun(r, "o", "r", 5, failedOnly=True)
act.cancel(r, "o", "r", 5)
act.dispatch(r, "o", "r", 9, "main")
check([c[1] for c in r.calls[-3:]] == ["/repos/o/r/actions/runs/5/rerun-failed-jobs", "/repos/o/r/actions/runs/5/cancel",
                                       "/repos/o/r/actions/workflows/9/dispatches"], "re-run, cancel, run workflow")

# ----- gists -----
r = Rec({"/gists": {"html_url": "g"}})
gists.createGist(r, "notes.md", "hi", "d", public=False)
check(r.calls[-1][2] == {"description": "d", "public": False, "files": {"notes.md": {"content": "hi"}}}, "new gist")
for bad in (("a/b.md", "x"), ("a.md", "  ")):
    try:
        gists.createGist(r, *bad)
        raise AssertionError("bad gist")
    except ApiError:
        pass
gists.updateGist(r, "abc", "new", "notes.md", "text", "renamed.md")
check(r.calls[-1][2] == {"description": "new", "files": {"notes.md": {"content": "text", "filename": "renamed.md"}}},
      "edit gist")
check("secret, 2 file(s)" in gists.describeGist({"description": "D", "public": False, "files": {"a": {}, "b": {}}}),
      "gist line")

# ----- people and settings -----
cal = {"totalContributions": 5, "weeks": [{"contributionDays": [
    {"date": "2026-11-25", "contributionCount": 0}, {"date": "2026-11-26", "contributionCount": 1},
    {"date": "2026-11-27", "contributionCount": 2}, {"date": "2026-11-28", "contributionCount": 0},
    {"date": "2026-11-29", "contributionCount": 2}, {"date": "2026-11-30", "contributionCount": 0}]}]}
text = users.contributionText(cal)
check("5 contributions" in text and "on 3 days" in text and "Longest streak: 2" in text
      and "Current streak: 1" in text, "contribution graph text")
profile = users.describeUser({"login": "me", "name": "Me", "bio": "Hi", "followers": 2, "following": 3,
                              "public_repos": 4, "html_url": "u"},
                             {"status": {"message": "Busy", "emoji": ":x:", "indicatesLimitedAvailability": True},
                              "pinned": [1, 2], "calendar": cal}, [1])
check("Status: :x: Busy (busy)" in profile and "Email: not public" in profile and "Pinned repositories: 2" in profile,
      "profile text")
r = Rec({"/user/social_accounts": [{"url": "https://a"}, {"url": "https://b"}]})
users.setSocialAccounts(r, ["https://b", "https://c"])
check([(c[0], c[2]) for c in r.calls if c[0] in ("POST", "DELETE")] ==
      [("DELETE", {"account_urls": ["https://a"]}), ("POST", {"account_urls": ["https://c"]})],
      "social links: only the differences are sent")
try:
    users.setSocialAccounts(r, ["https://1", "https://2", "https://3", "https://4", "https://5"])
    raise AssertionError("five links")
except ApiError:
    print("ok: more than four social links refused")
r = Rec({"/search/issues": {"items": [{"number": 1}]}})
users.myWork(r, "me", "review")
check(r.calls[-1][3]["q"] == "is:open is:pr review-requested:me archived:false", "my work: waiting for review")
for kind, key in (("ssh", "AAAA"), ("gpg", "not a key")):
    try:
        users.addKey(r, kind, "t", key)
        raise AssertionError("bad key")
    except ApiError:
        pass
users.addKey(r, "ssh", "laptop", "ssh-ed25519 AAAAC3 me@pc")
check(r.calls[-1][1:3] == ("/user/keys", {"title": "laptop", "key": "ssh-ed25519 AAAAC3 me@pc"}), "add SSH key")
for bad in ("bad name", "-x", ""):
    try:
        users.checkLogin(bad)
        raise AssertionError("bad login")
    except ApiError:
        pass
check(users.checkLogin("@Octo-Cat") == "Octo-Cat", "user names")
users.setStatus(r, "Away", ":palm_tree:", True, "2026-12-01T00:00:00Z")
check(r.calls[-1][2]["input"] == {"message": "Away", "emoji": ":palm_tree:", "limitedAvailability": True,
                                  "expiresAt": "2026-12-01T00:00:00Z"}, "status through GraphQL")
check(repos.parseRepoText("https://github.com/nvaccess/nvda/issues/5") == ("nvaccess", "nvda")
      and repos.parseRepoText("me/repo.git") == ("me", "repo") and repos.parseRepoText("just text") is None,
      "owner/repo from text and links")

# ----- files on GitHub -----
tree = [{"path": "docs/a.md", "sha": "s1", "type": "blob", "mode": "100644"},
        {"path": "docs/img/b.png", "sha": "s2", "type": "blob", "mode": "100644"},
        {"path": "README.md", "sha": "s3", "type": "blob", "mode": "100644"}]
answers = {"/repos/o/r/git/ref/heads/main": {"object": {"sha": "head"}},
           "/repos/o/r/git/commits/head": {"tree": {"sha": "t0"}},
           "/repos/o/r/git/trees/t0": {"tree": tree},
           ("POST", "/repos/o/r/git/trees"): {"sha": "t1"},
           ("POST", "/repos/o/r/git/commits"): {"sha": "c1"}}
r = Rec(answers)
rf.moveItem(r, "o", "r", "main", "docs", "guide", "Move docs")
treeCall = next(c for c in r.calls if c[0] == "POST" and c[1].endswith("/git/trees"))
changes = {(e["path"], e["sha"]) for e in treeCall[2]["tree"]}
check(changes == {("guide/a.md", "s1"), ("guide/img/b.png", "s2"), ("docs/a.md", None), ("docs/img/b.png", None)},
      "move a folder: new paths added, old paths removed, in one tree")
check(r.calls[-1][2] == {"sha": "c1", "force": False}, "branch moved forward, never forced")
r = Rec(answers)
rf.moveItem(r, "o", "r", "main", "README.md", "README-copy.md", "Copy", keepOld=True)
treeCall = next(c for c in r.calls if c[0] == "POST" and c[1].endswith("/git/trees"))
check([(e["path"], e["sha"]) for e in treeCall[2]["tree"]] == [("README-copy.md", "s3")], "duplicate a file")
r = Rec(answers)
rf.deleteItem(r, "o", "r", "main", "docs", "Delete docs")
treeCall = next(c for c in r.calls if c[0] == "POST" and c[1].endswith("/git/trees"))
check(sorted(e["path"] for e in treeCall[2]["tree"] if e["sha"] is None) == ["docs/a.md", "docs/img/b.png"],
      "delete a folder in one commit")
for bad in (("docs", "docs/inner"), ("README.md", "README.md"), ("x/../y", "z")):
    try:
        rf.moveItem(Rec(answers), "o", "r", "main", *bad, "m")
        raise AssertionError("bad move")
    except ApiError:
        pass
print("ok: impossible moves refused")
check(rf.decodeText("ಕನ್ನಡ".encode("utf-8")) == ("ಕನ್ನಡ", True) and rf.decodeText(b"caf\xe9")[1] is False,
      "only UTF-8 files are editable")
check(rf.rawUrl("o", "r", "main", "docs/a b.md") == "https://raw.githubusercontent.com/o/r/main/docs/a%20b.md",
      "raw address")
r = Rec()
rf.createFolder(r, "o", "r", "main", "new", "Create")
check(r.calls[-1][1] == "/repos/o/r/contents/new/.gitkeep", "new folder uses .gitkeep")

# ----- issues: close reason, lock, review, templates and forms -----
r = Rec()
gd.setIssueState(r, "o", "r", 3, "closed", "not_planned")
check(r.calls[-1][2] == {"state": "closed", "state_reason": "not_planned"}, "close as not planned")
gd.setLocked(r, "o", "r", 3, True, "spam")
check(r.calls[-1][:3] == ("PUT", "/repos/o/r/issues/3/lock", {"lock_reason": "spam"}), "lock")
gd.submitReview(r, "o", "r", 4, "APPROVE")
check(r.calls[-1][2] == {"event": "APPROVE", "body": ""}, "approve without text")
try:
    gd.submitReview(r, "o", "r", 4, "REQUEST_CHANGES", "")
    raise AssertionError("empty change request")
except ApiError:
    print("ok: request changes needs text")
base = "/repos/o/r/contents/.github/ISSUE_TEMPLATE"
formYaml = """name: Bug report
description: Tell us
title: "[Bug]: "
labels: [bug, triage]
body:
- type: markdown
  attributes:
    value: |
      Thanks for the report.
      Second line.
- type: input
  id: version
  attributes:
    label: Version
  validations:
    required: true
- type: dropdown
  id: os
  attributes:
    label: Operating system
    options: [
      "Windows 10",
      "Windows 11",
    ]
- type: checkboxes
  id: terms
  attributes:
    label: Checks
    options:
      - label: I searched first
        required: true
      - label: Optional thing
"""
mdTemplate = "---\nname: Feature\nabout: Ask for something\ntitle: '[Feature]'\nlabels: enhancement, idea\n---\n## Idea\n"
r = Rec({base: [{"type": "file", "name": "bug.yml"}, {"type": "file", "name": "feature.md"},
                {"type": "file", "name": "config.yml"}],
         ("BYTES", base + "/bug.yml"): formYaml.encode(), ("BYTES", base + "/feature.md"): mdTemplate.encode(),
         ("BYTES", base + "/config.yml"): b"blank_issues_enabled: false\ncontact_links:\n  - name: Forum\n    url: https://f\n"})
templates, blank, links = gd.issueTemplates(r, "o", "r")
check(blank is False and links == [{"name": "Forum", "url": "https://f"}], "config.yml: no blank issues, contact link")
form = next(t for t in templates if t["kind"] == "form")
md = next(t for t in templates if t["kind"] == "markdown")
check(form["title"] == "[Bug]: " and form["labels"] == ["bug", "triage"] and len(form["form"]) == 4, "issue form read")
check(form["form"][0]["attributes"]["value"] == "Thanks for the report.\nSecond line.\n", "block text kept")
check(form["form"][2]["attributes"]["options"] == ["Windows 10", "Windows 11"], "options over several lines")
check(md["name"] == "Feature" and md["labels"] == ["enhancement", "idea"] and md["body"] == "## Idea\n",
      "markdown template front matter")
answers = {"version": "", "os": "Windows 11", "terms": []}
check(gd.missingAnswers(form["form"], answers) == ["Version", "I searched first"], "required answers found")
answers = {"version": "2026.3", "os": "Windows 11", "terms": ["I searched first"]}
body = gd.formBody(form["form"], answers)
check(body == "### Version\n\n2026.3\n\n### Operating system\n\nWindows 11\n\n### Checks\n\n"
              "- [X] I searched first\n- [ ] Optional thing", "issue text like GitHub's form makes")
check(miniyaml.load("a: 'it''s'\nb: \"x\\ty\"\nc: true # note\nd: ~\n") == {"a": "it's", "b": "x\ty", "c": True,
                                                                         "d": None}, "YAML scalars")
check(miniyaml.load("folded: >\n  one\n  two\n\n  three\n") == {"folded": "one two\n\nthree\n"}, "YAML folded text")

# ----- background notification check -----
opts = {"interval": 60, "involvedOnly": False}
watcher = notifier.NotificationWatcher(lambda: "secret-token", lambda: opts, lambda new: None,
                                       apiFactory=lambda t: GitHubApi(t, apiBase=f"http://127.0.0.1:{PORT}"))
check(watcher.checkOnce() == [], "first check only remembers what is there")
check(watcher.checkOnce() == [] and watcher.pollInterval == 60, "not modified: nothing new, poll interval read")
opts["involvedOnly"] = True
check([n["id"] for n in watcher.checkOnce()] == ["2"], "new notifications, only the one that involves you")
srv.shutdown()

# ----- bookmarks -----
settings = AddonSettings(tempfile.mkdtemp())
check(settings.toggleBookmark("b/x") and settings.toggleBookmark("A/y") and settings.bookmarks() == ["A/y", "b/x"],
      "bookmarks sorted")
settings.renameBookmark("b/x", "b/z")
check(not settings.toggleBookmark("A/y") and settings.bookmarks() == ["b/z"], "bookmark removed and renamed")
check(settings.option("notifyInterval") == 0 and settings.option("markReadOnOpen") is True, "option defaults")
print("ALL MORE-FEATURE TESTS RAN")
