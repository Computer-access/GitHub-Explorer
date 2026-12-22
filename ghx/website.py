# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Websites (2.11.0): preview a built website on this computer, and publish a repository as a website with
GitHub Pages.

Preview: a small web server on 127.0.0.1 (only this computer can reach it) serves the website's folder, and the
browser opens it. The folder is the repository folder when it has index.html, else the first of the usual build
folders (_site, site, dist, build, public, docs, out, www) that has one; when there are several, the user chooses.
GitHub Explorer does not build the website: run the site's own build first (Jekyll, MkDocs, npm run build...).
The server stays until GitHub Explorer closes or the user stops it (Website, Stop the previews).

Preview settings (2.13.0, Website, Preview settings):
- address like GitHub Pages: the site is at http://127.0.0.1:<port>/<repository>/, so links such as
  /<repository>/css/site.css work as they do on GitHub Pages; several repositories share one server. A
  <name>.github.io repository is at the start (/), as on GitHub Pages. The other choice serves every site at /.
- the same port every time (8000 at first), so a bookmark keeps working; when another program holds it, the next
  free one is used and the user is told.
- reload: every web page gets a small script that asks the server once a second whether a file of the site
  changed, and reloads the page when one did.
Like GitHub Pages, /about also finds about.html, and a missing page shows the site's 404.html.

