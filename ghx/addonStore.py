# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""NVDA Add-on Store: send a submission, check what is published, read add-on packages.

No NVDA or wx imports.

NV Access takes submissions through the "Add-on registration" issue form of nvaccess/addon-datastore. Their
automation starts only when the form's label is put on the issue. GitHub drops the labels of an issue made through
the REST API by somebody who may not write to the repository. The GraphQL command createIssue can name the form
(issueTemplate); GitHub then puts the form's label itself, as on the web page. submit() uses that (2.15.0), reads
the label back, and the windows offer the filled form in the browser when GitHub does not go along.
"""

import json
import re
import zipfile
from urllib.parse import quote, urlencode

from .githubApi import ApiError

DATASTORE_OWNER = "nvaccess"
DATASTORE_REPO = "addon-datastore"
FORM_TEMPLATE = "registerAddon.yml"
FORM_LABEL = "autoSubmissionFromIssue"      # the store's automation starts when an issue gets this label
STORE = f"/repos/{DATASTORE_OWNER}/{DATASTORE_REPO}"
CHANNELS = ("stable", "beta", "dev")
DEFAULT_LICENSE_NAME = "GPL v2"
DEFAULT_LICENSE_URL = "https://www.gnu.org/licenses/gpl-2.0.html"
# Field ids and headings of the issue form; the store's automation reads the headings.
FIELDS = (("downloadUrl", "download-url", "Download URL"), ("sourceUrl", "source-url", "Source URL"),
          ("publisher", "publisher", "Publisher"), ("channel", "channel", "Channel"),
          ("licenseName", "license-name", "License Name"), ("licenseUrl", "license-url", "License URL"))


class StoreError(Exception):
    """A store step failed. The message is safe to show to the user."""


def isAddonAsset(asset):
    return (asset.get("name") or "").lower().endswith(".nvda-addon")


def addonAssets(release):
    return [a for a in release.get("assets") or [] if isAddonAsset(a)]


def readManifest(path):
    """Read manifest.ini from an .nvda-addon file. Returns a dict of its keys (values without quotes)."""
    try:
        with zipfile.ZipFile(path) as archive:
            raw = archive.read("manifest.ini")
    except (OSError, KeyError, zipfile.BadZipFile) as error:
        raise StoreError("This file is not a valid NVDA add-on: manifest.ini was not found.") from error
    text = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    values = {}
    for match in re.finditer(r'^(\w+)\s*=\s*(""".*?"""|"[^"\n]*"|[^\n]*)', text, re.MULTILINE | re.DOTALL):
        value = match.group(2).strip()
        if value.startswith('"""'):
            value = value[3:-3]
        elif value.startswith('"') and value.endswith('"') and len(value) >= 2:
            value = value[1:-1]
        values[match.group(1)] = value.strip()
    if not values.get("name") or not values.get("version"):
        raise StoreError("The add-on manifest has no name or version.")
    return values


def describeManifest(manifest):
    lines = [f"{manifest.get('summary', manifest['name'])} ({manifest['name']}), version {manifest['version']}"]
    for key, label in (("author", "Author"), ("minimumNVDAVersion", "Minimum NVDA version"),
                       ("lastTestedNVDAVersion", "Last tested NVDA version"), ("url", "Web page")):
        if manifest.get(key):
            lines.append(f"{label}: {manifest[key]}")
    return "\n".join(lines)


def publishedVersions(api, addonId):
    """Versions of the add-on that are in the store (file names under addons/<id>), newest last.

    Returns an empty list when the add-on was never published.
    """
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", addonId or ""):
        return []
    path = f"{STORE}/contents/addons/{quote(addonId, safe='')}"
    try:
        data, _ = api.request("GET", path)
    except ApiError as error:
        if error.status == 404:
            return []
        raise
    names = [item.get("name", "") for item in data or [] if item.get("name", "").endswith(".json")]
    return [name[:-5] for name in sorted(names, key=lambda name: versionNumbers(name[:-5]))]


def versionNumbers(text):
    """1.2 and 1.2.0 are the same version for the store: (1, 2, 0)."""
    numbers = tuple(int(n) for n in re.findall(r"\d+", text or ""))
    return numbers + (0,) * (3 - len(numbers))


def isPublished(version, versions):
    return versionNumbers(version) in [versionNumbers(v) for v in versions]


def _storeFile(api, path):
    """A JSON file of the store's repository."""
    raw = api.requestBytes(f"{STORE}/contents/{quote(path)}")
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as error:
        raise StoreError(_("The store's files could not be read. Try again later.")) from error


def publishedRecord(api, addonId, version):
    """What the store holds about one version: URL, publisher, channel, license and so on."""
    return _storeFile(api, f"addons/{addonId}/{version}.json")


