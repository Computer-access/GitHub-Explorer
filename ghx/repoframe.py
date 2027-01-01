# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""The repository window: a local repository, a repository on GitHub, or both.

Local views: Changes, Commits, Branches and tags, Files. GitHub views: About, Files on GitHub,
Commits on GitHub, Issues, Pull requests, Releases, Actions. Each view has its own menu;
the Repository and Add-on Store menus work on the whole repository. Since 2.12.0 the views are lists side by
side (three to a row): Tab goes from list to list and then to the details, the menu follows the focused list.
"""

import os
from pathlib import Path

import ui
import wx

from . import actions as act
from . import appstate
from . import branchui
from . import fileops
from . import flows
from . import githubData as data
from . import releases as rel
from . import remoteFiles as rf
from . import repos as repoApi
from . import storeui
from . import website
from .browser import SEPARATOR, Action, BrowserFrame, View, findOpen, openOnce, windowKey
from .common import afterWork, copyAndSay, openInBrowser, requireApi, runAsync, when
from .forms import FormDialog, askText, choosePaths, confirm, pickOne, progressAnnouncer, showError, showInfo
from .gitcli import (addAndCommit, commitDiff, commitLog, createBranch, getStatus, listBranches, listRemoteBranches,
                     listTags, localChanges, remoteRepo, updateRepository, workingDiff)
from .githubApi import ApiError
from .localwork import LocalWorkMixin
from .itemframes import (askCloseReason, changeStatusText, labelsText, openIssueFrame, openLocalCommit,
                         openIssueOrPull, openPullFrame, openRemoteCommit, openRun, pullState, resultWords)
from .textwin import EditorFrame, TextFrame, showMarkdown


class RepoFrame(LocalWorkMixin, BrowserFrame):
    """path: a local repository folder (or None). slug: (owner, repo) on GitHub (or None, read from origin)."""

    def __init__(self, parent, path=None, slug=None, startView=None):
        self.path = path
        self.git = appstate.gitExe
        if path and not slug and self.git:
            slug = remoteRepo(self.git, path)
        self.owner, self.repo = slug if slug else (None, None)
        self.api = appstate.api() if slug else None
        self.info = {}
        self.branches = []
        views = []
        if path:
            views += self._localViews()
        if self.api:
            views += self._githubViews()
        for view in views:
            # 2.12.0: every view is a list of its own, side by side; Tab goes from list to list, then to the details
            view.group = "repository"
        title =Path(path).name if path else f"{self.owner}/{self.repo}"
        repoMenu = self._repositoryMenu()
        super().__init__(parent, _("Repository: {name}").format(name=title), views,
                         extraMenus=[(_("&Repository"), repoMenu), (_("Add-&on Store"), storeui.repositoryMenu(self))])
        if slug and not self.api:
            self.say(_("Sign in to GitHub to see issues, pull requests, releases and actions."))
        elif path and not slug:
            self.say(_("This repository has no GitHub origin, so GitHub views are not shown."))
        if self.api:
            runAsync(self, self._loadInfo, lambda r, e: None)
        self.Show()
        if startView and not self.showViewByTitle(startView):
            self.say(_("This view is not available for this repository."))
        self._list.SetFocus()

    # ----------------------------------------------------------------
    # Repository menu
    # ----------------------------------------------------------------

    def _repositoryMenu(self):
        local = lambda: bool(self.path and self.git)  # noqa: E731
        remote = lambda: bool(self.api)  # noqa: E731
        localOnGitHub = lambda: bool(self.path and self.git and self.owner)  # noqa: E731
        localOnly = lambda: bool(self.path and self.git and not self.owner)  # noqa: E731
        return [
            Action(_("Send changes to GitHub..."), lambda x: flows.sendChanges(self, self.path, self._refreshLocal),
                   "Ctrl+Shift+U", needsItem=False, enabled=localOnGitHub),
            Action(_("Get changes from GitHub"), lambda x: self._update(), "Ctrl+U", needsItem=False,
                   enabled=localOnGitHub),
            Action(_("Sync with GitHub (get and send)"), lambda x: flows.syncRepository(self, self.path,
                                                                                         self._refreshLocal),
                   "Ctrl+Shift+Y", needsItem=False, enabled=localOnGitHub),
            Action(_("Publish to GitHub..."), lambda x: flows.publish(self, self.path, self._afterPublish),
                   needsItem=False, enabled=localOnly),
            Action(_("Send changes to the owner (pull request)..."), lambda x: flows.contribute(
                self, self.path, self._afterContribute), "Ctrl+Shift+G", needsItem=False, enabled=localOnGitHub),
            Action(_("Get the original repository's new changes (update my fork)"), lambda x: flows.updateFromOriginal(
                self, path=self.path, slug=None if self.path else (self.owner, self.repo), onDone=self._afterFork),
                needsItem=False, enabled=lambda: bool(self.api and (self.path or self.info.get("fork")))),
            Action(_("Commit all changes (without sending)..."), lambda x: self._commitAll(), "Ctrl+K",
                   needsItem=False, enabled=local),
            Action(_("Switch branch..."), lambda x: self._switchBranchDialog(), "Ctrl+B", needsItem=False, enabled=local),
            Action(_("New branch..."), lambda x: self._newBranch(), needsItem=False, enabled=local),
            Action(_("Delete merged branches..."), lambda x: self._deleteMerged(), needsItem=False,
                   enabled=lambda: bool(self.api or (self.path and self.git))),
            SEPARATOR,
            website.menu(self, lambda x: (self.owner, self.repo) if self.owner else None,
                         lambda: self.api or requireApi(self), needsItem=False,
                         localPathOf=(lambda x: self.path) if self.path else None),
            *self._localRepositoryActions(),
            Action(_("Open the folder in File Explorer"), lambda x: os.startfile(self.path), needsItem=False,
                   enabled=local),
            SEPARATOR,
            Action(_("Open on GitHub"), lambda x: openInBrowser(f"https://github.com/{self.owner}/{self.repo}"),
                   needsItem=False, enabled=remote),
            Action(_("Read the README"), lambda x: self._readme(), needsItem=False, enabled=remote),
            Action(_("Edit the README..."), lambda x: self._editReadme(), needsItem=False, enabled=remote),
            Action(_("Upload files and folders to GitHub..."), lambda x: self._upload(), needsItem=False,
                   enabled=remote),
            Action(_("Download as ZIP..."), lambda x: flows.downloadZip(self, self.api, self.owner, self.repo,
                                                                         self._defaultBranch()),
                   needsItem=False, enabled=remote),
            SEPARATOR,
            Action(_("Repository settings..."), lambda x: self._settings(), needsItem=False, enabled=remote),
            Action(_("Topics..."), lambda x: flows.repoTopics(self, self.api, self.owner, self.repo, self.info,
                                                               self._afterInfo), needsItem=False, enabled=remote),
            Action(_("Star or unstar"), lambda x: flows.toggleStar(self, self.api, self.owner, self.repo),
                   needsItem=False, enabled=remote),
            Action(_("Fork to your account..."), lambda x: flows.fork(self, self.api, self.owner, self.repo),
                   needsItem=False, enabled=remote),
            Action(_("Fork and clone to this computer (to suggest changes)..."), lambda x: flows.forkAndClone(
                self, self.api, self.owner, self.repo, self._addToList), needsItem=False,
                enabled=lambda: bool(self.api and not self.path)),
            Action(_("New pull request to the original repository..."), lambda x: flows.pullToOriginal(
                self, self.api, self.owner, self.repo, self.info, self._afterFork), needsItem=False,
                enabled=lambda: bool(self.api and self.info.get("fork"))),
            Action(_("Add or remove bookmark"), lambda x: flows.toggleBookmark(f"{self.owner}/{self.repo}"),
                   needsItem=False, enabled=remote),
            Action(_("Copy clone address"), lambda x: copyAndSay(f"https://github.com/{self.owner}/{self.repo}.git"),
                   needsItem=False, enabled=remote),
            Action(_("Copy link"), lambda x: copyAndSay(f"https://github.com/{self.owner}/{self.repo}"),
                   needsItem=False, enabled=remote),
            Action(_("Clone to this computer..."), lambda x: self._clone(), needsItem=False,
                   enabled=lambda: bool(self.api and not self.path)),
            SEPARATOR,
            Action(_("Delete the repository on GitHub..."), lambda x: flows.deleteRepository(
                self, self.api, f"{self.owner}/{self.repo}", self.Close), needsItem=False, enabled=remote),
        ]

    def _defaultBranch(self):
        return self.info.get("default_branch", "main")

    def _loadInfo(self):
        self.info = repoApi.getRepository(self.api, self.owner, self.repo)
        self.branches = repoApi.listRemoteBranches(self.api, self.owner, self.repo)
        return self.info

    def _afterInfo(self):
        runAsync(self, self._loadInfo, lambda r, e: self.reloadView(self.aboutView) if not e else None)

    def _update(self):
        token = appstate.token()
        self.say(_("Updating..."))
        runAsync(self, lambda: updateRepository(self.git, self.path, token=token),
                 lambda msg, error: (showError(self, error) if error else self.say(msg), self._refreshLocal()))

    def _refreshLocal(self):
        for view in (self.changesView, self.commitsView, self.refsView, self.filesView):
            self.reloadView(view)

    def _commitAll(self):
        message = askText(self, _("Commit message"), _("Commit all changes"), multiline=True)
        if message and message.strip():
            addAndCommit(self.git, self.path, message.strip())
            self.say(_("Committed. To put it on GitHub, use Send changes to GitHub (Ctrl+Shift+U)."))
            self._refreshLocal()

    def _afterPublish(self):
        self.say(_("Close and open this repository again to see its GitHub views."))
        self._refreshLocal()

    def _deleteMerged(self):
        slug = (self.owner, self.repo) if self.owner else None
        branchui.deleteMerged(self, self.api, slug, self.path, self._afterBranches)

    def _afterBranches(self):
        """The lists of branches again, after some were deleted."""
        if self.path:
            self.reloadView(self.refsView)
        if self.api:
            def done(branches, error):
                if error:
                    return
                self.branches = branches
                if self._remoteBranch and self._remoteBranch not in branches:   # its files were shown
                    self._remoteBranch, self._remoteDir = self._defaultBranch(), ""
                    self.reloadView(self.remoteFilesView)
            runAsync(self, lambda: repoApi.listRemoteBranches(self.api, self.owner, self.repo), done)

    def _switchBranchDialog(self):
        refs = [name for name, current in listBranches(self.git, self.path) if not current]
        refs += [r.split("/", 1)[1] for r in listRemoteBranches(self.git, self.path)
                 if r.split("/", 1)[1] not in refs]
        if not refs:
            ui.message(_("There is no other branch."))
            return
        index = pickOne(self, _("Switch to which branch?"), refs)
        if index is not None:
            self._switchSafely(refs[index])

    def _newBranch(self, start=""):
        starts = [""] + [n for n, _c in listBranches(self.git, self.path)] + listRemoteBranches(self.git, self.path) \
                 + listTags(self.git, self.path)
        with FormDialog(self, _("New branch"), [
            ("name", "text", _("&Name of the new branch"), ""),
            ("start", "combo", _("&Start from (empty for the current commit; a branch, tag or commit ID)"), start,
             starts),
        ]) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        if v["name"].strip():
            createBranch(self.git, self.path, v["name"].strip(), v["start"].strip())
            self.say(_("Branch {b} created and switched to.").format(b=v["name"].strip()))
            self._refreshLocal()

    def _readme(self):
        def done(result, error):
            if error:
                showError(self, error)
                return
            name, text = result
            if name is None:
                ui.message(_("This repository has no README."))
            else:
                showMarkdown(self, f"{self.owner}/{self.repo}: {name}", text)
        runAsync(self, lambda: repoApi.getReadme(self.api, self.owner, self.repo), done)

    def _editReadme(self):
        branch = self._defaultBranch()

        def loaded(result, error):
            if error:
                showError(self, error)
                return
            path, sha, text = result
            state = {"sha": sha, "path": path or "README.md"}

            def commit(newText, message):
                rf.saveFile(self.api, self.owner, self.repo, state["path"], newText.encode("utf-8"), message, branch,
                            state["sha"])
                state["sha"] = rf.readFile(self.api, self.owner, self.repo, state["path"], branch)[1]
            EditorFrame(self, state["path"], text, commit=commit, remote=True,
                        defaultMessage=_("Update {name}").format(name=state["path"]))
        runAsync(self, lambda: repoApi.readmeInfo(self.api, self.owner, self.repo), loaded)

    def _upload(self):
        flows.uploadToRepository(self, self.api, self.owner, self.repo, self._defaultBranch(),
                                 branches=self.branches, onDone=lambda: self.reloadView(self.remoteFilesView))

    def _settings(self):
        if not self.info:
            ui.message(_("Wait until the repository information is loaded."))
            return
        flows.repoSettings(self, self.api, self.owner, self.repo, self.info, self.branches, self._afterInfo,
                           onRenamed=self._renamed)

    def _renamed(self, newName):
        if appstate.settings:
            appstate.settings.renameBookmark(f"{self.owner}/{self.repo}", f"{self.owner}/{newName}")
        self.repo = newName

    def _afterContribute(self):
        self._refreshLocal()
        if self.api and hasattr(self, "pullsView"):
            self.reloadView(self.pullsView)

    def _afterFork(self):
        if self.path:
            self._refreshLocal()

    def _addToList(self, path):
        """A fork cloned for contributing goes straight into the main window's list."""
        repos = appstate.repoStore.load()
        resolved = str(Path(path).resolve())
        if resolved not in repos:
            appstate.repoStore.save(repos + [resolved])
        main = self.GetParent()
        if main is not None and hasattr(main, "localView"):
            main.reloadView(main.localView)
        ui.message(_("Added to Local repositories in the main window."))

    def _clone(self):
        def cloned(path):
            if confirm(self, _("Add the cloned repository to the list?")):
                repos = appstate.repoStore.load()
                appstate.repoStore.save(repos + [str(Path(path).resolve())])
                ui.message(_("Added to the list."))
        flows.clone(self, f"{self.owner}/{self.repo}", cloned)

    # ----------------------------------------------------------------
    # local views
    # ----------------------------------------------------------------

    def _localViews(self):
        git, path = self.git, self.path
        self._commitFilter = {"author": "", "path": ""}
        self._localDir = ""

        def openCommit(c):
            openLocalCommit(self, git, path, c)

        self.changesView = View(
            _("Changes"), _("&Change"), lambda: localChanges(git, path),
            lambda c: f"{c['path']} ({changeStatusText(c['status'])})",
            lambda c: workingDiff(git, path, c["path"], maxChars=60_000), asyncDetail=True,
            actions=[
                Action(_("Edit the file..."), self._editChangedFile, "Ctrl+E"),
                Action(_("Commit this file..."), self._commitOne, "Ctrl+Shift+K"),
                Action(_("Commit all changes..."), lambda c: self._commitAll(), needsItem=False),
                *self._changesActions(),
            ],
            onActivate=lambda c: TextFrame(self, c["path"], workingDiff(git, path, c["path"])),
            statusText=lambda items: _("{n} changed file(s)").format(n=len(items)) + ", " + self._localStatusLine(),
            emptyText=_("No local changes."))
        self.commitsView = View(
            _("Commits"), _("&Commit"),
            lambda: commitLog(git, path, author=self._commitFilter["author"], filePath=self._commitFilter["path"]),
            lambda c: f"{c['short']} {c['subject']} ({c['author']}, {c['date']})",
            lambda c: commitDiff(git, path, c["sha"], maxChars=60_000), asyncDetail=True,
            moreLoader=lambda count: commitLog(git, path, skip=count, author=self._commitFilter["author"],
                                               filePath=self._commitFilter["path"]),
            actions=[
                Action(_("New branch from this commit..."), lambda c: self._newBranch(c["sha"])),
                Action(_("Copy commit ID"), lambda c: copyAndSay(c["sha"])),
                *self._commitsActions(),
                SEPARATOR,
                Action(_("Filter by author or path..."), lambda c: self._filterCommits(), needsItem=False),
            ],
            onActivate=openCommit, emptyText=_("No commits."),
            statusText=lambda items: _("{count} commit(s) shown").format(count=len(items)) + (
                " (" + _("filtered") + ")" if any(self._commitFilter.values()) else ""))
        self.refsView = View(
            _("Branches and tags"), _("&Branch"), self._loadRefs, lambda r: r[3], self._refDetail,
            actions=[
                Action(_("Switch to this branch"), self._switchTo),
                Action(_("New branch from this one..."), lambda r: self._newBranch(r[1])),
                Action(_("New branch..."), lambda r: self._newBranch(), "Ctrl+Shift+N", needsItem=False),
                SEPARATOR,
                *self._refsActions(),
            ],
            onActivate=self._switchTo, emptyText=_("No branches."))
        self.filesView = View(
            _("Files"), _("Fol&der"), self._loadLocalDir, self._describeLocal, self._previewLocal, asyncDetail=True,
            actions=[
                Action(_("Go up one folder"), lambda e: self._localUp(), "Back", needsItem=False),
                Action(_("Edit..."), self._editLocal, "Ctrl+E"),
                Action(_("Open in the default program"), self._openDefault, "Ctrl+Shift+O"),
                SEPARATOR,
                Action(_("New file..."), lambda e: self._newLocalFile(), "Ctrl+N", needsItem=False),
                Action(_("New folder..."), lambda e: self._newLocalFolder(), "Ctrl+Shift+N", needsItem=False),
                Action(_("Rename or move..."), self._renameLocal, "F2"),
                Action(_("Copy to another name..."), self._copyLocal),
                Action(_("Move to the Recycle Bin..."), self._deleteLocal, "Del"),
                Action(_("Add files and folders from this computer..."), lambda e: self._addFromComputer(),
                       needsItem=False),
                SEPARATOR,
                Action(_("Show the changes of this file"), lambda e: TextFrame(self, e[2], workingDiff(git, path, e[2]))),
                Action(_("Copy the path"), lambda e: copyAndSay(str(fileops.resolveInside(path, e[2])))),
            ],
            onActivate=self._openLocal, emptyText=_("This folder is empty."),
            statusText=lambda items: _("Folder /{p}, {n} item(s)").format(p=self._localDir, n=len(items)))
        return [self.changesView, self.commitsView, self.refsView, self.filesView]

    def _filterCommits(self):
        with FormDialog(self, _("Filter commits"), [
            ("author", "text", _("&Author name or email (empty for all)"), self._commitFilter["author"]),
            ("path", "text", _("File or folder &path (empty for all)"), self._commitFilter["path"]),
        ]) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return False
            v = dlg.values()
        self._commitFilter = {"author": v["author"].strip(), "path": v["path"].strip().replace("\\", "/")}
        return True

    def _editChangedFile(self, change):
        if change["status"] == "deleted":
            ui.message(_("This file was deleted."))
            return
        self._editLocal(("file", Path(change["path"]).name, change["path"], ""))

    def _commitOne(self, change):
        message = askText(self, _("Commit message"), _("Commit {path}").format(path=change["path"]), multiline=True)
        if message and message.strip():
            # a renamed file: the old name goes in the same commit, or the old file would stay (2.9.0)
            paths = [change["path"]] + ([change["oldPath"]] if change.get("oldPath") else [])
            addAndCommit(self.git, self.path, message.strip(), paths=paths)
            self.say(_("Committed. To put it on GitHub, use Send changes to GitHub (Ctrl+Shift+U)."))
            self._refreshLocal()

    def _loadRefs(self):
        result = []
        for name, current in listBranches(self.git, self.path):
            result.append(("branch", name, current, f"{_('Branch')}: {name}" + (f" ({_('current')})" if current else "")))
        for name in listRemoteBranches(self.git, self.path):
            result.append(("remote", name, False, f"{_('Remote branch')}: {name}"))
        for name in listTags(self.git, self.path):
            result.append(("tag", name, False, f"{_('Tag')}: {name}"))
        return result

    def _refDetail(self, ref):
        if ref[0] == "branch":
            return _("Current branch.") if ref[2] else _("Local branch. Press Enter to switch to it.")
        if ref[0] == "remote":
            return _("Branch on GitHub, as of the last update. Switching creates a local branch that follows it.")
        return _("Tag {name}.").format(name=ref[1])

    def _switchTo(self, ref):
        if ref[0] == "tag":
            ui.message(_("Only branches can be switched to."))
            return
        if ref[0] == "branch" and ref[2]:
            ui.message(_("This is already the current branch."))
            return
        name = ref[1].split("/", 1)[1] if ref[0] == "remote" else ref[1]
        self._switchSafely(name)

    def _loadLocalDir(self):
        entries = fileops.listDirectory(self.path, self._localDir)
        try:
            changes = {c["path"]: c["status"] for c in localChanges(self.git, self.path)}
        except Exception:
            changes = {}
        marked = []
        for kind, name, rel_ in entries:
            status = changes.get(rel_, "")
            if kind == "folder" and not status and any(p.startswith(rel_ + "/") for p in changes):
                status = "has changes"
            marked.append((kind, name, rel_, status))
        return marked

    @staticmethod
    def _describeLocal(e):
        label = f"{e[1]}/" if e[0] == "folder" else e[1]
        status = _("has changes") if e[3] == "has changes" else changeStatusText(e[3])
        return f"{label} ({status})" if e[3] else label

    def _previewLocal(self, e):
        if e[0] == "folder":
            return _("Folder. Press Enter to open it.")
        text, _page, count = fileops.readPage(self.path, e[2], pageChars=20_000)
        return text + ("\n\n" + _("[Only the start is shown. Press Enter to read all of it.]") if count > 1 else "")

    def _openLocal(self, e):
        if e[0] == "folder":
            self._localDir = e[2]
            self.reload()
            return
        kind = fileops.fileKind(e[2])
        if kind == "image":
            self._openDefault(e)
        elif kind == "markdown":
            text, _p, _c = fileops.readPage(self.path, e[2], pageChars=2_000_000)
            showMarkdown(self, e[1], text)
        else:
            TextFrame(self, e[2], pager=lambda page: fileops.readPage(self.path, e[2], page))

    def _localUp(self):
        if not self._localDir:
            ui.message(_("Already at the top folder."))
            return
        self._localDir = self._localDir.rsplit("/", 1)[0] if "/" in self._localDir else ""
        self.reload()

    def _editLocal(self, e):
        if e[0] != "file":
            ui.message(_("Only files can be edited."))
            return
        text, info = fileops.readForEdit(self.path, e[2])
        EditorFrame(self, e[2], text,
                    save=lambda t: fileops.writeText(self.path, e[2], t, info),
                    commit=lambda t, message: addAndCommit(self.git, self.path, message, paths=[e[2]]),
                    defaultMessage=_("Update {name}").format(name=Path(e[2]).name),
                    onClosed=self._refreshLocal)

    def _openDefault(self, e):
        try:
            os.startfile(str(fileops.resolveInside(self.path, e[2])))
        except OSError:
            showError(self, _("No program is set to open this kind of file."))

    def _newLocalFile(self):
        name = askText(self, _("Name of the new file, for example notes.txt"), _("New file"))
        if name:
            relPath = fileops.newFile(self.path, self._localDir, name)
            self.say(_("File created."))
            self.reload()
            if confirm(self, _("Open the new file in the editor?")):
                self._editLocal(("file", name, relPath, ""))

    def _newLocalFolder(self):
        name = askText(self, _("Name of the new folder"), _("New folder"))
        if name:
            fileops.newFolder(self.path, self._localDir, name)
            self.say(_("Folder created. Git shows a folder only after a file is added to it."))
            return True

    def _renameLocal(self, e):
        newPath = askText(self, _("New name, or a path from the top folder to move it, for example docs/{name}")
                          .format(name=e[1]), _("Rename or move"), default=e[2])
        if newPath and newPath.strip() != e[2]:
            result = fileops.renameOrMove(self.path, e[2], newPath.strip())
            self.say(_("Renamed or moved to {path}.").format(path=result))
            return True

    def _copyLocal(self, e):
        stem, dot, ext = e[2].rpartition(".") if e[0] == "file" and "." in e[1] else (e[2], "", "")
        default = f"{stem} copy{dot}{ext}" if dot else f"{e[2]} copy"
        newPath = askText(self, _("Path of the copy, from the top folder"), _("Copy"), default=default)
        if newPath:
            result = fileops.copyItem(self.path, e[2], newPath.strip())
            self.say(_("Copied to {path}.").format(path=result))
            return True

    def _deleteLocal(self, e):
        what = _("folder {name} and everything in it") if e[0] == "folder" else _("file {name}")
        if confirm(self, _("Move the {what} to the Recycle Bin?").format(what=what.format(name=e[1]))):
            fileops.moveToRecycleBin(self.path, e[2])
            self.say(_("Moved to the Recycle Bin."))
            return True

    def _addFromComputer(self):
        sources = choosePaths(self, _("Files and folders to copy into this folder"), _("&Copy here"))
        if not sources:
            return
        for source in sources:
            fileops.copyFromOutside(self.path, self._localDir, source)
        self.say(_("{count} item(s) copied.").format(count=len(sources)))
        self.reload()

    # ----------------------------------------------------------------
    # GitHub views
    # ----------------------------------------------------------------

    def _githubViews(self):
        api, owner, repo = self.api, self.owner, self.repo
        self._remoteDir = ""
        self._remoteBranch = ""
        self._canWrite = False
        self._issueFilter = {"state": "open", "label": "", "assignee": "", "text": ""}
        self._pullState = "open"
        self._releaseKind = "all"
        self._runFilter = {"branch": "", "status": ""}

        self.aboutView = View(
            _("About"), _("&About"), self._aboutLines, lambda line: line, lambda line: self._aboutText(),
            actions=[Action(_("Copy the line"), lambda line: copyAndSay(line)),
                     Action(_("Read the README"), lambda line: self._readme(), needsItem=False)],
            emptyText=_("Loading..."))
        self.remoteFilesView = View(
            _("Files on GitHub"), _("Fol&der"), self._loadRemoteDir, self._describeRemote, self._previewRemote,
            asyncDetail=True, onActivate=self._openRemote,
            actions=[
                Action(_("Go up one folder"), lambda e: self._remoteUp(), "Back", needsItem=False),
                Action(_("Edit..."), self._editRemote, "Ctrl+E"),
                Action(_("Switch branch on GitHub..."), lambda e: self._switchRemoteBranch(), "Ctrl+Shift+H",
                       needsItem=False),
                SEPARATOR,
                Action(_("New file..."), lambda e: self._newRemoteFile(), "Ctrl+N", needsItem=False),
                Action(_("New folder..."), lambda e: self._newRemoteFolder(), "Ctrl+Shift+N", needsItem=False),
                Action(_("Upload files and folders here..."), lambda e: self._uploadHere(), needsItem=False),
                Action(_("Rename or move..."), lambda e: self._moveRemote(e, False), "F2"),
                Action(_("Duplicate..."), lambda e: self._moveRemote(e, True)),
                Action(_("Delete..."), self._deleteRemote, "Del"),
                SEPARATOR,
                Action(_("History"), lambda e: self._history(e["path"]), "Ctrl+H"),
                Action(_("Download..."), self._downloadRemote),
                Action(_("Copy GitHub link"), lambda e: copyAndSay(rf.webUrl(owner, repo, self._remoteBranch, e["path"],
                                                                             e["type"] == "dir")), "Ctrl+Shift+L"),
                Action(_("Copy raw address"), lambda e: copyAndSay(rf.rawUrl(owner, repo, self._remoteBranch, e["path"])),
                       enabled=lambda: (self.selectedItem() or {}).get("type") == "file"),
                Action(_("Copy file content"), self._copyRemoteContent,
                       enabled=lambda: (self.selectedItem() or {}).get("type") == "file"),
                Action(_("Copy the path"), lambda e: copyAndSay(e["path"])),
                Action(_("Properties"), self._remoteProperties),
                Action(_("Open in browser"), lambda e: openInBrowser(rf.webUrl(owner, repo, self._remoteBranch,
                                                                               e["path"], e["type"] == "dir")),
                       "Ctrl+Shift+B"),
                SEPARATOR,
                Action(_("Create a branch from this branch..."), lambda e: self._createRemoteBranch(), needsItem=False),
                Action(_("Delete the branch whose files are shown..."), lambda e: self._deleteRemoteBranch(),
                       needsItem=False, enabled=lambda: self._remoteBranch not in ("", self._defaultBranch())),
                Action(_("Delete merged branches..."), lambda e: self._deleteMerged(), needsItem=False),
            ],
            statusText=lambda items: _("Branch {b}, folder /{p}, {n} item(s)").format(
                b=self._remoteBranch, p=self._remoteDir, n=len(items)),
            emptyText=_("This folder is empty."))
        self.remoteCommitsView = View(
            _("Commits on GitHub"), _("&Commit"),
            lambda: rf.history(api, owner, repo, "", self._remoteBranch or self._defaultBranch()),
            self._commitLine, lambda c: (c.get("commit") or {}).get("message", "") + "\n\n" + c.get("html_url", ""),
            moreLoader=lambda count: rf.history(api, owner, repo, "", self._remoteBranch or self._defaultBranch(),
                                                limit=count + 100)[count:],
            actions=[Action(_("Copy commit ID"), lambda c: copyAndSay(c["sha"])),
                     Action(_("Open in browser"), lambda c: openInBrowser(c.get("html_url")), "Ctrl+Shift+B")],
            onActivate=lambda c: openRemoteCommit(self, api, owner, repo, c["sha"]), emptyText=_("No commits."))
        self.issuesView = View(
            _("Issues"), _("&Issue"), self._loadIssues, self._describeIssue, self._issueDetail,
            onActivate=self._openIssue,
            actions=[
                Action(_("New issue..."), lambda i: self._newIssue(), "Ctrl+N", needsItem=False),
                Action(_("Add comment..."), self._commentIssue, "Ctrl+R"),
                Action(_("Close or reopen..."), self._toggleIssue, "Ctrl+Shift+X"),
                SEPARATOR,
                Action(_("Filter issues..."), lambda i: self._filterIssues(), "Ctrl+Shift+I", needsItem=False),
                Action(_("Open in browser"), lambda i: openInBrowser(i.get("html_url")), "Ctrl+Shift+B"),
                Action(_("Copy link"), lambda i: copyAndSay(i.get("html_url")), "Ctrl+Shift+L"),
            ],
            statusText=self._issueStatus, emptyText=_("No issues."))
        self.pullsView = View(
            _("Pull requests"), _("&Pull request"), lambda: data.listPulls(api, owner, repo, state=self._pullState),
            lambda p: f"#{p['number']} {p['title']} ({p['head']['ref']} " + _("into") + f" {p['base']['ref']}, "
                      f"{pullState(p)}, {(p.get('user') or {}).get('login', '')})",
            lambda p: f"#{p['number']} {p['title']}\n{_('State')}: {pullState(p)}\n\n"
                      + (p.get("body") or _("(no description)")),
            onActivate=self._openPull,
            actions=[
                Action(_("New pull request..."), lambda p: self._newPull(), "Ctrl+N", needsItem=False),
                Action(_("Add comment..."), self._commentPull, "Ctrl+R"),
                Action(_("Merge..."), lambda p: flows.startMerge(self, api, owner, repo, p["number"],
                                                                  lambda: self.reloadView(self.pullsView)), "Ctrl+M"),
                Action(_("Close or reopen"), self._togglePull, "Ctrl+Shift+X"),
                Action(_("Check out on this computer (to try it)"), self._checkoutPull,
                       enabled=lambda: bool(self.path and self.git)),
                SEPARATOR,
                Action(_("Show open, closed or all..."), lambda p: self._filterPulls(), needsItem=False),
                Action(_("Open in browser"), lambda p: openInBrowser(p.get("html_url")), "Ctrl+Shift+B"),
                Action(_("Copy link"), lambda p: copyAndSay(p.get("html_url")), "Ctrl+Shift+L"),
            ],
            statusText=lambda items: _("{count} pull request(s), {state}").format(
                count=len(items), state={"open": _("open"), "closed": _("closed"),
                                         "all": _("open and closed")}[self._pullState]),
            emptyText=_("No pull requests."))
        reloadReleases = lambda: self.reloadView(self.releasesView)  # noqa: E731
        self.releasesView = View(
            _("Releases"), _("Re&lease"), lambda: rel.listReleases(api, owner, repo, kind=self._releaseKind),
            rel.describeRelease, flows.releaseText,
            onActivate=lambda r: TextFrame(self, rel.describeRelease(r), flows.releaseText(r)),
            actions=[
                Action(_("New release..."), lambda r: flows.beforeRelease(self, self.path, lambda: flows.newRelease(
                    self, api, owner, repo, reloadReleases)), "Ctrl+N",
                       needsItem=False),
                Action(_("Edit the release..."), lambda r: flows.editRelease(self, api, owner, repo, r, reloadReleases),
                       "Ctrl+E"),
                Action(_("Delete the release..."), lambda r: flows.deleteRelease(self, api, owner, repo, r,
                                                                                  reloadReleases), "Del"),
                SEPARATOR,
                Action(_("Attach files and folders..."), lambda r: flows.uploadToRelease(self, api, owner, repo, r, reloadReleases),
                       "Ctrl+Shift+A"),
                Action(_("Download a file..."), lambda r: flows.downloadAsset(self, api, owner, repo, r), "Ctrl+D"),
                Action(_("Delete a file..."), lambda r: flows.deleteAsset(self, api, owner, repo, r, reloadReleases)),
                Action(_("Copy a download link"), lambda r: flows.copyDownloadLink(self, r), "Ctrl+Shift+L"),
                SEPARATOR,
                Action(_("Read the notes as a web page"), lambda r: showMarkdown(self, rel.describeRelease(r),
                                                                                 r.get("body") or "")),
                Action(_("Show all, published, drafts or pre-releases..."), lambda r: self._filterReleases(),
                       needsItem=False),
                Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url")), "Ctrl+Shift+B"),
            ],
            emptyText=_("No releases yet."))
        self.actionsView = View(
            _("Actions"), _("Wor&kflow run"),
            lambda: act.listRuns(api, owner, repo, branch=self._runFilter["branch"], status=self._runFilter["status"]),
            lambda r: _("{name}: {result} (run {n}, {branch}, {event}, {when})").format(
                name=r.get("name") or r.get("display_title", ""), result=resultWords(r), n=r.get("run_number", ""),
                branch=r.get("head_branch", ""), event=r.get("event", ""), when=when(r.get("created_at"))),
            lambda r: f"{r.get('display_title', '')}\n{resultWords(r)}\n{r.get('html_url', '')}",
            onActivate=lambda r: openRun(self, api, owner, repo, r, lambda: self.reloadView(self.actionsView)),
            actions=[
                Action(_("Re-run failed jobs"), lambda r: self._rerun(r, True), "Ctrl+Shift+R"),
                Action(_("Re-run all jobs"), lambda r: self._rerun(r, False)),
                Action(_("Cancel the run"), self._cancelRun),
                SEPARATOR,
                Action(_("Run a workflow..."), lambda r: self._dispatch(), "Ctrl+N", needsItem=False),
                Action(_("Filter by branch or result..."), lambda r: self._filterRuns(), needsItem=False),
                Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url")), "Ctrl+Shift+B"),
            ],
            statusText=lambda items: _("{count} run(s), {branch}, {status}").format(
                count=len(items), branch=self._runFilter["branch"] or _("all branches"),
                status=self._runFilter["status"] or _("any result")),
            emptyText=_("No workflow runs."))
        self.notificationsView = View(
            _("Notifications"), _("&Notification"), lambda: data.listRepoNotifications(api, owner, repo),
            lambda n: f"{(n.get('subject') or {}).get('title', '')} ({(n.get('subject') or {}).get('type', '')}"
                      + ("" if n.get("unread", True) else ", " + _("read")) + ")",
            lambda n: f"{(n.get('subject') or {}).get('title', '')}\n{_('Reason')}: {n.get('reason', '')}\n"
                      f"{_('Updated')}: {when(n.get('updated_at'))}",
            onActivate=self._openNotification,
            actions=[
                Action(_("Mark as read"), self._markNotificationRead, "Ctrl+Shift+R"),
                Action(_("Mark all of this repository as read"), lambda n: self._markRepoNotificationsRead(),
                       needsItem=False),
                Action(_("Open in browser"), lambda n: openInBrowser(self._notificationUrl(n)), "Ctrl+Shift+B"),
            ],
            emptyText=_("No unread notifications for this repository."))
        return [self.aboutView, self.remoteFilesView, self.remoteCommitsView, self.issuesView, self.pullsView,
                self.releasesView, self.actionsView, self.notificationsView]

    # notifications of this repository

    @staticmethod
    def _notificationUrl(n):
        return data.htmlUrlFromApi(((n.get("subject") or {}).get("url") or ""),
                                   (n.get("repository") or {}).get("html_url", ""))

    def _openNotification(self, n):
        target = data.subjectTarget(n)
        if not target:
            openInBrowser(self._notificationUrl(n))
            return
        if appstate.option("markReadOnOpen") and n.get("unread", True):
            try:
                data.markNotificationRead(self.api, n["id"])
            except ApiError:
                pass
        openIssueOrPull(self, self.api, *target)
        return appstate.option("markReadOnOpen")

    def _markNotificationRead(self, n):
        data.markNotificationRead(self.api, n["id"])
        self.say(_("Marked as read."))
        return True

    def _markRepoNotificationsRead(self):
        if confirm(self, _("Mark every notification of this repository as read?")):
            data.markRepoNotificationsRead(self.api, self.owner, self.repo)
            self.say(_("Marked as read."))
            return True

    # about

    def _aboutLines(self):
        if not self.info:
            self._loadInfo()
        return [line for line in self._aboutText().splitlines() if line.strip()] + \
            [_("Branch on GitHub: {b}").format(b=b) for b in self.branches]

    def _aboutText(self):
        i = self.info
        yes = lambda v: _("yes") if v else _("no")  # noqa: E731
        lines = [i.get("full_name", ""), i.get("description") or ""]
        visibility = _("private") if i.get("private") else _("public")
        if i.get("archived"):
            visibility += ", " + _("archived")
        if i.get("fork"):
            visibility += ", " + _("fork")
        lines += [_("Visibility: {v}").format(v=visibility),
                  _("Stars: {s}, forks: {f}, watchers: {w}, open issues and pull requests: {i}").format(
                      s=i.get("stargazers_count", 0), f=i.get("forks_count", 0),
                      w=i.get("subscribers_count", i.get("watchers_count", 0)), i=i.get("open_issues_count", 0)),
                  _("Default branch: {b}").format(b=i.get("default_branch", ""))]
        if i.get("language"):
            lines.append(_("Main language: {l}").format(l=i["language"]))
        lines.append(_("Topics: {t}").format(t=", ".join(i.get("topics") or []) or _("none")))
        if (i.get("license") or {}).get("name"):
            lines.append(_("License: {l}").format(l=i["license"]["name"]))
        if i.get("homepage"):
            lines.append(_("Homepage: {h}").format(h=i["homepage"]))
        lines.append(_("Issues enabled: {i}, wiki enabled: {w}").format(i=yes(i.get("has_issues")),
                                                                         w=yes(i.get("has_wiki"))))
        if i.get("parent"):
            lines.append(_("Forked from: {p}").format(p=i["parent"].get("full_name", "")))
        lines.append(_("Created: {c}, last push: {p}").format(c=(i.get("created_at") or "")[:10],
                                                              p=(i.get("pushed_at") or "")[:10]))
        lines.append(_("Page: {u}").format(u=i.get("html_url", "")))
        lines.append(_("Clone address: {u}").format(u=i.get("clone_url", "")))
        return "\n".join(lines)

    # files on GitHub

    def _loadRemoteDir(self):
        if not self.info:
            self._loadInfo()
        if not self._remoteBranch:
            self._remoteBranch = self._defaultBranch()
        self._canWrite = bool((self.info.get("permissions") or {}).get("push"))
        return rf.listDirectory(self.api, self.owner, self.repo, self._remoteDir, self._remoteBranch)

    @staticmethod
    def _describeRemote(e):
        if e["type"] == "dir":
            return e["name"] + "/"
        if e["type"] == "file":
            return f"{e['name']} ({fileops.formatSize(e.get('size', 0))})"
        return f"{e['name']} ({e['type']})"

    def _previewRemote(self, e):
        if e["type"] == "dir":
            return _("Folder. Press Enter to open it.")
        if e["type"] != "file":
            return e["type"]
        if e.get("size", 0) > 2_000_000:
            return _("Large file. Use Download.")
        raw, _sha = rf.readFile(self.api, self.owner, self.repo, e["path"], self._remoteBranch)
        try:
            text = rf.decodeText(raw)[0]
        except ApiError as error:
            return str(error)
        return text[:20_000] + ("\n\n" + _("[Only the start is shown. Press Enter to read all of it.]")
                                if len(text) > 20_000 else "")

    def _needWrite(self):
        if not self._canWrite:
            showError(self, _("You do not have write access to this repository."))
            return False
        return True

    def _openRemote(self, e):
        if e["type"] == "dir":
            self._remoteDir = e["path"]
            self.reload()
            return
        if e["name"].lower().endswith((".md", ".markdown")):
            runAsync(self, lambda: rf.decodeText(rf.readFile(self.api, self.owner, self.repo, e["path"],
                                                             self._remoteBranch)[0])[0],
                     lambda text, error: showError(self, error) if error else showMarkdown(self, e["name"], text))
            return
        self._editRemote(e, viewOnly=not self._canWrite)

    def _remoteUp(self):
        if not self._remoteDir:
            ui.message(_("Already at the top folder."))
            return
        self._remoteDir = self._remoteDir.rsplit("/", 1)[0] if "/" in self._remoteDir else ""
        self.reload()

    def _switchRemoteBranch(self):
        branches = self.branches or repoApi.listRemoteBranches(self.api, self.owner, self.repo)
        index = pickOne(self, _("Choose a branch"), branches,
                        branches.index(self._remoteBranch) if self._remoteBranch in branches else 0)
        if index is not None:
            self._remoteBranch, self._remoteDir = branches[index], ""
            self.say(_("Branch {b}.").format(b=self._remoteBranch))
            self.reloadView(self.remoteFilesView)
            self.reloadView(self.remoteCommitsView)

    def _editRemote(self, e, viewOnly=False):
        if e["type"] != "file":
            ui.message(_("Only files can be edited."))
            return
        if not viewOnly and not self._needWrite():
            return
        branch = self._remoteBranch

        def loaded(result, error):
            if error:
                showError(self, error)
                return
            raw, sha = result
            try:
                text, editable = rf.decodeText(raw)
            except ApiError as err:
                showError(self, str(err))
                return
            state = {"sha": sha}

            def commit(newText, message):
                rf.saveFile(self.api, self.owner, self.repo, e["path"], newText.encode("utf-8"), message, branch,
                            state["sha"])
                state["sha"] = rf.readFile(self.api, self.owner, self.repo, e["path"], branch)[1]
            readOnly = viewOnly or not editable
            if readOnly and not viewOnly:
                ui.message(_("This file is not UTF-8 text, so it opens read only."))
            EditorFrame(self, e["path"], text, commit=commit, remote=True, readOnly=readOnly,
                        defaultMessage=_("Update {name}").format(name=e["name"]),
                        onClosed=lambda: self.reloadView(self.remoteFilesView))
        runAsync(self, lambda: rf.readFile(self.api, self.owner, self.repo, e["path"], branch), loaded)

    def _target(self, name):
        return f"{self._remoteDir}/{name}" if self._remoteDir else name

    def _newRemoteFile(self):
        if not self._needWrite():
            return
        with FormDialog(self, _("New file"), [
            ("name", "text", _("File &name with extension, for example notes.txt"), ""),
            ("content", "multiline", _("&Content"), ""),
            ("message", "text", _("Commit &message"), ""),
        ], okLabel=_("C&reate"), validate=lambda v: None if v["name"].strip() else _("Type a name first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        path = self._target(v["name"].strip())
        message = v["message"].strip() or _("Create {name}").format(name=v["name"].strip())
        runAsync(self, lambda: rf.saveFile(self.api, self.owner, self.repo, path,
                                           v["content"].replace("\r\n", "\n").encode("utf-8"), message,
                                           self._remoteBranch),
                 afterWork(self, _("File created."), lambda: self.reloadView(self.remoteFilesView)))

    def _newRemoteFolder(self):
        if not self._needWrite():
            return
        name = askText(self, _("Name of the new folder"), _("New folder"))
        if name and name.strip():
            runAsync(self, lambda: rf.createFolder(self.api, self.owner, self.repo, self._remoteBranch,
                                                   self._target(name.strip()),
                                                   _("Create folder {name}").format(name=name.strip())),
                     afterWork(self, _("Folder created with a .gitkeep file, because Git cannot store empty folders."),
                               lambda: self.reloadView(self.remoteFilesView)))

    def _uploadHere(self):
        if self._needWrite():
            flows.uploadToRepository(self, self.api, self.owner, self.repo, self._remoteBranch or self._defaultBranch(),
                                     targetFolder=self._remoteDir, branches=self.branches,
                                     onDone=lambda: self.reloadView(self.remoteFilesView))

    def _moveRemote(self, e, keepOld):
        if not self._needWrite():
            return
        newPath = askText(self, _("New path from the top folder, for example docs/{name}").format(name=e["name"]),
                          _("Duplicate") if keepOld else _("Rename or move"), default=e["path"])
        if not newPath or newPath.strip() == e["path"]:
            return
        message = (_("Copy {old} to {new}") if keepOld else _("Move {old} to {new}")).format(old=e["path"],
                                                                                           new=newPath.strip())
        runAsync(self, lambda: rf.moveItem(self.api, self.owner, self.repo, self._remoteBranch, e["path"],
                                           newPath.strip(), message, keepOld=keepOld),
                 afterWork(self, _("Done in one commit."), lambda: self.reloadView(self.remoteFilesView)))

    def _deleteRemote(self, e):
        if not self._needWrite():
            return
        what = _("folder {name} and everything in it") if e["type"] == "dir" else _("file {name}")
        if not confirm(self, _("Delete the {what} on GitHub, on branch {b}? It stays in the history.").format(
                what=what.format(name=e["name"]), b=self._remoteBranch)):
            return
        message = askText(self, _("Commit message"), _("Delete"), default=_("Delete {name}").format(name=e["path"]))
        if message and message.strip():
            runAsync(self, lambda: rf.deleteItem(self.api, self.owner, self.repo, self._remoteBranch, e["path"],
                                                 message.strip()),
                     afterWork(self, _("Deleted."), lambda: self.reloadView(self.remoteFilesView)))

    def _history(self, path):
        api, owner, repo, branch = self.api, self.owner, self.repo, self._remoteBranch
        view = View(_("History of {path}").format(path=path or "/"), _("&Commit"),
                    lambda: rf.history(api, owner, repo, path, branch), self._commitLine,
                    lambda c: (c.get("commit") or {}).get("message", ""),
                    actions=[],
                    onActivate=lambda c: openRemoteCommit(frame, api, owner, repo, c["sha"]), emptyText=_("No commits."))
        frame = BrowserFrame(self, view.title, [view])
        frame.Show()

    @staticmethod
    def _commitLine(c):
        info = c.get("commit") or {}
        first = (info.get("message") or "").splitlines()[0] if info.get("message") else ""
        return f"{c.get('sha', '')[:7]} {first} ({(info.get('author') or {}).get('name', '')}, " \
               f"{when((info.get('author') or {}).get('date'))})"

    def _downloadRemote(self, e):
        from .forms import chooseDownloadFolder
        folder = chooseDownloadFolder(self)
        if not folder:
            return
        if e["type"] == "dir":
            target = os.path.join(folder, e["name"] + ".zip")
            work = lambda: rf.downloadFolderZip(self.api, self.owner, self.repo, self._remoteBranch, e["path"], target,  # noqa: E731
                                                progressAnnouncer(_("Downloaded")))
        else:
            target = os.path.join(folder, e["name"])
            work = lambda: rf.downloadFile(self.api, self.owner, self.repo, e["path"], self._remoteBranch, target)  # noqa: E731
        if os.path.exists(target) and not confirm(self, _("{name} already exists there. Replace it?").format(
                name=os.path.basename(target))):
            return
        ui.message(_("Downloading {name}...").format(name=e["name"]))
        runAsync(self, work, afterWork(self, _("Downloaded to {p}.").format(p=target)))

    def _copyRemoteContent(self, e):
        runAsync(self, lambda: rf.decodeText(rf.readFile(self.api, self.owner, self.repo, e["path"],
                                                         self._remoteBranch)[0])[0],
                 lambda text, error: showError(self, error) if error else copyAndSay(text))

    def _remoteProperties(self, e):
        lines = [e["path"], _("Kind: {k}").format(k=_("folder") if e["type"] == "dir" else _("file"))]
        if e["type"] == "file":
            lines.append(_("Size: {s}").format(s=fileops.formatSize(e.get("size", 0))))
        lines += [_("Branch: {b}").format(b=self._remoteBranch), _("Git object: {sha}").format(sha=e.get("sha", ""))]
        showInfo(self, "\n".join(lines), _("Properties"))

    def _createRemoteBranch(self):
        if not self._needWrite():
            return
        name = askText(self, _("Name of the new branch, starting at {start}").format(start=self._remoteBranch),
                       _("New branch"))
        if name and name.strip():
            def done(result, error):
                if error:
                    showError(self, error)
                    return
                self._remoteBranch = name.strip()
                self.branches.append(self._remoteBranch)
                self.say(_("Branch {b} created and switched to.").format(b=self._remoteBranch))
                self.reloadView(self.remoteFilesView)
            runAsync(self, lambda: rf.createBranch(self.api, self.owner, self.repo, name.strip(), self._remoteBranch),
                     done)

    def _deleteRemoteBranch(self):
        if not self._needWrite():
            return
        branch = self._remoteBranch
        if confirm(self, _("Delete branch {b} on GitHub? Commits that are only on this branch may be lost.").format(
                b=branch)):
            def done(result, error):
                if error:
                    showError(self, error)
                    return
                if branch in self.branches:
                    self.branches.remove(branch)
                self._remoteBranch, self._remoteDir = self._defaultBranch(), ""
                self.say(_("Branch deleted. Now on {b}.").format(b=self._remoteBranch))
                self.reloadView(self.remoteFilesView)
            runAsync(self, lambda: rf.deleteBranch(self.api, self.owner, self.repo, branch, self._defaultBranch()), done)

    # issues

    def _loadIssues(self):
        f = self._issueFilter
        if f["text"]:
            items = data.searchIssues(self.api, self.owner, self.repo, f["text"], state=f["state"])
            if f["label"]:
                items = [i for i in items if f["label"] in [x.get("name") for x in i.get("labels") or []]]
            return items
        return data.listIssues(self.api, self.owner, self.repo, state=f["state"], labels=f["label"],
                               assignee=f["assignee"])

    def _issueStatus(self, items):
        f = self._issueFilter
        parts = [_("{count} issue(s)").format(count=len(items)),
                 {"open": _("open"), "closed": _("closed"), "all": _("open and closed")}[f["state"]]]
        if f["label"]:
            parts.append(_("label {l}").format(l=f["label"]))
        if f["assignee"]:
            parts.append(_("assigned to {a}").format(a=f["assignee"]))
        if f["text"]:
            parts.append(_("words {w}").format(w=f["text"]))
        return ", ".join(parts)

    @staticmethod
    def _describeIssue(issue):
        extra = []
        if issue.get("state") == "closed":
            extra.append(_("closed"))
        if labelsText(issue):
            extra.append(labelsText(issue))
        if issue.get("comments"):
            extra.append(_("{n} comment(s)").format(n=issue["comments"]))
        user = (issue.get("user") or {}).get("login", "")
        return f"#{issue['number']} {issue['title']} ({user}" + ("; " + "; ".join(extra) if extra else "") + ")"

    @staticmethod
    def _issueDetail(issue):
        state = _("closed") if issue.get("state") == "closed" else _("open")
        lines = [f"#{issue['number']} {issue['title']}", f"{_('State')}: {state}"]
        if labelsText(issue):
            lines.append(_("Labels: {l}").format(l=labelsText(issue)))
        return "\n".join(lines) + "\n\n" + (issue.get("body") or _("(no description)"))

    def _openIssue(self, issue):
        openIssueFrame(self, self.api, self.owner, self.repo, issue, onChanged=lambda: self.reloadView(self.issuesView))

    def _commentIssue(self, issue):
        text = askText(self, _("Comment"), _("Add comment"), multiline=True)
        if text and text.strip():
            runAsync(self, lambda: data.addComment(self.api, self.owner, self.repo, issue["number"], text),
                     afterWork(self, _("Comment added."), lambda: self.reloadView(self.issuesView)))

    def _toggleIssue(self, issue):
        newState = "closed" if issue["state"] == "open" else "open"
        reason = ""
        if newState == "closed":
            reason = askCloseReason(self)
            if reason is None:
                return
        runAsync(self, lambda: data.setIssueState(self.api, self.owner, self.repo, issue["number"], newState, reason),
                 afterWork(self, _("Issue closed.") if newState == "closed" else _("Issue reopened."),
                           lambda: self.reloadView(self.issuesView)))

    def _filterIssues(self):
        labels = [""] + flows._safe(data.listLabels, self.api, self.owner, self.repo)
        assignees = [""] + flows._safe(data.listAssignees, self.api, self.owner, self.repo)
        f = self._issueFilter
        states = ("open", "closed", "all")
        with FormDialog(self, _("Filter issues"), [
            ("state", "choice", _("&Show"), states.index(f["state"]),
             [_("Open issues"), _("Closed issues"), _("Open and closed issues")]),
            ("label", "combo", _("&Label (empty for all)"), f["label"], labels),
            ("assignee", "combo", _("&Assigned to (empty for anyone)"), f["assignee"], assignees),
            ("text", "text", _("&Words to search for (empty for none)"), f["text"]),
        ]) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return False
            v = dlg.values()
        self._issueFilter = {"state": states[v["state"]], "label": v["label"].strip(),
                             "assignee": v["assignee"].strip(), "text": v["text"].strip()}
        return True

    def _newIssue(self):
        """Like GitHub's New issue page: choose a template first when the repository has templates."""
        try:
            templates, blankAllowed, links = data.issueTemplates(self.api, self.owner, self.repo)
        except ApiError:
            templates, blankAllowed, links = [], True, []
        template = None
        if templates or links or not blankAllowed:
            choices = [f"{t['name']}: {t['about']}" if t.get("about") else t["name"] for t in templates]
            if blankAllowed:
                choices.append(_("Open a blank issue"))
            choices += [_("{name} (opens in the browser)").format(name=l.get("name", l["url"])) for l in links]
            index = pickOne(self, _("Choose an issue template"), choices)
            if index is None:
                return
            if index < len(templates):
                template = templates[index]
            elif not (blankAllowed and index == len(templates)):
                openInBrowser(links[index - len(templates) - (1 if blankAllowed else 0)]["url"])
                return
        if template and template["kind"] == "form":
            self._newIssueFromForm(template)
            return
        labels = flows._safe(data.listLabels, self.api, self.owner, self.repo)
        assignees = flows._safe(data.listAssignees, self.api, self.owner, self.repo)
        preset = template or {}
        fields = [("title", "text", _("&Title"), preset.get("title", "")),
                  ("body", "multiline", _("&Description (optional)"), preset.get("body", ""))]
        if labels:
            fields.append(("labels", "checklist", _("&Labels (Space to check)"), preset.get("labels", []), labels))
        if assignees:
            fields.append(("assignees", "checklist", _("&Assign to (Space to check)"), preset.get("assignees", []),
                           assignees))
        with FormDialog(self, _("New issue"), fields, okLabel=_("C&reate"),
                        validate=lambda v: None if v["title"].strip() else _("The title cannot be empty.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        self._createIssue(v["title"].strip(), v["body"], v.get("labels"), v.get("assignees"))

    def _createIssue(self, title, body, labels, assignees):
        runAsync(self, lambda: data.createIssue(self.api, self.owner, self.repo, title, body, labels=labels,
                                                assignees=assignees),
                 afterWork(self, lambda issue: _("Issue #{n} created.").format(n=(issue or {}).get("number", "")),
                           lambda: self.reloadView(self.issuesView)))

    def _newIssueFromForm(self, template):
        form = [item for item in template["form"] if isinstance(item, dict)]
        fields = [("title", "text", _("&Title"), template.get("title", ""))]
        keys = {}
        for number, item in enumerate(form):
            kind, attrs = item.get("type"), item.get("attributes") or {}
            key = item.get("id") or attrs.get("label", f"q{number}")
            label = attrs.get("label", "")
            if (item.get("validations") or {}).get("required"):
                label += " " + _("(required)")
            if attrs.get("description"):
                label += ". " + str(attrs["description"]).strip()
            fieldKey = f"f{number}"
            keys[fieldKey] = (key, item)
            if kind == "markdown":
                fields.append((fieldKey, "info", _("Instructions"), str(attrs.get("value", "")).strip()))
            elif kind == "input":
                fields.append((fieldKey, "text", label, str(attrs.get("value") or "")))
            elif kind == "textarea":
                fields.append((fieldKey, "multiline", label, str(attrs.get("value") or "")))
            elif kind == "dropdown":
                options = [str(o) for o in attrs.get("options") or []]
                fields.append((fieldKey, "checklist", label, [], options) if attrs.get("multiple")
                              else (fieldKey, "choice", label, 0, [_("(no answer)")] + options))
            elif kind == "checkboxes":
                options = [o.get("label", "") if isinstance(o, dict) else str(o) for o in attrs.get("options") or []]
                fields.append((fieldKey, "checklist", label, [], options))

        def answersOf(values):
            answers = {}
            for fieldKey, (key, item) in keys.items():
                if item.get("type") == "markdown":
                    continue
                value = values[fieldKey]
                if item.get("type") == "dropdown" and not (item.get("attributes") or {}).get("multiple"):
                    options = [str(o) for o in (item.get("attributes") or {}).get("options") or []]
                    value = options[value - 1] if value > 0 else ""
                answers[key] = value
            return answers

        def check(values):
            if not values["title"].strip():
                return _("The title cannot be empty.")
            missing = data.missingAnswers(form, answersOf(values))
            return _("Please answer: {questions}").format(questions="; ".join(missing)) if missing else None

        with FormDialog(self, template["name"], fields, okLabel=_("C&reate"), validate=check, size=(760, 700)) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            values = dlg.values()
        self._createIssue(values["title"].strip(), data.formBody(form, answersOf(values)), template.get("labels"),
                          template.get("assignees"))

    # pull requests

    def _openPull(self, pull):
        openPullFrame(self, self.api, self.owner, self.repo, pull, onChanged=lambda: self.reloadView(self.pullsView))

    def _commentPull(self, pull):
        self._commentIssue(pull)

    def _togglePull(self, pull):
        if pull.get("merged_at"):
            ui.message(_("A merged pull request cannot be reopened."))
            return
        newState = "closed" if pull["state"] == "open" else "open"
        runAsync(self, lambda: data.setPullState(self.api, self.owner, self.repo, pull["number"], newState),
                 afterWork(self, _("Pull request closed.") if newState == "closed" else _("Pull request reopened."),
                           lambda: self.reloadView(self.pullsView)))

    def _filterPulls(self):
        states = ("open", "closed", "all")
        index = pickOne(self, _("Show which pull requests?"), [_("Open"), _("Closed and merged"), _("All")],
                        states.index(self._pullState))
        if index is not None:
            self._pullState = states[index]
            return True

    def _newPull(self):
        branches = self.branches or flows._safe(repoApi.listRemoteBranches, self.api, self.owner, self.repo)
        base = self._defaultBranch()
        with FormDialog(self, _("New pull request"), [
            ("title", "text", _("&Title"), ""),
            ("head", "combo", _("&Source branch (the branch with your changes)"), "", branches),
            ("base", "combo", _("Tar&get branch (where the changes go)"), base, branches),
            ("body", "multiline", _("&Description (optional)"), ""),
            ("draft", "check", _("Create as dra&ft"), False),
        ], okLabel=_("C&reate"), validate=lambda v: None if (v["title"].strip() and v["head"].strip()
                                                               and v["base"].strip())
                else _("Title, source branch and target branch are required.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        runAsync(self, lambda: data.createPull(self.api, self.owner, self.repo, v["title"].strip(), v["head"].strip(),
                                               v["base"].strip(), v["body"], draft=v["draft"]),
                 afterWork(self, lambda p: _("Pull request #{n} created.").format(n=(p or {}).get("number", "")),
                           lambda: self.reloadView(self.pullsView)))

    # releases

    def _filterReleases(self):
        labels = [_("All releases"), _("Published only"), _("Drafts only"), _("Pre-releases only")]
        index = pickOne(self, _("Show which releases?"), labels, rel.FILTERS.index(self._releaseKind))
        if index is not None:
            self._releaseKind = rel.FILTERS[index]
            return True

    # actions

    def _rerun(self, run, failedOnly):
        if confirm(self, _("Run the failed jobs again?") if failedOnly else _("Run all jobs again?")):
            act.rerun(self.api, self.owner, self.repo, run["id"], failedOnly)
            self.say(_("The run was started again."))
            return True

    def _cancelRun(self, run):
        if confirm(self, _("Cancel this run?")):
            act.cancel(self.api, self.owner, self.repo, run["id"])
            self.say(_("Cancel requested."))
            return True

    def _dispatch(self):
        workflows = act.listWorkflows(self.api, self.owner, self.repo)
        if not workflows:
            ui.message(_("This repository has no workflows."))
            return
        branches = self.branches or [self._defaultBranch()]
        with FormDialog(self, _("Run workflow"), [
            ("workflow", "choice", _("&Workflow (it must allow manual runs)"), 0,
             [w.get("name") or w.get("path", "") for w in workflows]),
            ("branch", "combo", _("&Branch"), self._defaultBranch(), branches),
        ], okLabel=_("&Run")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        act.dispatch(self.api, self.owner, self.repo, workflows[v["workflow"]]["id"], v["branch"])
        self.say(_("Workflow started. Refresh in a moment to see the run."))

    def _filterRuns(self):
        statuses = list(act.STATUSES)
        labels = [_("Any result"), _("Waiting in queue"), _("Running"), _("Completed"), _("Passed"), _("Failed"),
                  _("Cancelled"), _("Skipped"), _("Action required"), _("Waiting for approval")]
        current = ""
        if self.path and self.git:
            try:
                current = getStatus(self.git, self.path).branch
            except Exception:
                current = ""
        with FormDialog(self, _("Filter workflow runs"), [
            ("branch", "combo", _("&Branch (empty for all branches)"), self._runFilter["branch"],
             [""] + ([current] if current else []) + list(self.branches)),
            ("status", "choice", _("&Result"), statuses.index(self._runFilter["status"]), labels),
        ]) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return False
            v = dlg.values()
        self._runFilter = {"branch": v["branch"].strip(), "status": statuses[v["status"]]}
        return True

    def isRepository(self, path=None, slug=None):
        """True when this window shows that local folder, or that repository on GitHub (slug)."""
        if path:
            return bool(self.path) and _samePath(self.path, path)
        if slug and self.owner and self.api is not None:
            return (self.owner.lower(), self.repo.lower()) == (slug[0].lower(), slug[1].lower())
        return False


def _samePath(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def openRepository(parent, path=None, slug=None, startView=None):
    """One window per repository. All its parts (Changes, Files, About, Issues, Releases, Notifications...) are in
    that window; asking for the repository again, also at another part, brings the open window to the front at
    that part instead of opening a second window that downloads everything again."""
    def switch(frame):
        if startView and not frame.showViewByTitle(startView):
            frame.say(_("This view is not available for this repository."))

    existing = findOpen(lambda f: isinstance(f, RepoFrame) and f.isRepository(path, slug))
    if existing is not None:
        switch(existing)
        existing.bringToFront()
        return existing
    key = windowKey("repository", os.path.normcase(os.path.abspath(path))) if path else \
        windowKey("repository", *slug)
    return openOnce(key, lambda: RepoFrame(parent, path=path, slug=slug, startView=startView), switch)
