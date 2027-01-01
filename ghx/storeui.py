# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Everything of the NVDA Add-on Store (2.15.0): the Add-on Store menu, its window and its steps.

The user asked for one place: nothing of the store is in another menu, in the right-click menu of a repository or
a release, or among the views of the main window. The menu is made here, for the main window and for a repository
window. The window has two lists side by side: my add-ons in the store, and my submissions with the store's answers.

Submitting needs no browser: addonStore.submit sends the store's form from the account that is signed in. Only when
GitHub or NV Access does not allow that, the filled form is offered in the browser.
"""

import os
import shutil
import tempfile

import ui
import wx

from . import addonStore as store
from . import appstate, flows
from . import githubData as data
from . import releases as rel
from . import repos as repoApi
from .browser import SEPARATOR, Action, BrowserFrame, View, openOnce, windowKey
from .common import copyAndSay, openInBrowser, requireApi, runAsync, when
from .forms import FormDialog, confirm, pickOne, showError, showInfo
from .githubApi import ApiError

GUIDE_URL = "https://github.com/nvaccess/addon-datastore/blob/master/docs/submitters/submissionGuide.md"


# ----------------------------------------------------------------------
# the menu
# ----------------------------------------------------------------------

def mainMenu(frame):
    """The Add-on Store menu of the main window."""
    return [
        Action(_("Update my add-on in the store..."), lambda x: openStore(frame), needsItem=False),
        Action(_("Submit a new add-on to the store..."), lambda x: submitNew(frame), needsItem=False),
        Action(_("My submissions and the store's answers"), lambda x: openStore(frame, submissions=True), "Ctrl+8",
               needsItem=False),
        SEPARATOR,
        Action(_("New release with an add-on file..."), lambda x: _withRepository(
            frame, lambda api, owner, repo: flows.newRelease(frame, api, owner, repo, lambda: None)), needsItem=False),
        Action(_("Install an add-on from a release..."), lambda x: _withRepository(
            frame, lambda api, owner, repo: flows.chooseRelease(
                frame, api, owner, repo, lambda release: installAddon(frame, api, owner, repo, release),
                onlyAddons=True)), needsItem=False),
        SEPARATOR,
        Action(_("Store rules and help"), lambda x: openInBrowser(GUIDE_URL), needsItem=False),
    ]


def repositoryMenu(frame):
    """The Add-on Store menu of a repository window: the same steps for this repository. In the Releases list the
    selected release is taken, elsewhere the newest one with an add-on file."""
    remote = lambda: bool(frame.api)  # noqa: E731

    def selected():
        if frame.view is not getattr(frame, "releasesView", None):
            return None
        release = frame.selectedItem()
        return release if release and store.addonAssets(release) else None

    def install():
        release = selected()
        if release:
            installAddon(frame, frame.api, frame.owner, frame.repo, release)
        else:
            flows.chooseRelease(frame, frame.api, frame.owner, frame.repo, lambda r: installAddon(
                frame, frame.api, frame.owner, frame.repo, r), onlyAddons=True)
    return [
        Action(_("Submit or update this add-on in the store..."), lambda x: submit(
            frame, frame.api, frame.owner, frame.repo, selected()), "Ctrl+Shift+S", needsItem=False, enabled=remote),
        Action(_("My submissions and the store's answers"), lambda x: openStore(frame, submissions=True),
               needsItem=False),
        SEPARATOR,
        Action(_("Install an add-on from a release..."), lambda x: install(), needsItem=False, enabled=remote),
        SEPARATOR,
        Action(_("Store rules and help"), lambda x: openInBrowser(GUIDE_URL), needsItem=False),
    ]


def _withRepository(frame, then):
    api = requireApi(frame)
    if api:
        flows.chooseMyRepository(frame, api, lambda owner, repo: then(api, owner, repo))


# ----------------------------------------------------------------------
# the store window
# ----------------------------------------------------------------------

def openStore(parent, submissions=False):
    api = requireApi(parent)
    if not api:
        return None

    def switch(frame):
        frame.showView(1 if submissions else 0, focus=True)
        frame.reload()
    frame = openOnce(windowKey("addon store", appstate.settings.get("activeAccount", "")),
                     lambda: StoreFrame(parent, api, submissions), switch)
    return frame


class StoreFrame(BrowserFrame):
    """My add-ons in the store (Enter sends the new version), and my submissions (Enter opens one, with the store's
    answers as comments)."""

    def __init__(self, parent, api, submissions=False):
        self.api = api
        self._login = None
        self.addonsView = View(
            _("My add-ons in the store"), _("&Add-on"), lambda: store.myAddons(api, self.login()), self._addonLine,
            self._addonDetail, onActivate=self._update,
            actions=[
                Action(_("Send the new version to the store..."), self._update, "Ctrl+Shift+S"),
                Action(_("Open the repository"), self._openRepository,
                       enabled=lambda: bool((self.selectedItem() or {}).get("slug"))),
                SEPARATOR,
                Action(_("Submit a new add-on to the store..."), lambda a: submitNew(self, self._sent), "Ctrl+N",
                       needsItem=False),
            ],
            emptyText=_("No add-on of yours is approved in the store yet. Submit a new add-on with Ctrl+N."),
            group="store")
        self.submissionsView = View(
            _("My submissions"), _("&Submission"), lambda: store.mySubmissions(api, self.login()),
            lambda i: f"#{i['number']} {i.get('title', '')} ("
                      + (_("closed") if i.get("state") == "closed" else _("open"))
                      + f", {when(i.get('created_at'))}, " + _("{n} answer(s)").format(n=i.get("comments", 0)) + ")",
            lambda i: (i.get("body") or "")[:5000], onActivate=self._openSubmission,
            actions=[
                Action(_("Copy link"), lambda i: copyAndSay(i.get("html_url")), "Ctrl+Shift+L"),
                Action(_("Open in browser"), lambda i: openInBrowser(i.get("html_url")), "Ctrl+Shift+B"),
            ],
            emptyText=_("No submissions yet."), group="store")
        super().__init__(parent, _("NVDA Add-on Store"), [self.addonsView, self.submissionsView])
        if submissions:
            self.showView(1)
        self.Show()

    def login(self):
        if self._login is None:
            self._login = self.api.currentUser()
        return self._login

    @staticmethod
    def _addonLine(a):
        line = _("{name}: version {v} in the store").format(name=a["name"], v=a["version"] or "?")
        release = (a["release"] or {}).get("tag_name", "")
        return line + ", " + {
            "update": _("the release {tag} can be sent, press Enter").format(tag=release),
            "sent": _("the release {tag} is already sent, submission #{n} is open").format(tag=release, n=a["number"]),
            "same": _("the newest release is in the store"),
            "none": _("no release with an add-on file was found"),
        }[a["state"]]

    def _addonDetail(self, a):
        record = a["record"]
        lines = [self._addonLine(a), ""]
        for label, key in ((_("Channel"), "channel"), (_("Publisher"), "publisher"), (_("Source"), "sourceURL"),
                           (_("License"), "license"), (_("File in the store"), "URL")):
            if record.get(key):
                lines.append(f"{label}: {record[key]}")
        if record.get("description"):
            lines += ["", record["description"]]
        return "\n".join(lines)

    def _update(self, a):
        if a["state"] == "same":
            showInfo(self, _("The newest release of {name} is already in the store. For an update, raise the version in "
                             "the add-on, make a new release with the new file (Add-on Store, New release with an "
                             "add-on file), and come back here.").format(name=a["name"]))
        elif a["state"] == "none":
            showError(self, _("{name} has no release with an .nvda-addon file in a repository on GitHub that you can "
                              "see.").format(name=a["name"]))
        else:
            submit(self, self.api, *a["slug"], a["release"], self._sent)

    def _openRepository(self, a):
        from .repoframe import openRepository
        openRepository(self, slug=a["slug"])

    def _openSubmission(self, i):
        openSubmission(self, self.api, i["number"])

    def _sent(self):
        for view in (self.addonsView, self.submissionsView):
            self.reloadView(view)


def openSubmission(parent, api, number):
    from .itemframes import openIssueOrPull
    openIssueOrPull(parent, api, store.DATASTORE_OWNER, store.DATASTORE_REPO, "issue", number)


# ----------------------------------------------------------------------
# submitting
# ----------------------------------------------------------------------

def submitNew(parent, onSent=None):
    """Choose among the repositories that have a release with an add-on file, then submit the newest release."""
    api = requireApi(parent)
    if not api:
        return
    ui.message(_("Looking for your repositories with an add-on file..."))

    def work():
        try:
            return store.addonRepositories(api)
        except ApiError as error:
            if error.status == 401:
                raise
            return None     # an organization that does not answer: the plain list of repositories does it too

    def done(found, error):
        if error:
            showError(parent, error)
            return
        if found is None:
            flows.chooseMyRepository(parent, api, lambda owner, repo: submit(parent, api, owner, repo, None, onSent))
            return
        if not found:
            showError(parent, _("None of your repositories has a release with an .nvda-addon file. Make one first: "
                                "Add-on Store, New release with an add-on file."))
            return
        index = pickOne(parent, _("Which add-on? The newest release is submitted."),
                        [f"{name}, {release}" for name, release in found])
        if index is not None:
            submit(parent, api, *found[index][0].split("/", 1), None, onSent)
    runAsync(parent, work, done)


def _downloadToTemp(api, owner, repo, asset):
    folder = tempfile.mkdtemp(prefix="ghx-addon-")
    target = os.path.join(folder, asset["name"])
    data.downloadAsset(api, owner, repo, asset["id"], target)
    return target


def submit(parent, api, owner, repo, release=None, onSent=None):
    """Submit a release (None: the newest one with an add-on file) to the store: read and check the add-on, show what
    will be sent, send it. The same steps for a new add-on and for an update."""
    def withRelease(release):
        asset = flows._pickAsset(parent, release, _("Choose the add-on file"), onlyAddons=True)
        if asset is None:
            return
        ui.message(_("Reading the add-on file..."))
        runAsync(parent, lambda: _read(api, owner, repo, asset),
                 lambda result, error: showError(parent, error) if error else
                 _show(parent, api, release, asset, onSent, *result))
    if release:
        withRelease(release)
        return
    ui.message(_("Looking for the newest release..."))

    def loaded(items, error):
        if error:
            showError(parent, error)
            return
        newest = store.newestAddonRelease(items or [])
        if newest is None:
            showError(parent, _("This repository has no release with an .nvda-addon file."))
            return
        withRelease(newest)
    runAsync(parent, lambda: rel.listReleases(api, owner, repo, limit=100), loaded)


def _read(api, owner, repo, asset):
    path = _downloadToTemp(api, owner, repo, asset)
    try:
        manifest = store.readManifest(path)
    finally:
        shutil.rmtree(os.path.dirname(path), ignore_errors=True)
    versions = store.publishedVersions(api, manifest["name"])
    record = store.publishedRecord(api, manifest["name"], versions[-1]) if versions else None
    return (manifest, versions, record, repoApi.getRepository(api, owner, repo), store.nvdaVersions(api),
            api.currentUser())


def _summary(manifest, versions, fields, release, login):
    """What will be sent, to read before pressing Submit."""
    lines = [store.describeManifest(manifest), ""]
    if versions:
        lines.append(_("This is an update. Newest version in the store now: {v}").format(v=versions[-1]))
    else:
        lines.append(_("This add-on is new in the store. NV Access checks the first submission by hand, which can take "
                       "up to two weeks."))
    channel = {"stable": _("stable"), "beta": _("beta"), "dev": _("dev")}
    lines += ["", _("Release: {r}").format(r=rel.describeRelease(release)),
              _("File: {u}").format(u=fields["downloadUrl"]), _("Source: {u}").format(u=fields["sourceUrl"]),
              _("Publisher: {p}").format(p=fields["publisher"]),
              _("Channel: {c}").format(c=channel.get(fields["channel"], fields["channel"])),
              _("License: {name} {u}").format(name=fields["licenseName"], u=fields["licenseUrl"]).strip(), "",
              _("Submit sends this as a public issue to NV Access's add-on repository, from your GitHub account {login}. "
                "The store asks that add-ons follow the NVDA code of conduct.").format(login=login)]
    return "\n".join(lines)


def _show(parent, api, release, asset, onSent, manifest, versions, record, info, known, login):
    problems = store.packageProblems(manifest, versions, bool((info or {}).get("private")))
    if problems:
        showError(parent, _("This add-on cannot be submitted yet.") + "\n\n" + "\n".join(problems))
        return
    fields = store.defaultFields(release, asset, info, manifest, record)
    if fields["channel"] == "stable" and store.nvdaVersionProblems(manifest, "stable", known) and \
            not store.nvdaVersionProblems(manifest, "beta", known):
        fields["channel"] = "beta"      # made for an NVDA version that is not final: the store takes it only so

    def problemsOf(values):
        found = store.validate(values, release) + store.nvdaVersionProblems(manifest, values["channel"], known)
        return "\n".join(found) if found else None
    change = 101        # the answer of the Change button
    while True:
        wrong = problemsOf(fields)
        if wrong:
            showNow = _changeForm(parent, fields, problemsOf, wrong)
            if showNow is None:
                return
            fields = showNow
            continue
        with FormDialog(parent, _("Submit to the NVDA Add-on Store"), [
            ("info", "info", _("What will be sent"), _summary(manifest, versions, fields, release, login)),
        ], okLabel=_("&Submit"), extraButtons=[(_("&Change the values..."), lambda dlg: dlg.EndModal(change))]) as dlg:
            dlg.control("info").SetFocus()
            answer = dlg.ShowModal()
        if answer == change:
            fields = _changeForm(parent, fields, problemsOf) or fields
            continue
        if answer != wx.ID_OK:
            return
        break
    ui.message(_("Sending to the store..."))
    runAsync(parent, lambda: store.submit(api, login, fields, manifest),
             lambda result, error: showError(parent, error) if error else
             _afterSubmit(parent, api, fields, manifest, onSent, result))


def _changeForm(parent, fields, problemsOf, wrong=""):
    """The values of the store's form, to change. Returns the new values, or None when cancelled."""
    channels = list(store.CHANNELS)

    def read(v):
        v = {key: value.strip() if isinstance(value, str) else value for key, value in v.items() if key != "wrong"}
        return dict(v, channel=channels[v["channel"]])
    rows = [("wrong", "info", _("This has to be changed first"), wrong)] if wrong else []
    with FormDialog(parent, _("Values for the store"), rows + [
        ("publisher", "text", _("&Publisher (your name or group)"), fields["publisher"]),
        ("channel", "choice", _("&Channel"), channels.index(fields["channel"]) if fields["channel"] in channels else 0,
         [_("stable"), _("beta"), _("dev")]),
        ("sourceUrl", "text", _("&Source code address"), fields["sourceUrl"]),
        ("licenseName", "text", _("&License name"), fields["licenseName"]),
        ("licenseUrl", "text", _("License &address"), fields["licenseUrl"]),
        ("downloadUrl", "text", _("&Download address of the add-on file"), fields["downloadUrl"]),
    ], validate=lambda v: problemsOf(read(v))) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return None
        return read(dlg.values())