def approvedAddons(api):
    """The add-on ids that NV Access approved for the signed-in account (their submitters.json)."""
    user, _headers = api.request("GET", "/user")
    entry = _storeFile(api, "submitters.json").get(str((user or {}).get("id", ""))) or {}
    return list(entry.get("addons") or [])


def sourceRepository(record):
    """(owner, repo) with the releases of a published add-on, or None when it is not on GitHub."""
    from .repos import parseRepoText
    return parseRepoText(record.get("URL")) or parseRepoText(record.get("sourceURL"))


def newestAddonRelease(releases):
    """The newest published release with an .nvda-addon file, or None. releases: newest first, as GitHub sends."""
    return next((r for r in releases if not r.get("draft") and addonAssets(r)), None)


def myAddons(api, login):
    """The account's add-ons in the store, each with its version there and the newest release of its repository.

    A list of dicts: id, name, version, record, slug, release, state (update, same, sent or none), number.
    """
    from . import releases as rel
    ids = approvedAddons(api)
    waiting = [i for i in mySubmissions(api, login) if i.get("state") == "open"] if ids else []
    result = []
    for addonId in ids:
        versions = publishedVersions(api, addonId)
        record = publishedRecord(api, addonId, versions[-1]) if versions else {}
        slug = sourceRepository(record)
        release = None
        if slug:
            try:
                release = newestAddonRelease(rel.listReleases(api, *slug, limit=100))
            except ApiError as error:
                if error.status != 404:
                    raise
        entry = {"id": addonId, "name": record.get("displayName") or addonId, "record": record, "slug": slug,
                 "version": record.get("addonVersionName") or (versions[-1] if versions else ""),
                 "release": release, "number": None, "state": "none"}
        if release:
            urls = [a.get("browser_download_url") for a in addonAssets(release)]
            sent = next((i for i in waiting if any(_sends(i, url) for url in urls)), None)
            entry["state"] = "same" if record.get("URL") in urls else "sent" if sent else "update"
            entry["number"] = sent["number"] if sent else None
        result.append(entry)
    return sorted(result, key=lambda e: (e["state"] != "update", e["name"].lower()))


def addonRepositories(api, limit=300):
    """The account's repositories with an .nvda-addon file in one of their newest releases:
    [(owner/repo, release name)], the one changed last first."""
    query = """query($after: String) { viewer { repositories(first: 50, after: $after, isFork: false,
      affiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER],
      ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER],
      orderBy: {field: PUSHED_AT, direction: DESC}) { pageInfo { hasNextPage endCursor }
      nodes { nameWithOwner releases(first: 3, orderBy: {field: CREATED_AT, direction: DESC}) { nodes {
        name tagName isDraft releaseAssets(first: 20) { nodes { name } } } } } } } }"""
    found, seen, after = [], 0, None
    while seen < limit:
        page = ((api.graphql(query, {"after": after}).get("viewer") or {}).get("repositories") or {})
        nodes = page.get("nodes") or []
        seen += len(nodes)
        for node in nodes:
            for release in ((node or {}).get("releases") or {}).get("nodes") or []:
                files = (release.get("releaseAssets") or {}).get("nodes") or []
                if not release.get("isDraft") and any(isAddonAsset(f) for f in files):
                    found.append((node["nameWithOwner"], release.get("name") or release.get("tagName") or ""))
                    break
        info = page.get("pageInfo") or {}
        if not nodes or not info.get("hasNextPage"):
            break
        after = info.get("endCursor")
    return found


def defaultFields(release, asset, repoInfo, manifest=None, record=None):
    """Proposed values for the form. record: what the store holds about the version before (publishedRecord); an
    update keeps its publisher, source and license, so nothing has to be typed again."""
    if record:
        return {
            "downloadUrl": asset.get("browser_download_url", ""),
            "sourceUrl": record.get("sourceURL") or (repoInfo or {}).get("html_url", ""),
            "publisher": record.get("publisher", ""),
            "channel": "beta" if release.get("prerelease") else "stable",
            "licenseName": record.get("license") or DEFAULT_LICENSE_NAME,
            "licenseUrl": record.get("licenseURL") or "",
        }
    repoInfo = repoInfo or {}
    publisher = ""
    if manifest and manifest.get("author"):
        publisher = re.sub(r"\s*<[^>]*>", "", manifest["author"]).strip()
    licenseName = _licenseName(repoInfo)
    licenseUrl = DEFAULT_LICENSE_URL
    if licenseName != DEFAULT_LICENSE_NAME and repoInfo.get("html_url"):
        licenseUrl = repoInfo["html_url"] + "/blob/HEAD/LICENSE"
    return {
        "downloadUrl": asset.get("browser_download_url", ""),
        "sourceUrl": repoInfo.get("html_url", "") or (manifest or {}).get("url", ""),
        "publisher": publisher or (repoInfo.get("owner") or {}).get("login", ""),
        "channel": "beta" if release.get("prerelease") else "stable",
        "licenseName": licenseName,
        "licenseUrl": licenseUrl,
    }


