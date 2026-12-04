# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Organizations through the GitHub API: profile settings, members and roles, invitations, outside collaborators,
teams (members and repository access) and repositories. No wx imports.

Creating an organization and leaving one are only possible on the GitHub website (see WEB_PAGES).
Managing members and teams needs the admin:org permission and the owner role in the organization.
"""

import re
from urllib.parse import quote

from .githubApi import ApiError

ORG_FIELDS = ("name", "description", "email", "blog", "location", "twitter_username", "billing_email",
              "default_repository_permission", "members_can_create_repositories")
REPO_PERMISSIONS = ("pull", "triage", "push", "maintain", "admin")
DEFAULT_PERMISSIONS = ("read", "write", "admin", "none")
NEW_ORG_URL = "https://github.com/account/organizations/new"
MY_ORGS_URL = "https://github.com/settings/organizations"


def _org(org):
    return f"/orgs/{quote(org, safe='')}"


def _login(login):
    login = (login or "").strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login):
        raise ApiError("This is not a valid GitHub user name.")
    return login


def _ownerOnly(error):
    if error.status in (403, 404):
        return ApiError("GitHub refused this. You must be an owner of the organization, and the sign-in must allow "
                        "managing organizations (sign out and sign in again to give that permission).", error.status)
    return error


def _call(api, method, path, body=None, params=None):
    try:
        data, _ = api.request(method, path, body=body, params=params)
        return data
    except ApiError as error:
        raise _ownerOnly(error) from None


# ----- your organizations -----

def myMemberships(api):
    """Your organizations with your role (admin means owner) and state (active or pending)."""
    return api.getAll("/user/memberships/orgs")


def acceptInvitation(api, org):
    """Accept a pending invitation to join an organization."""
    data, _ = api.request("PATCH", f"/user/memberships/orgs/{quote(org, safe='')}", body={"state": "active"})
    return data


def setPublicMembership(api, org, login, public):
    """Show or hide your membership on the organization's public page."""
    path = f"{_org(org)}/public_members/{quote(_login(login), safe='')}"
    _call(api, "PUT" if public else "DELETE", path)


def isPublicMember(api, org, login):
    try:
        api.request("GET", f"{_org(org)}/public_members/{quote(_login(login), safe='')}")
        return True
    except ApiError as error:
        if error.status == 404:
            return False
        raise


def getOrg(api, org):
    data, _ = api.request("GET", _org(org))
    return data or {}


def describeOrg(info, membership=None):
    lines = [info.get("login", "") + (f" ({info['name']})" if info.get("name") else "")]
    if info.get("description"):
        lines.append(info["description"])
    if membership:
        lines.append(f"Your role: {'owner' if membership.get('role') == 'admin' else 'member'}"
                     + (", invitation not accepted yet" if membership.get("state") == "pending" else ""))
    for key, label in (("email", "Email"), ("blog", "Website"), ("location", "Location"),
                       ("twitter_username", "X (Twitter)")):
        if info.get(key):
            lines.append(f"{label}: {info[key]}")
    lines.append(f"Public repositories: {info.get('public_repos', 0)}")
    if "total_private_repos" in info:
        lines.append(f"Private repositories: {info.get('total_private_repos', 0)}")
    if info.get("default_repository_permission"):
        lines.append(f"Default permission for members: {info['default_repository_permission']}")
    if (info.get("plan") or {}).get("name"):
        lines.append(f"Plan: {info['plan']['name']}")
    lines.append(f"Created: {(info.get('created_at') or '')[:10]}")
    lines.append(f"Page: {info.get('html_url', '')}")
    return "\n".join(lines)


def updateOrg(api, org, **fields):
    payload = {k: v for k, v in fields.items() if k in ORG_FIELDS}
    if not payload:
        raise ApiError("Nothing to change.")
    return _call(api, "PATCH", _org(org), body=payload)


# ----- members, invitations, outside collaborators -----

def members(api, org, role="all"):
    """role: all, admin (owners) or member."""
    return api.getAll(f"{_org(org)}/members", params={"role": role})


def membersWithRoles(api, org):
    owners = {m["login"] for m in members(api, org, "admin")}
    result = []
    for m in members(api, org, "all"):
        result.append(dict(m, orgRole="owner" if m["login"] in owners else "member"))
    return result


def setRole(api, org, login, owner):
    """Make someone an owner or a member. For someone who is not in the organization this sends an invitation."""
    return _call(api, "PUT", f"{_org(org)}/memberships/{quote(_login(login), safe='')}",
                 body={"role": "admin" if owner else "member"})


