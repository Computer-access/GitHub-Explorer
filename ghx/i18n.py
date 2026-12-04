# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Translations: installs _() for the whole program. Languages: English and Kannada (locale/kn)."""

import builtins
import gettext
import locale

from . import appstate

LANGUAGES = (("auto", "Windows language"), ("en", "English"), ("kn", "ಕನ್ನಡ (Kannada)"))
_current = "en"


def _windowsLanguage():
    try:
        import ctypes
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        name = locale.windows_locale.get(lcid, "")
    except Exception:
        name = (locale.getlocale()[0] or "")
    return name.split("_")[0].lower()


def install(choice="auto", localeDir=None):
    """Install _() for choice (auto, en or kn)."""
    global _current
    lang = _windowsLanguage() if choice == "auto" else choice
    folder = localeDir or (appstate.programDir() / "locale")
    try:
        translation = gettext.translation("ghexplorer", localedir=str(folder), languages=[lang])
        _current = lang
    except OSError:
        translation = gettext.NullTranslations()
        _current = "en"
    builtins.__dict__["_"] = translation.gettext
    return _current


def language():
    return _current


builtins.__dict__.setdefault("_", lambda text: text)