GitHub Pages: turn on (from a branch and folder, or from a GitHub Actions workflow), change, turn off, see the
status and the last build, ask for a new build, open and copy the address.
"""

import http.server
import os
import socket
import socketserver
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

BUILD_FOLDERS = ("_site", "site", "dist", "build", "public", "docs", "out", "www")
PAGE_FOLDERS = ("/", "/docs")       # the folders GitHub Pages can publish from a branch
DEFAULT_PORT = 8000
PORT_TRIES = 20                     # a fixed port that is taken: the next ones are tried
RELOAD_PATH = "/__ghexplorer_reload__"
SKIP_FOLDERS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".sass-cache", ".jekyll-cache"}
MAX_WATCHED_FILES = 20000

# Windows can map .js to text/plain in the registry; browsers then refuse module scripts. These are fixed here.
TYPES = {
    ".html": "text/html", ".htm": "text/html", ".css": "text/css", ".js": "text/javascript",
    ".mjs": "text/javascript", ".json": "application/json", ".map": "application/json",
    ".webmanifest": "application/manifest+json", ".xml": "application/xml", ".svg": "image/svg+xml",
    ".wasm": "application/wasm", ".txt": "text/plain; charset=utf-8", ".md": "text/markdown; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon", ".woff": "font/woff",
    ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg", ".wav": "audio/wav", ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf",
}

RELOAD_SCRIPT = (
    '<script>/* GitHub Explorer preview: reload when the site changes */(function(){var seen=null;'
    'function check(){fetch("' + RELOAD_PATH + '?site=%s",{cache:"no-store"}).then(function(r){return r.text()})'
    '.then(function(t){if(seen===null){seen=t}else if(t!==seen){location.reload();return}setTimeout(check,1000)})'
    '.catch(function(){setTimeout(check,3000)})}check()})();</script>')

# ----------------------------------------------------------------
# preview on this computer
# ----------------------------------------------------------------

_servers = []   # the running _Server objects
_lock = threading.Lock()


def siteFolders(path):
    """The folders of a repository that hold a built website (an index.html), the repository folder first."""
    root = Path(path)
    found = []
    if (root / "index.html").is_file():
        found.append(root)
    for name in BUILD_FOLDERS:
        folder = root / name
        if (folder / "index.html").is_file():
            found.append(folder)
    return found


class _Server(http.server.ThreadingHTTPServer):
    # HTTPServer turns SO_REUSEADDR on; on Windows that lets a second server take a port that is already in use,
    # and the browser then reaches either one. A taken port must fail, so the next one is tried.
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, port, pagesStyle, reload):
        self.mounts = {}            # "/" or "/<name>/" -> resolved folder (str)
        self.pagesStyle = pagesStyle
        self.reload = reload
        self._stamps = {}           # folder -> (time checked, stamp)
        super().__init__(("127.0.0.1", port), _Handler)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True, name="website preview")
        self.thread.start()

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # HTTPServer.server_bind asks the name service for the computer's name (socket.getfqdn), which can take
        # seconds on Windows; the address is known
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    @property
    def port(self):
        return self.server_address[1]

    def stamp(self, folder):
        """Something that changes when a file of folder is added, removed or saved (checked at most once a
        second however many pages ask)."""
        now = time.monotonic()
        with _lock:
            last = self._stamps.get(folder)
            if last and now - last[0] < 0.8:
                return last[1]
        newest, count = 0.0, 0
        for top, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in SKIP_FOLDERS]
            for name in files:
                try:
                    newest = max(newest, os.stat(os.path.join(top, name)).st_mtime)
                except OSError:
                    continue
                count += 1
            if count > MAX_WATCHED_FILES:
                break
        value = f"{newest:.3f}-{count}"
        with _lock:
            self._stamps[folder] = (now, value)
        return value


class _Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **TYPES}

    def log_message(self, format, *args):  # noqa: A002 - the name comes from the base class
        pass

    def end_headers(self):
        # always the newest files: a preview is looked at again after each build
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        self._handle(True)

    def do_HEAD(self):
        self._handle(False)

    def _handle(self, withBody):
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        server = self.server
        if path == RELOAD_PATH:
            prefix = (parse_qs(parts.query).get("site") or ["/"])[0]
            folder = server.mounts.get(prefix)
            if not folder:
                return self._send(404, b"", "text/plain", withBody)
            return self._send(200, server.stamp(folder).encode("ascii"), "text/plain", withBody)
        match = None
        for prefix in sorted(server.mounts, key=len, reverse=True):
            if path.startswith(prefix) or path + "/" == prefix:
                match = prefix
                break
        if match is None:
            if path == "/":
                return self._listing(withBody)
            return self._send(404, b"Not found", "text/plain", withBody)
        if path + "/" == match:
            return self._redirect(quote(match) + (f"?{parts.query}" if parts.query else ""))
        folder = server.mounts[match]
        rest = path[len(match):]
        target = os.path.normpath(os.path.join(folder, rest))
        try:
            inside = os.path.commonpath([folder, target]) == folder
        except ValueError:      # another drive
            inside = False
        if not inside:
            return self._send(404, b"Not found", "text/plain", withBody)
        if os.path.isdir(target):
            if not path.endswith("/"):
                return self._redirect(quote(path + "/") + (f"?{parts.query}" if parts.query else ""))
            for index in ("index.html", "index.htm"):
                if os.path.isfile(os.path.join(target, index)):
                    return self._html(os.path.join(target, index), 200, match, withBody)
            return self._passOn(folder, rest, parts.query, withBody)     # a folder list
        if not os.path.isfile(target) and not os.path.splitext(target)[1] and os.path.isfile(target + ".html"):
            target += ".html"   # /about finds about.html, as on GitHub Pages
        if os.path.isfile(target):
            if os.path.splitext(target)[1].lower() in (".html", ".htm"):
                return self._html(target, 200, match, withBody)
            return self._passOn(folder, os.path.relpath(target, folder).replace(os.sep, "/"), parts.query, withBody)
        missing = os.path.join(folder, "404.html")
        if os.path.isfile(missing):
            return self._html(missing, 404, match, withBody)
        return self._send(404, b"Not found", "text/plain", withBody)

    def _passOn(self, folder, rest, query, withBody):
        """Let the standard handler send a file or a folder list."""
        self.directory = folder
        self.path = quote("/" + rest.lstrip("/")) + (f"?{query}" if query else "")
        if withBody:
            super().do_GET()
        else:
            super().do_HEAD()

    def _html(self, file, status, prefix, withBody):
        try:
            with open(file, "rb") as stream:
                data = stream.read()
        except OSError:
            return self._send(404, b"Not found", "text/plain", withBody)
        if self.server.reload and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            script = (RELOAD_SCRIPT % quote(prefix)).encode("ascii")
            end = data.lower().rfind(b"</body")
            data = data[:end] + script + data[end:] if end >= 0 else data + script
        self._send(status, data, "text/html", withBody)

    def _listing(self, withBody):
        """The start page of a server shared by several repositories: a link to each."""
        import html
        links = "".join(f'<li><a href="{quote(prefix)}">{html.escape(prefix.strip("/") or "/")}</a></li>'
                        for prefix in sorted(self.server.mounts.copy()))
        page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Website previews</title></head>'
                f'<body><h1>Website previews</h1><ul>{links}</ul></body></html>')
        self._send(200, page.encode("utf-8"), "text/html; charset=utf-8", withBody)

    def _redirect(self, location):
        self.send_response(301)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send(self, status, data, contentType, withBody):
        self.send_response(status)
        self.send_header("Content-Type", contentType)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if withBody:
            self.wfile.write(data)


def _address(server, prefix):
    return f"http://127.0.0.1:{server.port}{quote(prefix)}"


def _newServer(port, fixedPort, pagesStyle, reload):
    """A new server; with fixedPort, port or the next free one. Returns (server, note for the user or "")."""
    if fixedPort:
        ours = {s.port for s in _servers}
        for candidate in range(port, min(port + PORT_TRIES, 65536)):
            if candidate in ours:
                continue
            try:
                server = _Server(candidate, pagesStyle, reload)
            except OSError:
                continue
            note = "" if candidate == port or port in ours else _(
                "Port {port} is used by another program; the preview uses port {used}.").format(
                port=port, used=candidate)
            return server, note
    return _Server(0, pagesStyle, reload), ""


def startPreview(folder, name=None, pagesStyle=False, port=DEFAULT_PORT, fixedPort=False, reload=False):
    """Serve folder on 127.0.0.1 and return (address, note). name is the repository's name: with pagesStyle the
    site is at /<name>/ as on GitHub Pages (a <name>.github.io site at /), on a server that all such sites share.
    The same folder in the same place keeps its server. note says when the chosen port was taken."""
    key = str(Path(folder).resolve())
    shared = bool(pagesStyle and name and not name.lower().endswith(".github.io"))
    prefix = f"/{name}/" if shared else "/"
    with _lock:
        alive = [s for s in _servers if s.thread.is_alive()]
        _servers[:] = alive
    for server in alive:
        if server.mounts.get(prefix) == key and server.reload == reload:
            return _address(server, prefix), ""
    if shared:
        for server in alive:
            if server.pagesStyle and server.reload == reload:
                server.mounts[prefix] = key     # a site of the same name from another folder replaces it
                return _address(server, prefix), ""
    server, note = _newServer(port, fixedPort, shared, reload)
    server.mounts[prefix] = key
    with _lock:
        _servers.append(server)
    return _address(server, prefix), note


def runningPreviews():
    """(folder, address) of the previews that run now."""
    with _lock:
        servers = [s for s in _servers if s.thread.is_alive()]
    return [(folder, _address(s, prefix)) for s in servers for prefix, folder in sorted(s.mounts.items())]


def stopPreviews():
    """Stop every preview. Returns how many were running."""
    with _lock:
        running = list(_servers)
        _servers.clear()
    count = 0
    for server in running:
        count += len(server.mounts)
        server.shutdown()
        server.server_close()
    return count


def previewOptions():
    """The preview settings: (pagesStyle, fixedPort, port, reload)."""
    from . import appstate
    s = appstate.settings
    port = s.option("previewPort")
    if not 1024 <= port <= 65535:
        port = DEFAULT_PORT
    return s.option("previewPagesStyle"), s.option("previewFixedPort"), port, s.option("previewReload")


def previewSettings(parent):
    """Website, Preview settings: the recommended choice is first in each list."""
    import ui
    import wx
    from . import appstate
    from .forms import FormDialog
    pagesStyle, fixedPort, port, reload = previewOptions()

    def validate(v):
        text = v["port"].strip()
        if v["portKind"] == 0 and not (text.isdigit() and 1024 <= int(text) <= 65535):
            return _("The port number must be from 1024 to 65535.")
        return None

    with FormDialog(parent, _("Preview settings"), [
        ("address", "choice", _("&Address of the preview"), 0 if pagesStyle else 1,
         [_("Like GitHub Pages: http://127.0.0.1:{port}/repository/ (recommended)").format(port=port),
          _("The website at the start: http://127.0.0.1:{port}/").format(port=port)]),
        ("portKind", "choice", _("&Port"), 0 if fixedPort else 1,
         [_("The same port every time, so bookmarks keep working (recommended)"), _("A free port each time")]),
        ("port", "text", _("Port &number (1024 to 65535)"), str(port)),
        ("reload", "check", _("&Reload the page in the browser when a file of the website changes"), reload),
    ], okLabel=_("&Save"), validate=validate) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return False
        v = dlg.values()
    s = appstate.settings
    newPort = int(v["port"].strip()) if v["port"].strip().isdigit() else port
    new = (v["address"] == 0, v["portKind"] == 0, newPort, bool(v["reload"]))
    s.set("previewPagesStyle", new[0])
    s.set("previewFixedPort", new[1])
    s.set("previewPort", new[2])
    s.set("previewReload", new[3])
    if new != (pagesStyle, fixedPort, port, reload) and runningPreviews():
        stopPreviews()
        ui.message(_("Settings saved. The running previews were stopped; start the preview again to use them."))
    else:
        ui.message(_("Settings saved."))
    return True


# ----------------------------------------------------------------
# GitHub Pages (REST API)
# ----------------------------------------------------------------

def _pagesPath(owner, repo):
    from urllib.parse import quote
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pages"


def getPages(api, owner, repo):
    """The repository's GitHub Pages site, or None when it has none."""
    from .githubApi import ApiError
    try:
        data, _headers = api.request("GET", _pagesPath(owner, repo))
        return data
    except ApiError as error:
        if error.status == 404:
            return None
        raise


