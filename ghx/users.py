# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Profiles, people, account settings and "my work" through the GitHub API. No NVDA or wx imports."""

import re
from urllib.parse import quote

from .githubApi import ApiError

PROFILE_FIELDS = ("name", "bio", "company", "location", "blog", "twitter_username", "hireable")
INTERACTION_LIMITS = ("existing_users", "contributors_only", "collaborators_only")
INTERACTION_EXPIRY = ("one_day", "three_days", "one_week", "one_month", "six_months")
INVOLVED_REASONS = {"assign", "mention", "review_requested", "team_mention", "author", "approval_requested",
                    "security_alert"}


def _user(login):
    return f"/users/{quote(login, safe='')}"


def checkLogin(login):
    login = (login or "").strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login):
        raise ApiError("This is not a valid GitHub user name.")
    return login


# ----- profiles -----

def getUser(api, login=None):
    data, _ = api.request("GET", _user(login) if login else "/user")
    return data or {}


def updateProfile(api, **fields):
    payload = {k: v for k, v in fields.items() if k in PROFILE_FIELDS}
    if not payload:
        raise ApiError("Nothing to change.")
    data, _ = api.request("PATCH", "/user", body=payload)
    return data


def socialAccounts(api, login=None):
    return api.getAll(f"{_user(login)}/social_accounts" if login else "/user/social_accounts")


def setSocialAccounts(api, urls):
    """Replace your social media links with urls (GitHub allows up to four)."""
    urls = [u.strip() for u in urls if u.strip()]
    if len(urls) > 4:
        raise ApiError("GitHub allows up to four social media links.")
    for url in urls:
        if not url.startswith(("https://", "http://")):
            raise ApiError(f"{url} is not a web address.")
    current = [a["url"] for a in socialAccounts(api)]
    remove = [u for u in current if u not in urls]
    add = [u for u in urls if u not in current]
    if remove:
        api.request("DELETE", "/user/social_accounts", body={"account_urls": remove})
    if add:
        api.request("POST", "/user/social_accounts", body={"account_urls": add})


_PROFILE_QUERY = """
query($login: String!) {
  user(login: $login) {
    status { message emoji indicatesLimitedAvailability expiresAt }
    pinnedItems(first: 6, types: REPOSITORY) { nodes { ... on Repository { nameWithOwner description url } } }
    contributionsCollection { contributionCalendar { totalContributions
      weeks { contributionDays { date contributionCount } } } }
  }
}"""


def profileExtras(api, login):
    """Status, pinned repositories and the contribution calendar (GraphQL)."""
    data = api.graphql(_PROFILE_QUERY, {"login": login})
    user = data.get("user") or {}
    calendar = ((user.get("contributionsCollection") or {}).get("contributionCalendar") or {})
    return {
        "status": user.get("status") or {},
        "pinned": [n for n in (user.get("pinnedItems") or {}).get("nodes", []) if n],
        "calendar": calendar,
    }


def setStatus(api, message, emoji="", busy=False, expiresAt=None):
    """Set or clear (empty message and emoji) your status."""
    mutation = """mutation($input: ChangeUserStatusInput!) { changeUserStatus(input: $input) { status { message } } }"""
    payload = {"message": message, "emoji": emoji or None, "limitedAvailability": bool(busy)}
    if expiresAt:
        payload["expiresAt"] = expiresAt
    api.graphql(mutation, {"input": payload})


def contributionText(calendar):
    """The contribution graph as readable lines: totals, streaks, months, then one line per week."""
    days = [d for week in calendar.get("weeks", []) for d in week.get("contributionDays", [])]
    if not days:
        return "No contribution data."
    total = calendar.get("totalContributions", sum(d["contributionCount"] for d in days))
    active = [d for d in days if d["contributionCount"]]
    busiest = max(days, key=lambda d: d["contributionCount"])
    longest = current = run = 0
    for d in days:
        run = run + 1 if d["contributionCount"] else 0
        longest = max(longest, run)
    # Today may still be empty without breaking the streak.
    recent = days[:-1] if not days[-1]["contributionCount"] else days
    for d in reversed(recent):
        if not d["contributionCount"]:
            break
        current += 1
    months = {}
    for d in days:
        months[d["date"][:7]] = months.get(d["date"][:7], 0) + d["contributionCount"]
    lines = [f"{total} contributions in the last year, on {len(active)} days.",
             f"Busiest day: {busiest['date']} with {busiest['contributionCount']}.",
             f"Longest streak: {longest} days. Current streak: {current} days.", "", "By month:"]
    lines += [f"  {month}: {count}" for month, count in months.items()]
    lines += ["", "By week (week starting, total, days):"]
    for week in calendar.get("weeks", []):
        wdays = week.get("contributionDays", [])
        if wdays:
            counts = " ".join(str(d["contributionCount"]) for d in wdays)
            lines.append(f"  {wdays[0]['date']}: {sum(d['contributionCount'] for d in wdays)} ({counts})")
    return "\n".join(lines)


