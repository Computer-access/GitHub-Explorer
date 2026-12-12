# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Issues, pull requests, notifications, repository search and file transfer via the GitHub API."""

import base64
import json
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

from .githubApi import API_VERSION, TIMEOUT_SECONDS, USER_AGENT, ApiError, _errorMessage

UPLOAD_BASE = "https://uploads.github.com"
MAX_CONTENT_UPLOAD_BYTES = 50_000_000


def _repo(owner, repo):
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


def htmlUrlFromApi(apiUrl, fallback=""):
    """Turn an API address such as .../repos/o/r/issues/5 into the page address on github.com."""
    if not apiUrl or "/repos/" not in apiUrl:
        return fallback
    tail = apiUrl.split("/repos/", 1)[1]
    tail = tail.replace("/pulls/", "/pull/").replace("/commits/", "/commit/")
    if "/releases/" in tail:
        return fallback or ("https://github.com/" + tail.split("/releases/", 1)[0] + "/releases")
    return "https://github.com/" + tail


# ----- issues -----

def listIssues(api, owner, repo, state="open", labels="", assignee="", limit=500):
    """Issues only. The issues endpoint also returns pull requests; those are filtered out."""
    params = {"state": state}
    if labels:
        params["labels"] = labels
    if assignee:
        params["assignee"] = assignee
    items = api.getAll(f"{_repo(owner, repo)}/issues", params=params, limit=limit)
    return [item for item in items if "pull_request" not in item]


def searchIssues(api, owner, repo, text, state="open", kind="issue", limit=100):
    """Search issues or pull requests of one repository by words."""
    parts = [f"repo:{owner}/{repo}", f"is:{'pr' if kind == 'pr' else 'issue'}"]
    if state in ("open", "closed"):
        parts.append(f"is:{state}")
    if text.strip():
        parts.append(text.strip())
    data, _ = api.request("GET", "/search/issues", params={"q": " ".join(parts), "per_page": min(limit, 100)})
    return (data or {}).get("items", [])


def getIssue(api, owner, repo, number):
    data, _ = api.request("GET", f"{_repo(owner, repo)}/issues/{int(number)}")
    return data


def createIssue(api, owner, repo, title, body="", labels=None, assignees=None):
    if not title.strip():
        raise ApiError("The title cannot be empty.")
    payload = {"title": title, "body": body}
    if labels:
        payload["labels"] = list(labels)
    if assignees:
        payload["assignees"] = list(assignees)
    data, _ = api.request("POST", f"{_repo(owner, repo)}/issues", body=payload)
    return data


def updateIssue(api, owner, repo, number, **fields):
    allowed = {"title", "body", "state", "labels", "assignees"}
    payload = {key: value for key, value in fields.items() if key in allowed}
    data, _ = api.request("PATCH", f"{_repo(owner, repo)}/issues/{int(number)}", body=payload)
    return data


def listLabels(api, owner, repo):
    return [item["name"] for item in api.getAll(f"{_repo(owner, repo)}/labels") if item.get("name")]


def listAssignees(api, owner, repo):
    return [item["login"] for item in api.getAll(f"{_repo(owner, repo)}/assignees") if item.get("login")]


def listComments(api, owner, repo, number):
    return api.getAll(f"{_repo(owner, repo)}/issues/{int(number)}/comments")


def addComment(api, owner, repo, number, text):
    if not text.strip():
        raise ApiError("The comment cannot be empty.")
    data, _ = api.request("POST", f"{_repo(owner, repo)}/issues/{int(number)}/comments", body={"body": text})
    return data


def editComment(api, owner, repo, commentId, text):
    if not text.strip():
        raise ApiError("The comment cannot be empty.")
    data, _ = api.request("PATCH", f"{_repo(owner, repo)}/issues/comments/{int(commentId)}", body={"body": text})
    return data


def deleteComment(api, owner, repo, commentId):
    api.request("DELETE", f"{_repo(owner, repo)}/issues/comments/{int(commentId)}")


