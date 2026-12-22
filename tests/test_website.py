"""Website menu (2.11.0): the preview server on this computer and the GitHub Pages calls (with a fake API).

Run: python tests/test_website.py   (nothing is sent to GitHub; the preview server listens on 127.0.0.1 only)
"""
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from helpers import check

from ghx import website
from ghx.githubApi import ApiError

# ----- finding the website folder -----
base = Path(tempfile.mkdtemp(prefix="gdx-site-"))
try:
    check(website.siteFolders(base) == [], "no index.html: no website folder")
    (base / "docs").mkdir()
    (base / "docs" / "index.html").write_text("<h1>docs</h1>", encoding="utf-8")
    (base / "_site").mkdir()
    (base / "_site" / "index.html").write_text("<h1>built</h1>", encoding="utf-8")
    (base / "build").mkdir()                       # no index.html: not offered
    check([f.name for f in website.siteFolders(base)] == ["_site", "docs"], "build folders in their order")
    (base / "index.html").write_text("<h1>root</h1>", encoding="utf-8")
    check(website.siteFolders(base)[0] == base, "the repository folder comes first")

    # ----- the preview server: the site at /, a free port, no reload -----
    def get(url):
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode("utf-8"), response.headers

    address, note = website.startPreview(base / "_site")
    check(address.startswith("http://127.0.0.1:") and note == "", "the preview listens on this computer only")
    status, body, headers = get(address)
    check("built" in body, "the preview serves the chosen folder")
    check(headers.get("Cache-Control") == "no-store", "the browser always gets the newest build")
    check(website.RELOAD_PATH not in body, "no reload script when reload is off")
    (base / "_site" / "index.html").write_text("<h1>rebuilt</h1>", encoding="utf-8")
    check("rebuilt" in get(address)[1], "a new build shows without restarting")
    check(website.startPreview(base / "_site")[0] == address, "the same folder keeps its server")
    other = website.startPreview(base / "docs")[0]
    check(other != address and len(website.runningPreviews()) == 2, "another folder gets its own server")
    try:
        with urllib.request.urlopen(address + "..%2Findex.html", timeout=5) as response:
            outside = "root" in response.read().decode("utf-8", "replace")
    except OSError:
        outside = False
    check(not outside, "files outside the folder are not served")
    (base / "_site" / "app.js").write_text("let a = 1;", encoding="utf-8")
    (base / "_site" / "about.html").write_text("<p>about</p>", encoding="utf-8")
    check(get(address + "app.js")[2].get("Content-Type", "").startswith("text/javascript"),
          "scripts are sent as JavaScript whatever Windows says")
    check("about" in get(address + "about")[1], "/about finds about.html, as on GitHub Pages")
    (base / "_site" / "404.html").write_text("<p>no such page</p>", encoding="utf-8")
    try:
        urllib.request.urlopen(address + "missing", timeout=5)
        missing = None
    except urllib.error.HTTPError as error:
        missing = (error.code, error.read().decode("utf-8"))
    check(missing == (404, "<p>no such page</p>"), "a missing page shows the site's 404.html")
    check(website.stopPreviews() == 2 and website.runningPreviews() == [], "Stop the previews stops them all")
    try:
        urllib.request.urlopen(address, timeout=2)
        stopped = False
    except OSError:
        stopped = True
    check(stopped, "a stopped preview no longer answers")
    check(website.stopPreviews() == 0, "stopping again: nothing was running")

    # ----- like GitHub Pages: /<repository>/, a fixed port, reload -----
    import socket
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]           # a port another program holds
    probe.listen()
    try:
        address, note = website.startPreview(base / "_site", "mysite", True, port, True, True)
        check(address == f"http://127.0.0.1:{port + 1}/mysite/" and str(port) in note,
              "a taken port: the next one is used and the user is told")
    finally:
        probe.close()
    status, body, _headers = get(address)
    check("rebuilt" in body and website.RELOAD_PATH in body and body.index(website.RELOAD_PATH) > body.index("rebuilt"),
          "the page gets the reload script")
    check(get(address[:-1])[0] == 200, "/mysite goes on to /mysite/")
    second, _note = website.startPreview(base / "docs", "other", True, port, True, True)
    check(second == f"http://127.0.0.1:{port + 1}/other/", "another repository shares the same server")
    check("/mysite/" in get(f"http://127.0.0.1:{port + 1}/")[1], "the start page lists the previews")
    root, _note = website.startPreview(base, "me.github.io", True, port, True, True)
    check(root == f"http://127.0.0.1:{port}/", "a name.github.io site is at /, as on GitHub Pages")
    stampUrl = f"http://127.0.0.1:{port + 1}{website.RELOAD_PATH}?site=/mysite/"
    before = get(stampUrl)[1]
    time.sleep(1.1)
    (base / "_site" / "new.css").write_text("p {}", encoding="utf-8")
    check(get(stampUrl)[1] != before, "a changed file changes what the reload script asks for")
    check(website.stopPreviews() == 3, "Stop the previews stops every site")