def describeUser(user, extras=None, social=None):
    lines = [f"{user.get('login', '')}" + (f" ({user['name']})" if user.get("name") else "")]
    kind = user.get("type", "User")
    if kind == "Organization":
        lines.append("Organization")
    for key, label in (("bio", "Bio"), ("description", "Description"), ("company", "Company"),
                       ("location", "Location"), ("blog", "Website"), ("twitter_username", "X (Twitter)")):
        if user.get(key):
            lines.append(f"{label}: {user[key]}")
    lines.append(f"Email: {user.get('email') or 'not public'}")
    if user.get("hireable"):
        lines.append("Available for hire")
    lines.append(f"Public repositories: {user.get('public_repos', 0)}, gists: {user.get('public_gists', 0)}")
    if "total_private_repos" in user:
        lines.append(f"Private repositories: {user.get('total_private_repos', 0)}")
    lines.append(f"Followers: {user.get('followers', 0)}, following: {user.get('following', 0)}")
    if extras:
        status = extras.get("status") or {}
        statusText = " ".join(x for x in (status.get("emoji"), status.get("message")) if x)
        if status.get("indicatesLimitedAvailability"):
            statusText += " (busy)"
        lines.append(f"Status: {statusText or 'none'}")
        lines.append(f"Pinned repositories: {len(extras.get('pinned') or [])}")
        lines.append(f"Contributions in the last year: {(extras.get('calendar') or {}).get('totalContributions', 0)}")
    if social is not None:
        lines.append(f"Social media links: {len(social)}")
    lines.append(f"Joined: {(user.get('created_at') or '')[:10]}")
    lines.append(f"Profile: {user.get('html_url', '')}")
    return "\n".join(lines)


# ----- people lists -----

def followers(api, login=None):
    return api.getAll(f"{_user(login)}/followers" if login else "/user/followers")


def following(api, login=None):
    return api.getAll(f"{_user(login)}/following" if login else "/user/following")


def starred(api, login=None):
    return api.getAll(f"{_user(login)}/starred" if login else "/user/starred")


def userRepositories(api, login):
    return api.getAll(f"{_user(login)}/repos", params={"sort": "updated"})


def organizations(api, login=None):
    return api.getAll(f"{_user(login)}/orgs" if login else "/user/orgs")


def isFollowing(api, login):
    return api.check(f"/user/following/{quote(checkLogin(login), safe='')}")


def setFollowing(api, login, follow):
    api.request("PUT" if follow else "DELETE", f"/user/following/{quote(checkLogin(login), safe='')}")


# ----- my work -----

def myWork(api, login, kind):
    """kind: assigned, review, pulls, issues, mentions, done."""
    queries = {
        "assigned": f"is:open assignee:{login}",
        "review": f"is:open is:pr review-requested:{login}",
        "pulls": f"is:open is:pr author:{login}",
        "issues": f"is:open is:issue author:{login}",
        "mentions": f"is:open mentions:{login}",
        "done": f"is:closed involves:{login}",
    }
    data, _ = api.request("GET", "/search/issues", params={"q": queries[kind] + " archived:false",
                                                         "sort": "updated", "order": "desc", "per_page": 50})
    return (data or {}).get("items", [])


def repoOfIssue(item):
    """(owner, repo) of a search result issue or pull request."""
    url = item.get("repository_url", "")
    parts = url.rstrip("/").split("/")
    return (parts[-2], parts[-1]) if len(parts) >= 2 else ("", "")


# ----- search people, issues and code -----

USER_SORTS = ("", "followers", "repositories", "joined")
ISSUE_SORTS = ("updated", "", "comments", "reactions", "created")


def searchUsers(api, query, sort="", page=1):
    params = {"q": query, "per_page": 30, "page": page}
    if sort:
        params.update(sort=sort, order="desc")
    data, _ = api.request("GET", "/search/users", params=params)
    return (data or {}).get("items", []), int((data or {}).get("total_count", 0))


def searchAllIssues(api, query, sort="updated", page=1):
    params = {"q": query, "per_page": 30, "page": page}
    if sort:
        params.update(sort=sort, order="desc")
    data, _ = api.request("GET", "/search/issues", params=params)
    return (data or {}).get("items", []), int((data or {}).get("total_count", 0))


def searchCode(api, query, page=1):
    data, _ = api.request("GET", "/search/code", params={"q": query, "per_page": 30, "page": page})
    return (data or {}).get("items", []), int((data or {}).get("total_count", 0))


