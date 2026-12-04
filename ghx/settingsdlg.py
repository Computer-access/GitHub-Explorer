# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Tools, Settings: language, notifications, folders."""

import ui
import wx

from . import appstate
from .forms import FormDialog
from .i18n import LANGUAGES
from .notifier import INTERVALS


def intervalLabels():
    labels = [_("Off")]
    for seconds in INTERVALS[1:]:
        if seconds < 60:
            labels.append(_("Every {n} seconds").format(n=seconds))
        elif seconds == 60:
            labels.append(_("Every minute"))
        else:
            labels.append(_("Every {n} minutes").format(n=seconds // 60))
    return labels


def showSettings(parent):
    """Returns True when the settings were saved."""
    s = appstate.settings
    languages = [code for code, _name in LANGUAGES]
    current = s.get("language", "auto")
    interval = s.option("notifyInterval")
    with FormDialog(parent, _("Settings"), [
        ("language", "choice", _("&Language (used after a restart)"), languages.index(current) if current in languages
         else 0, [_("Windows language"), "English", "ಕನ್ನಡ (Kannada)"]),
        ("interval", "choice", _("&Background check for new notifications"),
         INTERVALS.index(interval) if interval in INTERVALS else 0, intervalLabels()),
        ("involved", "choice", _("&Announce"), 1 if s.option("notifyInvolvedOnly") else 0,
         [_("All new notifications"),
          _("Only notifications that involve me (assigned, mentioned, review requested and so on)")]),
        ("sound", "check", _("&Play a sound for new notifications"), s.option("notifySound")),
        ("titles", "check", _("&Say what new notifications are about"), s.option("notifySpeakTitles")),
        ("markRead", "check", _("&Mark a notification as read when I open it"), s.option("markReadOnOpen")),
        ("download", "text", _("&Download folder (empty to ask each time)"), s.option("downloadFolder")),
        ("clone", "text", _("&Clone folder (empty for Documents\\GitHub)"), s.get("cloneFolder", "")),
    ], okLabel=_("&Save")) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return False
        v = dlg.values()
    s.set("language", languages[v["language"]])
    s.set("notifyInterval", INTERVALS[v["interval"]])
    s.set("notifyInvolvedOnly", v["involved"] == 1)
    s.set("notifySound", v["sound"])
    s.set("notifySpeakTitles", v["titles"])
    s.set("markReadOnOpen", v["markRead"])
    s.set("downloadFolder", v["download"].strip())
    s.set("cloneFolder", v["clone"].strip())
    ui.message(_("Settings saved."))
    if languages[v["language"]] != current:
        wx.MessageBox(_("The new language is used after GitHub Explorer is started again."), _("GitHub Explorer"),
                      wx.OK | wx.ICON_INFORMATION, parent)
    return True
