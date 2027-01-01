# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Small client for the GitHub REST API. No NVDA or wx imports."""

import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://api.github.com"
API_VERSION = "2022-11-28"
USER_AGENT = "GitHubExplorer-App"
TIMEOUT_SECONDS = 30
OFFLINE_MESSAGE = "GitHub could not be reached. Check your internet connection."
TIMEOUT_MESSAGE = "GitHub did not answer in time. Try again; for very big files use fewer files at once."
MOVED_MESSAGE = ("GitHub says this repository has moved (it was renamed or given to another owner), so nothing was "
                 "changed. Refresh the list, open the repository again and try once more.")
# Shown when GitHub no longer accepts the sign-in; the windows recognise it and offer to sign in again.
SIGNIN_MESSAGE = "GitHub no longer accepts your sign-in. Sign in again: Account menu, Sign in to GitHub."


class ApiError(Exception):
    """A GitHub API call failed. The message is safe to show to the user."""

    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class GitHubApi:
    def __init__(self, token, apiBase=API_BASE, opener=None):
        self._token = token
        self._base = apiBase.rstrip("/")
        self._opener = opener or urllib.request.build_opener(_SafeRedirect)

    def _headers(self, extra=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        }
        if extra:
            headers.update(extra)
        return headers

    def _open(self, method, path, body=None, params=None, accept=None, extraHeaders=None, opener=None,
              _moved=False):
        try:
            from .winfocus import waitInBackground
        except ImportError:  # used without the windows
            return self._openNow(method, path, body, params, accept, extraHeaders, opener, _moved)
        return waitInBackground(
            lambda: self._openNow(method, path, body, params, accept, extraHeaders, opener, _moved))

    def _openNow(self, method, path, body=None, params=None, accept=None, extraHeaders=None, opener=None,
                 _moved=False):
        url = path if path.startswith("http") else self._base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        data = None
        headers = self._headers({"Accept": accept} if accept else None)
        if extraHeaders:
            headers.update(extraHeaders)
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        # Big uploads (file contents) need more time: about 20 KB per second at the slowest, up to 15 minutes.
        timeout = TIMEOUT_SECONDS if not data else min(900, max(TIMEOUT_SECONDS * 2, len(data) // 20_000))
        try:
            with (opener or self._opener).open(req, timeout=timeout) as response:
                return response.status, response.read(), dict(response.headers.items())
        except urllib.error.HTTPError as error:
            headersOut = dict(error.headers.items())
            if error.code == 304 or (opener is not None and error.code in (301, 302, 303, 307, 308)):
                return error.code, b"", headersOut
            if error.code in (301, 302, 303, 307, 308):
                # A renamed or moved repository: GitHub answers a change (POST, PATCH, PUT, DELETE) with a redirect.
                # Before 2.9.0 that counted as done though nothing was changed. Send it again to the new address.
                location = next((v for k, v in headersOut.items() if k.lower() == "location"), "")
                if location.startswith(self._base + "/") and not _moved and error.code in (307, 308):
                    return self._openNow(method, location, body, None, accept, extraHeaders, opener, _moved=True)
                raise ApiError(MOVED_MESSAGE, error.code) from None
            raise ApiError(_errorMessage(error.code, error.read()), error.code) from None
        except (TimeoutError, socket.timeout):
            raise ApiError(TIMEOUT_MESSAGE) from None
        except urllib.error.URLError as error:
            if isinstance(getattr(error, "reason", None), (TimeoutError, socket.timeout)):
                raise ApiError(TIMEOUT_MESSAGE) from None
            raise ApiError(OFFLINE_MESSAGE) from None
        except OSError:
            raise ApiError(OFFLINE_MESSAGE) from None

    def request(self, method, path, body=None, params=None, rawAccept=None, extraHeaders=None):
        """Call the API. Returns (decoded JSON or None, response headers). 304 Not Modified gives None."""
        _status, raw, headers_out = self._open(method, path, body, params, rawAccept, extraHeaders)
        if not raw:
            return None, headers_out
        return json.loads(raw.decode("utf-8")), headers_out

    def requestBytes(self, path, params=None, accept="application/vnd.github.raw+json"):
        """GET raw bytes, for example a file's content."""
        _status, raw, _headers = self._open("GET", path, params=params, accept=accept)
        return raw

    def check(self, path):
        """True when GitHub answers 204 or 200, False on 404 (used for star and follow checks)."""
        try:
            self._open("GET", path)
            return True
        except ApiError as error:
            if error.status == 404:
                return False
            raise

    def redirectTarget(self, path, params=None):
        """The address an API call redirects to (logs, archives), without following it.

        The target is then fetched WITHOUT the token, so the token never goes to download servers.
        """
        opener = urllib.request.build_opener(_NoRedirect)
        status, _raw, headers = self._open("GET", path, params=params, opener=opener)
        location = next((v for k, v in headers.items() if k.lower() == "location"), "")
        if status not in (301, 302, 303, 307, 308) or not location:
            raise ApiError("GitHub did not give a download address.")
        return location

    def graphql(self, query, variables=None):
        data, _ = self.request("POST", "/graphql", body={"query": query, "variables": variables or {}})
        data = data or {}
        if data.get("errors"):
            error = ApiError("GitHub refused the request. " + str(data["errors"][0].get("message", "")))
            error.refused = True        # GitHub answered no (not a lost connection)
            raise error
        return data.get("data") or {}

    def rateLimit(self):
        data, _ = self.request("GET", "/rate_limit")
        return (data or {}).get("resources", {}).get("core", {})

    def getPages(self, path, key, params=None, limit=300):
        """Paging for answers shaped like {"total_count": n, key: [...]}, such as Actions runs."""
        items = []
        page = 1
        params = dict(params or {})
        while len(items) < limit:
            params.update(per_page=min(100, limit), page=page)
            data, _ = self.request("GET", path, params=params)
            batch = (data or {}).get(key, [])
            items.extend(batch)
            if len(batch) < params["per_page"] or len(items) >= (data or {}).get("total_count", 0):
                break
            page += 1
        return items[:limit]

    def getAll(self, path, params=None, limit=500):
        """Follow Link-header pagination and return a list of items."""
        items = []
        nextUrl = None
        params = dict(params or {})
        params.setdefault("per_page", 100)
        url = path
        while url and len(items) < limit:
            page, headers = self.request("GET", url, params=params if nextUrl is None else None)
            if isinstance(page, list):
                items.extend(page)
            nextUrl = _nextLink(next((v for k, v in headers.items() if k.lower() == "link"), ""))
            url = nextUrl
        return items[:limit]

    def currentUser(self):
        data, _ = self.request("GET", "/user")
        return data.get("login", "")

    def tokenScopes(self):
        """Scopes granted to the token, from the X-OAuth-Scopes header."""
        _data, headers = self.request("GET", "/user")
        for key, value in headers.items():
            if key.lower() == "x-oauth-scopes":
                return {s.strip() for s in value.split(",") if s.strip()}
        return set()


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects of reading only (a change is sent again by _open, never turned into a reading), and never
    send the token to another server (downloads are redirected to storage servers)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method() not in ("GET", "HEAD"):
            return None  # urllib then raises HTTPError; _open decides
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc.lower() != \
                urllib.parse.urlsplit(req.full_url).netloc.lower():
            for name in list(new.headers):
                if name.lower() == "authorization":
                    del new.headers[name]
            for name in list(new.unredirected_hdrs):
                if name.lower() == "authorization":
                    del new.unredirected_hdrs[name]
        return new


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # urllib then raises HTTPError with the Location header


def downloadPlain(url, destination=None, maxBytes=None, progress=None):
    """Fetch a public or pre-signed address without any GitHub token. Returns bytes, or writes to destination."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=max(TIMEOUT_SECONDS, 120)) as response:
            total = int(response.headers.get("Content-Length") or 0)
            if destination is None:
                return response.read(maxBytes) if maxBytes else response.read()
            done, lastStep = 0, -1
            with open(destination, "wb") as out:
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress and total and int(done * 10 / total) != lastStep:
                        lastStep = int(done * 10 / total)
                        progress(done, total)
            return destination
    except urllib.error.HTTPError as error:
        raise ApiError(_errorMessage(error.code, error.read()), error.code) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ApiError("The download did not work. Check your internet connection.") from None


def _nextLink(linkHeader):
    for part in linkHeader.split(","):
        match = re.search(r'<([^>]+)>;\s*rel="next"', part)
        if match:
            return match.group(1)
    return None


def _errorDetails(body):
    """GitHub's list of reasons, for example: name already exists."""
    words = {"already_exists": "already exists", "missing": "is missing", "missing_field": "is missing",
             "invalid": "is not valid", "unprocessable": "cannot be used", "custom": ""}
    parts = []
    for item in body.get("errors") or []:
        if isinstance(item, str):
            parts.append(item)
            continue
        if item.get("message"):
            parts.append(item["message"])
            continue
        field = item.get("field") or item.get("resource") or ""
        code = item.get("code", "")
        parts.append(f"{field} {words.get(code, code)}".strip())
    return "; ".join(p for p in parts if p)


def _errorMessage(status, rawBody):
    detail = ""
    try:
        body = json.loads(rawBody.decode("utf-8"))
        detail = body.get("message", "")
        extra = _errorDetails(body)
        if extra:
            detail = f"{detail}: {extra}" if detail else extra
    except (ValueError, AttributeError, UnicodeError):
        pass
    if status == 401:
        return SIGNIN_MESSAGE
    if status == 403:
        return "GitHub refused this action. " + (detail or "Check that your account has permission.")
    if status == 404:
        return "Not found on GitHub. It may have been deleted, or you do not have access."
    if status == 405:
        return "GitHub does not allow this now. " + (detail or "")
    if status == 409:
        return "GitHub reported a conflict. " + (detail or "The repository may be empty or changed meanwhile.")
    if status == 422:
        return "GitHub rejected the data. " + (detail or "Check the values and try again.")
    return f"GitHub returned an error ({status}). {detail}".strip()
