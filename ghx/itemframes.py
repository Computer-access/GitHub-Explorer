# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Windows for one thing: an issue, a pull request, a commit, a workflow run, a profile, GitHub settings."""

import html
from datetime import datetime, timedelta, timezone

import ui
import wx

from . import actions as act
from . import appstate
from . import githubData as data
from . import mdrender
from . import remoteFiles as rf
from . import users
from .browser import SEPARATOR, Action, BrowserFrame, View, openOnce, showOpen, windowKey
from .common import afterWork, copyAndSay, openInBrowser, runAsync, when
from .forms import FormDialog, askText, confirm, pickOne, showError, showInfo
from .githubApi import ApiError
from .textwin import TextFrame, showHtml


def changeStatusText(status):
    return {"new file": _("new file"), "deleted": _("deleted"), "renamed": _("renamed"), "added": _("added"),
            "conflict": _("conflict"), "modified": _("modified"), "copied": _("copied"),
            "type changed": _("type changed"), "unmerged": _("unmerged"), "removed": _("deleted"),
            "changed": _("modified")}.get(status, status)


def mergeMessage(reason):
    return {
        "merged": _("This pull request is already merged."),
        "closed": _("This pull request is closed."),
        "draft": _("This pull request is a draft. Mark it ready for review on GitHub first."),
        "checking": _("GitHub is still checking whether this pull request can be merged. Try again in a moment."),
        "conflicts": _("This pull request has conflicts that must be solved first."),
        "blocked": _("Merging is blocked by branch rules, for example required reviews or checks."),
        "unstable": _("It can be merged, but some checks failed or the branch is behind its target."),
        "clean": _("It can be merged."),
    }.get(reason, reason)


def labelsText(item):
    return ", ".join(label.get("name", "") for label in item.get("labels") or [])


def pullState(pull):
    if pull.get("merged_at") or pull.get("merged"):
        return _("merged")
    if pull.get("state") == "closed":
        return _("closed")
    return _("draft") if pull.get("draft") else _("open")


def resultWords(item):
    words = act.resultText(item)
    return {"success": _("passed"), "failure": _("failed"), "cancelled": _("cancelled"), "skipped": _("skipped"),
            "in progress": _("running"), "queued": _("waiting"), "waiting": _("waiting"),
            "action required": _("action required"), "timed out": _("timed out"), "neutral": _("neutral"),
            "completed": _("completed")}.get(words, words)


# ----------------------------------------------------------------------
# issues and pull requests
# ----------------------------------------------------------------------

def threadAsHtml(item, comments):
    parts = [f"<h1>#{item.get('number')} {html.escape(item.get('title', ''))}</h1>",
             "<p>" + html.escape(_("{user} opened this on {when}").format(
                 user=(item.get("user") or {}).get("login", ""), when=when(item.get("created_at")))) + "</p>",
             mdrender.toHtml(item.get("body") or _("(no description)"))]
    for c in comments:
        parts.append("<h2>" + html.escape(_("{user}, {when}").format(user=(c.get("user") or {}).get("login", ""),
                                                                      when=when(c.get("created_at")))) + "</h2>")
        parts.append(mdrender.toHtml(c.get("body") or ""))
    return "\n".join(parts)


