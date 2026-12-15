# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Websites (2.11.0): preview a built website on this computer, and publish a repository as a website with
GitHub Pages.

Preview: a small web server on 127.0.0.1 (only this computer can reach it) serves the website's folder, and the
browser opens it. The folder is the repository folder when it has index.html, else the first of the usual build
folders (_site, site, dist, build, public, docs, out, www) that has one; when there are several, the user chooses.
GitHub Explorer does not build the website: run the site's own build first (Jekyll, MkDocs, npm run build...).
The server stays until GitHub Explorer closes or the user stops it (Website, Stop the previews).

GitHub Pages: turn on (from a branch and folder, or from a GitHub Actions workflow), change, turn off, see the
status and the last build, ask for a new build, open and copy the address.
"""

import http.server
import threading
from functools import partial
from pathlib import Path

BUILD_FOLDERS = ("_site", "site", "dist", "build", "public", "docs", "out", "www")
PAGE_FOLDERS = ("/", "/docs")       # the folders GitHub Pages can publish from a branch

# ----------------------------------------------------------------
# preview on this computer
# ----------------------------------------------------------------

_servers = {}   # resolved folder (str) -> (server, thread)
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


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - the name comes from the base class
        pass

    def end_headers(self):
        # always the newest files: a preview is looked at again after each build
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def startPreview(folder):
    """Serve folder on 127.0.0.1 (a free port) and return its address. The same folder gives the same server."""
    key = str(Path(folder).resolve())
    with _lock:
        running = _servers.get(key)
        if running and running[1].is_alive():
            return _address(running[0])
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=key))
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True, name="website preview")
        thread.start()
        _servers[key] = (server, thread)
        return _address(server)


def _address(server):
    return f"http://127.0.0.1:{server.server_address[1]}/"


def runningPreviews():
    """(folder, address) of the previews that run now."""
    with _lock:
        return [(folder, _address(server)) for folder, (server, thread) in _servers.items() if thread.is_alive()]


def stopPreviews():
    """Stop every preview. Returns how many were running."""
    with _lock:
        running = list(_servers.values())
        _servers.clear()
    for server, _thread in running:
        server.shutdown()
        server.server_close()
    return len(running)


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

def previewFolder(parent, path):
    """Website, Preview on this computer: find the built website in a local repository and open it."""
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
    try:
        address = startPreview(folder)
    except OSError as error:
        showError(parent, _("The preview could not start: {err}").format(err=error))
        return
    ui.message(_("Preview opened in the browser."))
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
        items += [Action(_("Preview on this computer"), lambda item: previewFolder(parent, localPathOf(item)),
                         needsItem=needsItem),
                  Action(_("Stop the previews"), lambda item: stopAllPreviews(parent), needsItem=False),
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

