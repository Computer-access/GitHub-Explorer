# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Start GitHub Explorer.

Run:  python app.py            (or GitHubExplorer.exe after build_exe.bat)
Portable: settings and the repository list are kept in the "data" folder next to the program.
"""

import sys

import wx

from ghx import appstate, i18n


def main():
    appstate.init()
    i18n.install(appstate.settings.get("language", "auto"))
    app = wx.App(False)
    from ghx import watchdog, winfocus
    from ghx.mainframe import MainFrame  # after _() is installed
    winfocus.install()
    watchdog.start()
    frame = MainFrame()
    frame.Show()
    frame.Raise()
    app.MainLoop()
    watchdog.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
