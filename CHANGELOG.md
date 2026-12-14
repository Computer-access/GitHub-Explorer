# Changelog

## 2.9.2 - 2026-12-14
* After Sync, Send changes, Publish and the other actions on a local repository, the list selects the
  repository the action was done on again. Before, the selection sometimes moved to another repository,
  and the next command went to the wrong one. If it still moves, the error log says so.
* Sync and Send changes in a repository that is not on GitHub yet no longer show git's English error
  ("'origin' does not appear to be a git repository"); they offer Publish to GitHub instead.

## 2.9.1 - 2026-12-13
* At start the program says which saved sign-in it uses.
* The version number is kept in one place only (ghx\__init__.py).

## 2.9.0 - 2026-12-12
* Freeze fix: a window that is not shown stays quiet about load errors.
* Browser-like page switching, and shortcuts for most commands.
* Kannada text, and guides for page navigation, shortcuts and waiting messages.

## 2.8.0 - 2026-12-07
* Everything in one window: every list is a page of the same window, so the taskbar and Alt+Tab show
  one window. Closing a page shows the page used before.
* Ctrl+Tab and Ctrl+Shift+Tab switch pages; views moved to Ctrl+Page Down and Ctrl+Page Up.
* New Window menu (Alt+W): next, previous, the main window (Alt+Home) and the open pages.
* The selected item stays selected after Send changes and other reloads.

## 2.7.1 - 2026-12-05
* A saved sign-in that GitHub refuses now offers to sign in again instead of showing git's raw error.
* After a reload the list no longer jumps to the first item.
* Sign in with a working saved key says so and does not ask GitHub for a new key.
* Sign-in events are written to the error log (never the key itself).

## 2.7.0 - 2026-12-04
* One window per repository and per item: opening it again brings the open window to the front.
* Ctrl+Tab and Ctrl+Shift+Tab move between views in every window.
* Repository window: new Notifications view.
* Clearer messages when an organization has not approved the sign-in app, with a link to the approval page.
* A commit that could not be sent now says it is on the computer; lists refresh even after errors.
* "Email visibility is unchanged" is no longer shown as an error.
* The Files views' menu is now "Folder", so the menu bar no longer has File and Files.
* Sign in once: sign-ins are found in Windows Credential Manager, and the data folder and Client ID are
  kept per user, so every copy or installation of the program stays signed in.

## 2.6.0 - 2026-12-04
* GitHub Desktop's options: discard changes (to the Recycle Bin first), ignore, stash ("leave changes
  aside"), undo and change the last commit, merge a branch, update from the main branch, conflicts
  (mine, theirs, mark fixed, finish or cancel), revert, cherry-pick, tags, rename and delete branches,
  check out a pull request, open a command prompt.
* Switching branch with changes asks whether to leave them or bring them along.
* Forks: after sending to your own fork the program offers the pull request to the owner at once;
  a Sync conflict offers to combine with a merge.

## 2.5.0 - 2026-12-03
* Git is no longer bundled. When git is missing, the program offers to download and install Git for
  Windows (checked by SHA-256). Also in Tools.

## 2.4.0 - 2026-12-03
* Contributing through forks: Send changes to the owner (pull request), update my fork from the
  original, fork and clone, new pull request to the original repository.

## 2.3.0 - 2026-12-02
* Organizations and teams: members, roles, invitations, teams, team repositories, outside
  collaborators, new repository in an organization.
* Installer (NSIS, per user, no administrator rights).

## 2.2.0 - 2026-12-02
* Sending local work: Send changes, Get changes, Sync, Publish to GitHub, make a folder a repository.
* Easier sign-in: Quick token (picked up from the clipboard) or device code.
* Fixed git sign-in, clearer git errors, longer time limits for big uploads.
* Every window comes to the front with focus on its list.

## 2.1.0 - 2026-12-01
* Enter opens items; Escape no longer closes windows (Ctrl+W does); Ctrl+1 to Ctrl+0 switch views.
* Every menu starts with Open (Enter).
* Release uploads: replace a file with the same name, many files and folders at once.
* Error log in the data folder.

## 2.0.0 - 2026-12-01
* First version as a portable program (it was an NVDA add-on before): menus only, no buttons,
  a list and a details box in every window. Kannada translation. GPL 3.