CLOSE_REASONS = ("completed", "not_planned")


def setIssueState(api, owner, repo, number, state, reason=""):
    """Open or close an issue. reason for closing: completed or not_planned."""
    if state not in ("open", "closed"):
        raise ApiError("Invalid state.")
    body = {"state": state}
    if state == "closed" and reason in CLOSE_REASONS:
        body["state_reason"] = reason
    elif state == "open":
        body["state_reason"] = "reopened"
    data, _ = api.request("PATCH", f"{_repo(owner, repo)}/issues/{int(number)}", body=body)
    return data


LOCK_REASONS = ("", "off-topic", "too heated", "resolved", "spam")


def setLocked(api, owner, repo, number, locked, reason=""):
    path = f"{_repo(owner, repo)}/issues/{int(number)}/lock"
    if locked:
        api.request("PUT", path, body={"lock_reason": reason} if reason in LOCK_REASONS[1:] else {})
    else:
        api.request("DELETE", path)


# ----- reviews -----

REVIEW_EVENTS = ("COMMENT", "APPROVE", "REQUEST_CHANGES")


def submitReview(api, owner, repo, number, event, body=""):
    if event not in REVIEW_EVENTS:
        raise ApiError("Choose comment, approve or request changes.")
    if event != "APPROVE" and not body.strip():
        raise ApiError("Write what you want to say in the review.")
    data, _ = api.request("POST", f"{_repo(owner, repo)}/pulls/{int(number)}/reviews",
                          body={"event": event, "body": body})
    return data


def reviewComments(api, owner, repo, number):
    """Comments on lines of code in a pull request."""
    return api.getAll(f"{_repo(owner, repo)}/pulls/{int(number)}/comments")


def reviewCommentsText(comments):
    if not comments:
        return "No code comments."
    lines = []
    for c in comments:
        where = f"{c.get('path', '')} line {c.get('line') or c.get('original_line') or ''}"
        lines.append(f"{(c.get('user') or {}).get('login', '')} on {where}, {(c.get('created_at') or '')[:10]}:")
        if c.get("diff_hunk"):
            lines.append(c["diff_hunk"].splitlines()[-1])
        lines.append(c.get("body") or "")
        lines.append("")
    return "\n".join(lines)


# ----- issue templates -----

def issueTemplates(api, owner, repo):
    """Templates of a repository, like GitHub's New issue page.

    Returns (templates, blankAllowed, contactLinks). Each template: dict kind (markdown or form),
    name, about, title, labels, assignees, body (markdown text) or form (list of form items).
    """
    from . import miniyaml
    base = f"{_repo(owner, repo)}/contents/.github/ISSUE_TEMPLATE"
    try:
        entries, _ = api.request("GET", base)
    except ApiError as error:
        if error.status == 404:
            return [], True, []
        raise
    templates, blank, links = [], True, []
    for entry in entries or []:
        name = entry.get("name", "")
        if entry.get("type") != "file":
            continue
        try:
            raw = api.requestBytes(f"{base}/{quote(name, safe='')}").decode("utf-8", errors="replace")
        except ApiError:
            continue
        lower = name.lower()
        if lower in ("config.yml", "config.yaml"):
            config = miniyaml.load(raw) or {}
            blank = config.get("blank_issues_enabled", True) is not False
            links = [l for l in config.get("contact_links") or [] if isinstance(l, dict) and l.get("url")]
        elif lower.endswith((".yml", ".yaml")):
            form = miniyaml.load(raw) or {}
            if isinstance(form, dict) and form.get("body"):
                templates.append({"kind": "form", "name": form.get("name", name), "about": form.get("description", ""),
                                  "title": form.get("title", ""), "labels": _asList(form.get("labels")),
                                  "assignees": _asList(form.get("assignees")), "form": form["body"]})
        elif lower.endswith(".md"):
            meta, body = _frontMatter(raw)
            templates.append({"kind": "markdown", "name": meta.get("name", name), "about": meta.get("about", ""),
                              "title": meta.get("title", ""), "labels": _asList(meta.get("labels")),
                              "assignees": _asList(meta.get("assignees")), "body": body})
    return templates, blank, links