def _afterSubmit(parent, api, fields, manifest, onSent, result):
    what, number = result["result"], result.get("number")
    if what == "sent":
        showInfo(parent, _("Submitted. It is submission #{n} in the store, and its automatic checks start now. Read the "
                           "answer in Add-on Store, My submissions and the store's answers.").format(n=number),
                 _("NVDA Add-on Store"))
    elif what == "waiting":
        if confirm(parent, _("This file is already sent: submission #{n} is still open, so nothing was sent again. "
                             "Open it?").format(n=number)):
            openSubmission(parent, api, number)
        return
    elif what == "unsure":
        showError(parent, _("GitHub did not answer, so it is not certain whether the submission arrived. Look in Add-on "
                            "Store, My submissions and the store's answers, before you send it again."))
    elif what == "noLabel":
        if confirm(parent, _("Submission #{n} was made, but GitHub did not give it the store's label, so the automatic "
                             "checks do not start. Close it, and open the filled form in the browser instead? There "
                             "you only press Create.").format(n=number)):
            runAsync(parent, lambda: store.withdraw(api, number),
                     lambda r, error: showError(parent, error) if error else _inBrowser(fields, manifest))
    elif confirm(parent, _("Nothing was sent, because GitHub does not let this program send it: {reason}\n\nOpen the "
                           "filled form in the browser instead? There you only press Create.").format(
            reason=result.get("reason", ""))):
        _inBrowser(fields, manifest)
    if onSent:
        onSent()


def _inBrowser(fields, manifest):
    openInBrowser(store.submissionUrl(fields, manifest))
    ui.message(_("The filled form is open in your browser. Press Create there."))


# ----------------------------------------------------------------------
# installing
# ----------------------------------------------------------------------

def installAddon(parent, api, owner, repo, release):
    """Download the release's .nvda-addon file and open it, so NVDA asks whether to install it."""
    asset = flows._pickAsset(parent, release, _("Choose the add-on file"), onlyAddons=True)
    if asset is None or not confirm(parent, _("Download {name} and open it in NVDA? NVDA then asks whether to install "
                                              "it.").format(name=asset["name"])):
        return

    def work():
        path = _downloadToTemp(api, owner, repo, asset)
        return path, store.readManifest(path)

    def done(result, error):
        if error:
            showError(parent, error)
            return
        path, manifest = result
        try:
            os.startfile(path)
        except OSError:
            showInfo(parent, _("The file was saved here; open it to install: {p}").format(p=path))
            return
        ui.message(_("Opening {name} version {v} in NVDA.").format(name=manifest.get("summary", manifest["name"]),
                                                                  v=manifest["version"]))
    ui.message(_("Downloading {name}...").format(name=asset["name"]))
    runAsync(parent, work, done)
