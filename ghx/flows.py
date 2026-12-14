# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Step-by-step tasks that menus start: releases, the NVDA Add-on Store, uploads, repository
settings, new and deleted repositories, merging, cloning. Each asks with forms and works in the background."""

import os
import shutil
import tempfile
from pathlib import Path

import ui
import wx

from . import addonStore as store
from . import appstate
from . import githubData as data
from . import releases as rel
from . import repos as repoApi
from .common import afterWork, copyAndSay, openInBrowser, runAsync
from .forms import (messageBox, FormDialog, TypeToConfirmDialog, chooseDownloadFolder, choosePaths, confirm, pickOne,
                    progressAnnouncer, showError, showInfo)
from .gitcli import cloneRepository
from .githubApi import ApiError


def _safe(func, *args):
    try:
        return func(*args)
    except ApiError:
        return []


# ----------------------------------------------------------------------
# releases
# ----------------------------------------------------------------------

def releaseForm(parent, api, owner, repo, title, values=None):
    """The release form. Returns the values, or None when cancelled."""
    values = values or {}
    tags = _safe(rel.listRepoTags, api, owner, repo)
    branches = _safe(repoApi.listRemoteBranches, api, owner, repo)

    def generate(dlg):
        tag = dlg.getValue("tag").strip()
        if not tag:
            showError(dlg, _("Type or choose the tag name first."))
            return
        try:
            name, body = rel.generateNotes(api, owner, repo, tag, dlg.getValue("target"))
        except ApiError as error:
            showError(dlg, str(error))
            return
        if not dlg.getValue("name").strip():
            dlg.setValue("name", name)
        current = dlg.getValue("body").strip()
        dlg.setValue("body", (current + "\n\n" + body) if current else body)
        ui.message(_("Notes generated."))
        dlg.control("body").SetFocus()

    with FormDialog(parent, title, [
        ("tag", "combo", _("&Tag name (choose an existing tag or type a new one)"), values.get("tag_name", ""), tags),
        ("name", "text", _("T&itle"), values.get("name", "") or ""),
        ("target", "combo", _("Ta&rget branch for a new tag (optional)"), values.get("target_commitish", "") or "",
         branches),
        ("body", "multiline", _("&Notes"), values.get("body", "") or ""),
        ("draft", "check", _("&Draft"), bool(values.get("draft", False))),
        ("prerelease", "check", _("&Pre-release"), bool(values.get("prerelease", False))),
    ], extraButtons=[(_("&Generate notes from GitHub"), generate)],
            validate=lambda v: None if v["tag"].strip() else _("The tag name is required.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return dlg.values()


def _zipFolder(folder, workDir):
    """A folder becomes <name>.zip for a release (releases hold files only)."""
    base = os.path.join(workDir, Path(folder).name)
    return shutil.make_archive(base, "zip", root_dir=folder)


def _releaseFiles(paths, workDir):
    files = []
    for path in paths:
        files.append(_zipFolder(path, workDir) if os.path.isdir(path) else path)
    return files


def _uploadAssets(api, owner, repo, releaseId, paths, replace, progress):
    """Upload files (folders are zipped first). replace: names of existing assets to delete first.

    Returns (uploaded names, failed (name, error) pairs); one failed file does not stop the others.
    """
    workDir = tempfile.mkdtemp(prefix="ghx-upload-")
    uploaded, failed = [], []
    try:
        existing = {a["name"]: a["id"] for a in rel.listAssets(api, owner, repo, releaseId)}
        for path in _releaseFiles(paths, workDir):
            name = os.path.basename(path)
            try:
                if name in existing:
                    if name not in replace:
                        failed.append((name, _("a file with this name is already in the release")))
                        continue
                    data.deleteAsset(api, owner, repo, existing[name])
                data.uploadAsset(api, owner, repo, releaseId, path, progress=progress)
                uploaded.append(name)
            except ApiError as error:
                failed.append((name, str(error)))
    finally:
        shutil.rmtree(workDir, ignore_errors=True)
    return uploaded, failed


def _uploadReport(result):
    uploaded, failed = result
    text = _("{n} file(s) attached.").format(n=len(uploaded))
    if failed:
        text += " " + _("Not attached: {list}").format(list="; ".join(f"{n} ({e})" for n, e in failed))
    return text


def _askReplace(parent, release, paths):
    """Names that exist already in the release and that the user agrees to replace (None = cancelled)."""
    existing = {a.get("name") for a in release.get("assets") or []}
    names = {Path(p).name + (".zip" if os.path.isdir(p) else "") for p in paths}
    clash = sorted(names & existing)
    if not clash:
        return set()
    answer = messageBox(_("These files are already in the release: {names}\nReplace them with the new ones?").format(
        names=", ".join(clash)), wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, parent)
    if answer == wx.CANCEL:
        return None
    return set(clash) if answer == wx.YES else set()


def _reportUploads(parent, onDone):
    def done(result, error):
        if error:
            showError(parent, error)
        else:
            uploaded, failed = result
            (showError if failed else lambda p, t: ui.message(t))(parent, _uploadReport(result))
        if onDone:
            onDone()
    return done


def newRelease(parent, api, owner, repo, onDone):
    v = releaseForm(parent, api, owner, repo, _("New release"))
    if v is None:
        return
    paths = []
    if confirm(parent, _("Attach files or folders to the release now, for example your .nvda-addon file?")):
        paths = choosePaths(parent, _("Files for the release (folders are zipped)"), _("&Create the release"))
        if paths is None:  # Cancel stops it all; before 2.9.0 the release was made without the files
            ui.message(_("The release was not created."))
            return
    progress = progressAnnouncer(_("Uploaded"))

    def work():
        release = rel.createRelease(api, owner, repo, tag=v["tag"].strip(), name=v["name"].strip(), body=v["body"],
                                    draft=v["draft"], prerelease=v["prerelease"], target=v["target"].strip())
        if not paths:
            return [], []
        return _uploadAssets(api, owner, repo, release["id"], paths, set(), progress)

    ui.message(_("Creating the release..."))

    def done(result, error):
        if error:
            showError(parent, error)
        elif result[1]:
            showError(parent, _("The release was created.") + " " + _uploadReport(result))
        else:
            ui.message(_("Release created with {n} file(s).").format(n=len(result[0])))
        if onDone:
            onDone()
    runAsync(parent, work, done)


def editRelease(parent, api, owner, repo, release, onDone):
    v = releaseForm(parent, api, owner, repo, _("Edit release"), values=release)
    if v is None:
        return
    fields = dict(tag_name=v["tag"].strip(), name=v["name"].strip(), body=v["body"], draft=v["draft"],
                  prerelease=v["prerelease"])
    if v["target"].strip():
        fields["target_commitish"] = v["target"].strip()
    runAsync(parent, lambda: rel.updateRelease(api, owner, repo, release["id"], **fields),
             afterWork(parent, _("Release updated."), onDone))


def deleteRelease(parent, api, owner, repo, release, onDone):
    if not confirm(parent, _("Delete release {name}? Its tag is not removed.").format(
            name=release.get("name") or release.get("tag_name"))):
        return
    runAsync(parent, lambda: rel.deleteRelease(api, owner, repo, release["id"]),
             afterWork(parent, _("Release deleted."), onDone))


def uploadToRelease(parent, api, owner, repo, release, onDone):
    paths = choosePaths(parent, _("Files for the release (folders are zipped)"), _("&Attach"))
    if not paths:
        return
    replace = _askReplace(parent, release, paths)
    if replace is None:
        return
    ui.message(_("Uploading {n} file(s)...").format(n=len(paths)))
    runAsync(parent, lambda: _uploadAssets(api, owner, repo, release["id"], paths, replace,
                                           progressAnnouncer(_("Uploaded"))),
             _reportUploads(parent, onDone))


def _pickAsset(parent, release, prompt, onlyAddons=False):
    assets = store.addonAssets(release) if onlyAddons else (release.get("assets") or [])
    if not assets:
        showError(parent, _("This release has no .nvda-addon file. Upload the add-on file to the release first.")
                  if onlyAddons else _("This release has no files."))
        return None
    if len(assets) == 1:
        return assets[0]
    index = pickOne(parent, prompt, [f"{a['name']} ({rel.formatSize(a.get('size', 0))})" for a in assets])
    return None if index is None else assets[index]


def downloadAsset(parent, api, owner, repo, release):
    asset = _pickAsset(parent, release, _("Choose a file to download"))
    if not asset:
        return
    folder = chooseDownloadFolder(parent)
    if not folder:
        return
    target = os.path.join(folder, asset["name"])
    if os.path.exists(target) and not confirm(parent, _("{name} already exists there. Replace it?").format(
            name=asset["name"])):
        return
    ui.message(_("Downloading {name}...").format(name=asset["name"]))
    runAsync(parent, lambda: data.downloadAsset(api, owner, repo, asset["id"], target,
                                                progress=progressAnnouncer(_("Downloaded"))),
             afterWork(parent, _("Downloaded to {p}.").format(p=target)))


def deleteAsset(parent, api, owner, repo, release, onDone):
    asset = _pickAsset(parent, release, _("Choose a file to delete"))
    if not asset or not confirm(parent, _("Delete {name} from the release?").format(name=asset["name"])):
        return
    runAsync(parent, lambda: data.deleteAsset(api, owner, repo, asset["id"]),
             afterWork(parent, _("File deleted."), onDone))


def copyDownloadLink(parent, release):
    asset = _pickAsset(parent, release, _("Choose a file"))
    if asset:
        copyAndSay(asset.get("browser_download_url", ""))


def releaseText(release):
    lines = [rel.describeRelease(release), ""]
    author = (release.get("author") or {}).get("login")
    if author:
        lines.append(_("Author: {a}").format(a=author))
    if release.get("target_commitish"):
        lines.append(_("Target: {t}").format(t=release["target_commitish"]))
    if release.get("html_url"):
        lines.append(_("Page: {u}").format(u=release["html_url"]))
    lines += ["", release.get("body") or _("(no notes)"), "", _("Assets:")]
    assets = release.get("assets") or []
    for a in assets:
        lines.append("  " + _("{name}, {size}, downloaded {count} time(s), {url}").format(
            name=a.get("name"), size=rel.formatSize(a.get("size", 0)), count=a.get("download_count", 0),
            url=a.get("browser_download_url", "")))
    if not assets:
        lines.append("  " + _("none"))
    return "\n".join(lines)


# ----------------------------------------------------------------------
# NVDA Add-on Store
# ----------------------------------------------------------------------

def _downloadToTemp(api, owner, repo, asset):
    folder = tempfile.mkdtemp(prefix="ghx-addon-")
    target = os.path.join(folder, asset["name"])
    data.downloadAsset(api, owner, repo, asset["id"], target)
    return target


def submitToStore(parent, api, owner, repo, release):
    """Check the release, then open NV Access's submission form on GitHub with every field filled in.

    NV Access's automation starts only when the form is sent from the web page, so the user presses
    Submit new issue there.
    """
    asset = _pickAsset(parent, release, _("Choose the add-on file"), onlyAddons=True)
    if asset is None:
        return
    ui.message(_("Reading the add-on file..."))

    def work():
        path = _downloadToTemp(api, owner, repo, asset)
        try:
            manifest = store.readManifest(path)
        finally:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
        return manifest, store.publishedVersions(api, manifest["name"]), repoApi.getRepository(api, owner, repo)

    def done(result, error):
        if error:
            showError(parent, error)
            return
        _submitForm(parent, release, asset, *result)
    runAsync(parent, work, done)


def _submitForm(parent, release, asset, manifest, versions, info):
    fields = store.defaultFields(release, asset, info, manifest)
    lines = [store.describeManifest(manifest), ""]
    if versions:
        lines.append(_("Versions already in the store: {v}").format(v=", ".join(versions)))
        if manifest["version"] in versions:
            lines.append(_("Warning: version {v} is already in the store. Raise the version number first.").format(
                v=manifest["version"]))
    else:
        lines.append(_("This add-on is not in the store yet. The first submission is checked by NV Access staff, "
                       "which can take some days."))
    lines += ["", _("When you press Open filled form, the GitHub page opens with these values. Check them there and "
                    "press Submit new issue. NV Access's automation then checks the add-on and reports in that issue.")]
    channels = list(store.CHANNELS)

    def values(dlg):
        v = dlg.values()
        v.pop("info", None)
        v["channel"] = channels[v["channel"]]
        return v

    def copyText(dlg):
        copyAndSay(store.submissionTitle(manifest) + "\n\n" + store.submissionText(values(dlg)))

    def check(v):
        v = dict(v, channel=channels[v["channel"]])
        problems = store.validate(v, release)
        return "\n".join(problems) if problems else None

    with FormDialog(parent, _("Submit to the NVDA Add-on Store"), [
        ("info", "info", _("Add-on"), "\n".join(lines)),
        ("downloadUrl", "text", _("&Download address of the add-on file"), fields["downloadUrl"]),
        ("sourceUrl", "text", _("&Source code address"), fields["sourceUrl"]),
        ("publisher", "text", _("&Publisher (your name or group)"), fields["publisher"]),
        ("channel", "choice", _("&Channel"), channels.index(fields["channel"]), [_("stable"), _("beta"), _("dev")]),
        ("licenseName", "text", _("&License name"), fields["licenseName"]),
        ("licenseUrl", "text", _("License &address"), fields["licenseUrl"]),
    ], okLabel=_("&Open filled form on GitHub"), extraButtons=[(_("Cop&y submission text"), copyText)],
            validate=check) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        v = values(dlg)
    wx.LaunchDefaultBrowser(store.submissionUrl(v, manifest))
    ui.message(_("The submission form is open in your browser. Check it and press Submit new issue."))


def installAddon(parent, api, owner, repo, release):
    """Download the release's .nvda-addon file and open it, so NVDA asks whether to install it."""
    asset = _pickAsset(parent, release, _("Choose the add-on file"), onlyAddons=True)
    if asset is None or not confirm(parent, _("Download {name} and open it in NVDA? NVDA then asks whether to install "
                                              "it.").format(name=asset["name"])):
        return

    def work():
        path = _downloadToTemp(api, owner, repo, asset)
        return path, store.readManifest(path)

    def done(result, error):
        if error:
            showError(parent, error)
            return
        path, manifest = result
        try:
            os.startfile(path)
        except OSError:
            showInfo(parent, _("The file was saved here; open it to install: {p}").format(p=path))
            return
        ui.message(_("Opening {name} version {v} in NVDA.").format(name=manifest.get("summary", manifest["name"]),
                                                                  v=manifest["version"]))
    ui.message(_("Downloading {name}...").format(name=asset["name"]))
    runAsync(parent, work, done)