def _asList(value):
    if not value:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(v) for v in value]


def _frontMatter(text):
    from . import miniyaml
    text = text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end > 0:
            meta = miniyaml.load(text[4:end]) or {}
            return (meta if isinstance(meta, dict) else {}), text[end + 4:].lstrip("\n")
    return {}, text


def formBody(form, answers):
    """The issue text that GitHub makes from an issue form: ### Label, then the answer."""
    parts = []
    for item in form:
        kind = item.get("type")
        if kind == "markdown":
            continue
        attrs = item.get("attributes") or {}
        key = item.get("id") or attrs.get("label", "")
        value = answers.get(key)
        if kind == "checkboxes":
            options = [o.get("label", "") if isinstance(o, dict) else str(o) for o in attrs.get("options") or []]
            chosen = value or []
            text = "\n".join(f"- [{'X' if o in chosen else ' '}] {o}" for o in options)
        elif isinstance(value, list):
            text = ", ".join(value)
        else:
            text = (value or "").strip()
            if text and attrs.get("render"):
                text = f"```{attrs['render']}\n{text}\n```"
        parts.append(f"### {attrs.get('label', key)}\n\n{text or '_No response_'}")
    return "\n\n".join(parts)


def missingAnswers(form, answers):
    """Labels of required form questions that have no answer."""
    missing = []
    for item in form:
        if item.get("type") == "markdown":
            continue
        attrs = item.get("attributes") or {}
        key = item.get("id") or attrs.get("label", "")
        if (item.get("validations") or {}).get("required") and not answers.get(key):
            missing.append(attrs.get("label", key))
        if item.get("type") == "checkboxes":
            for option in attrs.get("options") or []:
                if isinstance(option, dict) and option.get("required") and option.get("label") not in (answers.get(key) or []):
                    missing.append(option.get("label"))
    return missing


# ----- pull requests -----

def listPulls(api, owner, repo, state="open", limit=500):
    return api.getAll(f"{_repo(owner, repo)}/pulls", params={"state": state}, limit=limit)


def getPull(api, owner, repo, number):
    data, _ = api.request("GET", f"{_repo(owner, repo)}/pulls/{int(number)}")
    return data


def pullFiles(api, owner, repo, number):
    return api.getAll(f"{_repo(owner, repo)}/pulls/{int(number)}/files")


def pullReviews(api, owner, repo, number):
    return api.getAll(f"{_repo(owner, repo)}/pulls/{int(number)}/reviews")


def checkRuns(api, owner, repo, sha):
    """Check runs (GitHub Actions and other checks) and the older commit statuses for a commit."""
    data, _ = api.request("GET", f"{_repo(owner, repo)}/commits/{quote(sha, safe='')}/check-runs",
                          params={"per_page": 100})
    runs = [{"name": r.get("name", ""), "status": r.get("status", ""),
             "conclusion": r.get("conclusion") or "", "url": r.get("html_url", "")}
            for r in (data or {}).get("check_runs", [])]
    status, _ = api.request("GET", f"{_repo(owner, repo)}/commits/{quote(sha, safe='')}/status")
    for s in (status or {}).get("statuses", []):
        runs.append({"name": s.get("context", ""), "status": "completed",
                     "conclusion": s.get("state", ""), "url": s.get("target_url") or ""})
    return runs


def createPull(api, owner, repo, title, head, base, body="", draft=False):
    if not (title.strip() and head.strip() and base.strip()):
        raise ApiError("Title, source branch and target branch are required.")
    payload = {"title": title, "head": head, "base": base, "body": body}
    if draft:
        payload["draft"] = True
    data, _ = api.request("POST", f"{_repo(owner, repo)}/pulls", body=payload)
    return data


