# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Gists: list, read every file, create, edit and delete. No NVDA or wx imports."""

from urllib.parse import quote

from .githubApi import ApiError, downloadPlain


def listGists(api, limit=300):
    return api.getAll("/gists", limit=limit)


def getGist(api, gistId):
    """The gist with every file's full text (large files are fetched from their raw address)."""
    data, _ = api.request("GET", f"/gists/{quote(gistId, safe='')}")
    for info in (data.get("files") or {}).values():
        if info.get("truncated") and info.get("raw_url"):
            info["content"] = downloadPlain(info["raw_url"], maxBytes=5_000_000).decode("utf-8", errors="replace")
    return data


def describeGist(gist):
    files = list((gist.get("files") or {}).keys())
    name = gist.get("description") or (files[0] if files else gist.get("id", ""))
    visibility = "public" if gist.get("public") else "secret"
    return f"{name} ({visibility}, {len(files)} file(s), {(gist.get('updated_at') or '')[:10]})"


def gistText(gist):
    parts = [gist.get("description") or "", gist.get("html_url", ""), ""]
    for name, info in (gist.get("files") or {}).items():
        parts.append(f"===== {name} =====")
        parts.append(info.get("content") or "")
        parts.append("")
    return "\n".join(parts)


def createGist(api, fileName, content, description="", public=False):
    if not fileName.strip() or "/" in fileName or "\\" in fileName:
        raise ApiError("Type a file name without folders, for example notes.md.")
    if not content.strip():
        raise ApiError("The gist cannot be empty.")
    data, _ = api.request("POST", "/gists", body={"description": description, "public": bool(public),
                                                  "files": {fileName.strip(): {"content": content}}})
    return data


def updateGist(api, gistId, description=None, fileName=None, content=None, newFileName=None):
    body = {}
    if description is not None:
        body["description"] = description
    if fileName:
        change = {}
        if content is not None:
            if not content.strip():
                raise ApiError("The gist cannot be empty.")
            change["content"] = content
        if newFileName and newFileName != fileName:
            change["filename"] = newFileName
        if change:
            body["files"] = {fileName: change}
    data, _ = api.request("PATCH", f"/gists/{quote(gistId, safe='')}", body=body)
    return data


def deleteGist(api, gistId):
    api.request("DELETE", f"/gists/{quote(gistId, safe='')}")