finally:
    shutil.rmtree(base, ignore_errors=True)


# ----- GitHub Pages with a fake API -----
class FakeApi:
    def __init__(self, site=None, build=None):
        self.site, self.build, self.calls = site, build, []

    def request(self, method, path, body=None, **kw):
        self.calls.append((method, path, body))
        if method == "GET" and path.endswith("/pages"):
            if self.site is None:
                raise ApiError("Not found", 404)
            return self.site, {}
        if method == "GET" and path.endswith("/builds/latest"):
            if self.build is None:
                raise ApiError("Not found", 404)
            return self.build, {}
        if method == "POST" and path.endswith("/pages"):
            return {"html_url": "https://me.github.io/site/"}, {}
        return None, {}


api = FakeApi()
check(website.getPages(api, "me", "my site") is None, "no Pages site: None, not an error")
check(api.calls[0][1] == "/repos/me/my%20site/pages", "the names are quoted in the address")
try:
    website.getPages(type("Broken", (), {"request": lambda self, *a, **k: (_ for _ in ()).throw(
        ApiError("refused", 403))})(), "me", "site")
    raised = False
except ApiError:
    raised = True
check(raised, "other errors still reach the user")

api = FakeApi()
result = website.turnOn(api, "me", "site", False, "gh-pages", "/docs")
check(api.calls[-1] == ("POST", "/repos/me/site/pages",
                        {"build_type": "legacy", "source": {"branch": "gh-pages", "path": "/docs"}}),
      "turn on from a branch and folder")
check(result["html_url"] == "https://me.github.io/site/", "the address comes back")
website.turnOn(api, "me", "site", True)
check(api.calls[-1][2] == {"build_type": "workflow"}, "turn on from a workflow")
website.change(api, "me", "site", False, "main", "/")
check(api.calls[-1][0] == "PUT" and api.calls[-1][2]["source"] == {"branch": "main", "path": "/"}, "change")
website.turnOff(api, "me", "site")
check(api.calls[-1][:2] == ("DELETE", "/repos/me/site/pages"), "turn off")
website.requestBuild(api, "me", "site")
check(api.calls[-1][:2] == ("POST", "/repos/me/site/pages/builds"), "build again")
check(website.latestBuild(FakeApi(), "me", "site") is None, "no build yet: None")

# ----- the status text -----
check(website.describe(None) == "GitHub Pages is off for this repository.", "status of a repository without Pages")
text = website.describe({"html_url": "https://me.github.io/site/", "status": "built", "build_type": "legacy",
                         "source": {"branch": "main", "path": "/docs"}, "https_enforced": True},
                        {"status": "errored", "updated_at": "2026-12-14T10:20:30Z",
                         "error": {"message": "Page build failed."}})
for part in ("https://me.github.io/site/", "published", "main", "/docs", "HTTPS: on", "2026-12-14 10:20",
             "Page build failed."):
    check(part in text, f"the status says {part}")
text = website.describe({"html_url": "u", "build_type": "workflow", "cname": "example.org", "public": False})
check("GitHub Actions" in text and "example.org" in text and "access" in text, "status of a workflow site")

# ----- the menu -----
import wx  # noqa: E402
app = wx.App(False)
title, items = website.menu(None, lambda r: ("me", "site"), lambda: api, localPathOf=lambda r: r["path"])
labels = [getattr(a, "label", None) for a in items]
check(title == "&Website", "the submenu is called Website")
check(labels[:3] == ["Preview on this computer", "Stop the previews", "Preview settings..."],
      "a local repository can be previewed, with its settings")
check("Publish with GitHub Pages..." in labels and "Open the website" in labels, "Pages commands in the menu")
_title, remoteItems = website.menu(None, lambda r: ("me", "site"), lambda: api)
check("Preview on this computer" not in [getattr(a, "label", None) for a in remoteItems],
      "no preview for a repository that is only on GitHub")
_title, windowItems = website.menu(None, lambda r: ("me", "site"), lambda: api, needsItem=False)
check(all(not a.needsItem for a in windowItems if hasattr(a, "needsItem")), "the repository window needs no item")
app.Destroy()
print("WEBSITE TEST PASSED")
sys.exit(0)
