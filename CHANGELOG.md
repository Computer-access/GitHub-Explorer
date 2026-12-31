# Changelog

## 2.15.0 - unreleased
* Everything of the NVDA Add-on Store is in the Add-on Store menu, and nowhere else: not in the Repository and
  Release menus, not in the right-click menus, not among the views of the main window. Ctrl+8 opens my submissions
  from that menu; Organizations keeps Ctrl+9.
* Submitting needs no browser. The submission is sent as the store's own form from the account you are signed in
  with, so the store's automatic checks start by themselves. The browser is offered only when GitHub or a changed
  form does not allow it, with the reason.
* Update my add-on in the store (new): your add-ons in the store, with the version there and the release that can be
  sent. Publisher, source and license come from the version before; Enter, then Submit.
* Submit a new add-on lists only repositories that have a release with an .nvda-addon file, and takes the newest one.
* What the store would refuse is said before anything is sent: a version that is already there (1.2 and 1.2.0 are the
  same for the store), another form of version number, a private repository, an NVDA version that is not final, a file
  that is already in an open submission.
* Delete merged branches (new, Ctrl+F9; Repository menu, the branches lists and both repository lists): one list of
  the branches whose work is in the main branch, on GitHub and on this computer, also after Squash and Rebase; one
  question; and the reason for every branch that stays. Before, there was only Delete for one branch at a time.
* Fixed: deleting a branch whose pull request was merged with Squash warned that its commits would be lost. Delete
  did nothing on a remote branch in Branches and tags; it now deletes it on GitHub. A branch deleted from Files on
  GitHub stayed in the list to choose from.
* In Branches and tags, Enter switches to a branch; Ctrl+Shift+S is now the store's key in the whole repository window.

## 2.14.0 - unreleased
* The Applications key, Shift+F10 and a right click open a menu in the details too: copy the selected text or all
  the details, select all, read them in a window, and the menu of the selected item. The windows that show or
  edit a text, the list of open windows (Ctrl+Tab) and the lists to choose from have such a menu as well; before,
  they had only the plain Copy and Select all of Windows, or nothing.
* The menu of the list opens under the selected line, not where the mouse happens to be, shows the shortcut key of
  every command, and has Filter the list and Load more. A right click selects the line under the pointer first,
  so the menu is about the line you clicked.

## 2.13.0 - 2026-12-21
* Website, Preview settings (new; the recommended choice is first in each list):
  * Address like GitHub Pages: the preview is at http://127.0.0.1:8000/repository/, so links such as
    /repository/css/site.css work as they do on GitHub Pages. Several repositories share one address
    (http://127.0.0.1:8000/ lists them); a name.github.io repository is at the start, as on GitHub Pages.
    The other choice puts the website at the start (http://127.0.0.1:8000/).
  * The same port every time (8000, can be changed), so a bookmark keeps working. When another program
    uses it, the next free port is used and GitHub Explorer says so. The other choice: a free port each time.
  * Reload the page in the browser when a file of the website changes (after a new build, for example).
* The preview now works like GitHub Pages in two more ways: /about also finds about.html, and a missing
  page shows the website's 404.html.
* Fixed: scripts (.js) could be sent as plain text when Windows has a wrong file type for them, and the
  browser then did not run them; a second preview could silently take a port already in use; starting a
  preview could wait several seconds for the computer's network name.
* The message after starting a preview says its address.

## 2.12.1 - 2026-12-21
* The release of 2.12.0 was made from older code (2.9.1 with only the number changed), because the
  work of 2.9.2 to 2.12.0 was on a separate branch that had not been merged into main. On other
  computers Tab therefore did not go from list to list. 2.12.1 has all of it: the columns, Tab,
  the Website menu and the fixes of 2.9.2.
* test_output.txt is no longer stored in the repository.

## 2.12.0 - 2026-12-15
* The repository window shows its views side by side too, as lists three to a row: Changes, Commits,
  Branches and tags, Files, and the GitHub views (About, Files on GitHub, Commits on GitHub, Issues,
  Pull requests, Releases, Actions, Notifications). Tab goes from list to list and then to the details;
  Shift+Tab goes back. The menu and the details follow the list that has the focus. Ctrl+Page Down,
  Ctrl+Page Up and Ctrl+1 to Ctrl+0 still work.

## 2.11.0 - 2026-12-14
* Tab now really goes from list to list on the first page. In 2.10.0 the Tab key stayed in the list
  (only the tests moved on); the lists now pass Tab and Shift+Tab on themselves, in every window.
* New Website menu (in the Repository menu of every repository list and of the repository window):
  * Preview on this computer: opens the built website of a local repository in the browser. It is
    served from this computer only (127.0.0.1). The folder is the repository folder when it has
    index.html, else _site, site, dist, build, public, docs, out or www; you choose when there are several.
    Build the website first with its own tool. Stop the previews stops them (closing the program does too).
  * Publish with GitHub Pages: turn the website on, from a branch and folder (/ or /docs) or from a
    GitHub Actions workflow; change it later, or turn it off.
  * Website status, Open the website, Copy the website address, Build the website again.

## 2.10.0 - 2026-12-14
* The first page shows the repositories as columns of lists, three to a row: local repositories, your
  account's own GitHub repositories, one list for each organization, and one for other people's
  repositories shared with you. Tab goes from list to list and then to the details; Shift+Tab goes back.
* The menu, the details and the status bar follow the list that has the focus. Each list keeps its own
  selection and filter. F5 in any GitHub list downloads them all again.
* Ctrl+1 goes to the local list, Ctrl+2 to your account's list.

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