def _body(fromWorkflow, branch, folder):
    if fromWorkflow:
        return {"build_type": "workflow"}
    return {"build_type": "legacy", "source": {"branch": branch, "path": folder}}


def turnOn(api, owner, repo, fromWorkflow, branch="", folder="/"):
    data, _headers = api.request("POST", _pagesPath(owner, repo), body=_body(fromWorkflow, branch, folder))
    return data


def change(api, owner, repo, fromWorkflow, branch="", folder="/"):
    api.request("PUT", _pagesPath(owner, repo), body=_body(fromWorkflow, branch, folder))


def turnOff(api, owner, repo):
    api.request("DELETE", _pagesPath(owner, repo))


def latestBuild(api, owner, repo):
    """The last build of a site built from a branch, or None (none yet, or built by a workflow)."""
    from .githubApi import ApiError
    try:
        data, _headers = api.request("GET", _pagesPath(owner, repo) + "/builds/latest")
        return data
    except ApiError as error:
        if error.status == 404:
            return None
        raise


def requestBuild(api, owner, repo):
    api.request("POST", _pagesPath(owner, repo) + "/builds")


def describe(site, build=None):
    """The status of a Pages site as lines of text for the user."""
    if not site:
        return _("GitHub Pages is off for this repository.")
    lines = [_("Address: {url}").format(url=site.get("html_url") or "")]
    status = site.get("status")
    if status:
        lines.append(_("Status: {status}").format(status={
            "built": _("published"), "building": _("being built"), "errored": _("the build failed"),
            "queued": _("waiting to be built")}.get(status, status)))
    if site.get("build_type") == "workflow":
        lines.append(_("Built by a GitHub Actions workflow (see the Actions view of the repository)."))
    else:
        source = site.get("source") or {}
        lines.append(_("Published from branch {branch}, folder {folder}").format(
            branch=source.get("branch", "?"), folder=source.get("path", "/")))
    if site.get("cname"):
        lines.append(_("Own domain: {name}").format(name=site["cname"]))
    lines.append(_("HTTPS: on") if site.get("https_enforced") else _("HTTPS: not enforced"))
    if site.get("public") is False:
        lines.append(_("Only people with access to the repository can see it."))
    if build:
        when = (build.get("updated_at") or build.get("created_at") or "").replace("T", " ").replace("Z", "")[:16]
        lines.append(_("Last build: {status}, {when}").format(status=build.get("status", "?"), when=when))
        message = (build.get("error") or {}).get("message")
        if message:
            lines.append(_("Build error: {message}").format(message=message))
    return "\n".join(lines)


