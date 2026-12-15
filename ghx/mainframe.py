# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""The main window.

Views (View menu, Ctrl+1 to Ctrl+9): local repositories, my GitHub repositories, notifications,
my work, bookmarks, gists, search results, add-on store submissions, organizations.
Menus: File, Edit, View, the current view's menu, Account, Add-on Store, Tools, Help.
"""

import os
import threading
from datetime import datetime
from pathlib import Path

import ui
import wx

from . import addonStore as store
from . import appstate
from . import flows
from . import gists as gistApi
from . import githubData as data
from . import orgs as orgApi
from . import repos as repoApi
from . import users
from . import website
from .auth import DEVICE_PAGE_URL, OAUTH_APP_SETUP_URL, AuthError
from .browser import SEPARATOR, Action, BrowserFrame, View
from .common import afterWork, clipboardText, copyAndSay, openInBrowser, requireApi, runAsync, when
from .forms import FormDialog, askText, confirm, messageBox, pickOne, showError, showInfo
from .gitcli import addAndCommit, getStatus, isRepository, updateRepository
from .githubApi import ApiError
from .browser import openOnce, windowKey
from .itemframes import SettingsFrame, openIssueOrPull, openProfile, openRemoteCommit, openRun
from .repoframe import openRepository
from .store import StoreError
from .textwin import TextFrame, showHtml

SORTS = ("", "stars", "forks", "updated")


class MainFrame(BrowserFrame):
    def __init__(self):
        self._repoSort = 0
        self._notifyMode = 0
        self._workKind = 0
        self._search = {"kind": 0, "query": "", "language": "", "sort": 0, "order": 0}
        self._searchTotal = 0
        self._login = None
        views = self._makeViews()
        fileMenu = [
            Action(_("Add a local repository..."), lambda x: self._addLocal(), "Ctrl+O", needsItem=False),
            Action(_("Scan a folder for repositories..."), lambda x: self._scan(), needsItem=False),
            Action(_("Make a folder a repository..."), lambda x: flows.makeRepository(
                self, lambda folder: self._saveRepos(lambda repos: repos + [str(Path(folder).resolve())])),
                needsItem=False),
            Action(_("Clone a repository..."), lambda x: self._cloneAsk(), "Ctrl+Shift+O", needsItem=False),
            Action(_("New repository on GitHub..."), lambda x: self._newRepo(), "Ctrl+Shift+N", needsItem=False),
            SEPARATOR,
            Action(_("Open a link or repository..."), lambda x: self._openLink(), "Ctrl+L", needsItem=False),
            Action(_("Search GitHub..."), lambda x: self._askSearch(), "Ctrl+E", needsItem=False),
        ]
        accountMenu = [
            Action(_("Sign in to GitHub..."), lambda x: self._signIn(), needsItem=False),
            Action(_("Sign in with another account..."), lambda x: self._signIn(another=True), needsItem=False),
            Action(_("Switch account..."), lambda x: self._switchAccount(), needsItem=False),
            Action(_("Sign out..."), lambda x: self._signOut(), needsItem=False),
            SEPARATOR,
            Action(_("My profile"), lambda x: self._withApi(lambda api: openProfile(self,api)), "Ctrl+P",
                   needsItem=False),
            Action(_("Find a person..."), lambda x: self._findPerson(), needsItem=False),
            Action(_("GitHub settings"), lambda x: self._withApi(lambda api: SettingsFrame(self, api)), needsItem=False),
            Action(_("My organizations"), lambda x: self.showViewByTitle(self.orgsView), needsItem=False),
            Action(_("Create an organization (opens GitHub)"), lambda x: openInBrowser(orgApi.NEW_ORG_URL),
                   needsItem=False),
            Action(_("Sign-in status and requests left"), lambda x: self._status(), needsItem=False),
            SEPARATOR,
            Action(_("Set the OAuth app client ID..."), lambda x: self._setClientId(), needsItem=False),
            Action(_("Open the OAuth app setup page"), lambda x: self._openSetup(), needsItem=False),
            Action(_("Open the device code page"), lambda x: openInBrowser(DEVICE_PAGE_URL), needsItem=False),
        ]
        storeMenu = [
            Action(_("Submit an add-on release to the store..."), lambda x: self._storeFlow(flows.submitToStore),
                   needsItem=False),
            Action(_("Install an add-on from a release..."), lambda x: self._storeFlow(flows.installAddon),
                   needsItem=False),
            Action(_("New release with an add-on file..."), lambda x: self._newReleaseFlow(), needsItem=False),
            SEPARATOR,
            Action(_("My store submissions"), lambda x: self.showViewByTitle(self.submissionsView), needsItem=False),
            Action(_("Store rules and help"), lambda x: openInBrowser(
                "https://github.com/nvaccess/addon-datastore/blob/master/docs/submitters/submissionGuide.md"),
                needsItem=False),
        ]
        toolsMenu = [
            Action(_("Settings..."), lambda x: self._settingsDialog(), "Ctrl+Shift+P", needsItem=False),
            Action(_("Set the git path..."), lambda x: self._gitPath(), needsItem=False),
            Action(_("Download and install Git for Windows..."), lambda x: self._installGit(), needsItem=False),
            Action(_("Check for new notifications now"), lambda x: self._checkNotifications(), needsItem=False),
            Action(_("Open the data folder"), lambda x: os.startfile(str(appstate.dataDir)), needsItem=False),
            Action(_("Open the error log"), lambda x: self._errorLog(), needsItem=False),
        ]
        helpMenu = [
            Action(_("User guide"), lambda x: self._guide(), "F1", needsItem=False),
            Action(_("About GitHub Explorer"), lambda x: self._about(), needsItem=False),
        ]
        super().__init__(None, _("GitHub Explorer"), views, fileMenu=fileMenu,
                         extraMenus=[(_("&Account"), accountMenu), (_("Add-&on Store"), storeMenu),
                                     (_("&Tools"), toolsMenu)],
                         helpMenu=helpMenu, escapeCloses=False, exitLabel=_("E&xit\tAlt+F4"))
        ui.sink = lambda text: self.SetStatusText(text[:200])
        if appstate.gitError:
            self.SetStatusText(appstate.gitError)
        self._startWatcher()
        self.Bind(wx.EVT_CLOSE, self._onClose)
        self._migrate()
        appstate.signInHandler = lambda parent: self._signIn(parent=parent)
        wx.CallLater(1500, self._startChecks)

    # ----------------------------------------------------------------
    # views
    # ----------------------------------------------------------------

    def _makeViews(self):
        self.localView = View(
            _("Local repositories"), _("&Repository"), self._loadLocal,
            lambda r: f"{Path(r['path']).name}: {r['summary']}", lambda r: f"{r['path']}\n{r['summary']}",
            onActivate=lambda r: self._openLocal(r),
            actions=[
                Action(_("Send changes to GitHub..."), lambda r: flows.sendChanges(
                    self, r["path"], lambda: self.reloadView(self.localView, r)), "Ctrl+Shift+U"),
                Action(_("Get changes from GitHub"), self._update, "Ctrl+U"),
                Action(_("Sync with GitHub (get and send)"), lambda r: flows.syncRepository(
                    self, r["path"], lambda: self.reloadView(self.localView, r)), "Ctrl+Shift+Y"),
                Action(_("Publish to GitHub..."), lambda r: flows.publish(
                    self, r["path"], lambda: self.reloadView(self.localView, r))),
                Action(_("Send changes to the owner (pull request)..."), lambda r: flows.contribute(
                    self, r["path"], lambda: self.reloadView(self.localView, r)), "Ctrl+Shift+G"),
                Action(_("Get the original repository's new changes (update my fork)"),
                       lambda r: flows.updateFromOriginal(self, path=r["path"],
                                                          onDone=lambda: self.reloadView(self.localView, r))),
                Action(_("Commit all changes (without sending)..."), self._commitAll, "Ctrl+K"),
                (_("Open at"), self._openAtMenu(local=True)),
                website.menu(self, self._localSlug, lambda: requireApi(self), localPathOf=lambda r: r["path"]),
                SEPARATOR,
                Action(_("New release..."), lambda r: self._onGitHub(r, lambda api, o, n: flows.newRelease(
                    self, api, o, n, lambda: None))),
                Action(_("Upload files and folders to GitHub..."), lambda r: self._onGitHub(r, self._uploadTo)),
                Action(_("Submit an add-on release to the store..."), lambda r: self._onGitHub(r, lambda api, o, n:
                       flows.chooseRelease(self, api, o, n, lambda rl: flows.submitToStore(self, api, o, n, rl),
                                           onlyAddons=True))),
                Action(_("Repository settings on GitHub..."), lambda r: self._onGitHub(r, self._settingsFor)),
                SEPARATOR,
                Action(_("Open the folder in File Explorer"), lambda r: os.startfile(r["path"])),
                Action(_("Open on GitHub"), self._openLocalOnGitHub, "Ctrl+Shift+B"),
                Action(_("Copy the folder path"), lambda r: copyAndSay(r["path"])),
                SEPARATOR,
                Action(_("Add a local repository..."), lambda r: self._addLocal(), needsItem=False),
                Action(_("Remove from the list..."), self._removeLocal, "Del"),
            ],
            emptyText=_("No repositories yet. Use File, Add a local repository, or Scan a folder."), group="repos")
        self.myReposView = View(
            _("My GitHub repositories"), _("&Repository"), self._loadMyRepos, self._describeRepo, self._repoDetail,
            onActivate=lambda r: openRepository(self,slug=tuple(r["full_name"].split("/", 1))),
            actions=[
                (_("Open at"), self._openAtMenu(local=False)),
                website.menu(self, lambda r: tuple(r["full_name"].split("/", 1)), lambda: requireApi(self)),
                Action(_("Clone to this computer..."), lambda r: flows.clone(self, r["full_name"], self._addCloned)),
                SEPARATOR,
                Action(_("New release..."), lambda r: flows.newRelease(self, self._api(), *r["full_name"].split("/", 1),
                                                                        lambda: None)),
                Action(_("Upload files and folders to GitHub..."),
                       lambda r: self._uploadTo(self._api(), *r["full_name"].split("/", 1))),
                Action(_("Submit an add-on release to the store..."), lambda r: self._storeFor(r["full_name"])),
                Action(_("Repository settings..."), lambda r: self._settingsFor(self._api(), *r["full_name"].split("/", 1))),
                Action(_("Topics..."), lambda r: flows.repoTopics(self, self._api(), *r["full_name"].split("/", 1), r,
                                                                  lambda: self.reloadView(self.myReposView))),
                Action(_("Download as ZIP..."), lambda r: flows.downloadZip(self, self._api(), *r["full_name"].split("/", 1),
                                                                            r.get("default_branch", "main"))),
                SEPARATOR,
                Action(_("Star or unstar"), lambda r: flows.toggleStar(self, self._api(), *r["full_name"].split("/", 1))),
                Action(_("Fork to your account..."), lambda r: flows.fork(self, self._api(), *r["full_name"].split("/", 1))),
                Action(_("Get the original repository's new changes (update my fork)"),
                       lambda r: flows.updateFromOriginal(self, slug=tuple(r["full_name"].split("/", 1))),
                       enabled=lambda: bool((self.selectedItem() or {}).get("fork"))),
                Action(_("New pull request to the original repository..."), self._pullToOriginal,
                       enabled=lambda: bool((self.selectedItem() or {}).get("fork"))),
                Action(_("Add or remove bookmark"), lambda r: flows.toggleBookmark(r["full_name"])),
                Action(_("Copy clone address"), lambda r: copyAndSay(r.get("clone_url"))),
                Action(_("Copy link"), lambda r: copyAndSay(r.get("html_url")), "Ctrl+Shift+L"),
                Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url")), "Ctrl+Shift+B"),
                SEPARATOR,
                Action(_("New repository on GitHub..."), lambda r: self._newRepo(), needsItem=False),
                Action(_("Delete the repository on GitHub..."), lambda r: flows.deleteRepository(
                    self, self._api(), r["full_name"], lambda: self.reloadView(self.myReposView)), "Del"),
                Action(_("Sort by..."), lambda r: self._chooseSort(), needsItem=False),
            ],
            statusText=self._repoStatus,
            emptyText=_("No repositories."), group="repos")
        self._ownerViews = {}   # organization login (or SHARED) -> View: a column of its own beside the account's
        self.notificationsView = View(
            _("Notifications"), _("&Notification"), self._loadNotifications,
            lambda n: f"{n['repository']['full_name']}: {n['subject']['title']} ({n['subject']['type']}"
                      + ("" if n.get("unread", True) else ", " + _("read")) + ")",
            lambda n: f"{n['repository']['full_name']}\n{n['subject']['title']}\n{_('Reason')}: {n['reason']}\n"
                      f"{_('Updated')}: {when(n['updated_at'])}",
            onActivate=self._viewNotification,
            actions=[
                Action(_("Open in browser"), lambda n: openInBrowser(self._notificationUrl(n)), "Ctrl+Shift+B"),
                Action(_("Mark as read"), self._markRead, "Ctrl+Shift+R"),
                Action(_("Mark as done"), self._markDone, "Del"),
                Action(_("Mute this thread..."), self._mute),
                Action(_("Mark all as read..."), lambda n: self._markAllRead(), needsItem=False),
                Action(_("Copy link"), lambda n: copyAndSay(self._notificationUrl(n)), "Ctrl+Shift+L"),
                SEPARATOR,
                Action(_("Show unread, all, or involving me..."), lambda n: self._chooseNotifyMode(), needsItem=False),
            ],
            statusText=lambda items: f"{self._notifyModes()[self._notifyMode]}: {len(items)}",
            emptyText=_("No unread notifications."))
        self.workView = View(
            _("My work"), _("Work &item"), self._loadWork, self._describeIssueResult,
            lambda i: (i.get("body") or _("(no description)"))[:5000], onActivate=self._openIssueResult,
            actions=[Action(_("Open in browser"), lambda i: openInBrowser(i.get("html_url")), "Ctrl+Shift+B"),
                     SEPARATOR,
                     Action(_("Show..."), lambda i: self._chooseWork(), needsItem=False)],
            statusText=lambda items: f"{self._workKinds()[self._workKind]}: {len(items)}",
            emptyText=_("Nothing here."))
        self.bookmarksView = View(
            _("Bookmarks"), _("&Bookmark"),
            lambda: [{"full_name": n} for n in appstate.settings.bookmarks()], lambda b: b["full_name"],
            lambda b: f"https://github.com/{b['full_name']}",
            onActivate=lambda b: openRepository(self,slug=tuple(b["full_name"].split("/", 1))),
            actions=[Action(_("Add a bookmark..."), lambda b: self._addBookmark(), "Ctrl+N", needsItem=False),
                     Action(_("Remove the bookmark"), lambda b: (flows.toggleBookmark(b["full_name"]), True)[1], "Del")],
            emptyText=_("No bookmarks. Add them here or from a repository's Repository menu."))
        self.gistsView = View(
            _("Gists"), _("&Gist"), lambda: gistApi.listGists(self._api(required=True)), gistApi.describeGist,
            lambda g: "\n".join([g.get("description") or "", g.get("html_url", "")] + list((g.get("files") or {}).keys())),
            onActivate=self._viewGist,
            actions=[Action(_("New gist..."), lambda g: self._newGist(), "Ctrl+N", needsItem=False),
                     Action(_("Edit..."), self._editGist),
                     Action(_("Delete..."), self._deleteGist, "Del"),
                     Action(_("Copy link"), lambda g: copyAndSay(g.get("html_url")), "Ctrl+Shift+L"),
                     Action(_("Open in browser"), lambda g: openInBrowser(g.get("html_url")), "Ctrl+Shift+B")],
            emptyText=_("No gists."))
        self.searchView = View(
            _("Search results"), _("&Result"), lambda: self._searchPage(1), self._describeResult, self._resultDetail,
            moreLoader=lambda count: self._searchPage(count // 30 + 1), onActivate=self._openResult,
            actions=[Action(_("New search..."), lambda r: self._askSearch(), needsItem=False),
                     Action(_("Clone to this computer..."), lambda r: flows.clone(self, r["full_name"], self._addCloned),
                            enabled=lambda: self._search["kind"] == 0),
                     Action(_("Fork and clone to this computer (to suggest changes)..."),
                            lambda r: flows.forkAndClone(self, self._api(required=True), *r["full_name"].split("/", 1),
                                                         self._addForked),
                            enabled=lambda: self._search["kind"] == 0),
                     Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url")), "Ctrl+Shift+B")],
            statusText=lambda items: (_("{shown} of {total} results").format(shown=len(items), total=self._searchTotal)
                                      if self._search["query"]
                                      else _("Use File, Search GitHub to find repositories, people, issues or code.")),
            emptyText=_("Use File, Search GitHub to find repositories, people, issues or code."))
        self.submissionsView = View(
            _("Add-on store submissions"), _("&Submission"), self._loadSubmissions,
            lambda i: f"#{i['number']} {i.get('title', '')} ("
                      + (_("closed") if i.get("state") == "closed" else _("open")) + f", {when(i.get('created_at'))})",
            lambda i: (i.get("body") or "")[:5000],
            onActivate=lambda i: openIssueOrPull(self, self._api(), store.DATASTORE_OWNER, store.DATASTORE_REPO,
                                                 "issue", i["number"]),
            actions=[Action(_("Open in browser"), lambda i: openInBrowser(i.get("html_url")), "Ctrl+Shift+B")],
            emptyText=_("No submissions yet. Use the Add-on Store menu to submit a release."))
        self.orgsView = View(
            _("Organizations"), _("Or&ganization"), lambda: orgApi.myMemberships(self._api(required=True)),
            self._describeMembership,
            lambda m: orgApi.describeOrg(orgApi.getOrg(self._api(required=True), m["organization"]["login"]), m),
            asyncDetail=True, onActivate=self._openOrg,
            actions=[
                (_("Open at"), [
                    Action(_("Members"), lambda m: self._openOrg(m, _("Members"))),
                    Action(_("Pending invitations"), lambda m: self._openOrg(m, _("Pending invitations"))),
                    Action(_("Teams"), lambda m: self._openOrg(m, _("Teams"))),
                    Action(_("Repositories"), lambda m: self._openOrg(m, _("Repositories"))),
                    Action(_("Outside collaborators"), lambda m: self._openOrg(m, _("Outside collaborators"))),
                ]),
                Action(_("Accept the invitation"), self._acceptOrg,
                       enabled=lambda: (self.selectedItem() or {}).get("state") == "pending"),
                Action(_("Show or hide my membership on the public page..."), self._publicMembership),
                SEPARATOR,
                Action(_("New repository in this organization..."), lambda m: flows.newRepository(
                    self, self._api(), lambda r: ui.message(_("Repository {name} created.").format(
                        name=r.get("full_name", ""))), org=m["organization"]["login"])),
                Action(_("Open in browser"), lambda m: openInBrowser(
                    f"https://github.com/{m['organization']['login']}"), "Ctrl+Shift+B"),
                Action(_("Copy link"), lambda m: copyAndSay(f"https://github.com/{m['organization']['login']}"),
                       "Ctrl+Shift+L"),
                SEPARATOR,
                Action(_("Create an organization (opens GitHub)"), lambda m: openInBrowser(orgApi.NEW_ORG_URL),
                       needsItem=False),
                Action(_("Leave an organization (opens GitHub)"), lambda m: openInBrowser(orgApi.MY_ORGS_URL),
                       needsItem=False),
            ],
            emptyText=_("You are not in any organization. Account menu, Create an organization."))
        return [self.localView, self.myReposView, self.notificationsView, self.workView, self.bookmarksView,
                self.gistsView, self.searchView, self.submissionsView, self.orgsView]

    # organizations

    def _describeMembership(self, m):
        role = _("owner") if m.get("role") == "admin" else _("member")
        text = f"{m['organization']['login']}, {role}"
        if m.get("state") == "pending":
            text += ", " + _("invitation waiting for you")
        return text

    def _openOrg(self, m, startView=None):
        from .orgframe import OrgFrame
        if m.get("state") == "pending" and confirm(self, _("You have not accepted the invitation to {org} yet. "
                                                           "Accept it now?").format(org=m["organization"]["login"])):
            self._acceptOrg(m)
            return
        org = m["organization"]["login"]

        def switch(frame):
            if startView:
                frame.showViewByTitle(startView)
        openOnce(windowKey("organization", org),
                 lambda: OrgFrame(self, self._api(required=True), org, membership=m, startView=startView), switch)

    def _acceptOrg(self, m):
        org = m["organization"]["login"]
        runAsync(self, lambda: orgApi.acceptInvitation(self._api(required=True), org),
                 afterWork(self, _("You joined {org}.").format(org=org), lambda: self.reloadView(self.orgsView)))

    def _publicMembership(self, m):
        org = m["organization"]["login"]
        index = pickOne(self, _("Your membership in {org} on its public page").format(org=org),
                        [_("Show it publicly"), _("Hide it")])
        if index is not None:
            api = self._api(required=True)
            runAsync(self, lambda: orgApi.setPublicMembership(
                api, org, (m.get("user") or {}).get("login") or api.currentUser(), index == 0),
                     afterWork(self, _("Membership shown publicly.") if index == 0 else _("Membership hidden.")))

    def _api(self, required=False):
        api = appstate.api()
        if api is None and required:
            raise ApiError(_("Sign in to GitHub first: Account menu, Sign in to GitHub."))
        return api

    def _withApi(self, then):
        api = requireApi(self)
        if api:
            then(api)

    def _me(self, api):
        if self._login is None:
            self._login = api.currentUser()
        return self._login

    # local repositories

    def _loadLocal(self):
        try:
            paths = appstate.repoStore.load()
        except StoreError as error:
            raise ApiError(str(error))
        result = []
        for path in paths:
            if not Path(path).is_dir():
                summary = _("The folder no longer exists.")
            elif not appstate.gitExe:
                summary = appstate.gitError
            else:
                summary = getStatus(appstate.gitExe, path).summary()
            result.append({"path": path, "summary": summary})
        return result

    def _openLocal(self, r):
        if not Path(r["path"]).is_dir():
            showError(self, _("This folder no longer exists. Remove it from the list, or add it again."))
            return
        if not appstate.gitExe:
            showError(self, appstate.gitError or _("Git is not available."))
            return
        openRepository(self,path=r["path"])

    def _update(self, r):
        token = appstate.token()
        self.say(_("Updating {name}...").format(name=Path(r["path"]).name))
        runAsync(self, lambda: updateRepository(appstate.gitExe, r["path"], token=token),
                 lambda msg, error: (showError(self, error) if error else self.say(msg),
                                     self.reloadView(self.localView, r)))

    def _commitAll(self, r):
        message = askText(self, _("Commit message"), _("Commit all changes"), multiline=True)
        if message and message.strip():
            addAndCommit(appstate.gitExe, r["path"], message.strip())
            self.say(_("Committed. To put it on GitHub, use Send changes to GitHub (Ctrl+Shift+U)."))
            return True

    def _openAtMenu(self, local):
        """Open at: the repository window straight at one of its views."""
        views = [_("Changes"), _("Commits"), _("Branches and tags"), _("Files")] if local else []
        views += [_("Files on GitHub")] if not local else []
        views += [_("Issues"), _("Pull requests"), _("Releases"), _("Actions")]

        def opener(title):
            def handler(r):
                if local:
                    if not Path(r["path"]).is_dir() or not appstate.gitExe:
                        self._openLocal(r)
                        return
                    openRepository(self,path=r["path"], startView=title)
                else:
                    openRepository(self,slug=tuple(r["full_name"].split("/", 1)), startView=title)
            return handler
        return [Action(title, opener(title)) for title in views]

    def _onGitHub(self, r, then):
        """Run then(api, owner, repo) for a local repository that comes from GitHub."""
        from .gitcli import remoteRepo
        api = requireApi(self)
        if not api:
            return
        slug = remoteRepo(appstate.gitExe, r["path"]) if appstate.gitExe else None
        if not slug:
            showError(self, _("This repository has no GitHub origin."))
            return
        then(api, *slug)

    def _uploadTo(self, api, owner, repo):
        def done(result, error):
            if error:
                showError(self, error)
                return
            info, branches = result
            flows.uploadToRepository(self, api, owner, repo, info.get("default_branch", "main"), branches=branches)
        runAsync(self, lambda: (repoApi.getRepository(api, owner, repo), repoApi.listRemoteBranches(api, owner, repo)),
                 done)

    def _settingsFor(self, api, owner, repo):
        def done(result, error):
            if error:
                showError(self, error)
                return
            info, branches = result
            flows.repoSettings(self, api, owner, repo, info, branches, lambda: self.reloadView(self.myReposView))
        runAsync(self, lambda: (repoApi.getRepository(api, owner, repo), repoApi.listRemoteBranches(api, owner, repo)),
                 done)

    def _storeFor(self, fullName):
        api = self._api()
        owner, repo = fullName.split("/", 1)
        flows.chooseRelease(self, api, owner, repo, lambda rl: flows.submitToStore(self, api, owner, repo, rl),
                            onlyAddons=True)

    def _localSlug(self, r):
        """(owner, repo) of a local repository's GitHub origin, or None."""
        from .gitcli import remoteRepo
        return remoteRepo(appstate.gitExe, r["path"]) if appstate.gitExe else None

    def _openLocalOnGitHub(self, r):
        from .gitcli import remoteRepo
        slug = remoteRepo(appstate.gitExe, r["path"]) if appstate.gitExe else None
        if slug:
            openInBrowser(f"https://github.com/{slug[0]}/{slug[1]}")
        else:
            ui.message(_("This repository has no GitHub origin."))

    def _saveRepos(self, change):
        try:
            appstate.repoStore.save(change(appstate.repoStore.load()))
        except (OSError, StoreError):
            showError(self, _("The repository list could not be saved."))
            return
        self.reloadView(self.localView)

    def _addLocal(self):
        with wx.DirDialog(self, _("Choose a repository folder"), defaultPath=flows.defaultCloneFolder(),
                          style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            chosen = dlg.GetPath()
        if not isRepository(chosen):
            showError(self, _("This folder is not a Git repository. It must contain a .git folder."))
            return
        self._saveRepos(lambda repos: repos + [str(Path(chosen).resolve())])
        self.showView(0, focus=True)

    def _scan(self):
        with wx.DirDialog(self, _("Choose a folder that contains your repositories"),
                          defaultPath=flows.defaultCloneFolder(), style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            chosen = Path(dlg.GetPath())
        try:
            found = [str(c.resolve()) for c in sorted(chosen.iterdir()) if c.is_dir() and isRepository(c)]
        except OSError:
            found = []
        if isRepository(chosen):
            found.insert(0, str(chosen.resolve()))
        if not found:
            showInfo(self, _("No repositories were found directly inside this folder."))
            return
        self._saveRepos(lambda repos: repos + found)
        self.showView(0, focus=True)
        self.say(_("Found {count} repositories.").format(count=len(found)))

    def _removeLocal(self, r):
        if confirm(self, _("Remove this repository from the list? Its files on disk are not deleted.")):
            self._saveRepos(lambda repos: [p for p in repos if p != r["path"]])

    def _addForked(self, path):
        self._saveRepos(lambda repos: repos + [str(Path(path).resolve())])
        ui.message(_("Added to Local repositories in the main window."))

    def _pullToOriginal(self, r):
        api = self._api(required=True)
        owner, name = r["full_name"].split("/", 1)
        runAsync(self, lambda: repoApi.getRepository(api, owner, name),
                 lambda info, error: showError(self, error) if error else flows.pullToOriginal(
                     self, api, owner, name, info or {}))

    def _addCloned(self, path):
        if confirm(self, _("Add the cloned repository to the list?")):
            self._saveRepos(lambda repos: repos + [str(Path(path).resolve())])

    def _cloneAsk(self):
        clip = clipboardText().strip()
        default = clip if "github.com/" in clip else ""
        text = askText(self, _("owner/repository or a GitHub link"), _("Clone a repository"), default=default)
        if text and text.strip():
            flows.clone(self, text.strip(), self._addCloned)

    def _newRepo(self):
        api = requireApi(self)
        if not api:
            return

        def created(info):
            self.say(_("Repository {name} created.").format(name=info.get("full_name", "")))
            self.reloadView(self.myReposView)
            if confirm(self, _("Clone the new repository to this computer now?")):
                flows.clone(self, info["full_name"], self._addCloned)
        flows.newRepository(self, api, created)

    # my repositories

    def _repoSorts(self):
        return [_("Recently updated"), _("Name"), _("Private first"), _("Public first"), _("Forks first"),
                _("Archived first")]

    # One download of all repositories fills the account's column and one column per organization (and one for
    # other people's repositories shared with you). F5 in any of these columns downloads them all again.
    SHARED = ":shared"     # not a GitHub name (they never have a colon)

    def _repoStatus(self, items):
        return _("{count} repositories, sorted by {sort}").format(count=len(items),
                                                                  sort=self._repoSorts()[self._repoSort].lower())

    def _sortRepos(self, items):
        items = list(items)
        keys = {1: lambda r: r["full_name"].lower(), 2: lambda r: not r.get("private"), 3: lambda r: bool(r.get("private")),
                4: lambda r: not r.get("fork"), 5: lambda r: not r.get("archived")}
        if self._repoSort in keys:
            items.sort(key=keys[self._repoSort])
        return items

    def _ownerKey(self, repo, me):
        owner = repo.get("owner") or {}
        login = owner.get("login", "")
        if login.lower() == me.lower():
            return None
        return login if owner.get("type") == "Organization" else self.SHARED

    def _downloadRepos(self, wanted):
        """All repositories of the account; gives those of wanted (None: the account's own) and fills the other
        columns when the download is back."""
        api = self._api(required=True)
        items = data.listMyRepositories(api)
        me = self._me(api)
        wx.CallAfter(self._fillOwnerColumns, items, me)
        return self._sortRepos(r for r in items if self._ownerKey(r, me) == wanted)

    def _loadMyRepos(self):
        return self._downloadRepos(None)

    def _ownerView(self, key):
        view = self._ownerViews.get(key)
        if view is None:
            title = _("Shared with me") if key == self.SHARED else _("Organization {name}").format(name=key)
            view = View(title, _("&Repository"), lambda k=key: self._downloadRepos(k), self._describeRepo,
                        self._repoDetail, onActivate=self.myReposView.onActivate, actions=self.myReposView.actions,
                        statusText=self._repoStatus, emptyText=_("No repositories."), group="repos")
            self._ownerViews[key] = view
            self.addColumn(view)
        return view

    def _fillOwnerColumns(self, items, me):
        try:
            if not self or self.IsBeingDeleted():
                return
        except RuntimeError:
            return
        groups = {}
        for repo in items:
            groups.setdefault(self._ownerKey(repo, me), []).append(repo)
        if self.myReposView.loaded or not getattr(self.myReposView, "loading", False):
            self.setViewItems(self.myReposView, self._sortRepos(groups.get(None, [])))
        owners = sorted((k for k in groups if k not in (None, self.SHARED)), key=str.lower)
        if self.SHARED in groups:
            owners.append(self.SHARED)
        for key in owners:
            view = self._ownerView(key)
            if not getattr(view, "loading", False):
                self.setViewItems(view, self._sortRepos(groups[key]))
        for key in [k for k in self._ownerViews if k not in groups]:
            self.removeColumn(self._ownerViews.pop(key))
        self.orderColumns([self._ownerViews[k] for k in owners])

    def _clearOwnerColumns(self):
        for key in list(self._ownerViews):
            self.removeColumn(self._ownerViews.pop(key))

    @staticmethod
    def _describeRepo(r):
        flags = [w for w, on in ((_("private"), r.get("private")), (_("fork"), r.get("fork")),
                                 (_("archived"), r.get("archived"))) if on]
        return r["full_name"] + (f" ({', '.join(flags)})" if flags else "")

    @staticmethod
    def _repoDetail(r):
        lines = [r["full_name"], r.get("description") or _("(no description)"),
                 _("Stars: {s}, forks: {f}").format(s=r.get("stargazers_count", 0), f=r.get("forks_count", 0))]
        if r.get("language"):
            lines.append(_("Main language: {l}").format(l=r["language"]))
        lines.append(_("Updated: {u}").format(u=(r.get("pushed_at") or r.get("updated_at") or "")[:10]))
        lines.append(r.get("html_url", ""))
        return "\n".join(lines)

    def _chooseSort(self):
        index = pickOne(self, _("Sort by"), self._repoSorts(), self._repoSort)
        if index is not None:
            self._repoSort = index
            return True

    # notifications

    def _notifyModes(self):
        return [_("Unread notifications"), _("All notifications"), _("Unread notifications that involve you")]

    def _loadNotifications(self):
        items = data.listNotifications(self._api(required=True), includeRead=self._notifyMode == 1, limit=200)
        if self._notifyMode == 2:
            items = [n for n in items if n.get("reason") in users.INVOLVED_REASONS]
        return items

    @staticmethod
    def _notificationUrl(n):
        return data.htmlUrlFromApi(((n.get("subject") or {}).get("url") or ""),
                                   (n.get("repository") or {}).get("html_url", ""))

    def _viewNotification(self, n):
        api = self._api()
        target = data.subjectTarget(n)
        if not target:
            openInBrowser(self._notificationUrl(n))
            return
        if appstate.option("markReadOnOpen") and n.get("unread", True):
            try:
                data.markNotificationRead(api, n["id"])
            except ApiError:
                pass
        openIssueOrPull(self, api, *target)
        return appstate.option("markReadOnOpen")

    def _markRead(self, n):
        data.markNotificationRead(self._api(), n["id"])
        self.say(_("Marked as read."))
        return True

    def _markDone(self, n):
        data.markNotificationDone(self._api(), n["id"])
        self.say(_("Marked as done."))
        return True

    def _mute(self, n):
        if confirm(self, _("Stop notifications for this thread?")):
            data.muteNotification(self._api(), n["id"])
            data.markNotificationRead(self._api(), n["id"])
            self.say(_("Thread muted."))
            return True

    def _markAllRead(self):
        if confirm(self, _("Mark all notifications as read?")):
            data.markAllNotificationsRead(self._api())
            self.say(_("All marked as read."))
            return True

    def _chooseNotifyMode(self):
        index = pickOne(self, _("Show"), self._notifyModes(), self._notifyMode)
        if index is not None:
            self._notifyMode = index
            return True

    # my work

    WORK = ("assigned", "review", "pulls", "issues", "mentions", "done")

    def _workKinds(self):
        return [_("Assigned to you"), _("Waiting for your review"), _("Your open pull requests"), _("Your open issues"),
                _("Mentioning you"), _("Recently finished")]

    def _loadWork(self):
        api = self._api(required=True)
        return users.myWork(api, self._me(api), self.WORK[self._workKind])

    def _chooseWork(self):
        index = pickOne(self, _("Show"), self._workKinds(), self._workKind)
        if index is not None:
            self._workKind = index
            return True

    @staticmethod
    def _describeIssueResult(item):
        owner, repo = users.repoOfIssue(item)
        kind = _("pull request") if item.get("pull_request") else _("issue")
        state = _("closed") if item.get("state") == "closed" else _("open")
        return f"{owner}/{repo} #{item['number']} {item.get('title', '')} ({kind}, {state}, " \
               f"{(item.get('updated_at') or '')[:10]})"

    def _openIssueResult(self, item):
        owner, repo = users.repoOfIssue(item)
        openIssueOrPull(self, self._api(), owner, repo, "pull" if item.get("pull_request") else "issue", item["number"])

    # bookmarks and gists

    def _addBookmark(self):
        text = askText(self, _("owner/repository or a GitHub link"), _("Add a bookmark"))
        parsed = repoApi.parseRepoText(text or "")
        if parsed:
            fullName = f"{parsed[0]}/{parsed[1]}"
            if fullName.lower() in (b.lower() for b in appstate.settings.bookmarks()):
                # toggling here took an existing bookmark away (before 2.9.0)
                ui.message(_("{name} is already a bookmark.").format(name=fullName))
                return False
            appstate.settings.toggleBookmark(fullName)
            return True
        if text:
            showError(self, _("Type it as owner/repository, for example nvaccess/nvda."))

    def _viewGist(self, g):
        runAsync(self, lambda: gistApi.getGist(self._api(), g["id"]),
                 lambda full, error: showError(self, error) if error else TextFrame(self, gistApi.describeGist(full),
                                                                                    gistApi.gistText(full)))

    def _newGist(self):
        api = requireApi(self)
        if not api:
            return
        with FormDialog(self, _("New gist"), [
            ("name", "text", _("&File name, for example notes.md"), ""),
            ("description", "text", _("&Description"), ""),
            ("content", "multiline", _("&Content (filled from the clipboard)"), clipboardText()),
            ("public", "check", _("P&ublic (otherwise secret)"), False),
        ], okLabel=_("C&reate")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()

        def done(gist, error):
            if error:
                showError(self, error)
                return
            copyAndSay((gist or {}).get("html_url"))
            self.say(_("Gist created. Its link is copied."))
            self.reloadView(self.gistsView)
        runAsync(self, lambda: gistApi.createGist(api, v["name"], v["content"], v["description"], v["public"]), done)

    def _editGist(self, g):
        api = self._api()
        full = gistApi.getGist(api, g["id"])
        files = list((full.get("files") or {}).items())
        if len(files) != 1:
            showError(self, _("Only gists with one file can be edited here. Use Open in browser."))
            return
        fileName, info = files[0]
        with FormDialog(self, _("Edit gist"), [
            ("name", "text", _("&File name"), fileName),
            ("description", "text", _("&Description"), full.get("description") or ""),
            ("content", "multiline", _("&Content"), info.get("content") or ""),
        ], okLabel=_("&Save")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        gistApi.updateGist(api, g["id"], v["description"], fileName, v["content"], v["name"].strip())
        self.say(_("Gist saved."))
        return True

    def _deleteGist(self, g):
        if confirm(self, _("Delete this gist? This cannot be undone.")):
            gistApi.deleteGist(self._api(), g["id"])
            self.say(_("Gist deleted."))
            return True

    # search

    def _kinds(self):
        return [_("Repositories"), _("Users and organizations"), _("Issues and pull requests"), _("Code")]

    def _sortChoices(self, kind):
        return [[_("Best match"), _("Most stars"), _("Most forks"), _("Recently updated")],
                [_("Best match"), _("Most followers"), _("Most repositories"), _("Recently joined")],
                [_("Recently updated"), _("Best match"), _("Most commented"), _("Most reactions"),
                 _("Recently created")],
                [_("Best match")]][kind]

    def _askSearch(self):
        if not requireApi(self):
            return
        s = self._search
        kind = pickOne(self, _("Search for"), self._kinds(), s["kind"])
        if kind is None:
            return
        sorts = self._sortChoices(kind)
        fields = [("query", "text", _("Search &words (GitHub search words such as user: or repo: work too)"),
                   s["query"])]
        if kind in (0, 3):
            fields.append(("language", "text", _("Programming &language (optional, for example Python)"),
                           s["language"]))
        if len(sorts) > 1:
            fields.append(("sort", "choice", _("Sort &by"), s["sort"] if s["kind"] == kind else 0, sorts))
        if kind == 0:
            fields.append(("order", "choice", _("&Order"), s["order"], [_("Highest first"), _("Lowest first")]))
        with FormDialog(self, _("Search {what}").format(what=self._kinds()[kind].lower()), fields, okLabel=_("&Search"),
                        validate=lambda v: None if v["query"].strip() else _("Type a search word first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        self._search = {"kind": kind, "query": v["query"].strip(), "language": v.get("language", "").strip(),
                        "sort": v.get("sort", 0), "order": v.get("order", 0)}
        self.searchView.loaded = False
        self.showView(self.views.index(self.searchView), focus=True)
        if self.view is self.searchView and self.searchView.loaded is False:
            self.reload()

    def _searchPage(self, page):
        s = self._search
        if not s["query"]:
            return []
        api = self._api(required=True)
        if s["kind"] == 0:
            items, self._searchTotal = data.searchRepositoriesPage(
                api, s["query"], language=s["language"], sort=SORTS[s["sort"]],
                order="asc" if s["order"] == 1 else "desc", page=page, perPage=30)
        elif s["kind"] == 1:
            items, self._searchTotal = users.searchUsers(api, s["query"], users.USER_SORTS[s["sort"]], page)
        elif s["kind"] == 2:
            items, self._searchTotal = users.searchAllIssues(api, s["query"], users.ISSUE_SORTS[s["sort"]], page)
        else:
            query = s["query"] + (f" language:{s['language']}" if s["language"] else "")
            items, self._searchTotal = users.searchCode(api, query, page)
        return items

    def _describeResult(self, r):
        kind = self._search["kind"]
        if kind == 1:
            return r.get("login", "") + (f" ({_('organization')})" if r.get("type") == "Organization" else "")
        if kind == 2:
            return self._describeIssueResult(r)
        if kind == 3:
            return f"{(r.get('repository') or {}).get('full_name', '')}: {r.get('path', '')}"
        return f"{r['full_name']}, {r.get('stargazers_count', 0)} " + _("stars") + \
            (f", {r['language']}" if r.get("language") else "")

    def _resultDetail(self, r):
        kind = self._search["kind"]
        if kind == 0:
            return self._repoDetail(r)
        if kind == 2:
            return (r.get("body") or _("(no description)"))[:5000]
        return r.get("html_url", "")

    def _openResult(self, r):
        kind = self._search["kind"]
        if kind == 0:
            openRepository(self,slug=tuple(r["full_name"].split("/", 1)))
        elif kind == 1:
            openProfile(self,self._api(), r["login"])
        elif kind == 2:
            self._openIssueResult(r)
        else:
            from . import remoteFiles as rf
            owner, repo = (r.get("repository") or {}).get("full_name", "/").split("/", 1)
            runAsync(self, lambda: rf.decodeText(rf.readFile(self._api(), owner, repo, r["path"])[0])[0],
                     lambda text, error: showError(self, error) if error else TextFrame(self, r.get("path", ""), text))

    # submissions

    def _loadSubmissions(self):
        api = self._api(required=True)
        return store.mySubmissions(api, self._me(api))

    # ----------------------------------------------------------------
    # File menu: open link
    # ----------------------------------------------------------------

    def _openLink(self):
        import re
        api = requireApi(self)
        if not api:
            return
        clip = clipboardText().strip()
        text = askText(self, _("owner/repository, a user name, or a GitHub link"), _("Open a link or repository"),
                       default=clip if "github.com/" in clip else "")
        if not text or not text.strip():
            return
        text = text.strip()
        match = re.match(r"^(?:https?://(?:www\.)?github\.com/)?([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)"
                         r"(?:/(issues|pull|commit|actions/runs)/([0-9a-f]+))?", text)
        if match and match.group(3):
            owner, repo, kind, ref = match.groups()
            if kind in ("issues", "pull"):
                openIssueOrPull(self, api, owner, repo, "pull" if kind == "pull" else "issue", int(ref))
            elif kind == "commit":
                openRemoteCommit(self, api, owner, repo, ref)
            else:
                runAsync(self, lambda: api.request("GET", f"/repos/{owner}/{repo}/actions/runs/{int(ref)}")[0],
                         lambda run, error: showError(self, error) if error else openRun(self, api, owner, repo, run))
            return
        parsed = repoApi.parseRepoText(text)
        if parsed and "/" in text:
            openRepository(self,slug=parsed)
            return
        try:
            openProfile(self,api, users.checkLogin(re.sub(r"^https?://(?:www\.)?github\.com/", "", text).strip("/")))
        except ApiError as error:
            showError(self, str(error))

    # ----------------------------------------------------------------
    # Account menu
    # ----------------------------------------------------------------

    def _signIn(self, another=False, parent=None):
        from .signin import signIn
        before = appstate.accounts.activeLogin()
        login = signIn(parent or self, another=another)
        if login:
            self._login = None
            if before and login != before:
                self._closeAccountPages()
            self._afterAccountChange()
        return login

    def _closeAccountPages(self):
        """Windows opened with one account would go on working with it after a change of account: close them.
        An editor with changes asks first; False when one of them stays open."""
        if not any(isinstance(c, wx.TopLevelWindow) and not isinstance(c, wx.Dialog) for c in self.GetChildren()):
            return True
        if not self.closeOwnedPages():
            ui.message(_("A window with changes is still open, so the account was not changed."))
            return False
        self.bringToFront()
        self.say(_("The other windows were closed, because they belonged to the account used before."))
        return True

    def _startChecks(self):
        """At start: offer Git for Windows when no git is found, then offer to sign in."""
        if not appstate.gitExe and not appstate.settings.get("gitOfferOff", False):
            self._offerGit()
        self._welcome()

    def _offerGit(self):
        dlg = wx.MessageDialog(self, _("Git for Windows is not installed. GitHub Explorer needs it for "
                                       "repositories on this computer: cloning, committing and sending changes. "
                                       "Everything on GitHub itself works without it.\n\n"
                                       "Download and install Git for Windows now? (about 70 MB, free)"),
                               _("GitHub Explorer"), wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION)
        dlg.SetYesNoCancelLabels(_("&Download and install"), _("Don't &ask again"), _("&Not now"))
        answer = dlg.ShowModal()
        dlg.Destroy()
        if answer == wx.ID_YES:
            self._installGit()
        elif answer == wx.ID_NO:
            appstate.settings.set("gitOfferOff", True)
            ui.message(_("You can install it later: Tools menu, Download and install Git for Windows."))

    def _installGit(self):
        if appstate.gitExe and not confirm(self, _("Git is already here: {path}. Install Git for Windows "
                                                   "anyway?").format(path=appstate.gitExe)):
            return
        flows.installGit(self, lambda: self.reloadView(self.localView))

    def _welcome(self):
        """First start, or nobody signed in: offer to sign in. Signed in: say with which saved account."""
        if appstate.token():
            self._sayStartAccount()
            return
        if appstate.settings.get("welcomeDone", False):
            return
        appstate.settings.set("welcomeDone", True)
        if messageBox(_("Welcome to GitHub Explorer. Sign in to GitHub now? It takes one page on GitHub; the "
                        "program picks up the sign-in by itself."), wx.YES_NO | wx.ICON_QUESTION, self) == wx.YES:
            self._signIn()

    def _sayStartAccount(self):
        """The sign-in comes from Windows Credential Manager on this computer, never from the program's files. Say so at
        start, so that a sign-in nobody typed in this copy is never a surprise, and note it in the error log."""
        from .signin import logSignIn
        login = appstate.accounts.activeLogin()
        found = appstate.accounts.foundOnComputer
        logSignIn(f"started with the key saved on this computer for {login or '(unnamed)'}"
                  + (" (taken over from Credential Manager by this copy)" if found else ""), appstate.token())
        if not login:
            return
        if found:
            others = [n for n in found if n != login]
            text = _("GitHub Explorer is signed in as {name}, with a sign-in saved earlier on this computer in Windows "
                     "Credential Manager, by this or another copy of the program. The program itself contains no "
                     "sign-in. To use another account, choose Account, Sign out, then sign in.").format(name=login)
            if others:
                text += "\n\n" + _("Other accounts saved on this computer: {names}. Account, Switch account uses "
                                     "one of them.").format(names=", ".join(others))
            showInfo(self, text, _("Signed in"))
        else:
            self.say(_("Signed in as {name}, with the sign-in saved on this computer.").format(name=login))

    def _afterAccountChange(self):
        self._clearOwnerColumns()
        for view in self.views[1:]:
            view.loaded = False
        if self.view is not self.localView:
            self.reload()
        if self.view is not self.myReposView:
            self.reloadView(self.myReposView)   # its column is beside the local list: load it for the new account
        self._status()

    def _switchAccount(self):
        names = appstate.accounts.accounts()
        if not names:
            ui.message(_("No accounts. Sign in first."))
            return
        active = appstate.accounts.activeLogin()
        index = pickOne(self, _("Use which account?"), [f"{n} ({_('in use')})" if n == active else n for n in names],
                        names.index(active) if active in names else 0)
        if index is not None:
            if names[index] != active and not self._closeAccountPages():
                return
            appstate.accounts.setActive(names[index])
            self._login = None
            self.say(_("Using account {name}.").format(name=names[index]))
            self._afterAccountChange()

    def _signOut(self):
        login = appstate.accounts.activeLogin()
        question = (_("Sign out of GitHub account {name} on this computer?").format(name=login) if login
                    else _("Sign out of GitHub on this computer?"))
        if confirm(self, question):
            if not self._closeAccountPages():
                return
            try:
                appstate.accounts.deleteToken()
            except AuthError as error:
                showError(self, str(error))
                return
            self._login = None
            self.say(_("Signed out."))
            self._clearOwnerColumns()
            for view in self.views[1:]:
                view.loaded = False
            self.reloadView(self.myReposView)   # the column beside the local list now says to sign in

    def _findPerson(self):
        api = requireApi(self)
        if api:
            login = askText(self, _("User or organization name"), _("Find a person"))
            if login and login.strip():
                openProfile(self,api, users.checkLogin(login))

    def _status(self):
        api = appstate.api()
        if api is None:
            self.say(_("Not signed in to GitHub.") if appstate.settings.clientId()
                     else _("Not signed in. First set the client ID."))
            return

        def done(result, error):
            if error:
                self.say(error)
                return
            login, core = result
            reset = datetime.fromtimestamp(core.get("reset", 0)).strftime("%H:%M") if core.get("reset") else ""
            self.say(_("Signed in as {user}. {left} of {limit} requests left; the count starts again at {reset}.").format(
                user=login, left=core.get("remaining", "?"), limit=core.get("limit", "?"), reset=reset))
        runAsync(self, lambda: (api.currentUser(), api.rateLimit()), done)

    def _setClientId(self):
        value = askText(self, _("Paste the Client ID of your GitHub OAuth app. It is not a secret, but it must be your "
                                "own app's ID."), _("GitHub client ID"), default=appstate.settings.clientId())
        if value is None:
            return
        try:
            appstate.settings.setClientId(value)
        except (OSError, StoreError) as error:
            showError(self, str(error))
            return
        self.say(_("Client ID saved."))

    def _openSetup(self):
        showInfo(self, _("On the GitHub page, create a new OAuth app. Give it any name. Set the homepage and callback URL "
                         "to any address, for example https://github.com. Then tick Enable Device Flow, save, and copy "
                         "the Client ID into Account, Set the OAuth app client ID."), _("Create a GitHub OAuth app"))
        openInBrowser(OAUTH_APP_SETUP_URL)

    def _migrate(self):
        if appstate.accounts.accounts() or not appstate.accounts.hasLegacyToken():
            return

        def work():
            appstate.accounts.migrateLegacy(lambda t: appstate.apiFactory(t).currentUser())
        threading.Thread(target=lambda: _quiet(work), daemon=True).start()

    # ----------------------------------------------------------------
    # Add-on Store menu
    # ----------------------------------------------------------------

    def _storeFlow(self, then):
        api = requireApi(self)
        if api:
            flows.chooseMyRepository(self, api, lambda owner, repo: flows.chooseRelease(
                self, api, owner, repo, lambda release: then(self, api, owner, repo, release), onlyAddons=True))

    def _newReleaseFlow(self):
        api = requireApi(self)
        if api:
            flows.chooseMyRepository(self, api, lambda owner, repo: flows.newRelease(self, api, owner, repo,
                                                                                    lambda: None))

    # ----------------------------------------------------------------
    # Tools and Help
    # ----------------------------------------------------------------

    def _settingsDialog(self):
        from .settingsdlg import showSettings
        if showSettings(self):
            self._watcher.wake()

    def _gitPath(self):
        current = appstate.settings.gitPath()
        index = pickOne(self, _("Git now: {path}").format(path=appstate.gitExe or appstate.gitError),
                        [_("Choose git.exe..."), _("Find git automatically")],
                        1 if current else 0)
        if index is None:
            return
        path = ""
        if index == 0:
            with wx.FileDialog(self, _("Choose git.exe"), wildcard="git.exe|git.exe",
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                path = dlg.GetPath()
        try:
            appstate.settings.setGitPath(path)
        except (OSError, StoreError) as error:
            showError(self, str(error))
            return
        appstate.findGitNow()
        self.say(_("Using git: {path}").format(path=appstate.gitExe) if appstate.gitExe else appstate.gitError)
        self.reloadView(self.localView)

    def _errorLog(self):
        path = appstate.dataDir / "errors.log"
        if not path.exists():
            ui.message(_("No errors were recorded."))
            return
        TextFrame(self, _("Error log"), path.read_text(encoding="utf-8", errors="replace"))

    def _guide(self):
        from . import i18n
        guide = appstate.programDir() / "docs" / i18n.language() / "guide.md"
        if not guide.exists():
            guide = appstate.programDir() / "docs" / "en" / "guide.md"
        try:
            text = guide.read_text(encoding="utf-8")
        except OSError:
            showError(self, _("The user guide was not found."))
            return
        from . import mdrender
        showHtml(self, _("GitHub Explorer user guide"), mdrender.toHtml(text), lang=i18n.language())

    def _about(self):
        from . import VERSION
        showInfo(self, _("GitHub Explorer {version}\nA portable GitHub program for screen reader users.\n"
                         "Data folder: {folder}\nLicense: GNU General Public License version 3.").format(
            version=VERSION, folder=appstate.dataDir), _("About GitHub Explorer"))

    # ----------------------------------------------------------------
    # background notifications
    # ----------------------------------------------------------------

    def _startWatcher(self):
        from .notifier import NotificationWatcher
        self._watcher = NotificationWatcher(appstate.token, lambda: {
            "interval": appstate.option("notifyInterval"), "involvedOnly": appstate.option("notifyInvolvedOnly")},
            lambda new: wx.CallAfter(self._announceNew, new))
        self._watcher.start()

    def _announceNew(self, new):
        if appstate.option("notifySound"):
            import tones
            tones.beep(880, 60)
            wx.CallLater(120, tones.beep, 1175, 80)
        text = _("{n} new GitHub notification(s).").format(n=len(new))
        if appstate.option("notifySpeakTitles"):
            text += " " + "; ".join(f"{(n.get('repository') or {}).get('name', '')}: "
                                    f"{(n.get('subject') or {}).get('title', '')}" for n in new[:5])
        self.say(text)
        self.notificationsView.loaded = False
        if self.view is self.notificationsView:
            self.reload()

    def _checkNotifications(self):
        api = requireApi(self)
        if not api:
            return
        from .notifier import unreadCount
        runAsync(self, lambda: unreadCount(appstate.token()),
                 lambda count, error: self.say(error if error else (
                     _("No unread GitHub notifications.") if count == 0
                     else _("{n} unread GitHub notification(s).").format(n=count))))

    def _onClose(self, event):
        """Closing the main window ends the program: every open page is asked first (an editor with changes asks
        to save; Cancel there keeps the program open)."""
        if event.CanVeto() and not self.closeOwnedPages():
            event.Veto()
            return
        self._watcher.stop()
        for child in list(self.GetChildren()):
            if isinstance(child, wx.TopLevelWindow) and not child.IsBeingDeleted():
                child.Destroy()
        event.Skip()


def _quiet(work):
    try:
        work()
    except Exception:
        pass
