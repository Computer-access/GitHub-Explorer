# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Repository, Delete merged branches: one list of what can go, on GitHub and on this computer, one question,
one report (2.15.0). What counts as merged is in mergedbranches.py."""

import ui
import wx

from . import appstate
from . import mergedbranches as mb
from . import repos as repoApi
from .common import runAsync
from .forms import FormDialog, confirm, showError, showInfo

LISTED = 40     # so many names at most in a question or a report


def rowText(row, default):
    """A branch as one line: its name, where it is, and why it can go."""
    where = _("on GitHub and on this computer") if row["github"] and row["local"] else (
        _("on GitHub") if row["github"] else _("on this computer"))
    if row["pull"]:
        why = _("merged by pull request #{n}").format(n=row["pull"])
    elif row["empty"]:
        why = _("no commits of its own yet, perhaps a new branch")
    else:
        why = _("all its commits are in {main}").format(main=default)
    return f"{row['name']}, {where}, {why}"


def keptText(entry, default):
    """Why a branch is not offered."""
    reason, number = entry["reason"], entry.get("pull")
    text = {
        mb.PROTECTED: _("protected on GitHub"),
        mb.OPEN_PULL: _("pull request #{n} is still open").format(n=number),
        mb.CURRENT: _("you are on this branch now; switch to another one first"),
        mb.OTHER_FOLDER: _("in use in another folder (worktree)"),
        mb.NEW_COMMITS: _("has commits made after pull request #{n} was merged").format(n=number),
        mb.OTHER_BASE: _("pull request #{n} was merged into another branch, not into {main}").format(
            n=number, main=default),
        mb.NOT_MERGED: _("not merged into {main}").format(main=default),
    }[reason]
    where = {"github": _("on GitHub"), "local": _("on this computer")}.get(
        entry["where"], _("on GitHub and on this computer"))
    return f"{entry['name']}, {where}: {text}"


def _keptLines(entries, default):
    """One line for a branch that stays in both places for the same reason."""
    together = {}
    for entry in entries:
        together.setdefault((entry["name"], entry["reason"], entry.get("pull")), []).append(entry)
    return [keptText(same[0] if len(same) == 1 else dict(same[0], where="both"), default) for same in together.values()]


def _names(names):
    text = ", ".join(names[:LISTED])
    return text + (" " + _("... and {n} more").format(n=len(names) - LISTED) if len(names) > LISTED else "")


def deleteMerged(parent, api=None, slug=None, path=None, onDone=None):
    """Look for merged branches, show them, ask, delete, report."""
    git = appstate.gitExe if path else None
    if not api and not git:
        showError(parent, _("Sign in to GitHub first: Account menu, Sign in to GitHub."))
        return
    ui.message(_("Looking for merged branches..."))
    token = appstate.token()
    said = [0]

    def progress(index, total):
        if total >= 20 and index * 4 // total > said[0]:
            said[0] = index * 4 // total
            wx.CallAfter(ui.message, _("{n} of {total} branches checked").format(n=index, total=total))

    def work():
        info = repoApi.getRepository(api, *slug) if api and slug else {}
        return mb.find(api if slug else None, slug, info, git, path if git else None, token, progress), info

    def found(result, error):
        if error:
            showError(parent, error)
            return
        _choose(parent, api, slug, git, path, onDone, *result)
    runAsync(parent, work, found)


def _choose(parent, api, slug, git, path, onDone, state, info):
    default, rows = state["default"], state["rows"]
    kept = _keptLines(state["kept"], default)
    if slug and api and not state["mayDelete"]:
        kept.insert(0, _("You may not delete branches of this repository on GitHub, so only this computer was "
                         "looked at.") if path else _("You may not delete branches of this repository on GitHub."))
    if not rows:
        text = _("There is no merged branch to delete.")
        if kept:
            text += "\n\n" + _("These stay:") + "\n" + "\n".join(kept[:LISTED])
        showInfo(parent, text, _("Delete merged branches"))
        return
    texts = [rowText(row, default) for row in rows]
    fields = [("rows", "checklist", _("&Merged branches: {n}. The checked ones are deleted (Space checks or "
                                      "unchecks)").format(n=len(rows)),
               [t for t, row in zip(texts, rows) if not row["empty"]], texts)]
    if kept:
        fields.append(("kept", "info", _("Branches that &stay, and why: {n}").format(n=len(kept)), "\n".join(kept)))
    with FormDialog(parent, _("Delete merged branches"), fields, okLabel=_("&Delete the checked branches..."),
                    validate=lambda v: None if v["rows"] else _("Check at least one branch.")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        checked = set(dlg.getValue("rows"))
    chosen = [row for text, row in zip(texts, rows) if text in checked]
    places = _("on GitHub and on this computer") if any(r["github"] for r in chosen) and any(
        r["local"] for r in chosen) else (_("on GitHub") if any(r["github"] for r in chosen) else _("on this computer"))
    if not confirm(parent, _("Delete {n} branch(es) {where}? {names}\n\nTheir work is in {main} and stays there.").format(
            n=len(chosen), where=places, names=_names([r["name"] for r in chosen]), main=default)):
        ui.message(_("Nothing was deleted."))
        return
    ui.message(_("Deleting..."))
    now = tuple(str(info["full_name"]).split("/", 1)) if info.get("full_name") else slug

    def done(result, error):
        if error:
            showError(parent, error)
        else:
            _report(parent, *result)
        if onDone:
            onDone()
    runAsync(parent, lambda: mb.delete(chosen, default, api, now, git, path), done)


def _report(parent, deleted, failed):
    lines = []
    if deleted:
        lines.append(_("{n} branch(es) deleted.").format(n=len(deleted)))
        lines += [_("{name} (it was at commit {id})").format(name=name, id=sha[:10])
                  for name, sha in deleted[:LISTED]]
    if failed:
        lines.append(_("Not deleted: {n}.").format(n=len(failed)))
        lines += [f"{name}: {text or _('it got new commits meanwhile')}" for name, text in failed[:LISTED]]
    if failed:
        showError(parent, "\n".join(lines))
    else:
        showInfo(parent, "\n".join(lines), _("Delete merged branches"))
