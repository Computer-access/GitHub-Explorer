# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Repository management through the GitHub API: details, README, branches, create, settings, delete.

No NVDA or wx imports.
"""

import base64
import re
from urllib.parse import quote

from .githubApi import ApiError

REPO_NAME_PATTERN = r"[A-Za-z0-9._-]{1,100}"
SETTINGS_FIELDS = ("name", "description", "homepage", "private", "default_branch",
                   "has_issues", "has_wiki", "has_projects", "archived")


def _repo(owner, repo):
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


def getRepository(api, owner, repo):
    data, _ = api.request("GET", _repo(owner, repo))
    return data


def getReadme(api, owner, repo):
    """Return (fileName, text) of the README, or (None, '') when the repository has none."""
    try:
        data, _ = api.request("GET", f"{_repo(owner, repo)}/readme")
    except ApiError as error:
        if error.status == 404:
            return None, ""
        raise
    raw = base64.b64decode((data or {}).get("content", "") or b"")
    return data.get("name", "README"), raw.decode("utf-8", errors="replace")


def listRemoteBranches(api, owner, repo, limit=500):
    return [b["name"] for b in api.getAll(f"{_repo(owner, repo)}/branches", limit=limit) if b.get("name")]


def checkRepoName(name):
    name = (name or "").strip()
    if not re.fullmatch(REPO_NAME_PATTERN, name) or name in (".", ".."):
        raise ApiError("A repository name can use letters, digits, dot, dash and underscore only.")
    return name


def createRepository(api, name, description="", private=True, autoInit=True, org="",
                     gitignore="", licenseKey=""):
    payload = {"name": checkRepoName(name), "description": description, "private": bool(private),
               "auto_init": bool(autoInit)}
    if gitignore.strip():
        payload["gitignore_template"] = gitignore.strip()
    if licenseKey.strip():
        payload["license_template"] = licenseKey.strip().lower()
    path = f"/orgs/{quote(org, safe='')}/repos" if org else "/user/repos"
    data, _ = api.request("POST", path, body=payload)
    return data


def updateRepositorySettings(api, owner, repo, **fields):
    payload = {key: value for key, value in fields.items() if key in SETTINGS_FIELDS}
    if "name" in payload:
        payload["name"] = checkRepoName(payload["name"])
    if not payload:
        raise ApiError("Nothing to change.")
    data, _ = api.request("PATCH", _repo(owner, repo), body=payload)
    return data


def setTopics(api, owner, repo, topics):
    names = [t.strip().lower() for t in topics if t.strip()]
    for name in names:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", name):
            raise ApiError(f"The topic {name} is not valid. Use lowercase letters, digits and dashes.")
    data, _ = api.request("PUT", f"{_repo(owner, repo)}/topics", body={"names": names})
    return (data or {}).get("names", names)


def deleteRepository(api, owner, repo, typedName):
    """Delete a repository on GitHub. typedName must be exactly owner/repo, as a safety check."""
    if typedName.strip() != f"{owner}/{repo}":
        raise ApiError("The typed name does not match. Nothing was deleted.")
    try:
        api.request("DELETE", _repo(owner, repo))
    except ApiError as error:
        if error.status == 403:
            raise ApiError("GitHub refused to delete the repository. You must be its owner or admin, and the "
                           "sign-in must allow deleting. Sign out and sign in again to give that permission.",
                           403) from None
        raise


def readmeInfo(api, owner, repo):
    """(path, sha, text) of the README, or (None, None, '') when there is none."""
    try:
        data, _ = api.request("GET", f"{_repo(owner, repo)}/readme")
    except ApiError as error:
        if error.status == 404:
            return None, None, ""
        raise
    raw = base64.b64decode((data or {}).get("content", "") or b"")
    return data.get("path", "README.md"), data.get("sha"), raw.decode("utf-8", errors="replace")


def isStarred(api, owner, repo):
    return api.check(f"/user/starred/{quote(owner, safe='')}/{quote(repo, safe='')}")


def setStarred(api, owner, repo, star):
    api.request("PUT" if star else "DELETE", f"/user/starred/{quote(owner, safe='')}/{quote(repo, safe='')}")


def fork(api, owner, repo, org=""):
    data, _ = api.request("POST", f"{_repo(owner, repo)}/forks", body={"organization": org} if org else {})
    return data


def parseRepoText(text):
    """owner/repo from text such as owner/repo or https://github.com/owner/repo/... Returns (owner, repo) or None."""
    text = (text or "").strip()
    match = re.match(r"^(?:https?://(?:www\.)?github\.com/)?([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?(?:[/?#].*)?$",
                     text)
    return (match.group(1), match.group(2)) if match else None


def listMyOrganizations(api):
    try:
        return [o["login"] for o in api.getAll("/user/orgs") if o.get("login")]
    except ApiError:
        return []