def chooseRelease(parent, api, owner, repo, then, onlyAddons=False):
    """Load the repository's releases, let the user choose one, then call then(release)."""
    def done(items, error):
        if error:
            showError(parent, error)
            return
        items = [r for r in items or [] if not onlyAddons or store.addonAssets(r)]
        if not items:
            showError(parent, _("This repository has no release with an .nvda-addon file.") if onlyAddons
                      else _("No releases yet."))
            return
        index = pickOne(parent, _("Choose a release"), [rel.describeRelease(r) for r in items])
        if index is not None:
            then(items[index])
    runAsync(parent, lambda: rel.listReleases(api, owner, repo), done)


def chooseMyRepository(parent, api, then):
    """Let the user choose one of their GitHub repositories, then call then(owner, repo)."""
    def done(items, error):
        if error:
            showError(parent, error)
            return
        names = sorted((r["full_name"] for r in items or []), key=str.lower)
        if not names:
            showError(parent, _("No repositories."))
            return
        index = pickOne(parent, _("Choose a repository"), names)
        if index is not None:
            then(*names[index].split("/", 1))
    runAsync(parent, lambda: data.listMyRepositories(api), done)


# ----------------------------------------------------------------------
# repositories on GitHub
# ----------------------------------------------------------------------

def repoSettings(parent, api, owner, repo, info, branches, onDone, onRenamed=None):
    with FormDialog(parent, _("Repository settings"), [
        ("name", "text", _("&Name"), info.get("name", "")),
        ("description", "text", _("&Description"), info.get("description") or ""),
        ("homepage", "text", _("&Homepage address"), info.get("homepage") or ""),
        ("default_branch", "combo", _("Default &branch"), info.get("default_branch", ""), branches),
        ("private", "check", _("&Private (only people you allow can see it)"), info.get("private", False)),
        ("has_issues", "check", _("&Issues enabled"), info.get("has_issues", True)),
        ("has_wiki", "check", _("&Wiki enabled"), info.get("has_wiki", True)),
        ("has_projects", "check", _("Pro&jects enabled"), info.get("has_projects", True)),
        ("archived", "check", _("&Archived (read-only)"), info.get("archived", False)),
    ], okLabel=_("&Save")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        v = dlg.values()
    changes = {k: val for k, val in v.items() if val != (info.get(k) or ("" if isinstance(val, str) else False))}
    if not changes:
        ui.message(_("Nothing changed."))
        return
    if "private" in changes and not changes["private"] and not confirm(
            parent, _("Make this repository public? Everyone will be able to see its code.")):
        return
    if changes.get("archived") and not confirm(parent, _("Archive this repository? It becomes read-only until you "
                                                         "unarchive it.")):
        return

    def done(result, error):
        if error:
            showError(parent, error)
            return
        ui.message(_("Settings saved."))
        if result and result.get("name") and result["name"] != repo and onRenamed:
            onRenamed(result["name"])
        onDone()
    runAsync(parent, lambda: repoApi.updateRepositorySettings(api, owner, repo, **changes), done)


def repoTopics(parent, api, owner, repo, info, onDone):
    with FormDialog(parent, _("Topics"), [("topics", "text", _("&Topics, separated by commas (lowercase, digits and "
                                                               "dashes)"), ", ".join(info.get("topics") or []))]) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        text = dlg.values()["topics"]
    topics = [t for t in text.replace(";", ",").split(",") if t.strip()]
    runAsync(parent, lambda: repoApi.setTopics(api, owner, repo, topics), afterWork(parent, _("Topics saved."), onDone))


def uploadToRepository(parent, api, owner, repo, branch, targetFolder="", branches=(), onDone=None):
    """Upload any mix of files and folders (each folder keeps its structure) in one commit."""
    sources = choosePaths(parent, _("Files and folders to upload to GitHub"), _("&Next"))
    if not sources:
        return
    try:
        preview = data.collectUploads(sources, targetFolder)
    except ApiError as error:
        showError(parent, str(error))
        return
    shown = [repoPath for _local, repoPath in preview[:40]]
    if len(preview) > 40:
        shown.append(_("... and {n} more").format(n=len(preview) - 40))
    with FormDialog(parent, _("Upload to GitHub"), [
        ("files", "info", _("Files to upload ({n}). Existing files with the same path are replaced.").format(
            n=len(preview)), "\n".join(shown)),
        ("folder", "text", _("&Folder in the repository (empty for the top folder)"), targetFolder),
        ("branch", "combo", _("&Branch"), branch, list(branches)),
        ("message", "text", _("Commit &message"), _("Upload files")),
    ], okLabel=_("&Upload"), validate=lambda v: None if v["message"].strip() and v["branch"].strip()
            else _("Branch and commit message are required.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        v = dlg.values()
    pairs = data.collectUploads(sources, v["folder"])
    ui.message(_("Uploading {n} file(s)...").format(n=len(pairs)))
    runAsync(parent, lambda: data.uploadFilesToRepository(api, owner, repo, pairs, v["message"].strip(),
                                                          v["branch"].strip(), progressAnnouncer(_("Uploaded"))),
             afterWork(parent, lambda n: _("{n} file(s) uploaded in one commit.").format(n=n), onDone))


def deleteRepository(parent, api, fullName, onDone):
    with TypeToConfirmDialog(
        parent, _("Delete repository"),
        _("This deletes {name} on GitHub with all its issues, pull requests, releases and wiki. It cannot be undone "
          "from this program. Local copies on your computer are not deleted.").format(name=fullName),
        fullName, _("&Delete for ever")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        typed = dlg.typedText()
    owner, repo = fullName.split("/", 1)
    runAsync(parent, lambda: repoApi.deleteRepository(api, owner, repo, typed),
             afterWork(parent, _("Repository {name} deleted.").format(name=fullName), onDone))


GITIGNORE_TEMPLATES = ["", "Python", "Node", "VisualStudio", "C++", "C", "Java", "Go", "Rust", "Android", "Unity",
                       "Global/Windows"]
LICENSES = ["", "mit", "gpl-2.0", "gpl-3.0", "lgpl-3.0", "agpl-3.0", "apache-2.0", "bsd-2-clause", "bsd-3-clause",
            "mpl-2.0", "unlicense"]


def newRepository(parent, api, onCreated, org=None):
    """org: the organization to choose first (from an organization window)."""
    if org:
        owners = [_("Your account"), org]
    else:
        owners = [_("Your account")] + repoApi.listMyOrganizations(api)
    with FormDialog(parent, _("New repository"), [
        ("name", "text", _("&Name (letters, digits, dot, dash, underscore)"), ""),
        ("description", "text", _("&Description (optional)"), ""),
        ("owner", "choice", _("&Owner"), 1 if org else 0, owners),
        ("private", "check", _("&Private"), True),
        ("readme", "check", _("Add a READ&ME file"), True),
        ("gitignore", "combo", _(".&gitignore template (optional)"), "", GITIGNORE_TEMPLATES),
        ("license", "combo", _("&License (optional, for example mit)"), "", LICENSES),
    ], okLabel=_("C&reate"), validate=lambda v: None if v["name"].strip() else _("Type a name first.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        v = dlg.values()
    org = owners[v["owner"]] if v["owner"] > 0 else ""
    runAsync(parent, lambda: repoApi.createRepository(api, v["name"], v["description"], private=v["private"],
                                                      autoInit=v["readme"], org=org, gitignore=v["gitignore"],
                                                      licenseKey=v["license"]),
             lambda result, error: showError(parent, error) if error else onCreated(result))


def toggleStar(parent, api, owner, repo):
    def work():
        starred = repoApi.isStarred(api, owner, repo)
        repoApi.setStarred(api, owner, repo, not starred)
        return not starred
    runAsync(parent, work, afterWork(parent, lambda s: _("Starred.") if s else _("Star removed.")))


def fork(parent, api, owner, repo):
    if confirm(parent, _("Make a copy (fork) of {name} in your account?").format(name=f"{owner}/{repo}")):
        runAsync(parent, lambda: repoApi.fork(api, owner, repo),
                 afterWork(parent, _("Fork is being made. Refresh in a moment.")))


def toggleBookmark(fullName):
    added = appstate.settings.toggleBookmark(fullName)
    ui.message(_("Bookmark added.") if added else _("Bookmark removed."))


def downloadZip(parent, api, owner, repo, branch):
    from . import remoteFiles as rf
    folder = chooseDownloadFolder(parent)
    if not folder:
        return
    target = os.path.join(folder, f"{repo}-{branch.replace('/', '-')}.zip")
    ui.message(_("Downloading {name}...").format(name=os.path.basename(target)))
    runAsync(parent, lambda: rf.downloadRepositoryZip(api, owner, repo, branch, target,
                                                      progressAnnouncer(_("Downloaded"))),
             afterWork(parent, _("Downloaded to {p}.").format(p=target)))


def startMerge(parent, api, owner, repo, number, onMerged):
    from .itemframes import mergeMessage
    ui.message(_("Checking whether it can be merged..."))

    def checked(result, error):
        if error:
            showError(parent, error)
            return
        canMerge, reason = result
        if not canMerge:
            showError(parent, mergeMessage(reason))
            return
        index = pickOne(parent, _("{message} Choose the merge method.").format(message=mergeMessage(reason)),
                        [_("Merge commit"), _("Squash and merge"), _("Rebase and merge")])
        if index is None or not confirm(parent, _("Merge pull request #{n}?").format(n=number)):
            return
        method = ("merge", "squash", "rebase")[index]
        runAsync(parent, lambda: data.mergePull(api, owner, repo, number, method),
                 afterWork(parent, _("Merged."), onMerged))
    runAsync(parent, lambda: data.mergeability(api, owner, repo, number), checked)


# ----------------------------------------------------------------------
# sending local work to GitHub
# ----------------------------------------------------------------------

def ensureIdentity(parent, path):
    """Git needs a name and email for commits. Take them from the GitHub account, or ask. Returns True when set."""
    from . import gitcli, users
    name, email = gitcli.identity(appstate.gitExe, path)
    if name and email:
        return True
    api = appstate.api()
    if api:
        try:
            user = users.getUser(api)
            login = user.get("login", "")
            gitcli.setIdentity(appstate.gitExe, path, user.get("name") or login,
                               f"{user.get('id')}+{login}@users.noreply.github.com")
            return True
        except (ApiError, gitcli.GitError):
            pass
    with FormDialog(parent, _("Your name for commits"), [
        ("name", "text", _("&Name"), name),
        ("email", "text", _("&Email"), email),
    ], validate=lambda v: None if v["name"].strip() and v["email"].strip() else _("Both are needed.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return False
        v = dlg.values()
    gitcli.setIdentity(appstate.gitExe, path, v["name"], v["email"])
    return True


def _changesSummary(changes):
    lines = [f"{c['path']} ({c['status']})" for c in changes[:30]]
    if len(changes) > 30:
        lines.append(_("... and {n} more").format(n=len(changes) - 30))
    return "\n".join(lines)


def sendChanges(parent, path, onDone=None, paths=None):
    """Commit the changes on this computer and send them to GitHub (get GitHub's new commits first)."""
    from . import gitcli
    if not appstate.gitExe:
        showError(parent, appstate.gitError or _("Git is not available."))
        return
    if offerPublishWhenNotOnGitHub(parent, path, onDone):
        return
    status = gitcli.getStatus(appstate.gitExe, path)
    if status.error:
        showError(parent, status.error)
        return
    origin = gitcli.remoteRepo(appstate.gitExe, path)
    if not origin:
        if confirm(parent, _("This repository is not on GitHub yet. Publish it to GitHub now?")):
            publish(parent, path, onDone)
        return
    api = appstate.api()
    remote = gitcli.trackingRemote(appstate.gitExe, path, status.branch) if status.branch else ""
    if api is None or remote not in ("", "origin"):
        _sendNow(parent, path, status, onDone, paths)
        return

    def checked(info, error):
        # GitHub refuses the saved sign-in: git would fail the same way, so offer to sign in again instead
        if error and getattr(error, "status", None) == 401:
            showError(parent, str(error))
            return
        # Someone else's repository: sending directly is not allowed, a pull request is the way.
        if not error and info and "permissions" in info and not _canWrite(info):
            if confirm(parent, _("You may not change {name} directly; it belongs to someone else. Send your changes "
                                 "to its owner as a pull request instead? (Your fork is made when needed.)").format(
                    name=f"{origin[0]}/{origin[1]}")):
                contribute(parent, path, onDone, paths)
            return
        then = None
        upstream = (info or {}).get("parent") or {}
        if not error and info and info.get("fork") and upstream.get("full_name"):
            # GitHub Desktop's way: after sending to your fork, offer the pull request to the original
            def then():
                if confirm(parent, _("Your changes are in your fork {fork}. Send them to the owner of {repo} as a "
                                     "pull request now?").format(fork=f"{origin[0]}/{origin[1]}",
                                                                 repo=upstream["full_name"])):
                    contribute(parent, path, onDone)
        _sendNow(parent, path, gitcli.getStatus(appstate.gitExe, path), onDone, paths, then)
    runAsync(parent, lambda: repoApi.getRepository(api, *origin), checked)


def _canWrite(info):
    permissions = info.get("permissions") or {}
    return bool(permissions.get("push") or permissions.get("maintain") or permissions.get("admin"))


def _sendNow(parent, path, status, onDone, paths, then=None):
    from . import gitcli
    message = "-"
    if status.hasChanges:
        changes = gitcli.localChanges(appstate.gitExe, path)
        if paths:
            changes = [c for c in changes if c["path"] in paths]
        with FormDialog(parent, _("Send changes to GitHub"), [
            ("files", "info", _("Changed files ({n})").format(n=len(changes)), _changesSummary(changes)),
            ("message", "multiline", _("&What did you change? (the commit message)"), ""),
        ], okLabel=_("&Send to GitHub"),
                validate=lambda v: None if v["message"].strip() else _("Write a short message first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            message = dlg.values()["message"].strip()
        if not ensureIdentity(parent, path):
            return
    elif not status.ahead and not status.behind and status.hasUpstream:
        ui.message(_("Checking GitHub..."))
    token = appstate.token()
    ui.message(_("Sending to GitHub..."))
    runAsync(parent, lambda: gitcli.sendChanges(appstate.gitExe, path, message, token=token, paths=paths),
             _successThen(parent, onDone, then))


def explainSignInRefusal(parent, error, path=None):
    """git refused the sign-in. For a repository of an organization the usual reason is that the organization has
    not approved GitHub Explorer yet (GitHub blocks a new sign-in app for organizations until an owner grants it).
    Offer the page where it is granted."""
    from . import gitcli
    if gitcli.SIGNIN_REFUSED not in str(error):
        return
    path = path or getattr(parent, "path", None)
    owner = ""
    if path and appstate.gitExe:
        origin = gitcli.remoteRepo(appstate.gitExe, path)
        owner = origin[0] if origin else ""
    owner = owner or getattr(parent, "owner", "") or ""
    try:
        login = appstate.accounts.activeLogin() or ""
    except Exception:
        login = ""
    if not owner or owner.lower() == login.lower():
        return
    try:
        clientId = appstate.settings.clientId()
    except Exception:
        clientId = ""
    url = f"https://github.com/settings/connections/applications/{clientId}" if clientId \
        else "https://github.com/settings/applications"
    if confirm(parent, _("{owner} is not your own account. An organization must allow GitHub Explorer before it "
                         "may send to its repositories. Open the page where you allow it now? There, press Grant "
                         "(owners) or Request next to {owner}, then send again.").format(owner=owner)):
        openInBrowser(url)


def _successThen(parent, onDone, then=None):
    """Report the result; run then only when it worked. onDone (refreshing the lists) always runs, because a commit
    may have been made even when sending failed."""
    def done(text, error):
        if error:
            showError(parent, error)
            if onDone:
                onDone()
            if "change the same lines" in str(error):
                _offerMergeInstead(parent, onDone)
            else:
                explainSignInRefusal(parent, error)
            return
        ui.message(_(text) if text else _("Done."))
        if onDone:
            onDone()
        if then:
            then()
    return done


def _offerMergeInstead(parent, onDone):
    """Sync stopped on a conflict (nothing changed). Offer a merge that the user finishes in the Changes view."""
    path = getattr(parent, "path", None)
    if not path or not hasattr(parent, "showViewByTitle"):
        return
    from . import localgit
    if not confirm(parent, _("Combine them with a merge instead? You then choose, file by file, which lines to "
                             "keep, in the Changes view.")):
        return
    token = appstate.token()

    def done(text, error):
        if onDone:
            onDone()
        if error:
            showError(parent, error)
            if localgit.operationInProgress(appstate.gitExe, path):
                parent.showViewByTitle(_("Changes"))
            return
        ui.message(text)
    runAsync(parent, lambda: localgit.pullWithMerge(appstate.gitExe, path, token), done)


def offerPublishWhenNotOnGitHub(parent, path, onDone=None):
    """A repository with no remote cannot be synced or sent (git only says "'origin' does not appear to be a git
    repository"). Say so and offer Publish to GitHub instead. Returns True when the repository has no remote."""
    from . import gitcli
    if gitcli.remotes(appstate.gitExe, path):
        return False
    if confirm(parent, _("This repository is not on GitHub yet. Publish it to GitHub now?")):
        publish(parent, path, onDone)
    return True


def syncRepository(parent, path, onDone=None):
    """Get new commits from GitHub and send the committed local ones."""
    from . import gitcli
    if not appstate.gitExe:
        showError(parent, appstate.gitError or _("Git is not available."))
        return
    if offerPublishWhenNotOnGitHub(parent, path, onDone):
        return
    status = gitcli.getStatus(appstate.gitExe, path)
    if status.hasChanges:
        answer = messageBox(_("There are changes that are not committed yet. Commit and send them too?"),
                            wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, parent)
        if answer == wx.CANCEL:
            return
        if answer == wx.YES:
            sendChanges(parent, path, onDone)
            return
    token = appstate.token()
    ui.message(_("Syncing with GitHub..."))
    runAsync(parent, lambda: gitcli.sync(appstate.gitExe, path, token=token), _successThen(parent, onDone))


def publish(parent, path, onDone=None):
    """Make a new repository on GitHub for this local folder and send everything to it."""
    from . import gitcli
    api = appstate.api()
    if api is None:
        showError(parent, _("Sign in to GitHub first: Account menu, Sign in to GitHub."))
        return
    if gitcli.remoteRepo(appstate.gitExe, path):
        ui.message(_("This repository is already on GitHub."))
        return
    owners = [_("Your account")] + repoApi.listMyOrganizations(api)
    with FormDialog(parent, _("Publish to GitHub"), [
        ("name", "text", _("&Name on GitHub"), Path(path).name.replace(" ", "-")),
        ("description", "text", _("&Description (optional)"), ""),
        ("owner", "choice", _("&Owner"), 0, owners),
        ("private", "check", _("&Private (only you and people you allow can see it)"), True),
    ], okLabel=_("&Publish"), validate=lambda v: None if v["name"].strip() else _("Type a name first.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        v = dlg.values()
    if not ensureIdentity(parent, path):
        return
    org = owners[v["owner"]] if v["owner"] > 0 else ""
    token = appstate.token()

    def work():
        gitcli.initRepository(appstate.gitExe, path)
        if gitcli.getStatus(appstate.gitExe, path).hasChanges or not gitcli.hasCommits(appstate.gitExe, path):
            gitcli.addAndCommit(appstate.gitExe, path, "First version")
        info = repoApi.createRepository(api, v["name"], v["description"], private=v["private"], autoInit=False,
                                        org=org)
        gitcli.setOrigin(appstate.gitExe, path, info["clone_url"])
        gitcli.push(appstate.gitExe, path, token)
        return info
    ui.message(_("Publishing..."))
    runAsync(parent, work, afterWork(parent, lambda info: _("Published as {name}.").format(
        name=(info or {}).get("full_name", "")), onDone))


def makeRepository(parent, onAdded):
    """Choose a folder; make it a git repository if it is not one; add it to the list."""
    from . import gitcli
    with wx.DirDialog(parent, _("Choose the folder"), defaultPath=defaultCloneFolder(),
                      style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        folder = dlg.GetPath()
    created = gitcli.initRepository(appstate.gitExe, folder)
    ui.message(_("The folder is now a repository.") if created else _("This folder is already a repository."))
    onAdded(folder)
    if confirm(parent, _("Publish it to GitHub now?")):
        publish(parent, folder)


def beforeRelease(parent, path, then):
    """A release is made from what is on GitHub. Offer to send local work first, then call then()."""
    from . import gitcli
    if not path or not appstate.gitExe:
        then()
        return
    status = gitcli.getStatus(appstate.gitExe, path)
    if not (status.hasChanges or status.ahead or not status.hasUpstream):
        then()
        return
    answer = messageBox(_("Some work on this computer is not on GitHub yet, so the release would not contain it. "
                          "Send it to GitHub first?"), wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, parent)
    if answer == wx.CANCEL:
        return
    if answer == wx.NO:
        then()
        return
    sendChanges(parent, path, onDone=then)


# ----------------------------------------------------------------------
# contributing to other repositories (forks and pull requests)
# ----------------------------------------------------------------------

def _whereText(p):
    upstream = f"{p.upstream[0]}/{p.upstream[1]}"
    if not p.viaFork:
        return _("Your changes go to a new branch of {repo}, and a pull request asks to take them into its "
                 "{base} branch.").format(repo=upstream, base=p.base)
    fork = f"{p.target[0]}/{p.target[1]}"
    if p.needsFork:
        return _("You may not change {repo} directly. A copy (fork) {fork} is made in your account now, your "
                 "changes go to a branch there, and a pull request asks the owner of {repo} to take them into "
                 "the {base} branch.").format(repo=upstream, fork=fork, base=p.base)
    return _("Your changes go to a branch of your fork {fork}, and a pull request asks the owner of {repo} to take "
             "them into the {base} branch.").format(repo=upstream, fork=fork, base=p.base)


def contribute(parent, path, onDone=None, paths=None):
    """Send local work to the owner of the repository as a pull request (through your fork when needed)."""
    from . import contribute as contrib
    from . import gitcli
    api = appstate.api()
    if api is None:
        showError(parent, _("Sign in to GitHub first: Account menu, Sign in to GitHub."))
        return
    if not appstate.gitExe:
        showError(parent, appstate.gitError or _("Git is not available."))
        return
    ui.message(_("Checking where your changes can go..."))

    def planned(result, error):
        if error:
            showError(parent, error)
            return
        p, inFork = result
        status = gitcli.getStatus(appstate.gitExe, path)
        if status.error:
            showError(parent, status.error)
            return
        current = status.branch
        separate = current and current != p.base and current not in ("main", "master")
        if not status.hasChanges and not separate and not status.ahead and not inFork:
            showInfo(parent, _("There is nothing to send yet. Change files in the repository folder first, "
                               "then use this again."))
            return
        changes = gitcli.localChanges(appstate.gitExe, path) if status.hasChanges else []
        if paths:
            changes = [c for c in changes if c["path"] in paths]
        fields = [("where", "info", _("Where your changes go"), _whereText(p))]
        if changes:
            fields.append(("files", "info", _("Changed files ({n})").format(n=len(changes)), _changesSummary(changes)))
        fields += [
            ("title", "text", _("&Title: what did you change? (also the commit message)"), ""),
            ("body", "multiline", _("&Description for the owner: what and why (optional)"), ""),
            ("branch", "text", _("&Branch name (empty: made from the title)"), current if separate else ""),
            ("draft", "check", _("Send as a dra&ft (not ready for review yet)"), False),
        ]
        with FormDialog(parent, _("Send changes to the owner (pull request)"), fields, okLabel=_("&Send"),
                        validate=lambda v: None if v["title"].strip() else _("Type a title first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        if changes and not ensureIdentity(parent, path):
            return
        title = v["title"].strip()
        branch = v["branch"].strip() or contrib.suggestBranch(appstate.gitExe, path, p, title)
        message = title + ("\n\n" + v["body"].strip() if v["body"].strip() else "")
        token = appstate.token()
        ui.message(_("Sending your changes and making the pull request..."))
        runAsync(parent, lambda: contrib.send(api, appstate.gitExe, path, p, branch, message, title, v["body"],
                                              draft=v["draft"], token=token, paths=paths), sent(p, branch))

    def sent(p, branch):
        def done(pull, error):
            if onDone:
                onDone()
            if error:
                showError(parent, error)
                return
            number = (pull or {}).get("number", "")
            upstream = f"{p.upstream[0]}/{p.upstream[1]}"
            if (pull or {}).get("alreadyOpen"):
                text = _("Your new commits were added to the open pull request #{n} in {repo}.").format(
                    n=number, repo=upstream)
            else:
                text = _("Pull request #{n} sent to {repo}. The owner is told about it.").format(n=number, repo=upstream)
            text += " " + _("You are now on the branch {branch}. Later changes sent with Send changes to GitHub "
                            "are added to the same pull request.").format(branch=branch)
            ui.message(text)
            if number and confirm(parent, text + "\n\n" + _("Open the pull request now?")):
                from .itemframes import openIssueOrPull
                openIssueOrPull(parent, api, p.upstream[0], p.upstream[1], "pull", number)
        return done

    def work():
        p = contrib.plan(api, appstate.gitExe, path)
        # a clone of your own fork: work already sent to the fork still has to reach the owner
        branch = gitcli.currentBranch(appstate.gitExe, path)
        ahead = contrib.commitsAhead(api, p, branch) if p.remote == "origin" and p.viaFork and branch else None
        return p, bool(ahead)
    runAsync(parent, work, planned)


def updateFromOriginal(parent, path=None, slug=None, onDone=None):
    """Bring the original repository's new commits into your fork (on GitHub, and on this computer when the
    current branch is the fork's main branch)."""
    from . import contribute as contrib
    from . import gitcli
    api = appstate.api()
    if api is None:
        showError(parent, _("Sign in to GitHub first: Account menu, Sign in to GitHub."))
        return
    token = appstate.token()
    git = appstate.gitExe

    def work():
        fork = slug
        localToo = False
        if path:
            origin = gitcli.remoteRepo(git, path)
            info = repoApi.getRepository(api, *origin) if origin else {}
            if info.get("fork"):
                fork, localToo = origin, True
            else:
                fork = gitcli.remoteRepo(git, path, contrib.FORK_REMOTE)
                if not fork:
                    return _("This repository is not a fork. Use Get changes from GitHub to bring its new commits.")
        info = repoApi.getRepository(api, *fork)
        if not info.get("fork"):
            return _("This repository is not a fork, so there is no original to update from.")
        branch = info.get("default_branch", "main")
        text = _(contrib.syncFork(api, fork[0], fork[1], branch))
        if localToo and gitcli.currentBranch(git, path) == branch:
            received = gitcli.getFromRemote(git, path, "origin", branch, token)
            if received:
                text += " " + _("{n} commit(s) also brought to this computer.").format(n=received)
        elif localToo:
            text += " " + _("This computer is on another branch; switch to {branch} and use Get changes from "
                            "GitHub to bring them here.").format(branch=branch)
        return text
    ui.message(_("Updating from the original repository..."))
    runAsync(parent, work, afterWork(parent, lambda text: text, onDone))


def forkAndClone(parent, api, owner, repo, onCloned):
    """Make your fork of owner/repo (or use the one you have) and clone it; the original is added as "upstream"."""
    from . import contribute as contrib
    from . import gitcli

    def forked(info, error):
        if error:
            showError(parent, error)
            return

        def cloned(path):
            try:
                gitcli.setRemote(appstate.gitExe, path, contrib.UPSTREAM_REMOTE, f"https://github.com/{owner}/{repo}.git")
            except gitcli.GitError:
                pass
            ui.message(_("Your fork is on this computer. Change files there, then use Send changes to the owner."))
            onCloned(path)
        clone(parent, info["full_name"], cloned)
    if confirm(parent, _("Make your own copy (fork) of {name} and clone it to this computer? This is the way to "
                         "suggest changes to a repository that belongs to someone else.").format(name=f"{owner}/{repo}")):
        ui.message(_("Making your fork..."))
        runAsync(parent, lambda: contrib.ensureFork(api, owner, repo, api.currentUser()), forked)


def pullToOriginal(parent, api, owner, repo, info, onDone=None):
    """A pull request from a branch of this fork to the original repository (no local repository needed)."""
    from . import contribute as contrib
    parentInfo = info.get("parent") or {}
    if not parentInfo:
        showError(parent, _("This repository is not a fork, so there is no original to send to."))
        return
    upstream = tuple(parentInfo["full_name"].split("/", 1))

    def loaded(result, error):
        if error:
            showError(parent, error)
            return
        mine, theirs = result
        with FormDialog(parent, _("New pull request to {repo}").format(repo=parentInfo["full_name"]), [
            ("title", "text", _("&Title"), ""),
            ("head", "combo", _("&Branch of your fork with the changes"), info.get("default_branch", ""), mine),
            ("base", "combo", _("Tar&get branch in the original"), parentInfo.get("default_branch", "main"), theirs),
            ("body", "multiline", _("&Description for the owner (optional)"), ""),
            ("draft", "check", _("Create as dra&ft"), False),
        ], okLabel=_("C&reate"), validate=lambda v: None if (v["title"].strip() and v["head"].strip()
                                                               and v["base"].strip())
                else _("Title, source branch and target branch are required.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        runAsync(parent, lambda: contrib.pullFromFork(api, *upstream, owner, v["head"].strip(), v["base"].strip(),
                                                      v["title"].strip(), v["body"], draft=v["draft"]),
                 afterWork(parent, lambda p: _("Pull request #{n} sent to {repo}.").format(
                     n=(p or {}).get("number", ""), repo=parentInfo["full_name"]), onDone))
    runAsync(parent, lambda: (repoApi.listRemoteBranches(api, owner, repo),
                              repoApi.listRemoteBranches(api, *upstream)), loaded)


# ----------------------------------------------------------------------
# git itself
# ----------------------------------------------------------------------

def installGit(parent, onDone=None):
    """Download Git for Windows (checked with its SHA-256) and install it silently; then use it."""
    from . import gitsetup
    announce = progressAnnouncer(_("Git for Windows downloaded"))
    ui.message(_("Downloading Git for Windows, about 70 MB. GitHub Explorer keeps working meanwhile; "
                 "Windows may ask for permission when the installation starts."))

    def work():
        return gitsetup.installLatest(progress=lambda percent: announce(percent, 100))

    def done(version, error):
        if error:
            showError(parent, error)
            return
        appstate.findGitNow()
        if appstate.gitExe:
            text = _("Git for Windows {version} is installed. Local repositories, cloning and sending changes "
                     "now work.").format(version=version)
            ui.message(text)
            showInfo(parent, text)
        else:
            showError(parent, _("Git for Windows was installed, but GitHub Explorer cannot find it yet. Close "
                                "and start GitHub Explorer again."))
        if onDone:
            onDone()
    runAsync(parent, work, done)


# ----------------------------------------------------------------------
# cloning
# ----------------------------------------------------------------------

def defaultCloneFolder():
    folder = appstate.settings.get("cloneFolder", "") if appstate.settings else ""
    if folder and os.path.isdir(folder):
        return folder
    documents = Path.home() / "Documents"
    githubFolder = documents / "GitHub"
    return str(githubFolder if githubFolder.is_dir() else documents)


def clone(parent, fullNameOrUrl, onCloned):
    """Clone into a chosen folder; onCloned(path) runs afterwards (for example to add it to the list)."""
    if not appstate.gitExe:
        showError(parent, appstate.gitError or _("Git is not available."))
        return
    parsed = repoApi.parseRepoText(fullNameOrUrl)
    if not parsed:
        showError(parent, _("Type it as owner/repository, for example nvaccess/nvda."))
        return
    owner, repo = parsed
    with wx.DirDialog(parent, _("Choose the folder to clone into"), defaultPath=defaultCloneFolder()) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        destination = dlg.GetPath()
    token = appstate.token()
    url = f"https://github.com/{owner}/{repo}.git"
    ui.message(_("Cloning {name}...").format(name=f"{owner}/{repo}"))

    def done(path, error):
        if error:
            showError(parent, error)
            return
        ui.message(_("Cloned to {p}.").format(p=path))
        onCloned(path)
    runAsync(parent, lambda: cloneRepository(appstate.gitExe, url, destination, token=token), done)


def openInGitHub(url):
    openInBrowser(url)