# ----- account settings -----

def emails(api):
    return api.getAll("/user/emails")


def addEmail(api, address):
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address.strip()):
        raise ApiError("This is not an email address.")
    api.request("POST", "/user/emails", body={"emails": [address.strip()]})


def deleteEmail(api, address):
    api.request("DELETE", "/user/emails", body={"emails": [address]})


def setEmailVisibility(api, public):
    """Returns True when changed, False when it already was so (GitHub answers 422 "Email visibility is unchanged",
    which is not a failure)."""
    try:
        api.request("PATCH", "/user/email/visibility", body={"visibility": "public" if public else "private"})
    except ApiError as error:
        if error.status == 422 and "unchanged" in str(error).lower():
            return False
        raise
    return True


KEY_KINDS = {"ssh": "/user/keys", "signing": "/user/ssh_signing_keys", "gpg": "/user/gpg_keys"}


def listKeys(api, kind):
    return api.getAll(KEY_KINDS[kind])


def addKey(api, kind, title, key):
    key = key.strip()
    if not key:
        raise ApiError("Paste the key first.")
    if kind == "gpg":
        if "BEGIN PGP PUBLIC KEY BLOCK" not in key:
            raise ApiError("Paste the whole public GPG key block.")
        body = {"armored_public_key": key, "name": title.strip() or None}
    else:
        if not re.match(r"(ssh-|ecdsa-|sk-)", key):
            raise ApiError("This does not look like a public SSH key. It starts with ssh-, ecdsa- or sk-.")
        body = {"title": title.strip() or "NVDA", "key": key}
    api.request("POST", KEY_KINDS[kind], body=body)


def deleteKey(api, kind, keyId):
    api.request("DELETE", f"{KEY_KINDS[kind]}/{int(keyId)}")


def describeKey(kind, key):
    if kind == "gpg":
        emailsText = ", ".join(e.get("email", "") for e in key.get("emails") or [])
        return f"{key.get('name') or key.get('key_id', '')} {emailsText} (added {(key.get('created_at') or '')[:10]})"
    text = key.get("key", "")
    return f"{key.get('title', '')}: {text[:20]}...{text[-12:]} (added {(key.get('created_at') or '')[:10]})"


def orgMemberships(api):
    return api.getAll("/user/memberships/orgs")


def acceptOrgInvitation(api, org):
    api.request("PATCH", f"/user/memberships/orgs/{quote(org, safe='')}", body={"state": "active"})


def setMembershipPublic(api, org, login, public):
    api.request("PUT" if public else "DELETE", f"/orgs/{quote(org, safe='')}/public_members/{quote(login, safe='')}")


def repoInvitations(api):
    return api.getAll("/user/repository_invitations")


def answerRepoInvitation(api, invitationId, accept):
    api.request("PATCH" if accept else "DELETE", f"/user/repository_invitations/{int(invitationId)}")


def blockedUsers(api):
    return api.getAll("/user/blocks")


def setBlocked(api, login, blocked):
    api.request("PUT" if blocked else "DELETE", f"/user/blocks/{quote(checkLogin(login), safe='')}")


def interactionLimit(api):
    data, _ = api.request("GET", "/user/interaction-limits")
    return data or {}


def setInteractionLimit(api, limit, expiry):
    if limit not in INTERACTION_LIMITS or expiry not in INTERACTION_EXPIRY:
        raise ApiError("Choose a limit and how long it lasts.")
    api.request("PUT", "/user/interaction-limits", body={"limit": limit, "expiry": expiry})


def removeInteractionLimit(api):
    api.request("DELETE", "/user/interaction-limits")


def watchedRepositories(api):
    return api.getAll("/user/subscriptions")


def unwatch(api, fullName):
    owner, repo = fullName.split("/", 1)
    api.request("DELETE", f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/subscription")


SETTINGS_PAGES = (
    ("Password and authentication", "https://github.com/settings/security"),
    ("Sessions", "https://github.com/settings/sessions"),
    ("Notifications", "https://github.com/settings/notifications"),
    ("Billing and plans", "https://github.com/settings/billing"),
    ("Appearance", "https://github.com/settings/appearance"),
    ("Accessibility", "https://github.com/settings/accessibility"),
    ("Codespaces", "https://github.com/settings/codespaces"),
    ("Personal access tokens", "https://github.com/settings/tokens"),
    ("Developer settings (OAuth apps)", "https://github.com/settings/developers"),
    ("Applications", "https://github.com/settings/applications"),
    ("Security log", "https://github.com/settings/security-log"),
    ("Account (username, delete account)", "https://github.com/settings/admin"),
)
