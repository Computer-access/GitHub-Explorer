# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""NVDA Add-on Store: prepare a submission, check what is published, read add-on packages.

No NVDA or wx imports.

NV Access takes submissions through the "Add-on registration" issue form of
nvaccess/addon-datastore. Their automation starts only when the form's label is set,
which GitHub does when the form is sent from the web page. So the add-on opens the
form already filled in, and the user reviews it and presses Submit on GitHub.
"""

import re
import zipfile
from urllib.parse import quote, urlencode

from .githubApi import ApiError

DATASTORE_OWNER = "nvaccess"
DATASTORE_REPO = "addon-datastore"
FORM_TEMPLATE = "registerAddon.yml"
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
    path = f"/repos/{DATASTORE_OWNER}/{DATASTORE_REPO}/contents/addons/{quote(addonId, safe='')}"
    try:
        data, _ = api.request("GET", path)
    except ApiError as error:
        if error.status == 404:
            return []
        raise
    names = [item.get("name", "") for item in data or [] if item.get("name", "").endswith(".json")]

    def key(name):
        return tuple(int(n) for n in re.findall(r"\d+", name))
    return [name[:-5] for name in sorted(names, key=key)]


def defaultFields(release, asset, repoInfo, manifest=None):
    """Proposed values for the form."""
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
    if not (url.startswith("https://") and url.endswith("nvda-addon")):
        problems.append("The download address must start with https and end with nvda-addon.")
    if release is not None and release.get("draft"):
        problems.append("This release is a draft. Publish it first, so the download address works for everyone.")
    if not fields.get("sourceUrl", "").strip().startswith("https://"):
        problems.append("The source address must start with https.")
    if not fields.get("publisher", "").strip():
        problems.append("The publisher name is required.")
    if fields.get("channel") not in CHANNELS:
        problems.append("Choose a channel: stable, beta or dev.")
    if not fields.get("licenseName", "").strip():
        problems.append("The license name is required.")
    licenseUrl = fields.get("licenseUrl", "").strip()
    if licenseUrl and not licenseUrl.startswith("https://"):
        problems.append("The license address must start with https.")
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


def mySubmissions(api, login, limit=30):
    """Submission issues opened by this account in the store repository, newest first."""
    if not login:
        return []
    q = f"repo:{DATASTORE_OWNER}/{DATASTORE_REPO} is:issue author:{login}"
    data, _ = api.request("GET", "/search/issues", params={"q": q, "sort": "created", "order": "desc",
                                                         "per_page": min(limit, 100)})
    return (data or {}).get("items", [])