class _ThreadFrame(BrowserFrame):
    """Shared parts of the issue and pull request windows."""

    isPull = False

    def __init__(self, parent, api, owner, repo, item, extraViews=(), menus=(), onChanged=None):
        self._api, self._owner, self._repo, self.item = api, owner, repo, item
        self._onChanged = onChanged
        self._me = None
        self.conversation = View(
            _("Conversation"), _("&Comment"), self._loadConversation, self._describeComment, self._commentText,
            actions=[
                Action(_("Add comment..."), lambda c: self._addComment(), "Ctrl+R", needsItem=False),
                Action(_("Edit my comment..."), self._editComment, "Ctrl+E"),
                Action(_("Delete my comment..."), self._deleteComment, "Del"),
                SEPARATOR,
                Action(_("Copy comment text"), lambda c: copyAndSay(c.get("body") or "")),
                Action(_("Read the whole conversation as a web page"), lambda c: self._readThread(), "Ctrl+Shift+W",
                       needsItem=False),
            ],
            onActivate=lambda c: TextFrame(self, self._describeComment(c), self._commentText(c)),
            emptyText=_("No comments yet."))
        kind = _("Pull request") if self.isPull else _("Issue")
        super().__init__(parent, _("{kind} #{n}: {title}").format(kind=kind, n=item["number"],
                                                                  title=item.get("title", "")),
                         [self.conversation] + list(extraViews), extraMenus=menus)
        self.Bind(wx.EVT_CLOSE, self._closed)
        self.Show()

    def _closed(self, event):
        if self._onChanged and getattr(self, "_changed", False):
            self._onChanged()
        event.Skip()

    def markChanged(self):
        self._changed = True

    def _loadConversation(self):
        if self._me is None:
            try:
                self._me = self._api.currentUser()
            except ApiError:
                self._me = ""
        first = dict(self.item, _description=True)
        return [first] + data.listComments(self._api, self._owner, self._repo, self.item["number"])

    def _describeComment(self, c):
        if c.get("_description"):
            state = pullState(c) if self.isPull else (_("closed") if c.get("state") == "closed" else _("open"))
            return _("Description by {user}, {when} ({state})").format(
                user=(c.get("user") or {}).get("login", ""), when=when(c.get("created_at")), state=state)
        body = (c.get("body") or "").strip()
        return _("{user}, {when}: {start}").format(user=(c.get("user") or {}).get("login", ""),
                                                  when=when(c.get("created_at")),
                                                  start=body.splitlines()[0][:80] if body else "")

    def _commentText(self, c):
        if c.get("_description"):
            i = self.item
            lines = [f"#{i['number']} {i.get('title', '')}"]
            labels = labelsText(i)
            if labels:
                lines.append(_("Labels: {l}").format(l=labels))
            assignees = ", ".join(a.get("login", "") for a in i.get("assignees") or [])
            if assignees:
                lines.append(_("Assigned to: {a}").format(a=assignees))
            if i.get("milestone"):
                lines.append(_("Milestone: {m}").format(m=i["milestone"].get("title", "")))
            if i.get("locked"):
                lines.append(_("The conversation is locked."))
            lines.extend(self.extraHeader())
            return "\n".join(lines) + "\n\n" + (i.get("body") or _("(no description)"))
        return (c.get("body") or "")

    def extraHeader(self):
        return []

    def _mine(self, c):
        if c.get("_description"):
            showError(self, _("Use Edit title and description for the description."))
            return False
        if self._me and (c.get("user") or {}).get("login") != self._me:
            showError(self, _("You can change only your own comments."))
            return False
        return True

    def _addComment(self):
        text = askText(self, _("Comment"), _("Add comment"), multiline=True)
        if text and text.strip():
            runAsync(self, lambda: data.addComment(self._api, self._owner, self._repo, self.item["number"], text),
                     afterWork(self, _("Comment added."), self._afterChange))

    def _editComment(self, c):
        if not self._mine(c):
            return
        text = askText(self, _("Comment"), _("Edit comment"), default=c.get("body") or "", multiline=True)
        if text and text.strip() and text != c.get("body"):
            runAsync(self, lambda: data.editComment(self._api, self._owner, self._repo, c["id"], text),
                     afterWork(self, _("Comment changed."), self._afterChange))

    def _deleteComment(self, c):
        if not self._mine(c) or not confirm(self, _("Delete this comment? This cannot be undone.")):
            return
        runAsync(self, lambda: data.deleteComment(self._api, self._owner, self._repo, c["id"]),
                 afterWork(self, _("Comment deleted."), self._afterChange))

    def _afterChange(self):
        self.markChanged()
        self.reloadView(self.conversation)

    def _readThread(self):
        comments = [c for c in self.conversation.items if not c.get("_description")]
        showHtml(self, self.GetTitle(), threadAsHtml(self.item, comments))

    def refreshItem(self):
        def done(result, error):
            if error:
                ui.message(error)
                return
            self.item = result or self.item
            self.reloadView(self.conversation)
        getter = data.getPull if self.isPull else data.getIssue
        runAsync(self, lambda: getter(self._api, self._owner, self._repo, self.item["number"]), done)

    # shared "more" actions

    def editTitle(self):
        i = self.item
        with FormDialog(self, _("Edit title and description"), [
            ("title", "text", _("&Title"), i.get("title", "")),
            ("body", "multiline", _("&Description"), i.get("body") or ""),
        ], okLabel=_("&Save"), validate=lambda v: None if v["title"].strip() else _("The title cannot be empty.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        if self.isPull:
            work = lambda: self._api.request("PATCH", f"/repos/{self._owner}/{self._repo}/pulls/{i['number']}",  # noqa: E731
                                             body={"title": v["title"].strip(), "body": v["body"]})
        else:
            work = lambda: data.updateIssue(self._api, self._owner, self._repo, i["number"],  # noqa: E731
                                            title=v["title"].strip(), body=v["body"])
        runAsync(self, work, afterWork(self, _("Saved."), lambda: (self.markChanged(), self.refreshItem())))

    def editChoices(self, key):
        i = self.item
        if key == "labels":
            options = data.listLabels(self._api, self._owner, self._repo)
            current = [label.get("name") for label in i.get("labels") or []]
            title, label = _("Edit labels"), _("&Labels (Space to check)")
        else:
            options = data.listAssignees(self._api, self._owner, self._repo)
            current = [a.get("login") for a in i.get("assignees") or []]
            title, label = _("Edit assignees"), _("&Assigned to (Space to check)")
        if not options:
            ui.message(_("This repository has nothing to choose from."))
            return
        with FormDialog(self, title, [("values", "checklist", label, current, options)], okLabel=_("&Save")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            chosen = dlg.values()["values"]
        runAsync(self, lambda: data.updateIssue(self._api, self._owner, self._repo, i["number"], **{key: chosen}),
                 afterWork(self, _("Saved."), lambda: (self.markChanged(), self.refreshItem())))

    def toggleLock(self):
        i = self.item
        if i.get("locked"):
            work = lambda: data.setLocked(self._api, self._owner, self._repo, i["number"], False)  # noqa: E731
        else:
            pick = pickOne(self, _("Why lock the conversation?"),
                           [_("No reason given"), _("Off-topic"), _("Too heated"), _("Resolved"), _("Spam")])
            if pick is None:
                return
            reason = data.LOCK_REASONS[pick]
            work = lambda: data.setLocked(self._api, self._owner, self._repo, i["number"], True, reason)  # noqa: E731
        runAsync(self, work, afterWork(self, _("Saved."), lambda: (self.markChanged(), self.refreshItem())))

    def sharedMenuItems(self):
        return [
            Action(_("Edit title and description..."), lambda x: self.editTitle(), "Ctrl+Shift+E", needsItem=False),
            Action(_("Edit labels..."), lambda x: self.editChoices("labels"), needsItem=False),
            Action(_("Edit assignees..."), lambda x: self.editChoices("assignees"), needsItem=False),
            Action(_("Lock or unlock the conversation..."), lambda x: self.toggleLock(), needsItem=False),
            SEPARATOR,
            Action(_("Open in browser"), lambda x: openInBrowser(self.item.get("html_url")), "Ctrl+Shift+B",
                   needsItem=False),
            Action(_("Copy link"), lambda x: copyAndSay(self.item.get("html_url")), "Ctrl+Shift+L", needsItem=False),
        ]


def askCloseReason(parent):
    index = pickOne(parent, _("Why is this issue closed?"), [_("Completed"), _("Not planned")])
    return None if index is None else data.CLOSE_REASONS[index]


class IssueFrame(_ThreadFrame):
    def __init__(self, parent, api, owner, repo, issue, onChanged=None):
        self._api, self._owner, self._repo, self.item = api, owner, repo, issue
        menu = [Action(_("Close or reopen the issue..."), lambda x: self.toggleState(), "Ctrl+Shift+X",
                       needsItem=False)] + [SEPARATOR] + self.sharedMenuItems()
        super().__init__(parent, api, owner, repo, issue, menus=[(_("&Issue"), menu)], onChanged=onChanged)

    def toggleState(self):
        newState = "closed" if self.item.get("state") == "open" else "open"
        reason = ""
        if newState == "closed":
            reason = askCloseReason(self)
            if reason is None:
                return
        runAsync(self, lambda: data.setIssueState(self._api, self._owner, self._repo, self.item["number"], newState,
                                                  reason),
                 afterWork(self, _("Issue closed.") if newState == "closed" else _("Issue reopened."),
                           lambda: (self.markChanged(), self.refreshItem())))


class PullFrame(_ThreadFrame):
    isPull = True

    def __init__(self, parent, api, owner, repo, pull, onChanged=None):
        self._api, self._owner, self._repo, self.item = api, owner, repo, pull
        number = pull["number"]
        files = View(_("Files changed"), _("Changed fi&le"), lambda: data.pullFiles(api, owner, repo, number),
                     lambda f: _("{name} ({status}, {add} added, {rem} removed lines)").format(
                         name=f.get("filename", ""), status=changeStatusText(f.get("status", "")),
                         add=f.get("additions", 0), rem=f.get("deletions", 0)),
                     lambda f: f.get("patch") or _("No text diff (binary or very large file)."),
                     actions=[],
                     onActivate=lambda f: TextFrame(self, f.get("filename", ""), f.get("patch") or ""),
                     emptyText=_("No changed files."))
        self.reviews = View(_("Reviews"), _("&Review"), lambda: data.pullReviews(api, owner, repo, number),
                            lambda r: _("{user}: {state}, {when}").format(
                                user=(r.get("user") or {}).get("login", ""), state=self._reviewState(r.get("state")),
                                when=when(r.get("submitted_at"))),
                            lambda r: r.get("body") or _("(no review text)"),
                            actions=[Action(_("Submit review..."), lambda r: self.submitReview(), needsItem=False)],
                            emptyText=_("No reviews yet."))
        codeComments = View(_("Code comments"), _("Code co&mment"), lambda: data.reviewComments(api, owner, repo, number),
                            lambda c: _("{user} on {path} line {line}").format(
                                user=(c.get("user") or {}).get("login", ""), path=c.get("path", ""),
                                line=c.get("line") or c.get("original_line") or ""),
                            lambda c: data.reviewCommentsText([c]), emptyText=_("No code comments."))
        checks = View(_("Checks"), _("C&heck"), self._loadChecks, lambda c: f"{c['name']}: {self._checkState(c)}",
                      lambda c: f"{c['name']}\n{self._checkState(c)}\n{c.get('url', '')}",
                      actions=[Action(_("Open the check in the browser"), lambda c: openInBrowser(c.get("url")))],
                      emptyText=_("No checks for this pull request."))
        menu = [
            Action(_("Merge..."), lambda x: self.merge(), "Ctrl+M", needsItem=False),
            Action(_("Submit review..."), lambda x: self.submitReview(), "Ctrl+Shift+V", needsItem=False),
            Action(_("Close or reopen the pull request"), lambda x: self.toggleState(), "Ctrl+Shift+X", needsItem=False),
            SEPARATOR,
        ] + self.sharedMenuItems()
        super().__init__(parent, api, owner, repo, pull, extraViews=[files, self.reviews, codeComments, checks],
                         menus=[(_("&Pull request"), menu)], onChanged=onChanged)
        self.refreshItem()

    def _loadChecks(self):
        sha = (self.item.get("head") or {}).get("sha", "")
        return data.checkRuns(self._api, self._owner, self._repo, sha) if sha else []

    def extraHeader(self):
        p = self.item
        lines = [_("State: {s}").format(s=pullState(p)),
                 _("From {head} into {base}").format(head=(p.get("head") or {}).get("ref", ""),
                                                     base=(p.get("base") or {}).get("ref", ""))]
        if "commits" in p:
            lines.append(_("{c} commit(s), {f} changed file(s), {a} added and {d} removed lines").format(
                c=p.get("commits", 0), f=p.get("changed_files", 0), a=p.get("additions", 0), d=p.get("deletions", 0)))
        if p.get("state") == "open" and not p.get("merged"):
            if p.get("mergeable") is True:
                lines.append(_("It can be merged."))
            elif p.get("mergeable") is False:
                lines.append(_("This pull request has conflicts that must be solved first."))
        return lines

    @staticmethod
    def _reviewState(state):
        return {"APPROVED": _("approved"), "CHANGES_REQUESTED": _("changes requested"), "COMMENTED": _("commented"),
                "DISMISSED": _("dismissed"), "PENDING": _("pending")}.get(state, state or "")

    @staticmethod
    def _checkState(check):
        if check.get("status") != "completed":
            return _("running") if check.get("status") == "in_progress" else _("waiting")
        return {"success": _("passed"), "failure": _("failed"), "error": _("failed"), "cancelled": _("cancelled"),
                "skipped": _("skipped"), "neutral": _("neutral"), "timed_out": _("timed out"),
                "action_required": _("action required"), "pending": _("waiting")}.get(check.get("conclusion", ""),
                                                                                       check.get("conclusion", ""))

    def merge(self):
        from .flows import startMerge
        startMerge(self, self._api, self._owner, self._repo, self.item["number"],
                   lambda: (self.markChanged(), self.refreshItem()))

    def submitReview(self):
        with FormDialog(self, _("Submit review"), [
            ("event", "choice", _("&Review"), 0, [_("Comment"), _("Approve"), _("Request changes")]),
            ("body", "multiline", _("&Text (needed for comment and request changes)"), ""),
        ], okLabel=_("&Submit")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        event = data.REVIEW_EVENTS[v["event"]]
        runAsync(self, lambda: data.submitReview(self._api, self._owner, self._repo, self.item["number"], event,
                                                 v["body"]),
                 afterWork(self, _("Review submitted."), lambda: (self.markChanged(), self.reloadView(self.reviews))))

    def toggleState(self):
        if self.item.get("merged_at") or self.item.get("merged"):
            ui.message(_("A merged pull request cannot be reopened."))
            return
        newState = "closed" if self.item.get("state") == "open" else "open"
        runAsync(self, lambda: data.setPullState(self._api, self._owner, self._repo, self.item["number"], newState),
                 afterWork(self, _("Pull request closed.") if newState == "closed" else _("Pull request reopened."),
                           lambda: (self.markChanged(), self.refreshItem())))


def _emailVisibilityText(changed, public):
    if changed:
        return _("Email visibility changed.")
    return _("Your primary email address was already public.") if public \
        else _("Your primary email address was already private.")


def openIssueFrame(parent, api, owner, repo, issue, onChanged=None):
    """One window per issue: an issue that is open already comes to the front."""
    return openOnce(windowKey("issue", owner, repo, issue["number"]),
                    lambda: IssueFrame(parent, api, owner, repo, issue, onChanged=onChanged))


def openPullFrame(parent, api, owner, repo, pull, onChanged=None):
    return openOnce(windowKey("pull", owner, repo, pull["number"]),
                    lambda: PullFrame(parent, api, owner, repo, pull, onChanged=onChanged))


def openIssueOrPull(parent, api, owner, repo, kind, number, onChanged=None):
    key = windowKey("pull" if kind == "pull" else "issue", owner, repo, number)
    if showOpen(key):
        return  # already open: nothing is downloaded again

    def loaded(item, error):
        if error or not (item or {}).get("number"):
            showError(parent, error or _("GitHub did not send this item."))
            return
        (openPullFrame if kind == "pull" else openIssueFrame)(parent, api, owner, repo, item, onChanged=onChanged)
    getter = data.getPull if kind == "pull" else data.getIssue
    runAsync(parent, lambda: getter(api, owner, repo, number), loaded)


def openLocalCommit(parent, gitExe, repoPath, commit):
    import os
    return openOnce(windowKey("local commit", os.path.normcase(os.path.abspath(repoPath)), commit["sha"]),
                    lambda: LocalCommitFrame(parent, gitExe, repoPath, commit))


def openRemoteCommit(parent, api, owner, repo, sha):
    return openOnce(windowKey("commit", owner, repo, sha), lambda: RemoteCommitFrame(parent, api, owner, repo, sha))


def openRun(parent, api, owner, repo, run, onChanged=None):
    return openOnce(windowKey("run", owner, repo, run.get("id", "")),
                    lambda: RunFrame(parent, api, owner, repo, run, onChanged))


def openProfile(parent, api, login=None):
    """Your own profile (login None) or someone else's; one window per person."""
    return openOnce(windowKey("profile", login or "me"), lambda: ProfileFrame(parent, api, login))


# ----------------------------------------------------------------------
# commits and workflow runs
# ----------------------------------------------------------------------

class LocalCommitFrame(BrowserFrame):
    """One commit of a local repository: changed files, each file's diff, the whole commit."""

    def __init__(self, parent, gitExe, repoPath, commit):
        from .gitcli import commitDiff, commitFiles, commitMessage, fileDiff
        sha = commit["sha"]
        header = {"text": ""}

        def load():
            header["text"] = commitMessage(gitExe, repoPath, sha).strip()
            return [{"path": "", "status": "", "oldPath": "", "_header": True}] + commitFiles(gitExe, repoPath, sha)

        def describe(f):
            if f.get("_header"):
                return _("Commit message")
            text = f"{f['path']} ({changeStatusText(f['status'])})"
            return text + (" " + _("from {old}").format(old=f["oldPath"]) if f["oldPath"] else "")

        def detail(f):
            return header["text"] if f.get("_header") else fileDiff(gitExe, repoPath, sha, f["path"])

        view = View(_("Changed files"), _("&Commit"), load, describe, detail, asyncDetail=True,
                    actions=[
                        Action(_("Show the whole commit"), lambda f: TextFrame(self, commit["short"],
                                                                                 commitDiff(gitExe, repoPath, sha)),
                               "Ctrl+Shift+A", needsItem=False),
                        Action(_("Copy commit ID"), lambda f: copyAndSay(sha), needsItem=False),
                    ],
                    onActivate=lambda f: TextFrame(self, describe(f), detail(f)))
        super().__init__(parent, _("Commit {sha}: {subject}").format(sha=commit["short"], subject=commit["subject"]),
                         [view])
        self.Show()


class RemoteCommitFrame(BrowserFrame):
    """One commit on GitHub: its message and files with their diffs."""

    def __init__(self, parent, api, owner, repo, sha):
        state = {"commit": {}}

        def load():
            state["commit"] = rf.getCommit(api, owner, repo, sha)
            return [{"_header": True}] + list(state["commit"].get("files") or [])

        def describe(f):
            if f.get("_header"):
                return _("Commit message")
            return f"{f.get('filename', '')} ({changeStatusText(f.get('status', ''))})"

        def detail(f):
            if f.get("_header"):
                info = state["commit"].get("commit") or {}
                author = info.get("author") or {}
                return f"{sha}\n{author.get('name', '')} <{author.get('email', '')}>, {when(author.get('date'))}\n\n" \
                       f"{info.get('message', '')}"
            return f.get("patch") or _("No text diff (binary or very large file).")

        view = View(_("Changed files"), _("&Commit"), load, describe, detail,
                    actions=[Action(_("Show the whole commit"),
                                    lambda f: TextFrame(self, sha[:7], rf.commitText(state["commit"])), "Ctrl+Shift+A",
                                    needsItem=False),
                             Action(_("Copy commit ID"), lambda f: copyAndSay(sha), needsItem=False),
                             Action(_("Open in browser"), lambda f: openInBrowser(state["commit"].get("html_url")),
                                    "Ctrl+Shift+B", needsItem=False)],
                    onActivate=lambda f: TextFrame(self, describe(f), detail(f)))
        super().__init__(parent, _("Commit {sha}").format(sha=sha[:7]), [view])
        self.Show()


class RunFrame(BrowserFrame):
    """A workflow run: jobs with their steps; Enter reads a job's log."""

    def __init__(self, parent, api, owner, repo, run, onChanged=None):
        self._api, self._owner, self._repo, self._run = api, owner, repo, run
        self._onChanged = onChanged

        def describe(job):
            return f"{job.get('name', '')}: {resultWords(job)}"

        def detail(job):
            lines = [describe(job)]
            lines += [f"{s.get('number', '')}. {s.get('name', '')}: {resultWords(s)}" for s in job.get("steps") or []]
            return "\n".join(lines)

        view = View(_("Jobs"), _("&Job"), lambda: act.runJobs(api, owner, repo, run["id"]), describe, detail,
                    actions=[Action(_("Read the job's log"), self._log, "Ctrl+L")], onActivate=self._log,
                    statusText=lambda items: _("{name}: {result}, {n} job(s)").format(
                        name=run.get("name", ""), result=resultWords(run), n=len(items)),
                    emptyText=_("No jobs."))
        menu = [
            Action(_("Re-run all jobs"), lambda x: self._rerun(False), needsItem=False),
            Action(_("Re-run failed jobs"), lambda x: self._rerun(True), "Ctrl+Shift+R", needsItem=False),
            Action(_("Cancel the run"), lambda x: self._cancel(), needsItem=False),
            SEPARATOR,
            Action(_("Summary of all jobs and steps"), lambda x: TextFrame(self, self.GetTitle(),
                                                                          act.runSummary(run, self.view.items)),
                   "Ctrl+Shift+S", needsItem=False),
            Action(_("Open in browser"), lambda x: openInBrowser(run.get("html_url")), "Ctrl+Shift+B", needsItem=False),
        ]
        super().__init__(parent, _("Workflow run {n}: {name}").format(n=run.get("run_number", ""),
                                                                      name=run.get("name", "")),
                         [view], extraMenus=[(_("&Run"), menu)])
        self.Show()

    def _log(self, job):
        ui.message(_("Loading the log..."))
        runAsync(self, lambda: act.jobLog(self._api, self._owner, self._repo, job["id"]),
                 lambda text, error: showError(self, error) if error else TextFrame(
                     self, _("Log of {job}").format(job=job.get("name", "")), text))

    def _rerun(self, failedOnly):
        if confirm(self, _("Run the failed jobs again?") if failedOnly else _("Run all jobs again?")):
            runAsync(self, lambda: act.rerun(self._api, self._owner, self._repo, self._run["id"], failedOnly),
                     afterWork(self, _("The run was started again."), self._onChanged))

    def _cancel(self):
        if confirm(self, _("Cancel this run?")):
            runAsync(self, lambda: act.cancel(self._api, self._owner, self._repo, self._run["id"]),
                     afterWork(self, _("Cancel requested."), self._onChanged))


# ----------------------------------------------------------------------
# people
# ----------------------------------------------------------------------

def _peopleView(title, loader, parent, api):
    return View(title, _("&Person"), loader, lambda u: u.get("login", "") + (
        f" ({_('organization')})" if u.get("type") == "Organization" else ""),
                lambda u: u.get("html_url", ""),
                actions=[Action(_("Open in browser"), lambda u: openInBrowser(u.get("html_url")), "Ctrl+Shift+B"),
                         Action(_("Copy link"), lambda u: copyAndSay(u.get("html_url")), "Ctrl+Shift+L")],
                onActivate=lambda u: openProfile(parent(), api, u["login"]), emptyText=_("Nobody here."))


def _reposView(title, loader, parent, api):
    def fullName(r):
        return r.get("full_name") or r.get("nameWithOwner", "")

    def openRepo(r):
        from .repoframe import openRepository
        openRepository(parent(), slug=tuple(fullName(r).split("/", 1)))

    return View(title, _("&Repository"), loader,
                lambda r: fullName(r) + (f", {r.get('stargazers_count', 0)} " + _("stars")
                                         if "stargazers_count" in r else ""),
                lambda r: f"{fullName(r)}\n{r.get('description') or _('(no description)')}\n"
                          f"{r.get('html_url') or r.get('url', '')}",
                actions=[Action(_("Open in browser"), lambda r: openInBrowser(r.get("html_url") or r.get("url")),
                                "Ctrl+Shift+B"),
                         Action(_("Copy link"), lambda r: copyAndSay(r.get("html_url") or r.get("url")), "Ctrl+Shift+L")],
                onActivate=openRepo, emptyText=_("No repositories."))


class ProfileFrame(BrowserFrame):
    """Your own profile (login None) or someone else's."""

    def __init__(self, parent, api, login=None):
        self._api, self._login = api, login
        self._state = {"user": {}, "extras": {}, "social": [], "following": None, "me": None}
        me = lambda: self  # noqa: E731
        name = lambda: self._login or "me"  # noqa: E731

        def target():
            return None if self._own() else self._login

        self.profile = View(_("Profile"), _("&Profile line"), self._loadProfile, lambda line: line,
                            lambda line: users.describeUser(self._state["user"], self._state["extras"],
                                                           self._state["social"]),
                            actions=[Action(_("Copy the line"), lambda line: copyAndSay(line))],
                            emptyText=_("Loading..."))
        views = [
            self.profile,
            _reposView(_("Pinned repositories"), lambda: self._state["extras"].get("pinned") or [], me, api),
            View(_("Contribution graph"), _("&Contributions"),
                 lambda: users.contributionText(self._state["extras"].get("calendar") or {}).splitlines(),
                 lambda line: line, lambda line: line),
            _reposView(_("Repositories"), lambda: users.userRepositories(api, self._state["user"].get("login", "")),
                       me, api),
            _reposView(_("Starred repositories"), lambda: users.starred(api, target()), me, api),
            _peopleView(_("Followers"), lambda: users.followers(api, target()), me, api),
            _peopleView(_("Following"), lambda: users.following(api, target()), me, api),
            _peopleView(_("Organizations"), lambda: users.organizations(api, target()), me, api),
            View(_("Social media links"), _("&Link"), lambda: self._state["social"],
                 lambda l: f"{l.get('provider', '')}: {l.get('url', '')}", lambda l: l.get("url", ""),
                 actions=[Action(_("Open in browser"), lambda l: openInBrowser(l.get("url")), "Ctrl+Shift+B"),
                          Action(_("Copy link"), lambda l: copyAndSay(l.get("url")), "Ctrl+Shift+L")],
                 onActivate=lambda l: openInBrowser(l.get("url")), emptyText=_("No social media links.")),
        ]
        for view in views[1:]:
            view.autoLoad = True
        ownMenu = [
            Action(_("Edit profile (name, bio, company, location, website, X, available for hire)..."),
                   lambda x: self._editProfile(), needsItem=False, enabled=self._own),
            Action(_("Edit status..."), lambda x: self._editStatus(), needsItem=False, enabled=self._own),
            Action(_("Edit social media links..."), lambda x: self._editSocial(), needsItem=False, enabled=self._own),
            Action(_("Email visibility..."), lambda x: self._emailVisibility(), needsItem=False, enabled=self._own),
            Action(_("Change username (opens GitHub settings)"),
                   lambda x: openInBrowser("https://github.com/settings/admin"), needsItem=False, enabled=self._own),
            SEPARATOR,
            Action(_("Follow or unfollow"), lambda x: self._toggleFollow(), needsItem=False,
                   enabled=lambda: not self._own()),
            Action(_("Block or unblock this person..."), lambda x: self._toggleBlock(), needsItem=False,
                   enabled=lambda: not self._own()),
            SEPARATOR,
            Action(_("Copy details"), lambda x: copyAndSay(users.describeUser(
                self._state["user"], self._state["extras"], self._state["social"])), needsItem=False),
            Action(_("Copy link"), lambda x: copyAndSay(self._state["user"].get("html_url")), needsItem=False),
            Action(_("Open in browser"), lambda x: openInBrowser(self._state["user"].get("html_url")), needsItem=False),
        ]
        title = _("My profile") if login is None else _("Profile of {u}").format(u=login)
        super().__init__(parent, title, views, extraMenus=[(_("&Account"), ownMenu)])
        self.Show()
        del name

    def _own(self):
        return self._login is None or self._login == self._state["me"]

    def _loadProfile(self):
        s = self._state
        if s["me"] is None:
            s["me"] = self._api.currentUser()
        s["user"] = users.getUser(self._api, self._login)
        login = s["user"].get("login", "")
        try:
            s["extras"] = users.profileExtras(self._api, login) if s["user"].get("type") != "Organization" else {}
        except ApiError:
            s["extras"] = {}
        try:
            s["social"] = users.socialAccounts(self._api, None if self._own() else login)
        except ApiError:
            s["social"] = []
        if not self._own() and login:
            s["following"] = users.isFollowing(self._api, login)
        for view in self.views[1:]:
            view.loaded = False
        lines = users.describeUser(s["user"], s["extras"], s["social"]).splitlines()
        if s["following"] is not None:
            lines.append(_("You follow this person.") if s["following"] else _("You do not follow this person."))
        return [line for line in lines if line.strip()]

    def _editProfile(self):
        u = self._state["user"]
        with FormDialog(self, _("Edit profile"), [
            ("name", "text", _("&Name"), u.get("name") or ""),
            ("bio", "multiline", _("&Bio"), u.get("bio") or ""),
            ("company", "text", _("&Company"), u.get("company") or ""),
            ("location", "text", _("L&ocation"), u.get("location") or ""),
            ("blog", "text", _("&Website"), u.get("blog") or ""),
            ("twitter_username", "text", _("&X (Twitter) user name"), u.get("twitter_username") or ""),
            ("hireable", "check", _("&Available for hire"), bool(u.get("hireable"))),
        ], okLabel=_("&Save")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        runAsync(self, lambda: users.updateProfile(self._api, **v),
                 afterWork(self, _("Profile saved."), lambda: self.reloadView(self.profile)))

    def _editStatus(self):
        status = self._state["extras"].get("status") or {}
        clears = [_("Never"), _("In 30 minutes"), _("In 1 hour"), _("In 4 hours"), _("Today"), _("This week")]
        with FormDialog(self, _("Edit status"), [
            ("message", "text", _("&Message (empty to clear the status)"), status.get("message") or ""),
            ("emoji", "text", _("&Emoji code, for example :house:"), status.get("emoji") or ""),
            ("busy", "check", _("&Busy (limited availability)"), bool(status.get("indicatesLimitedAvailability"))),
            ("clear", "choice", _("&Clear status"), 0, clears),
        ], okLabel=_("&Save")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        now = datetime.now(timezone.utc)
        expires = None
        if 0 < v["clear"] < 4:
            expires = (now + [None, timedelta(minutes=30), timedelta(hours=1), timedelta(hours=4)][v["clear"]])
            expires = expires.strftime("%Y-%m-%dT%H:%M:%SZ")
        elif v["clear"] in (4, 5):
            # the end of today / this week where you are, not in London (2.9.0)
            local = datetime.now().astimezone()
            if v["clear"] == 4:
                end = local.replace(hour=23, minute=59, second=0, microsecond=0)
            else:
                end = (local + timedelta(days=7 - local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
            expires = end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        runAsync(self, lambda: users.setStatus(self._api, v["message"].strip(), v["emoji"].strip(), v["busy"], expires),
                 afterWork(self, _("Status saved."), lambda: self.reloadView(self.profile)))

    def _editSocial(self):
        current = "\n".join(l.get("url", "") for l in self._state["social"])
        text = askText(self, _("One web address per line, up to four"), _("Social media links"), default=current,
                       multiline=True)
        if text is not None:
            runAsync(self, lambda: users.setSocialAccounts(self._api, text.splitlines()),
                     afterWork(self, _("Social media links saved."), lambda: self.reloadView(self.profile)))

    def _emailVisibility(self):
        index = pickOne(self, _("Show your primary email address on your profile?"),
                        [_("Make it public"), _("Make it private")])
        if index is not None:
            runAsync(self, lambda: users.setEmailVisibility(self._api, index == 0),
                     afterWork(self, lambda changed: _emailVisibilityText(changed, index == 0),
                               lambda: self.reloadView(self.profile)))

    def _toggleFollow(self):
        login, following = self._state["user"].get("login", ""), self._state["following"]
        runAsync(self, lambda: users.setFollowing(self._api, login, not following),
                 afterWork(self, _("No longer following {u}.").format(u=login) if following
                           else _("Following {u}.").format(u=login), lambda: self.reloadView(self.profile)))

    def _toggleBlock(self):
        login = self._state["user"].get("login", "")

        def work():
            blocked = login in [u.get("login") for u in users.blockedUsers(self._api)]
            return blocked

        def decided(blocked, error):
            if error:
                showError(self, error)
                return
            question = _("Unblock {u}?") if blocked else _("Block {u}? They can no longer follow you or interact with "
                                                           "your repositories.")
            if confirm(self, question.format(u=login)):
                runAsync(self, lambda: users.setBlocked(self._api, login, not blocked),
                         afterWork(self, _("Unblocked.") if blocked else _("Blocked.")))
        runAsync(self, work, decided)


# ----------------------------------------------------------------------
# GitHub settings
# ----------------------------------------------------------------------

class SettingsFrame(BrowserFrame):
    """GitHub's account settings, one view per section; each section has its own menu."""

    def __init__(self, parent, api):
        self._api = api
        self._me = None
        keyViews = [self._keysView(kind, title) for kind, title in (("ssh", _("SSH keys")),
                                                                     ("signing", _("SSH signing keys")),
                                                                     ("gpg", _("GPG keys")))]
        self.emails = View(_("Email addresses"), _("E&mail"), lambda: users.emails(api),
                           lambda e: e["email"] + "".join(f", {w}" for w, f in ((_("primary"), e.get("primary")),
                                                                               (_("verified"), e.get("verified")),
                                                                               (_("public"),
                                                                                e.get("visibility") == "public")) if f),
                           lambda e: e["email"],
                           actions=[Action(_("Add an email address..."), lambda e: self._addEmail(), "Ctrl+N",
                                           needsItem=False),
                                    Action(_("Delete the address..."), self._deleteEmail, "Del"),
                                    Action(_("Make the primary address public or private..."),
                                           lambda e: self._visibility(), needsItem=False)],
                           emptyText=_("No addresses."))
        views = [self.emails] + keyViews + [
            View(_("Organization memberships"), _("&Membership"), lambda: users.orgMemberships(api),
                 lambda m: f"{m['organization']['login']} ({m.get('role', '')}, {m.get('state', '')})",
                 lambda m: m["organization"].get("description") or "",
                 actions=[Action(_("Accept the invitation"), self._acceptOrg),
                          Action(_("Show or hide on my profile..."), self._publicity)],
                 emptyText=_("No organization memberships.")),
            View(_("Repository invitations"), _("&Invitation"), lambda: users.repoInvitations(api),
                 lambda i: _("{repo} from {user}").format(repo=(i.get("repository") or {}).get("full_name", ""),
                                                         user=(i.get("inviter") or {}).get("login", "")),
                 lambda i: i.get("permissions", ""),
                 actions=[Action(_("Accept"), lambda i: self._answer(i, True), "Ctrl+Shift+A"),
                          Action(_("Decline"), lambda i: self._answer(i, False), "Del")],
                 emptyText=_("No invitations.")),
            View(_("Blocked users"), _("&Blocked user"), lambda: users.blockedUsers(api), lambda u: u["login"],
                 lambda u: u.get("html_url", ""),
                 actions=[Action(_("Block a person..."), lambda u: self._block(), "Ctrl+N", needsItem=False),
                          Action(_("Unblock"), lambda u: self._unblock(u), "Del")],
                 emptyText=_("Nobody is blocked.")),
            View(_("Watched repositories"), _("Watc&hed repository"), lambda: users.watchedRepositories(api),
                 lambda r: r["full_name"], lambda r: r.get("description") or "",
                 actions=[Action(_("Stop watching"), self._unwatch, "Del")],
                 emptyText=_("You watch no repositories.")),
            _peopleView(_("Followers"), lambda: users.followers(api), lambda: self, api),
            _peopleView(_("Following"), lambda: users.following(api), lambda: self, api),
        ]
        menu = [
            Action(_("Public profile..."), lambda x: openProfile(self, api), needsItem=False),
            Action(_("Account overview and plan"), lambda x: self._overview(), needsItem=False),
            Action(_("Temporary interaction limits..."), lambda x: self._limits(), needsItem=False),
            Action(_("API limits"), lambda x: self._apiLimits(), needsItem=False),
            SEPARATOR,
            ((_("More settings on GitHub.com")), [Action(label, lambda x, u=url: openInBrowser(u), needsItem=False)
                                                  for label, url in users.SETTINGS_PAGES]),
        ]
        super().__init__(parent, _("GitHub settings"), views, extraMenus=[(_("&Settings"), menu)])
        self.Show()

    def _keysView(self, kind, title):
        def add(_item):
            with FormDialog(self, _("Add key"), [("title", "text", _("&Title or name"), ""),
                                                 ("key", "multiline", _("&Public key (paste it)"), "")],
                            okLabel=_("&Add")) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return False
                v = dlg.values()
            users.addKey(self._api, kind, v["title"], v["key"])
            ui.message(_("Key added."))
            return True

        def delete(key):
            if not confirm(self, _("Delete this key from GitHub? Computers that use it can no longer connect.")):
                return False
            users.deleteKey(self._api, kind, key["id"])
            ui.message(_("Key deleted."))
            return True

        return View(title, _("&Key"), lambda: users.listKeys(self._api, kind), lambda k: users.describeKey(kind, k),
                    lambda k: k.get("key") or k.get("public_key") or k.get("raw_key") or "",
                    actions=[Action(_("Add key..."), add, "Ctrl+N", needsItem=False), Action(_("Delete key..."), delete, "Del"),
                             Action(_("Copy key"), lambda k: copyAndSay(k.get("key") or k.get("raw_key")))],
                    emptyText=_("No keys."))

    def _addEmail(self):
        address = askText(self, _("Email address"), _("Add email address"))
        if address:
            users.addEmail(self._api, address)
            ui.message(_("Added. GitHub sends a message to confirm it."))
            return True

    def _deleteEmail(self, e):
        if e.get("primary"):
            showError(self, _("The primary address cannot be deleted. Make another address primary on GitHub first."))
            return False
        if confirm(self, _("Delete {a} from your account?").format(a=e["email"])):
            users.deleteEmail(self._api, e["email"])
            return True

    def _visibility(self):
        index = pickOne(self, _("Show your primary email address on your profile?"),
                        [_("Make it public"), _("Make it private")])
        if index is not None:
            ui.message(_emailVisibilityText(users.setEmailVisibility(self._api, index == 0), index == 0))
            return True

    def _acceptOrg(self, m):
        if m.get("state") != "pending":
            ui.message(_("This membership is already active."))
            return False
        users.acceptOrgInvitation(self._api, m["organization"]["login"])
        ui.message(_("Invitation accepted."))
        return True

    def _publicity(self, m):
        index = pickOne(self, _("Show this membership on your profile?"), [_("Public"), _("Private")])
        if index is not None:
            users.setMembershipPublic(self._api, m["organization"]["login"], self._api.currentUser(), index == 0)
            ui.message(_("Saved."))

    def _answer(self, inv, accept):
        # Del declines: ask first, because a declined invitation cannot be taken back (2.9.0)
        if not accept and not confirm(self, _("Decline the invitation to {repo}? It cannot be accepted later.").format(
                repo=(inv.get("repository") or {}).get("full_name", ""))):
            return False
        users.answerRepoInvitation(self._api, inv["id"], accept)
        ui.message(_("Invitation accepted.") if accept else _("Invitation declined."))
        return True

    def _block(self):
        login = askText(self, _("User name to block"), _("Block a person"))
        if login:
            users.setBlocked(self._api, login, True)
            ui.message(_("Blocked."))
            return True

    def _unblock(self, u):
        if not confirm(self, _("Unblock {name}?").format(name=u["login"])):
            return False
        users.setBlocked(self._api, u["login"], False)
        ui.message(_("Unblocked."))
        return True

    def _unwatch(self, r):
        if not confirm(self, _("Stop watching {r}?").format(r=r["full_name"])):
            return False
        users.unwatch(self._api, r["full_name"])
        ui.message(_("You no longer watch {r}.").format(r=r["full_name"]))
        return True

    def _overview(self):
        def done(u, error):
            if error:
                showError(self, error)
                return
            plan = u.get("plan") or {}
            showInfo(self, "\n".join([
                _("Plan: {p}").format(p=plan.get("name", "")),
                _("Two-factor authentication: {s}").format(s=_("on") if u.get("two_factor_authentication") else _("off")),
                _("Disk space used: {n} KB").format(n=u.get("disk_usage", 0)),
                _("Private repositories: {n}").format(n=u.get("total_private_repos", 0)),
                _("Private repository limit: {n}").format(n=plan.get("private_repos", "")),
                _("Collaborators limit: {n}").format(n=plan.get("collaborators", ""))]), _("Account overview and plan"))
        runAsync(self, lambda: users.getUser(self._api), done)

    def _limits(self):
        current = users.interactionLimit(self._api)
        text = (_("Now: {limit}, until {until}").format(limit=current.get("limit", ""),
                                                       until=(current.get("expires_at") or "")[:16])
                if current else _("No limit is set now."))
        with FormDialog(self, _("Temporary interaction limits"), [
            ("info", "info", _("Current limit"), text),
            ("limit", "choice", _("&Who can interact with your public repositories"), 0,
             [_("Remove the limit"), _("Only existing users"), _("Only contributors"), _("Only collaborators")]),
            ("expiry", "choice", _("&For how long"), 0, [_("24 hours"), _("3 days"), _("1 week"), _("1 month"),
                                                        _("6 months")]),
        ], okLabel=_("&Save")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        if v["limit"] == 0:
            users.removeInteractionLimit(self._api)
        else:
            users.setInteractionLimit(self._api, users.INTERACTION_LIMITS[v["limit"] - 1],
                                      users.INTERACTION_EXPIRY[v["expiry"]])
        ui.message(_("Saved."))

    def _apiLimits(self):
        def done(core, error):
            if error:
                showError(self, error)
                return
            reset = datetime.fromtimestamp(core.get("reset", 0)).strftime("%H:%M") if core.get("reset") else ""
            showInfo(self, _("{left} of {limit} requests left. The count starts again at {reset}.").format(
                left=core.get("remaining", "?"), limit=core.get("limit", "?"), reset=reset), _("API limits"))
        runAsync(self, self._api.rateLimit, done)
