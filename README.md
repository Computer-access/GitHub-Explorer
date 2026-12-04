# GitHub Explorer

A portable Windows program for Git and GitHub, made for screen reader users. Everything is in menus (File, Edit, View, the current view's menu, Repository, Account, Add-on Store, Tools, Help); there are no buttons to tab through. Interface in English and Kannada.

- Local repositories: status, get changes, send changes to GitHub (commit, safe sync, never forced), publish a folder to GitHub, commits, branches, files.
- Simple sign-in: a token page with every permission ticked, picked up from the clipboard automatically; or device code.
- GitHub: repositories, files without cloning, issues (with templates and forms), pull requests (reviews, merge), releases, Actions, notifications, my work, gists, search, profiles, GitHub settings.
- Organizations: settings, members and roles, invitations, teams (members and repository permissions), repositories, outside collaborators.
- NVDA Add-on Store: submit a release (filled form), install an add-on from a release, read the store's replies.
- Sign-in with GitHub's device code and your own OAuth app; kept in Windows Credential Manager.
- Portable: settings in the `data` folder next to the program.
- Git: when no git is on the computer, the program offers at start to download and install Git for Windows (newest release, checked with its SHA-256, silent install). Also Tools, Download and install Git for Windows.

Run from source: `run_from_source.bat` (Python 3.10+, `pip install -r requirements.txt`).
Build the portable folder: `build_exe.bat` (makes `dist\GitHubExplorer`; keeps its `data` folder).
Build the installer: `build_installer.cmd` (needs NSIS 3; makes `installer\output\GitHubExplorer-Setup-<version>.exe`; `nobuild` uses the existing dist folder).
Tests: `run_tests.bat`. Translations: `python tools\translations.py --check`.

License: GNU General Public License version 3.
