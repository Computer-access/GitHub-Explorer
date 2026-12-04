# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Organization window (About, Members, Pending invitations, Teams, Repositories, Outside collaborators)
and team window (Members, Repositories). Everything is in the menus, as in every other window.
"""

import ui
import wx

from . import flows
from . import orgs
from .browser import SEPARATOR, Action, BrowserFrame, View, openOnce, windowKey
from .common import afterWork, copyAndSay, openInBrowser, runAsync, when
from .forms import FormDialog, confirm, pickOne, showError


def permissionNames():
    return [_("Read (pull)"), _("Triage"), _("Write (push)"), _("Maintain"), _("Admin")]


def webPageNames():
    """Menu names for orgs.WEB_PAGES, in the same order."""
    return [_("Settings on GitHub.com"), _("Members on GitHub.com"), _("Billing and plans"), _("Security"),
            _("Member privileges"), _("Leave or manage your organizations")]


def permissionWord(word):
    names = dict(zip(orgs.REPO_PERMISSIONS, permissionNames()))
    return names.get(word, word)


def _askPermission(parent, current="push"):
    index = pickOne(parent, _("Choose the permission"), permissionNames(),
                    orgs.REPO_PERMISSIONS.index(current) if current in orgs.REPO_PERMISSIONS else 2)
    return None if index is None else orgs.REPO_PERMISSIONS[index]


def _profile(parent, api, login):
    from .itemframes import openProfile
    openProfile(parent, api, login)


def _repo(parent, fullName):
    from .repoframe import openRepository
    openRepository(parent, slug=tuple(fullName.split("/", 1)))


class OrgFrame(BrowserFrame):
    def __init__(self, parent, api, org, membership=None, startView=None):
        self._api, self._org, self._membership = api, org, membership
        self._info = {}
        self._teams = []
        self.aboutView = View(_("About"), _("&About"), self._loadAbout, lambda line: line,
                              lambda line: orgs.describeOrg(self._info, self._membership),
                              actions=[Action(_("Edit the organization settings..."), lambda x: self._editOrg(),
                                              needsItem=False)])
        self.membersView = View(
            _("Members"), _("&Member"), lambda: orgs.membersWithRoles(api, org),
            lambda m: f"{m['login']}, " + (_("owner") if m["orgRole"] == "owner" else _("member")),
            lambda m: f"{m['login']}\n" + (_("Role: owner") if m["orgRole"] == "owner" else _("Role: member"))
                      + f"\n{m.get('html_url', '')}",
            onActivate=lambda m: _profile(self, api, m["login"]),
            actions=[
                Action(_("Change the role (owner or member)..."), self._changeRole, "Ctrl+R"),
                Action(_("Add to a team..."), self._addToTeam, "Ctrl+T"),
                Action(_("Remove from the organization..."), self._removeMember, "Del"),
                SEPARATOR,
                Action(_("Invite someone..."), lambda m: self._invite(), needsItem=False),
                Action(_("Open in browser"), lambda m: openInBrowser(m.get("html_url")), "Ctrl+Shift+B"),
                Action(_("Copy link"), lambda m: copyAndSay(m.get("html_url")), "Ctrl+Shift+L"),
            ],
            statusText=lambda items: _("{count} members, {owners} owners").format(
                count=len(items), owners=sum(1 for m in items if m["orgRole"] == "owner")),
            emptyText=_("No members can be seen."))
        self.invitationsView = View(
            _("Pending invitations"), _("&Invitation"), lambda: orgs.invitations(api, org), self._describeInvitation,
            lambda i: self._describeInvitation(i) + "\n" + _("Invited by {who} on {date}").format(
                who=(i.get("inviter") or {}).get("login", ""), date=when(i.get("created_at"))),
            actions=[
                Action(_("Cancel the invitation..."), self._cancelInvitation, "Del"),
                Action(_("Invite someone..."), lambda i: self._invite(), needsItem=False),
            ],
            emptyText=_("No pending invitations."))
        self.teamsView = View(
            _("Teams"), _("&Team"), self._loadTeams,
            lambda t: t["name"] + (f", {_('secret')}" if t.get("privacy") == "secret" else ""),
            lambda t: "\n".join([t["name"], t.get("description") or _("(no description)"),
                                 _("Visible to all members") if t.get("privacy") != "secret" else _("Secret team"),
                                 t.get("html_url", "")]),
            onActivate=lambda t: openOnce(windowKey("team", org, t.get("slug") or t.get("name", "")),
                                          lambda: TeamFrame(self, api, org, t)),
            actions=[
                Action(_("Edit the team..."), self._editTeam),
                Action(_("Delete the team..."), self._deleteTeam, "Del"),
                SEPARATOR,
                Action(_("New team..."), lambda t: self._newTeam(), needsItem=False),
                Action(_("Open in browser"), lambda t: openInBrowser(t.get("html_url")), "Ctrl+Shift+B"),
                Action(_("Copy link"), lambda t: copyAndSay(t.get("html_url")), "Ctrl+Shift+L"),
            ],
            emptyText=_("No teams. Use New team in the Organization menu."))
        self.reposView = View(
            _("Repositories"), _("&Repository"), lambda: orgs.orgRepos(api, org),
            lambda r: r["name"] + (f", {_('private')}" if r.get("private") else "")
                      + (f", {_('archived')}" if r.get("archived") else ""),
            lambda r: f"{r['full_name']}\n{r.get('description') or _('(no description)')}\n"
                      f"{_('Updated')}: {when(r.get('pushed_at'))}\n{r.get('html_url', '')}",
            onActivate=lambda r: _repo(self, r["full_name"]),
            actions=[
                Action(_("Give a team access..."), self._teamAccess, "Ctrl+T"),
                Action(_("Repository settings..."), self._repoSettings),
                Action(_("Clone to this computer..."), lambda r: flows.clone(
                    self, r["full_name"], getattr(self.GetParent(), "_addCloned", lambda path: None))),
                SEPARATOR,
                Action(_("New repository in this organization..."), lambda r: self._newRepo(), needsItem=False),
                Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url")), "Ctrl+Shift+B"),
                Action(_("Copy link"), lambda r: copyAndSay(r.get("html_url")), "Ctrl+Shift+L"),
            ],
            emptyText=_("No repositories."))
        self.outsideView = View(
            _("Outside collaborators"), _("&Collaborator"), lambda: orgs.outsideCollaborators(api, org),
            lambda u: u["login"], lambda u: f"{u['login']}\n{u.get('html_url', '')}",
            onActivate=lambda u: _profile(self, api, u["login"]),
            actions=[
                Action(_("Invite to become a member..."), lambda u: self._invite(u["login"])),
                Action(_("Remove from all repositories of the organization..."), self._removeOutside, "Del"),
                Action(_("Open in browser"), lambda u: openInBrowser(u.get("html_url")), "Ctrl+Shift+B"),
            ],
            emptyText=_("No outside collaborators."))
        views = [self.aboutView, self.membersView, self.invitationsView, self.teamsView, self.reposView,
                 self.outsideView]
        orgMenu = [
            Action(_("Edit the organization settings..."), lambda x: self._editOrg(), "Ctrl+E", needsItem=False),
            Action(_("Invite someone..."), lambda x: self._invite(), "Ctrl+I", needsItem=False),
            Action(_("New team..."), lambda x: self._newTeam(), "Ctrl+Shift+N", needsItem=False),
            Action(_("New repository in this organization..."), lambda x: self._newRepo(), "Ctrl+N", needsItem=False),
            SEPARATOR,
            (_("Web pages"), [Action(label, lambda x, u=url: openInBrowser(u.format(org=org)), needsItem=False)
                              for label, url in zip(webPageNames(), (u for _n, u in orgs.WEB_PAGES))]),
            Action(_("Open on GitHub"), lambda x: openInBrowser(f"https://github.com/{org}"), needsItem=False),
            Action(_("Copy the link of the organization"), lambda x: copyAndSay(f"https://github.com/{org}"),
                   needsItem=False),
        ]
        super().__init__(parent, _("Organization {org}").format(org=org), views,
                         extraMenus=[(_("&Organization"), orgMenu)])
        if startView:
            self.showViewByTitle(startView)
        self.Show()

    # ----- loading -----

    def _loadAbout(self):
        self._info = orgs.getOrg(self._api, self._org)
        return [line for line in orgs.describeOrg(self._info, self._membership).splitlines() if line.strip()]

    def _loadTeams(self):
        self._teams = orgs.teams(self._api, self._org)
        return self._teams

    def _describeInvitation(self, i):
        who = i.get("login") or i.get("email") or ""
        role = {"admin": _("owner"), "direct_member": _("member"), "billing_manager": _("billing manager")}.get(
            i.get("role"), i.get("role", ""))
        return f"{who}, {role}"

    def _withTeams(self, then):
        """Run then(teams) with the organization's teams, loading them first if needed."""
        if self._teams:
            then(self._teams)
            return

        def done(result, error):
            if error:
                showError(self, error)
            elif not result:
                ui.message(_("This organization has no teams yet."))
            else:
                self._teams = result
                then(result)
        runAsync(self, lambda: orgs.teams(self._api, self._org), done)

    # ----- organization -----

    def _editOrg(self):
        info = self._info
        if not info:
            def loaded(result, error):
                if error:
                    showError(self, error)
                elif result:
                    self._info = result
                    self._editOrg()
            runAsync(self, lambda: orgs.getOrg(self._api, self._org), loaded)
            return
        permissions = [_("Read"), _("Write"), _("Admin"), _("None")]
        current = info.get("default_repository_permission") or "read"
        fields = [
            ("name", "text", _("&Display name"), info.get("name") or ""),
            ("description", "multiline", _("D&escription"), info.get("description") or ""),
            ("email", "text", _("Public &email"), info.get("email") or ""),
            ("blog", "text", _("&Website"), info.get("blog") or ""),
            ("location", "text", _("L&ocation"), info.get("location") or ""),
            ("twitter_username", "text", _("&X (Twitter) user name"), info.get("twitter_username") or ""),
            ("default_repository_permission", "choice", _("Default &permission of members on repositories"),
             orgs.DEFAULT_PERMISSIONS.index(current) if current in orgs.DEFAULT_PERMISSIONS else 0, permissions),
            ("members_can_create_repositories", "check", _("&Members can create repositories"),
             bool(info.get("members_can_create_repositories", True))),
        ]
        with FormDialog(self, _("Settings of {org}").format(org=self._org), fields, okLabel=_("&Save")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        v["default_repository_permission"] = orgs.DEFAULT_PERMISSIONS[v["default_repository_permission"]]
        before = {"default_repository_permission": current,
                  "members_can_create_repositories": bool(info.get("members_can_create_repositories", True))}
        changed = {k: value for k, value in v.items() if value != before.get(k, info.get(k) or "")}
        if not changed:
            ui.message(_("Nothing changed."))
            return
        runAsync(self, lambda: orgs.updateOrg(self._api, self._org, **changed),
                 afterWork(self, _("Organization settings saved."), lambda: self.reloadView(self.aboutView)))

    def _repoSettings(self, r):
        from . import repos as repoApi
        owner, name = r["full_name"].split("/", 1)

        def done(result, error):
            if error:
                showError(self, error)
                return
            info, branches = result
            flows.repoSettings(self, self._api, owner, name, info, branches, lambda: self.reloadView(self.reposView))
        runAsync(self, lambda: (repoApi.getRepository(self._api, owner, name),
                                repoApi.listRemoteBranches(self._api, owner, name)), done)

    def _newRepo(self):
        flows.newRepository(self, self._api, lambda r: (ui.message(_("Repository {name} created.").format(
            name=r.get("full_name", ""))), self.reloadView(self.reposView)), org=self._org)

    # ----- members and invitations -----

    def _invite(self, who=""):
        def ask(teams):
            names = [t["name"] for t in teams]
            fields = [("who", "text", _("GitHub &user name or email address"), who),
                      ("role", "choice", _("&Role"), 0, [_("Member"), _("Owner")])]
            if names:
                fields.append(("teams", "checklist", _("Add to &teams (optional)"), [], names))
            with FormDialog(self, _("Invite to {org}").format(org=self._org), fields, okLabel=_("&Invite"),
                            validate=lambda v: None if v["who"].strip() else _("Type a user name or email first.")) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                v = dlg.values()
            ids = [t["id"] for t in teams if t["name"] in v.get("teams", [])]
            runAsync(self, lambda: orgs.invite(self._api, self._org, v["who"], owner=v["role"] == 1, teamIds=ids),
                     afterWork(self, _("Invitation sent to {who}.").format(who=v["who"].strip()),
                               lambda: self.reloadView(self.invitationsView)))

        def done(result, error):
            ask(result or [])  # without teams (or without permission to see them) the form still works
        if self._teams:
            ask(self._teams)
        else:
            runAsync(self, lambda: orgs.teams(self._api, self._org), done)

    def _changeRole(self, m):
        index = pickOne(self, _("Role of {who} in {org}").format(who=m["login"], org=self._org),
                        [_("Member"), _("Owner (full control of the organization)")],
                        1 if m["orgRole"] == "owner" else 0)
        if index is None or (index == 1) == (m["orgRole"] == "owner"):
            return
        runAsync(self, lambda: orgs.setRole(self._api, self._org, m["login"], index == 1),
                 afterWork(self, _("{who} is now an owner.").format(who=m["login"]) if index == 1
                           else _("{who} is now a member.").format(who=m["login"]),
                           lambda: self.reloadView(self.membersView)))

    def _removeMember(self, m):
        if confirm(self, _("Remove {who} from {org}? They lose access to its repositories and teams.").format(
                who=m["login"], org=self._org)):
            runAsync(self, lambda: orgs.removeMember(self._api, self._org, m["login"]),
                     afterWork(self, _("{who} removed.").format(who=m["login"]),
                               lambda: self.reloadView(self.membersView)))

    def _addToTeam(self, m):
        def chosen(teams):
            index = pickOne(self, _("Add {who} to which team?").format(who=m["login"]), [t["name"] for t in teams])
            if index is None:
                return
            maintainer = pickOne(self, _("Role in the team"), [_("Member"), _("Maintainer")])
            if maintainer is None:
                return
            team = teams[index]
            runAsync(self, lambda: orgs.setTeamMember(self._api, self._org, team["slug"], m["login"], maintainer == 1),
                     afterWork(self, _("{who} added to {team}.").format(who=m["login"], team=team["name"])))
        self._withTeams(chosen)

    def _cancelInvitation(self, i):
        who = i.get("login") or i.get("email") or ""
        if confirm(self, _("Cancel the invitation of {who}?").format(who=who)):
            runAsync(self, lambda: orgs.cancelInvitation(self._api, self._org, i["id"]),
                     afterWork(self, _("Invitation cancelled."), lambda: self.reloadView(self.invitationsView)))

    def _removeOutside(self, u):
        if confirm(self, _("Remove {who} from all repositories of {org}?").format(who=u["login"], org=self._org)):
            runAsync(self, lambda: orgs.removeOutsideCollaborator(self._api, self._org, u["login"]),
                     afterWork(self, _("{who} removed.").format(who=u["login"]),
                               lambda: self.reloadView(self.outsideView)))

    # ----- teams -----

    def _teamForm(self, title, team=None):
        team = team or {}
        with FormDialog(self, title, [
            ("name", "text", _("&Name"), team.get("name", "")),
            ("description", "text", _("&Description (optional)"), team.get("description") or ""),
            ("secret", "check", _("&Secret (only its members and owners see it)"), team.get("privacy") == "secret"),
        ], okLabel=_("&Save"), validate=lambda v: None if v["name"].strip() else _("Type a name first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            return dlg.values()

    def _newTeam(self):
        v = self._teamForm(_("New team"))
        if v:
            runAsync(self, lambda: orgs.createTeam(self._api, self._org, v["name"], v["description"], v["secret"]),
                     afterWork(self, _("Team {name} created.").format(name=v["name"].strip()), self._teamsChanged))

    def _editTeam(self, team):
        v = self._teamForm(_("Edit team {name}").format(name=team["name"]), team)
        if v:
            runAsync(self, lambda: orgs.updateTeam(self._api, self._org, team["slug"], v["name"], v["description"],
                                                   v["secret"]),
                     afterWork(self, _("Team saved."), self._teamsChanged))

    def _deleteTeam(self, team):
        if confirm(self, _("Delete the team {name}? Its members stay in the organization.").format(name=team["name"])):
            runAsync(self, lambda: orgs.deleteTeam(self._api, self._org, team["slug"]),
                     afterWork(self, _("Team deleted."), self._teamsChanged))

    def _teamsChanged(self):
        self._teams = []
        self.reloadView(self.teamsView)

    def _teamAccess(self, repo):
        def chosen(teams):
            index = pickOne(self, _("Which team gets access to {repo}?").format(repo=repo["name"]),
                            [t["name"] for t in teams])
            if index is None:
                return
            permission = _askPermission(self)
            if permission:
                team = teams[index]
                runAsync(self, lambda: orgs.setTeamRepo(self._api, self._org, team["slug"], repo["full_name"],
                                                        permission),
                         afterWork(self, _("{team} now has {permission} access.").format(
                             team=team["name"], permission=permissionWord(permission))))
        self._withTeams(chosen)


class TeamFrame(BrowserFrame):
    def __init__(self, parent, api, org, team):
        self._api, self._org, self._team = api, org, team
        slug = team["slug"]
        self.membersView = View(
            _("Team members"), _("&Member"), lambda: orgs.teamMembers(api, org, slug),
            lambda m: f"{m['login']}, " + (_("maintainer") if m["teamRole"] == "maintainer" else _("member")),
            lambda m: f"{m['login']}\n{m.get('html_url', '')}",
            onActivate=lambda m: _profile(self, api, m["login"]),
            actions=[
                Action(_("Change the role (maintainer or member)..."), self._changeRole, "Ctrl+R"),
                Action(_("Remove from the team..."), self._removeMember, "Del"),
                SEPARATOR,
                Action(_("Add a member..."), lambda m: self._addMember(), needsItem=False),
                Action(_("Open in browser"), lambda m: openInBrowser(m.get("html_url")), "Ctrl+Shift+B"),
            ],
            emptyText=_("No members in this team."))
        self.reposView = View(
            _("Team repositories"), _("&Repository"), lambda: orgs.teamRepos(api, org, slug),
            lambda r: f"{r['full_name']}, {permissionWord(orgs.repoPermission(r))}",
            lambda r: f"{r['full_name']}\n{r.get('description') or _('(no description)')}\n{r.get('html_url', '')}",
            onActivate=lambda r: _repo(self, r["full_name"]),
            actions=[
                Action(_("Change the permission..."), self._changePermission, "Ctrl+R"),
                Action(_("Remove the team's access..."), self._removeRepo, "Del"),
                SEPARATOR,
                Action(_("Give access to a repository..."), lambda r: self._addRepo(), needsItem=False),
                Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url")), "Ctrl+Shift+B"),
            ],
            emptyText=_("This team has no repositories."))
        teamMenu = [
            Action(_("Add a member..."), lambda x: self._addMember(), "Ctrl+I", needsItem=False),
            Action(_("Give access to a repository..."), lambda x: self._addRepo(), "Ctrl+N", needsItem=False),
            SEPARATOR,
            Action(_("Open on GitHub"), lambda x: openInBrowser(team.get("html_url")), needsItem=False),
            Action(_("Copy link"), lambda x: copyAndSay(team.get("html_url")), needsItem=False),
        ]
        super().__init__(parent, _("Team {name} of {org}").format(name=team["name"], org=org),
                         [self.membersView, self.reposView], extraMenus=[(_("&Team"), teamMenu)])
        self.Show()

    def _addMember(self):
        with FormDialog(self, _("Add a member to {team}").format(team=self._team["name"]), [
            ("login", "text", _("GitHub &user name"), ""),
            ("role", "choice", _("&Role in the team"), 0, [_("Member"), _("Maintainer")]),
        ], okLabel=_("&Add"), validate=lambda v: None if v["login"].strip() else _("Type a user name first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        runAsync(self, lambda: orgs.setTeamMember(self._api, self._org, self._team["slug"], v["login"], v["role"] == 1),
                 afterWork(self, _("{who} added. Someone outside the organization gets an invitation first.").format(
                     who=v["login"].strip()), lambda: self.reloadView(self.membersView)))

    def _changeRole(self, m):
        index = pickOne(self, _("Role of {who} in the team").format(who=m["login"]), [_("Member"), _("Maintainer")],
                        1 if m["teamRole"] == "maintainer" else 0)
        if index is not None:
            runAsync(self, lambda: orgs.setTeamMember(self._api, self._org, self._team["slug"], m["login"], index == 1),
                     afterWork(self, _("Role changed."), lambda: self.reloadView(self.membersView)))

    def _removeMember(self, m):
        if confirm(self, _("Remove {who} from the team {team}? They stay in the organization.").format(
                who=m["login"], team=self._team["name"])):
            runAsync(self, lambda: orgs.removeTeamMember(self._api, self._org, self._team["slug"], m["login"]),
                     afterWork(self, _("{who} removed.").format(who=m["login"]),
                               lambda: self.reloadView(self.membersView)))

    def _addRepo(self):
        def chosen(repos, error):
            if error:
                showError(self, error)
                return
            if not repos:
                ui.message(_("No repositories."))
                return
            index = pickOne(self, _("Which repository?"), [r["full_name"] for r in repos])
            if index is None:
                return
            permission = _askPermission(self)
            if permission:
                name = repos[index]["full_name"]
                runAsync(self, lambda: orgs.setTeamRepo(self._api, self._org, self._team["slug"], name, permission),
                         afterWork(self, _("Access given."), lambda: self.reloadView(self.reposView)))
        runAsync(self, lambda: orgs.orgRepos(self._api, self._org), chosen)

    def _changePermission(self, r):
        permission = _askPermission(self, orgs.repoPermission(r))
        if permission:
            runAsync(self, lambda: orgs.setTeamRepo(self._api, self._org, self._team["slug"], r["full_name"],
                                                    permission),
                     afterWork(self, _("Permission changed."), lambda: self.reloadView(self.reposView)))

    def _removeRepo(self, r):
        if confirm(self, _("Remove the team's access to {repo}?").format(repo=r["full_name"])):
            runAsync(self, lambda: orgs.removeTeamRepo(self._api, self._org, self._team["slug"], r["full_name"]),
                     afterWork(self, _("Access removed."), lambda: self.reloadView(self.reposView)))
