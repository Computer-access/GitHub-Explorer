# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""The repository window's GitHub Desktop options for a local repository (menus and dialogs).

Used by RepoFrame as a mixin: it needs self.git, self.path, self.owner, self.repo, self.api, self.say,
self._refreshLocal and the local views. The git work itself is in localgit.py.
"""

import os
import subprocess

import ui
import wx

from . import appstate
from . import localgit as lg
from . import mergedbranches as mb
from .browser import SEPARATOR, Action, BrowserFrame, View
from .common import runAsync
from .forms import FormDialog, askText, confirm, pickOne, showError
from .gitcli import (GitError, addAndCommit, currentBranch, getStatus, hasCommits, listBranches,
                     listRemoteBranches, localChanges, remotes, switchBranch)
from .githubApi import ApiError


def operationText(op):
    return {"merge": _("the merge"), "revert": _("the revert"), "cherry-pick": _("the copy of a commit"),
            "rebase": _("the rebase")}.get(op, op)


class LocalWorkMixin:

    # ----------------------------------------------------------------
    # menu entries
    # ----------------------------------------------------------------

    def _localRepositoryActions(self):
        """Repository menu entries for a local repository (after Commit all changes)."""
        local = lambda: bool(self.path and self.git)  # noqa: E731
        busy = lambda: bool(self.path and self.git and lg.operationInProgress(self.git, self.path))  # noqa: E731
        return [
            Action(_("Undo the last commit"), lambda x: self._undoLastCommit(), "Ctrl+Z", needsItem=False,
                   enabled=local),
            Action(_("Change the last commit (amend)..."), lambda x: self._amendLastCommit(), needsItem=False,
                   enabled=local),
            Action(_("Leave changes aside (stash)..."), lambda x: self._stash(), needsItem=False,
                   enabled=local),
            Action(_("Changes left aside (stashes)..."), lambda x: self._stashesWindow(), needsItem=False,
                   enabled=local),
            Action(_("Merge a branch into the current branch..."), lambda x: self._mergeDialog(),
                   needsItem=False, enabled=local),
            Action(_("Update from the main branch"), lambda x: self._updateFromMain(), needsItem=False,
                   enabled=lambda: bool(self.path and self.git and self.owner)),
            Action(_("Finish the merge (after fixing conflicts)"), lambda x: self._finishOperation(),
                   needsItem=False, enabled=busy),
            Action(_("Cancel the merge"), lambda x: self._abortOperation(), needsItem=False, enabled=busy),
            Action(_("Open a command prompt here"), lambda x: self._commandPrompt(), needsItem=False, enabled=local),
        ]

    def _changesActions(self):
        conflict = lambda: (self.selectedItem() or {}).get("status") == "conflict"  # noqa: E731
        return [
            Action(_("Commit some files..."), lambda c: self._commitSome(), needsItem=False),
            Action(_("Discard the changes of this file..."), self._discardOne, "Del"),
            Action(_("Discard all changes..."), lambda c: self._discardAll(), "Ctrl+Shift+Del", needsItem=False),
            Action(_("Ignore this file (add to .gitignore)..."), self._ignore),
            Action(_("Leave changes aside (stash)..."), lambda c: self._stash(), needsItem=False),
            SEPARATOR,
            Action(_("Conflict: use my version"), lambda c: self._resolve(c, mine=True), enabled=conflict),
            Action(_("Conflict: use their version"), lambda c: self._resolve(c, mine=False), enabled=conflict),
            Action(_("Conflict: mark as fixed (after editing)"), self._markResolved, enabled=conflict),
        ]

    def _commitsActions(self):
        return [
            Action(_("Revert this commit (a new commit that takes it back)..."), self._revert),
            Action(_("Copy this commit to the current branch (cherry-pick)..."), self._cherryPick),
            Action(_("Create a tag on this commit..."), self._tagCommit, "Ctrl+T"),
        ]

    def _refsActions(self):
        kind = lambda *kinds: lambda: (self.selectedItem() or ("",))[0] in kinds  # noqa: E731
        return [
            Action(_("Merge into the current branch"), self._mergeRef, enabled=kind("branch", "remote")),
            Action(_("Rename the branch..."), self._renameRef, "F2", enabled=kind("branch")),
            Action(_("Delete..."), self._deleteRef, "Del"),
            Action(_("Delete merged branches..."), lambda r: self._deleteMerged(), needsItem=False),
            Action(_("Send the tag to GitHub"), self._pushTag, enabled=kind("tag")),
        ]

    # ----------------------------------------------------------------
    # helpers
    # ----------------------------------------------------------------

    def _afterStep(self, text=None):
        """Refresh after a git step; when a step waits for conflict fixes, go to the Changes view."""
        self._refreshLocal()
        if text:
            self.say(text)
        if lg.operationInProgress(self.git, self.path):
            self.showViewByTitle(_("Changes"))

    def _gitStep(self, work, okText):
        """Run a local git step; on a conflict explain it and show the Changes view."""
        try:
            result = work()
        except lg.ConflictError as error:
            self._afterStep()
            showError(self, _("Both sides changed the same lines in {n} file(s): {files}.\n\nIn the Changes view, "
                              "choose for each file: use my version, use their version, or edit it and mark it as "
                              "fixed. Then use Repository, Finish the merge. Or use Repository, Cancel the merge "
                              "to go back.").format(n=len(error.files), files=", ".join(error.files[:8])))
            return None
        self._afterStep(okText(result) if callable(okText) else okText)
        return result

    def _asyncStep(self, work, okText):
        def done(result, error):
            if error:
                self._afterStep()
                showError(self, error)
                return
            self._afterStep(okText(result) if callable(okText) else okText)
        runAsync(self, work, done)

    def _mainBranch(self):
        info = getattr(self, "info", None) or {}
        if info.get("default_branch"):
            return info["default_branch"]
        names = [n for n, _c in listBranches(self.git, self.path)]
        return "main" if "main" in names or "master" not in names else "master"

    # ----------------------------------------------------------------
    # switching branches with changes (as GitHub Desktop asks)
    # ----------------------------------------------------------------

    def _switchSafely(self, name):
        current = currentBranch(self.git, self.path)
        if not getStatus(self.git, self.path).hasChanges:
            switchBranch(self.git, self.path, name)
            left = lg.stashLeftOn(self.git, self.path, name)
        else:
            index = pickOne(self, _("You have changes that are not committed. What should happen to them?"), [
                _("Leave them on {current} (they come back when you switch back)").format(current=current),
                _("Bring them to {name}").format(name=name)])
            if index is None:
                return
            left = lg.switchWithChanges(self.git, self.path, name, leave=(index == 0))
        self.say(_("Switched to {b}.").format(b=name))
        if left and confirm(self, _("You left changes on {b} earlier. Put them back now?").format(b=name)):
            self._gitStep(lambda: lg.restoreStash(self.git, self.path, left["ref"]), _("Your changes are back."))
        self._refreshLocal()

    # ----------------------------------------------------------------
    # changes
    # ----------------------------------------------------------------

    def _commitSome(self):
        changes = localChanges(self.git, self.path)
        if not changes:
            ui.message(_("No local changes."))
            return
        names = [c["path"] for c in changes]
        with FormDialog(self, _("Commit some files"), [
            ("files", "checklist", _("&Files to commit (Space to check or uncheck)"), names, names),
            ("message", "multiline", _("&What did you change? (the commit message)"), ""),
        ], okLabel=_("&Commit"), validate=lambda v: _("Check at least one file.") if not v["files"] else (
                None if v["message"].strip() else _("Write a short message first."))) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        from . import flows
        if not flows.ensureIdentity(self, self.path):
            return
        paths = list(v["files"])
        for c in changes:
            if c["path"] in paths and c.get("oldPath"):
                paths.append(c["oldPath"])
        addAndCommit(self.git, self.path, v["message"].strip(), paths=paths)
        self.say(_("{n} file(s) committed. To put it on GitHub, use Send changes to GitHub (Ctrl+Shift+U).").format(
            n=len(v["files"])))
        self._refreshLocal()

    def _discardOne(self, change):
        if confirm(self, _("Discard the changes of {path}? The changed file goes to the Recycle Bin, and the file "
                           "is put back as in the last commit.").format(path=change["path"])):
            lg.discardChanges(self.git, self.path, [change])
            self.say(_("Changes discarded. The changed file is in the Recycle Bin."))
            self._refreshLocal()

    def _discardAll(self):
        changes = localChanges(self.git, self.path)
        if not changes:
            ui.message(_("No local changes."))
            return
        if confirm(self, _("Discard all changes in {n} file(s)? The changed files go to the Recycle Bin, and the "
                           "files are put back as in the last commit.").format(n=len(changes))):
            lg.discardChanges(self.git, self.path, changes)
            self.say(_("All changes discarded. The changed files are in the Recycle Bin."))
            self._refreshLocal()

    def _ignore(self, change):
        name = change["path"]
        ext = os.path.splitext(name)[1]
        choices = [name] + ([f"*{ext}"] if ext else [])
        folder = name.rsplit("/", 1)[0] + "/" if "/" in name else ""
        if folder:
            choices.append(folder)
        index = pickOne(self, _("What should Git ignore from now on?"), [
            _("This file: {p}").format(p=choices[0])] + ([_("All {ext} files").format(ext=f"*{ext}")] if ext else [])
            + ([_("The whole folder {f}").format(f=folder)] if folder else []))
        if index is None:
            return
        tracked = lg.ignorePath(self.git, self.path, choices[index])
        text = _("{p} added to .gitignore.").format(p=choices[index])
        if tracked and confirm(self, text + " " + _("It is already in the repository. Remove it from the "
                                                    "repository but keep it on this computer?")):
            lg.stopTracking(self.git, self.path, choices[index])
        self.say(text)
        self._refreshLocal()

    def _stash(self):
        if not getStatus(self.git, self.path).hasChanges:
            ui.message(_("There are no changes to leave aside."))
            return
        message = askText(self, _("A short note to find these changes again (optional)"),
                          _("Leave changes aside (stash)"))
        if message is None:
            return
        lg.stashChanges(self.git, self.path, message)
        self.say(_("Changes left aside. Bring them back with Repository, Changes left aside."))
        self._refreshLocal()

    def _stashesWindow(self):
        git, path = self.git, self.path

        def restore(stash):
            ok = self._gitStep(lambda: lg.restoreStash(git, path, stash["ref"]) or True, _("Your changes are back."))
            return bool(ok)

        def drop(stash):
            if confirm(frame, _("Delete these changes for good? {m}").format(m=stash["message"])):
                lg.dropStash(git, path, stash["ref"])
                frame.say(_("Deleted."))
                return True

        view = View(_("Changes left aside"), _("&Stash"), lambda: lg.listStashes(git, path),
                    lambda s: f"{s['message']} ({s['when']})",
                    lambda s: _("Changes left aside {when}: {m}. Press Enter to put them back.").format(
                        when=s["when"], m=s["message"]),
                    actions=[Action(_("Put back (restore)"), restore, "Ctrl+R"),
                             Action(_("Delete for good..."), drop, "Del")],
                    onActivate=lambda s: restore(s) and frame.reload(),
                    emptyText=_("No changes are left aside."))
        frame = BrowserFrame(self, _("Changes left aside"), [view])
        frame.Show()

    # ----------------------------------------------------------------
    # conflicts and merges
    # ----------------------------------------------------------------

    def _resolve(self, change, mine):
        lg.useVersion(self.git, self.path, change["path"], mine=mine)
        left = lg.conflictFiles(self.git, self.path)
        self.say((_("My version kept.") if mine else _("Their version taken.")) + " " + (
            _("{n} conflict(s) left.").format(n=len(left)) if left else
            _("No conflicts left. Use Repository, Finish the merge.")))
        return True

    def _markResolved(self, change):
        lg.markResolved(self.git, self.path, change["path"])
        left = lg.conflictFiles(self.git, self.path)
        self.say(_("Marked as fixed.") + " " + (_("{n} conflict(s) left.").format(n=len(left)) if left else
                                                 _("No conflicts left. Use Repository, Finish the merge.")))
        return True

    def _finishOperation(self):
        op = lg.operationInProgress(self.git, self.path)
        self._gitStep(lambda: lg.finishOperation(self.git, self.path),
                      lambda r: _("Finished {what}. Send it to GitHub with Send changes to GitHub.").format(
                          what=operationText(op)))

    def _abortOperation(self):
        op = lg.operationInProgress(self.git, self.path)
        if confirm(self, _("Cancel {what}? Everything goes back to how it was before it started.").format(
                what=operationText(op))):
            lg.abortOperation(self.git, self.path)
            self._afterStep(_("Cancelled."))

    def _mergeDialog(self):
        current = currentBranch(self.git, self.path)
        refs = [n for n, c in listBranches(self.git, self.path) if not c]
        refs += [r for r in listRemoteBranches(self.git, self.path) if r.split("/", 1)[1] != current]
        if not refs:
            ui.message(_("There is no other branch."))
            return
        index = pickOne(self, _("Merge which branch into {current}?").format(current=current), refs)
        if index is not None:
            self._gitStep(lambda: lg.mergeBranch(self.git, self.path, refs[index]), lambda text: text)

    def _mergeRef(self, ref):
        if ref[0] == "branch" and ref[2]:
            ui.message(_("This is already the current branch."))
            return
        self._gitStep(lambda: lg.mergeBranch(self.git, self.path, ref[1]), lambda text: text)

    def _updateFromMain(self):
        main = self._mainBranch()
        remote = "upstream" if "upstream" in self._remoteNames() else "origin"
        token = appstate.token()
        self.say(_("Getting {remote}/{branch} and merging it into the current branch...").format(remote=remote,
                                                                                               branch=main))
        self._asyncStep(lambda: self._updateWork(remote, main, token), lambda text: text)

    def _updateWork(self, remote, branch, token):
        try:
            return lg.updateFromBranch(self.git, self.path, remote, branch, token)
        except lg.ConflictError as error:
            raise GitError(_("Both sides changed the same lines in {n} file(s): {files}. Fix them in the Changes "
                             "view, then use Repository, Finish the merge.").format(
                n=len(error.files), files=", ".join(error.files[:8]))) from None

    def _remoteNames(self):
        return remotes(self.git, self.path)

    # ----------------------------------------------------------------
    # the last commit
    # ----------------------------------------------------------------

    def _undoLastCommit(self):
        message = lg.lastCommitMessage(self.git, self.path) if self._hasCommit() else ""
        if not message:
            ui.message(_("This repository has no commits yet."))
            return
        if confirm(self, _("Undo the last commit \"{m}\"? Its changes stay in your files, so you can commit them "
                           "again.").format(m=message.splitlines()[0])):
            lg.undoLastCommit(self.git, self.path)
            self.say(_("The last commit is undone; its changes are in the Changes view."))
            self._refreshLocal()

    def _hasCommit(self):
        return hasCommits(self.git, self.path)

    def _amendLastCommit(self):
        if not self._hasCommit():
            ui.message(_("This repository has no commits yet."))
            return
        if lg.lastCommitIsSent(self.git, self.path):
            showError(self, _("The last commit is already on GitHub, so it cannot be changed here."))
            return
        changed = getStatus(self.git, self.path).hasChanges
        fields = [("message", "multiline", _("&Commit message"), lg.lastCommitMessage(self.git, self.path))]
        if changed:
            fields.append(("include", "check", _("&Add the current changes to this commit"), True))
        with FormDialog(self, _("Change the last commit"), fields, okLabel=_("&Change"),
                        validate=lambda v: None if v["message"].strip() else _("Write a short message first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        lg.amendLastCommit(self.git, self.path, v["message"], includeChanges=v.get("include", False))
        self.say(_("The last commit is changed."))
        self._refreshLocal()

    # ----------------------------------------------------------------
    # commits, branches and tags
    # ----------------------------------------------------------------

    def _revert(self, commit):
        if confirm(self, _("Make a new commit that takes back \"{s}\"? The old commit stays in the history.").format(
                s=commit["subject"])):
            self._gitStep(lambda: lg.revertCommit(self.git, self.path, commit["sha"]),
                          _("Reverted. Send it to GitHub with Send changes to GitHub."))

    def _cherryPick(self, commit):
        current = currentBranch(self.git, self.path)
        if confirm(self, _("Copy the commit \"{s}\" to the branch {b}?").format(s=commit["subject"], b=current)):
            self._gitStep(lambda: lg.cherryPick(self.git, self.path, commit["sha"]),
                          _("The commit is copied to {b}.").format(b=current))

    def _tagCommit(self, commit):
        with FormDialog(self, _("Create a tag"), [
            ("name", "text", _("&Tag name, for example v1.2.0"), ""),
            ("message", "text", _("&Message (optional)"), ""),
            ("push", "check", _("&Send the tag to GitHub now"), bool(self.owner)),
        ], okLabel=_("C&reate"), validate=lambda v: None if v["name"].strip() else _("Type a name first.")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            v = dlg.values()
        name = v["name"].strip()
        lg.createTag(self.git, self.path, name, commit["sha"], v["message"])
        if v["push"] and self.owner:
            token = appstate.token()
            self._asyncStep(lambda: lg.pushTag(self.git, self.path, name, token=token),
                            _("Tag {t} created and sent to GitHub.").format(t=name))
        else:
            self._afterStep(_("Tag {t} created.").format(t=name))

    def _pushTag(self, ref):
        token = appstate.token()
        self._asyncStep(lambda: lg.pushTag(self.git, self.path, ref[1], token=token),
                        _("Tag {t} sent to GitHub.").format(t=ref[1]))

    def _renameRef(self, ref):
        new = askText(self, _("New name of the branch {b}").format(b=ref[1]), _("Rename the branch"), default=ref[1])
        if new and new.strip() and new.strip() != ref[1]:
            lg.renameBranch(self.git, self.path, ref[1], new.strip())
            self.say(_("Renamed to {b}. On GitHub the old name stays until you delete it there.").format(
                b=new.strip()))
            return True

    def _deleteRef(self, ref):
        kind, name = ref[0], ref[1]
        if kind == "tag":
            if not confirm(self, _("Delete the tag {t} on this computer?").format(t=name)):
                return
            lg.deleteTag(self.git, self.path, name)
            self.say(_("Tag deleted."))
            if self.owner and confirm(self, _("Delete the tag {t} on GitHub too?").format(t=name)):
                token = appstate.token()
                self._asyncStep(lambda: lg.deleteRemoteTag(self.git, self.path, name, token=token),
                                _("Tag deleted on GitHub too."))
            return True
        if kind == "remote":
            self._deleteOnGitHub(name)
            return
        if not confirm(self, _("Delete the branch {b} on this computer?").format(b=name)):
            return
        try:
            lg.deleteBranch(self.git, self.path, name)
        except GitError as error:
            if not getattr(error, "notMerged", False):
                raise
            # a pull request merged with Squash or Rebase: git does not see that the work is in the main branch
            number = self._mergedBy(name, f"refs/heads/{name}")
            if number:
                self.say(_("Pull request #{n} merged this branch, so nothing is lost.").format(n=number))
            elif not confirm(self, _("The branch {b} has commits that are on no other branch; they would be lost. "
                                   "Delete it anyway?").format(b=name)):
                return
            lg.deleteBranch(self.git, self.path, name, force=True)
        self.say(_("Branch deleted."))
        remote = self._trackedRemote(name)
        if remote and confirm(self, _("Delete the branch {b} on GitHub too ({r})?").format(b=name, r=remote) + "\n" +
                              self._whatIsLost(remote, name)):
            token = appstate.token()
            self._asyncStep(lambda: lg.deleteRemoteBranch(self.git, self.path, remote, name, token),
                            _("Branch deleted on GitHub too."))
        return True

    def _mergedBy(self, branch, ref):
        """The merged pull request that holds this branch as it is now, or None (also when GitHub cannot say)."""
        if not self.api:
            return None
        try:
            return mb.mergedPull(self.api, (self.owner, self.repo), getattr(self, "info", None), branch,
                                 lg.runGit(self.git, ["rev-parse", ref], self.path).strip())
        except (GitError, ApiError):
            return None

    def _whatIsLost(self, remote, branch):
        """For the question before a branch on GitHub goes: is its work in the main branch?"""
        main, ref = self._mainBranch(), f"refs/remotes/{remote}/{branch}"
        if mb.contains(self.git, self.path, f"refs/remotes/{remote}/{main}", ref):
            return _("All its commits are in {main}, so nothing is lost.").format(main=main)
        number = self._mergedBy(branch, ref) if remote == "origin" else None
        if number:
            return _("Pull request #{n} merged it, so nothing is lost.").format(n=number)
        return _("No merged pull request holds all its commits. Commits that are only on this branch would be lost.")

    def _deleteOnGitHub(self, ref):
        """Delete on a line "Remote branch: origin/name"."""
        remote, _sep, branch = ref.partition("/")
        if branch == self._mainBranch():
            showError(self, _("{b} is the main branch, so it cannot be deleted.").format(b=branch))
            return
        if confirm(self, _("Delete the branch {b} on GitHub ({r})?").format(b=branch, r=remote) + "\n" +
                   self._whatIsLost(remote, branch)):
            token = appstate.token()
            self._asyncStep(lambda: lg.deleteRemoteBranch(self.git, self.path, remote, branch, token),
                            _("Branch deleted on GitHub."))

    def _trackedRemote(self, name):
        """The remote that has a branch of this name (as of the last update), or ""."""
        for ref in listRemoteBranches(self.git, self.path):
            remote, _sep, branch = ref.partition("/")
            if branch == name and remote in ("origin", "fork"):
                return remote
        return ""

    # ----------------------------------------------------------------
    # pull requests and tools
    # ----------------------------------------------------------------

    def _checkoutPull(self, pull):
        if not self.path:
            showError(self, _("This repository is not on this computer. Clone it first."))
            return
        number = pull["number"]
        token = appstate.token()
        self.say(_("Getting pull request #{n}...").format(n=number))
        self._asyncStep(lambda: lg.checkoutPull(self.git, self.path, self.owner, self.repo, number, token),
                        lambda branch: _("Pull request #{n} is on this computer as the branch {b}; you are on it "
                                         "now. Switch back to your branch when you are done.").format(n=number,
                                                                                                    b=branch))

    def _commandPrompt(self):
        env = os.environ.copy()
        if self.git:
            env["PATH"] = str(os.path.dirname(str(self.git))) + os.pathsep + env.get("PATH", "")
        subprocess.Popen(["cmd.exe"], cwd=self.path, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)

    def _localStatusLine(self):
        """For the Changes view's status bar: branch, and a waiting merge."""
        op = lg.operationInProgress(self.git, self.path)
        branch = currentBranch(self.git, self.path) or _("no branch")
        text = _("Branch {b}").format(b=branch)
        if op:
            text += ", " + _("{what} is waiting: fix the conflicts, then Repository, Finish the merge").format(
                what=operationText(op))
        stashes = len(lg.listStashes(self.git, self.path))
        if stashes:
            text += ", " + _("{n} change set(s) left aside").format(n=stashes)
        return text

