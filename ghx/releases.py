# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Release management through the GitHub API. No NVDA or wx imports."""

from urllib.parse import quote

from .fileops import formatSize  # noqa: F401  (used by the release views)


def _repoPath(owner, repo):
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


FILTERS = ("all", "published", "draft", "prerelease")


def listReleases(api, owner, repo, limit=1000, kind="all"):
    """All releases (paged by the API). kind: all, published, draft or prerelease."""
    items = api.getAll(f"{_repoPath(owner, repo)}/releases", limit=limit)
    if kind == "published":
        return [r for r in items if not r.get("draft") and not r.get("prerelease")]
    if kind == "draft":
        return [r for r in items if r.get("draft")]
    if kind == "prerelease":
        return [r for r in items if r.get("prerelease")]
    return items


def listRepoTags(api, owner, repo, limit=300):
    """Tag names on GitHub, newest first as GitHub returns them."""
    return [t["name"] for t in api.getAll(f"{_repoPath(owner, repo)}/tags", limit=limit) if t.get("name")]


def generateNotes(api, owner, repo, tag, target="", previousTag=""):
    """Ask GitHub to write release notes from merged pull requests. Returns (name, body)."""
    if not tag.strip():
        raise ValueError("tag")
    payload = {"tag_name": tag.strip()}
    if target.strip():
        payload["target_commitish"] = target.strip()
    if previousTag.strip():
        payload["previous_tag_name"] = previousTag.strip()
    data, _ = api.request("POST", f"{_repoPath(owner, repo)}/releases/generate-notes", body=payload)
    data = data or {}
    return data.get("name", ""), data.get("body", "")


def getRelease(api, owner, repo, releaseId):
    data, _ = api.request("GET", f"{_repoPath(owner, repo)}/releases/{int(releaseId)}")
    return data


def createRelease(api, owner, repo, tag, name="", body="", draft=False,
                  prerelease=False, target=""):
    payload = {
        "tag_name": tag,
        "name": name or tag,
        "body": body,
        "draft": bool(draft),
        "prerelease": bool(prerelease),
    }
    if target:
        payload["target_commitish"] = target
    data, _ = api.request("POST", f"{_repoPath(owner, repo)}/releases", body=payload)
    return data


def updateRelease(api, owner, repo, releaseId, **fields):
    allowed = {"tag_name", "name", "body", "draft", "prerelease", "target_commitish"}
    payload = {key: value for key, value in fields.items() if key in allowed}
    data, _ = api.request("PATCH", f"{_repoPath(owner, repo)}/releases/{int(releaseId)}", body=payload)
    return data


def deleteRelease(api, owner, repo, releaseId):
    api.request("DELETE", f"{_repoPath(owner, repo)}/releases/{int(releaseId)}")


def listAssets(api, owner, repo, releaseId):
    # all files, not only the first 30 (2.9.0)
    return api.getAll(f"{_repoPath(owner, repo)}/releases/{int(releaseId)}/assets")


def describeRelease(release):
    """A one-line description for a list box."""
    name = release.get("name") or release.get("tag_name") or "(no name)"
    tags = []
    if release.get("draft"):
        tags.append("draft")
    if release.get("prerelease"):
        tags.append("pre-release")
    if release.get("tag_name"):
        tags.append(f"tag {release['tag_name']}")
    published = (release.get("published_at") or "")[:10]
    if published:
        tags.append(published)
    suffix = f" ({', '.join(tags)})" if tags else ""
    return f"{name}{suffix}"