# ----------------------------------------------------------------
# what the menus start
# ----------------------------------------------------------------

def previewFolder(parent, path, name=None):
    """Website, Preview on this computer: find the built website in a local repository and open it. name is the
    repository's name on GitHub (the folder's name when it has none)."""
    import ui
    import wx
    from .common import openInBrowser
    from .forms import pickOne, showError
    folders = siteFolders(path)
    if len(folders) > 1:
        names = [_("The repository folder") if f == Path(path) else f.name for f in folders]
        index = pickOne(parent, _("Which folder holds the website?"), names)
        if index is None:
            return
        folder = folders[index]
    elif folders:
        folder = folders[0]
    else:
        message = _("No built website (index.html) was found in the repository folder or in {folders}. Build the "
                    "website first, or choose its folder.").format(folders=", ".join(BUILD_FOLDERS))
        with wx.DirDialog(parent, message, defaultPath=str(path),
                          style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            folder = Path(dlg.GetPath())
        if not (folder / "index.html").is_file() and not any(folder.glob("*.htm*")):
            showError(parent, _("This folder has no web pages (.html files)."))
            return
    pagesStyle, fixedPort, port, reload = previewOptions()
    try:
        address, note = startPreview(folder, name or Path(path).name, pagesStyle, port, fixedPort, reload)
    except OSError as error:
        showError(parent, _("The preview could not start: {err}").format(err=error))
        return
    ui.message(" ".join(filter(None, (note, _("Preview opened in the browser: {address}").format(address=address)))))
    openInBrowser(address)


def stopAllPreviews(parent):
    import ui
    count = stopPreviews()
    ui.message(_("Previews stopped.") if count else _("No preview is running."))


def _withSite(parent, api, owner, repo, then):
    """Load the Pages site and its last build, then call then(site, build) on the UI thread."""
    from .common import runAsync
    from .forms import showError

    def work():
        site = getPages(api, owner, repo)
        build = latestBuild(api, owner, repo) if site and site.get("build_type") != "workflow" else None
        return site, build

    def done(result, error):
        if error:
            showError(parent, error)
            return
        then(*result)
    runAsync(parent, work, done)


def showStatus(parent, api, owner, repo):
    from .forms import showInfo
    _withSite(parent, api, owner, repo,
              lambda site, build: showInfo(parent, describe(site, build), _("Website of {repo}").format(repo=repo)))


def openSite(parent, api, owner, repo, copy=False):
    import ui
    from .common import copyAndSay, openInBrowser

    def then(site, _build):
        if not site or not site.get("html_url"):
            ui.message(_("GitHub Pages is off for this repository."))
        elif copy:
            copyAndSay(site["html_url"])
        else:
            openInBrowser(site["html_url"])
    _withSite(parent, api, owner, repo, then)


def rebuild(parent, api, owner, repo):
    import ui
    from .common import afterWork, runAsync

    def then(site, _build):
        if not site:
            ui.message(_("GitHub Pages is off for this repository."))
            return
        if site.get("build_type") == "workflow":
            ui.message(_("This website is built by a GitHub Actions workflow: run the workflow again in the "
                         "Actions view."))
            return
        runAsync(parent, lambda: requestBuild(api, owner, repo),
                 afterWork(parent, _("A new build was asked for. The website changes in a minute or two.")))
    _withSite(parent, api, owner, repo, then)


def setUp(parent, api, owner, repo):
    """Website, Publish with GitHub Pages: turn it on, change where it comes from, or turn it off."""
    from .common import runAsync
    from .forms import showError
    from . import repos as repoApi

    def work():
        return (getPages(api, owner, repo), repoApi.getRepository(api, owner, repo),
                repoApi.listRemoteBranches(api, owner, repo))

    def done(result, error):
        if error:
            showError(parent, error)
            return
        _setUpDialog(parent, api, owner, repo, *result)
    runAsync(parent, work, done)


def _setUpDialog(parent, api, owner, repo, site, info, branches):
    import ui
    import wx
    from .common import afterWork, runAsync
    from .forms import FormDialog, confirm
    branches = list(branches) or [info.get("default_branch", "main")]
    source = (site or {}).get("source") or {}
    if site:
        branch = source.get("branch") or info.get("default_branch", "main")
    else:
        branch = "gh-pages" if "gh-pages" in branches else info.get("default_branch", branches[0])
    folder = source.get("path", "/")
    kinds = [_("A branch and folder (the files as they are)"), _("A GitHub Actions workflow (the site is built)")]
    fields = [
        ("kind", "choice", _("&Publish from"), 1 if (site or {}).get("build_type") == "workflow" else 0, kinds),
        ("branch", "combo", _("&Branch"), branch, branches),
        ("folder", "choice", _("&Folder"), PAGE_FOLDERS.index(folder) if folder in PAGE_FOLDERS else 0,
         [_("/ (the whole repository)"), _("/docs")]),
    ]
    if site:
        fields.append(("off", "check", _("Turn the website &off"), False))
    title = _("Website settings (GitHub Pages)") if site else _("Publish as a website (GitHub Pages)")
    with FormDialog(parent, title, fields, okLabel=_("&Save") if site else _("&Publish")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        v = dlg.values()
    fromWorkflow = v["kind"] == 1
    branch = (v["branch"] or "").strip()
    folder = PAGE_FOLDERS[v["folder"]]
    if v.get("off"):
        if not confirm(parent, _("Turn off the website of {repo}? Its address stops working.").format(repo=repo)):
            return
        runAsync(parent, lambda: turnOff(api, owner, repo), afterWork(parent, _("The website is turned off.")))
        return
    if not fromWorkflow and not branch:
        ui.message(_("Choose a branch."))
        return
    if site:
        wasWorkflow = site.get("build_type") == "workflow"
        old = (True, None, None) if wasWorkflow else (False, source.get("branch"), source.get("path", "/"))
        if old == ((True, None, None) if fromWorkflow else (False, branch, folder)):
            ui.message(_("Nothing changed."))
            return
        runAsync(parent, lambda: change(api, owner, repo, fromWorkflow, branch, folder),
                 afterWork(parent, _("Website settings saved. The website changes in a minute or two.")))
        return

    def published(result):
        url = (result or {}).get("html_url") or f"https://{owner.lower()}.github.io/{repo}/"
        if fromWorkflow:
            return _("GitHub Pages is on. Add a workflow that builds and deploys the site; then it will be at "
                     "{url}").format(url=url)
        return _("GitHub Pages is on. In a minute or two the website will be at {url}").format(url=url)
    runAsync(parent, lambda: turnOn(api, owner, repo, fromWorkflow, branch, folder), afterWork(parent, published))


def menu(parent, slugOf, apiOf, localPathOf=None, needsItem=True):
    """The Website submenu. slugOf(item) gives (owner, repo) or None; apiOf() the API client or None (after
    telling the user); localPathOf(item) the folder of a local repository (only for local repositories).
    needsItem=False for a window of one repository, where the menu acts on that repository."""
    from .browser import SEPARATOR, Action

    def remote(then):
        def handler(item):
            api = apiOf()
            if not api:
                return
            slug = slugOf(item)
            if not slug:
                from .forms import showError
                showError(parent, _("This repository has no GitHub origin."))
                return
            then(parent, api, *slug)
        return handler

    items = []
    if localPathOf:
        def preview(item):
            try:
                slug = slugOf(item)
            except Exception:  # noqa: BLE001 - no origin or no git: the folder's name is used
                slug = None
            previewFolder(parent, localPathOf(item), slug[1] if slug else None)
        items += [Action(_("Preview on this computer"), preview, needsItem=needsItem),
                  Action(_("Stop the previews"), lambda item: stopAllPreviews(parent), needsItem=False),
                  Action(_("Preview settings..."), lambda item: previewSettings(parent), needsItem=False),
                  SEPARATOR]
    items += [
        Action(_("Publish with GitHub Pages..."), remote(setUp), needsItem=needsItem),
        Action(_("Website status"), remote(showStatus), needsItem=needsItem),
        Action(_("Open the website"), remote(openSite), needsItem=needsItem),
        Action(_("Copy the website address"), remote(lambda p, a, o, r: openSite(p, a, o, r, copy=True)),
               needsItem=needsItem),
        Action(_("Build the website again"), remote(rebuild), needsItem=needsItem),
    ]
    return (_("&Website"), items)