def setPullState(api, owner, repo, number, state):
    if state not in ("open", "closed"):
        raise ApiError("Invalid state.")
    data, _ = api.request("PATCH", f"{_repo(owner, repo)}/pulls/{int(number)}", body={"state": state})
    return data


def mergeability(api, owner, repo, number):
    """Return (canMerge, reason). canMerge is None while GitHub is still checking.

    reason is one of: merged, closed, draft, checking, conflicts, blocked, unstable, clean.
    The window turns the reason into a translated message.
    """
    pull = getPull(api, owner, repo, number)
    if pull.get("merged"):
        return False, "merged"
    if pull.get("state") != "open":
        return False, "closed"
    if pull.get("draft"):
        return False, "draft"
    mergeable = pull.get("mergeable")
    state = pull.get("mergeable_state", "")
    if mergeable is None:
        return None, "checking"
    if not mergeable or state == "dirty":
        return False, "conflicts"
    if state == "blocked":
        return False, "blocked"
    if state in ("unstable", "behind"):
        return True, "unstable"
    return True, "clean"


def mergePull(api, owner, repo, number, method="merge"):
    if method not in ("merge", "squash", "rebase"):
        raise ApiError("Invalid merge method.")
    data, _ = api.request("PUT", f"{_repo(owner, repo)}/pulls/{int(number)}/merge", body={"merge_method": method})
    return data


# ----- notifications -----

def listNotifications(api, includeRead=False, limit=50):
    params = {"all": "true" if includeRead else "false"}
    return api.getAll("/notifications", params=params, limit=limit)


def listRepoNotifications(api, owner, repo, includeRead=False, limit=100):
    """The notifications of one repository (unread ones unless includeRead)."""
    params = {"all": "true" if includeRead else "false"}
    return api.getAll(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/notifications", params=params,
                      limit=limit)