def removeMember(api, org, login):
    _call(api, "DELETE", f"{_org(org)}/memberships/{quote(_login(login), safe='')}")


def invitations(api, org):
    try:
        return api.getAll(f"{_org(org)}/invitations")
    except ApiError as error:
        raise _ownerOnly(error) from None


def invite(api, org, who, owner=False, teamIds=()):
    """Invite by user name or by email address."""
    who = (who or "").strip()
    body = {"role": "admin" if owner else "direct_member"}
    if teamIds:
        body["team_ids"] = list(teamIds)
    if "@" in who and "." in who.split("@")[-1]:
        body["email"] = who
    else:
        user, _ = api.request("GET", f"/users/{quote(_login(who), safe='')}")
        body["invitee_id"] = user["id"]
    return _call(api, "POST", f"{_org(org)}/invitations", body=body)


def cancelInvitation(api, org, invitationId):
    _call(api, "DELETE", f"{_org(org)}/invitations/{int(invitationId)}")


def outsideCollaborators(api, org):
    try:
        return api.getAll(f"{_org(org)}/outside_collaborators")
    except ApiError as error:
        raise _ownerOnly(error) from None


def removeOutsideCollaborator(api, org, login):
    _call(api, "DELETE", f"{_org(org)}/outside_collaborators/{quote(_login(login), safe='')}")


# ----- teams -----

def teams(api, org):
    return api.getAll(f"{_org(org)}/teams")


def createTeam(api, org, name, description="", secret=False):
    if not name.strip():
        raise ApiError("Type a name for the team.")
    return _call(api, "POST", f"{_org(org)}/teams",
                 body={"name": name.strip(), "description": description, "privacy": "secret" if secret else "closed"})


def updateTeam(api, org, slug, name=None, description=None, secret=None):
    body = {}
    if name is not None:
        body["name"] = name.strip()
    if description is not None:
        body["description"] = description
    if secret is not None:
        body["privacy"] = "secret" if secret else "closed"
    return _call(api, "PATCH", f"{_org(org)}/teams/{quote(slug, safe='')}", body=body)


def deleteTeam(api, org, slug):
    _call(api, "DELETE", f"{_org(org)}/teams/{quote(slug, safe='')}")


def teamMembers(api, org, slug):
    maintainers = {m["login"] for m in api.getAll(f"{_org(org)}/teams/{quote(slug, safe='')}/members",
                                                  params={"role": "maintainer"})}
    return [dict(m, teamRole="maintainer" if m["login"] in maintainers else "member")
            for m in api.getAll(f"{_org(org)}/teams/{quote(slug, safe='')}/members")]


def setTeamMember(api, org, slug, login, maintainer=False):
    return _call(api, "PUT", f"{_org(org)}/teams/{quote(slug, safe='')}/memberships/{quote(_login(login), safe='')}",
                 body={"role": "maintainer" if maintainer else "member"})


def removeTeamMember(api, org, slug, login):
    _call(api, "DELETE", f"{_org(org)}/teams/{quote(slug, safe='')}/memberships/{quote(_login(login), safe='')}")


def teamRepos(api, org, slug):
    return api.getAll(f"{_org(org)}/teams/{quote(slug, safe='')}/repos")


def repoPermission(repo):
    """The highest permission a team has on a repository, as one word."""
    permissions = repo.get("permissions") or {}
    for word in ("admin", "maintain", "push", "triage", "pull"):
        if permissions.get(word):
            return word
    return repo.get("role_name", "")


def setTeamRepo(api, org, slug, fullName, permission):
    if permission not in REPO_PERMISSIONS:
        raise ApiError("Choose a permission.")
    owner, repo = fullName.split("/", 1)
    _call(api, "PUT", f"{_org(org)}/teams/{quote(slug, safe='')}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}",
          body={"permission": permission})


def removeTeamRepo(api, org, slug, fullName):
    owner, repo = fullName.split("/", 1)
    _call(api, "DELETE",
          f"{_org(org)}/teams/{quote(slug, safe='')}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}")


# ----- repositories -----

def orgRepos(api, org):
    return api.getAll(f"{_org(org)}/repos", params={"sort": "updated", "type": "all"})


WEB_PAGES = (
    ("Settings on GitHub.com", "https://github.com/organizations/{org}/settings/profile"),
    ("Members on GitHub.com", "https://github.com/orgs/{org}/people"),
    ("Billing and plans", "https://github.com/organizations/{org}/settings/billing"),
    ("Security", "https://github.com/organizations/{org}/settings/security"),
    ("Member privileges", "https://github.com/organizations/{org}/settings/member_privileges"),
    ("Leave or manage your organizations", MY_ORGS_URL),
)
