# GitHub Explorer

A portable Windows program for Git and GitHub, made for screen reader users. Everything is in menus (File, Edit, View, the current view's menu, Repository, Account, Add-on Store, Tools, Help); there are no buttons to tab through. Interface in English and Kannada.

- Local repositories: status, get changes, send changes to GitHub (commit, safe sync, never forced), publish a folder to GitHub, commits, branches, files.
- Simple sign-in: a token page with every permission ticked, picked up from the clipboard automatically; or device code.
- GitHub: repositories, files without cloning, issues (with templates and forms), pull requests (reviews, merge), releases, Actions, notifications, my work, gists, search, profiles, GitHub settings.
- Organizations: settings, members and roles, invitations, teams (members and repository permissions), repositories, outside collaborators.
- NVDA Add-on Store: submit and update add-ons from the program, without a browser; install an add-on from a release; read the store's answers.
- Sign-in with GitHub's device code (GitHub Explorer's own OAuth app is built in); kept in Windows Credential Manager, used by every copy of the program, and not renewed while it works.
- Portable: settings in the `data` folder next to the program.
- Git: when no git is on the computer, the program offers at start to download and install Git for Windows (newest release, checked with its SHA-256, silent install). Also Tools, Download and install Git for Windows.

Run from source: `run_from_source.bat` (Python 3.10+, `pip install -r requirements.txt`).
Build the portable folder: `build_exe.bat` (makes `dist\GitHubExplorer`; keeps its `data` folder).
Build the installer: `build_installer.cmd` (needs NSIS 3; makes `installer\output\GitHubExplorer-Setup-<version>.exe`; `nobuild` uses the existing dist folder).
Tests: `run_tests.bat`. Translations: `python tools\translations.py --check`.

Version number: it is written in one place only, line 3 of `ghx\__init__.py` (`VERSION = "2.15.0"`). Change it there before a release; the program's About text, the .exe file properties (`GitHubExplorer.spec`) and the installer's name and properties (`build_installer.cmd`) all read it from that line. To publish a release, push a tag with the same number and a `v` in front (for example `v2.9.1`): the Build workflow then makes the installer and attaches it to a new release. The workflow stops when the tag and the version number differ.

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by
[SignPath Foundation](https://signpath.org).

- Committers and reviewers: [members of Computer-access](https://github.com/orgs/Computer-access/people)
- Approvers: [owners of Computer-access](https://github.com/orgs/Computer-access/people?query=role%3Aowner)

Only installers built by GitHub Actions from the source code in this repository are signed. Every signing
request is approved by hand by an approver. Details: [SIGNING.md](SIGNING.md).

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by
the user or the person installing or operating it. GitHub Explorer talks only to GitHub, with your own
account, for what you do in it. See [PRIVACY.md](PRIVACY.md).

## License

GNU General Public License version 3.