def markRepoNotificationsRead(api, owner, repo):
    api.request("PUT", f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/notifications", body={"read": True})


def markNotificationRead(api, threadId):
    api.request("PATCH", f"/notifications/threads/{quote(str(threadId), safe='')}")


def markAllNotificationsRead(api):
    api.request("PUT", "/notifications", body={"read": True})


def markNotificationDone(api, threadId):
    api.request("DELETE", f"/notifications/threads/{quote(str(threadId), safe='')}")


def muteNotification(api, threadId):
    """Stop notifications for this thread."""
    api.request("PUT", f"/notifications/threads/{quote(str(threadId), safe='')}/subscription", body={"ignored": True})


def subjectTarget(notification):
    """(owner, repo, kind, number) for an issue or pull request notification, else None."""
    url = ((notification.get("subject") or {}).get("url") or "")
    import re
    match = re.search(r"/repos/([^/]+)/([^/]+)/(issues|pulls)/(\d+)$", url)
    if not match:
        return None
    return match.group(1), match.group(2), "pull" if match.group(3) == "pulls" else "issue", int(match.group(4))


# ----- search and repositories -----

SEARCH_SORTS = ("", "stars", "forks", "updated")


def searchRepositoriesPage(api, query, language="", sort="", order="desc", page=1, perPage=30):
    """One page of repository search. Returns (items, totalCount)."""
    if not query.strip():
        raise ApiError("Type a search word first.")
    q = query.strip()
    if language.strip():
        q += f" language:{language.strip()}"
    params = {"q": q, "per_page": min(perPage, 100), "page": max(1, int(page))}
    if sort in SEARCH_SORTS[1:]:
        params["sort"] = sort
        params["order"] = "asc" if order == "asc" else "desc"
    data, _ = api.request("GET", "/search/repositories", params=params)
    data = data or {}
    return data.get("items", []), int(data.get("total_count", 0))


def searchRepositories(api, query, limit=30):
    return searchRepositoriesPage(api, query, perPage=limit)[0]


def listMyRepositories(api, limit=300):
    return api.getAll("/user/repos", params={"sort": "updated", "affiliation": "owner,collaborator,organization_member"},
                      limit=limit)


# ----- file transfer -----

class _ProgressReader:
    """File object for uploads that reports progress as it is read."""

    def __init__(self, path, progress=None):
        self._stream = open(path, "rb")
        self.total = Path(path).stat().st_size
        self._sent = 0
        self._progress = progress
        self._lastStep = -1

    def read(self, size=-1):
        chunk = self._stream.read(65536 if size is None or size < 0 else size)
        self._sent += len(chunk)
        _report(self._progress, self._sent, self.total, self)
        return chunk

    def close(self):
        self._stream.close()


def _report(progress, done, total, holder):
    """Call progress(done, total) at most once per 10 percent."""
    if not progress or not total:
        return
    step = int(done * 10 / total)
    if step != holder._lastStep:
        holder._lastStep = step
        progress(done, total)


class _Steps:
    _lastStep = -1


def downloadAsset(api, owner, repo, assetId, destination, opener=None, progress=None):
    """Download one release asset through the API (works for private repositories)."""
    url = f"{api._base}{_repo(owner, repo)}/releases/assets/{int(assetId)}"
    req = urllib.request.Request(url, headers={
        "Accept": "application/octet-stream",
        "Authorization": f"Bearer {api._token}",
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": USER_AGENT,
    })
    target = Path(destination)
    partial = target.with_name(target.name + ".part")
    steps = _Steps()
    try:
        with (opener or api._opener).open(req, timeout=TIMEOUT_SECONDS) as response, partial.open("wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                _report(progress, done, total, steps)
        partial.replace(target)
    except urllib.error.HTTPError as error:
        partial.unlink(missing_ok=True)
        raise ApiError(_errorMessage(error.code, error.read()), error.code) from None
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise ApiError("The file could not be downloaded.") from error
    return str(target)


def uploadAsset(api, owner, repo, releaseId, filePath, opener=None, progress=None):
    """Attach a local file to a release. The file is streamed, so large files do not fill memory."""
    source = Path(filePath)
    if not source.is_file():
        raise ApiError("The file to upload was not found.")
    reader = _ProgressReader(source, progress)
    # The real service uses uploads.github.com; a custom API base (tests) is used as-is.
    uploadBase = UPLOAD_BASE if api._base == "https://api.github.com" else api._base
    url = (f"{uploadBase}{_repo(owner, repo)}/releases/{int(releaseId)}/assets"
           f"?name={quote(source.name, safe='')}")
    req = urllib.request.Request(url, data=reader, method="POST", headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {api._token}",
        "Content-Type": "application/octet-stream",
        "Content-Length": str(reader.total),
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": USER_AGENT,
    })
    try:
        timeout = max(TIMEOUT_SECONDS, 600)
        with (opener or api._opener).open(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise ApiError(_errorMessage(error.code, error.read()), error.code) from None
    except OSError as error:
        raise ApiError("The file could not be uploaded.") from error
    finally:
        reader.close()


def deleteAsset(api, owner, repo, assetId):
    api.request("DELETE", f"{_repo(owner, repo)}/releases/assets/{int(assetId)}")


# ----- upload files to a repository (one commit on GitHub) -----

def _checkRepoPath(repoPath):
    clean = repoPath.replace("\\", "/").strip("/")
    parts = clean.split("/")
    if not clean or any(p in ("", ".", "..", ".git") for p in parts):
        raise ApiError("The path in the repository is not valid.")
    return clean


def collectUploads(localPaths, targetFolder=""):
    """Map local files and folders to repository paths. Returns a list of (localPath, repoPath)."""
    target = targetFolder.replace("\\", "/").strip("/")
    pairs = []
    for local in localPaths:
        source = Path(local)
        if source.is_dir():
            for child in sorted(source.rglob("*")):
                if child.is_file() and ".git" not in child.relative_to(source).parts:
                    rel = f"{source.name}/{child.relative_to(source).as_posix()}"
                    pairs.append((str(child), f"{target}/{rel}" if target else rel))
        elif source.is_file():
            pairs.append((str(source), f"{target}/{source.name}" if target else source.name))
    # The same file chosen twice (for example a folder added twice) is uploaded once.
    pairs = list({repoPath: (localPath, repoPath) for localPath, repoPath in pairs}.values())
    if not pairs:
        raise ApiError("There are no files to upload.")
    for localPath, repoPath in pairs:
        _checkRepoPath(repoPath)
        if Path(localPath).stat().st_size > MAX_CONTENT_UPLOAD_BYTES:
            raise ApiError(f"{Path(localPath).name} is larger than 50 MB. Use a release file for large files.")
    return pairs


def uploadFilesToRepository(api, owner, repo, pairs, message, branch, progress=None):
    """Create one commit on GitHub that adds or replaces the given files on branch.

    Uses the Git data API (blobs, tree, commit, then a fast-forward ref update),
    so nothing is force-pushed. An empty repository falls back to one commit per file.
    """
    if not message.strip():
        raise ApiError("The commit message cannot be empty.")
    if not branch.strip():
        raise ApiError("Choose a branch first.")
    base = _repo(owner, repo)
    refPath = f"{base}/git/ref/heads/{quote(branch, safe='/')}"
    try:
        ref, _ = api.request("GET", refPath)
    except ApiError as error:
        if error.status == 409:  # an empty repository: the first files make the first commit
            return _uploadByContents(api, owner, repo, pairs, message, branch, progress)
        if error.status == 404:
            # before 2.9.0 the files then went to the main branch without a word
            raise ApiError(f"The branch {branch} is not on GitHub. Choose another branch, or send this branch to "
                           "GitHub first.", 404) from None
        raise
    headSha = ref["object"]["sha"]
    commit, _ = api.request("GET", f"{base}/git/commits/{headSha}")
    tree = []
    for index, (localPath, repoPath) in enumerate(pairs, 1):
        content = base64.b64encode(Path(localPath).read_bytes()).decode("ascii")
        blob, _ = api.request("POST", f"{base}/git/blobs", body={"content": content, "encoding": "base64"})
        tree.append({"path": _checkRepoPath(repoPath), "mode": "100644", "type": "blob", "sha": blob["sha"]})
        if progress:
            progress(index, len(pairs))
    newTree, _ = api.request("POST", f"{base}/git/trees", body={"base_tree": commit["tree"]["sha"], "tree": tree})
    newCommit, _ = api.request("POST", f"{base}/git/commits",
                               body={"message": message, "tree": newTree["sha"], "parents": [headSha]})
    api.request("PATCH", f"{base}/git/refs/heads/{quote(branch, safe='/')}",
                body={"sha": newCommit["sha"], "force": False})
    return len(pairs)


def _uploadByContents(api, owner, repo, pairs, message, branch, progress):
    base = _repo(owner, repo)
    for index, (localPath, repoPath) in enumerate(pairs, 1):
        path = quote(_checkRepoPath(repoPath), safe="/")
        payload = {"message": message, "branch": branch,
                   "content": base64.b64encode(Path(localPath).read_bytes()).decode("ascii")}
        try:
            existing, _ = api.request("GET", f"{base}/contents/{path}", params={"ref": branch})
            if isinstance(existing, dict) and existing.get("sha"):
                payload["sha"] = existing["sha"]
        except ApiError as error:
            if error.status not in (404, 409):
                raise
        try:
            api.request("PUT", f"{base}/contents/{path}", body=payload)
        except ApiError as error:
            if error.status == 422 and "branch" in payload and index == 1:
                # A brand-new empty repository has no branch yet; the first file creates the default one.
                payload.pop("branch")
                api.request("PUT", f"{base}/contents/{path}", body=payload)
            else:
                raise
        if progress:
            progress(index, len(pairs))
    return len(pairs)