def _licenseName(repoInfo):
    spdx = ((repoInfo or {}).get("license") or {}).get("spdx_id", "")
    if spdx in ("GPL-2.0", "GPL-2.0-only", "GPL-2.0-or-later"):
        return DEFAULT_LICENSE_NAME
    if spdx in ("", "NOASSERTION"):
        return DEFAULT_LICENSE_NAME
    return spdx


def validate(fields, release=None):
    """Return a list of problems; empty when the submission looks right."""
    problems = []
    url = fields.get("downloadUrl", "").strip()
    if not (url.startswith("https://") and url.endswith(".nvda-addon")):
        problems.append(_("The download address must start with https and end with .nvda-addon."))
    if release is not None and release.get("draft"):
        problems.append(_("This release is a draft. Publish it first, so the download address works for everyone."))
    if not fields.get("sourceUrl", "").strip().startswith("https://"):
        problems.append(_("The source address must start with https."))
    if not fields.get("publisher", "").strip():
        problems.append(_("The publisher name is required."))
    if fields.get("channel") not in CHANNELS:
        problems.append(_("Choose a channel: stable, beta or dev."))
    if not fields.get("licenseName", "").strip():
        problems.append(_("The license name is required."))
    licenseUrl = fields.get("licenseUrl", "").strip()
    if licenseUrl and not licenseUrl.startswith("https://"):
        problems.append(_("The license address must start with https."))
    if any("###" in str(value) or "\n" in str(value).strip() for value in fields.values()):
        problems.append(_("A value must be one line, without ###."))
    return problems


def packageProblems(manifest, versions, private=False):
    """What the store would certainly refuse, found before anything is sent."""
    problems = []
    version = manifest.get("version", "")
    if private:
        problems.append(_("This repository is private, so the store cannot download the add-on. Make the repository "
                          "public first (Repository, Repository settings)."))
    if not re.fullmatch(r"\d+\.\d+(\.\d+)?", version):
        problems.append(_("The store takes only version numbers such as 1.2 or 1.2.3, but the add-on says {v}. "
                          "Change version in its manifest and make a new release.").format(v=version))
    elif isPublished(version, versions):
        problems.append(_("Version {v} is already in the store. Raise the version in the add-on's manifest, make a "
                          "new release with the new file, and submit that one.").format(v=version))
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*[A-Za-z0-9]", manifest.get("name", "")):
        problems.append(_("The name in the add-on's manifest can have only English letters, digits, - and _."))
    return problems


def nvdaVersions(api):
    """{(2026, 3, 0): True when that NVDA version is final}: the versions the store knows."""
    result = {}
    for entry in _storeFile(api, "transform/nvdaAPIVersions.json"):
        number = entry.get("apiVer") or {}
        result[(number.get("major", 0), number.get("minor", 0), number.get("patch", 0))] = not entry.get("experimental")
    return result


def nvdaVersionProblems(manifest, channel, known):
    """The NVDA versions in the manifest must be known to the store, and final for the stable channel."""
    problems = []
    for key in ("minimumNVDAVersion", "lastTestedNVDAVersion"):
        text = manifest.get(key, "")
        final = known.get(versionNumbers(text))
        if not text or not known:
            continue
        if final is None:
            problems.append(_("The add-on's manifest has {key} = {v}, but the store knows no such NVDA version.").format(
                key=key, v=text))
        elif not final and channel == "stable":
            problems.append(_("The add-on's manifest has {key} = {v}. That NVDA version is not final yet, so the "
                              "channel must be beta or dev.").format(key=key, v=text))
    return problems


def submissionTitle(manifest):
    name = (manifest or {}).get("summary") or (manifest or {}).get("name") or "add-on"
    version = (manifest or {}).get("version", "")
    return f"[Submit add-on]: {name} {version}".strip()


def submissionText(fields):
    """The issue text in the same form the GitHub issue form makes."""
    parts = []
    for key, _fieldId, heading in FIELDS:
        parts.append(f"### {heading}\n\n{fields.get(key, '').strip() or '_No response_'}")
    return "\n\n".join(parts)


def submissionUrl(fields, manifest=None):
    """Address of the store's issue form with every field filled in."""
    params = {"template": FORM_TEMPLATE, "title": submissionTitle(manifest)}
    for key, fieldId, _heading in FIELDS:
        params[fieldId] = fields.get(key, "").strip()
    return f"https://github.com/{DATASTORE_OWNER}/{DATASTORE_REPO}/issues/new?" + urlencode(params, quote_via=quote)


def mySubmissions(api, login, limit=100):
    """Submission issues opened by this account in the store repository, newest first."""
    if not login:
        return []
    # the list of issues, not the search: a submission sent a moment ago is in it
    items = api.getAll(f"{STORE}/issues", params={"creator": login, "state": "all", "sort": "created",
                                                  "direction": "desc"}, limit=limit)
    return [i for i in items if not i.get("pull_request")]


# ----- sending a submission from the program (2.15.0) -----

def _sends(issue, url):
    """Does this submission send the file at url?"""
    match = re.search(r"^### Download URL[ \t]*\r?\n\s*(\S+)", issue.get("body") or "", re.MULTILINE)
    return bool(url) and bool(match) and match.group(1) == url


def openSubmission(api, login, url):
    """The account's open submission of the file at url, or None."""
    return next((i for i in mySubmissions(api, login) if i.get("state") == "open" and _sends(i, url)), None)


def formName(api):
    """The name of the store's form, or "" when the form is no longer the one this program knows: other questions,
    or another label. Then only the page on GitHub can be right."""
    from . import miniyaml
    raw = api.requestBytes(f"{STORE}/contents/.github/ISSUE_TEMPLATE/{FORM_TEMPLATE}")
    form = miniyaml.load(raw.decode("utf-8-sig", errors="replace"))
    if not isinstance(form, dict):
        return ""
    questions = [q for q in form.get("body") or [] if isinstance(q, dict) and q.get("type") != "markdown"]
    headings = [(q.get("attributes") or {}).get("label") for q in questions]
    labels = form.get("labels") or []
    if isinstance(labels, str):
        labels = [part.strip() for part in labels.split(",")]
    if headings != [heading for _key, _id, heading in FIELDS] or FORM_LABEL not in labels:
        return ""
    return str(form.get("name") or "")


CREATE_ISSUE = """mutation($repo: ID!, $form: String!, $title: String!, $body: String!) {
  createIssue(input: {repositoryId: $repo, issueTemplate: $form, title: $title, body: $body}) {
    issue { number url labels(first: 20) { nodes { name } } } } }"""


def submit(api, login, fields, manifest):
    """Send the submission from the account that is signed in. Returns a dict with result:

    sent: number and url of the submission; the store's checks start by themselves.
    waiting: this file is already in an open submission (number); nothing was sent.
    noLabel: the submission was made (number, url), but without the label the checks do not start.
    refused: GitHub or the changed form does not allow it (reason); nothing was sent.
    unsure: no answer came, and the submission is not in the list; it must not be sent again blindly.
    """
    url = fields.get("downloadUrl", "").strip()
    before = openSubmission(api, login, url)
    if before:
        return {"result": "waiting", "number": before["number"], "url": before.get("html_url", "")}
    form = formName(api)
    if not form:
        return {"result": "refused", "reason": _("NV Access has changed the submission form.")}
    repo, _headers = api.request("GET", STORE)
    try:
        data = api.graphql(CREATE_ISSUE, {"repo": (repo or {}).get("node_id", ""), "form": form,
                                          "title": submissionTitle(manifest), "body": submissionText(fields)})
    except ApiError as error:
        if error.status == 401:
            raise
        issue = _arrived(api, login, url)       # also after no answer or a half answer: did it arrive?
        if issue is None:
            answered = getattr(error, "refused", False) or 400 <= error.status < 500
            return {"result": "refused" if answered else "unsure", "reason": str(error)}
        names = [label.get("name") for label in issue.get("labels") or []]
        return {"result": "sent" if FORM_LABEL in names else "noLabel", "number": issue["number"],
                "url": issue.get("html_url", "")}
    issue = (data.get("createIssue") or {}).get("issue") or {}
    if not issue.get("number"):
        return {"result": "unsure", "reason": ""}
    names = [label.get("name") for label in (issue.get("labels") or {}).get("nodes") or []]
    return {"result": "sent" if FORM_LABEL in names else "noLabel", "number": issue["number"],
            "url": issue.get("url", "")}


def _arrived(api, login, url):
    try:
        return openSubmission(api, login, url)
    except ApiError:
        return None


def withdraw(api, number):
    """Close a submission that was made without the store's label, before it is sent again from the web page."""
    api.request("PATCH", f"{STORE}/issues/{int(number)}", body={"state": "closed", "state_reason": "not_planned"})
