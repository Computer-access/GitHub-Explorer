# GitHub Explorer user guide

GitHub Explorer is a portable program for working with Git and GitHub with a screen reader. Everything you can do is in the menus. There are no buttons to tab through: in every window, Tab moves only between the list and the details. The first page of the main window is the one place with more lists: see Repositories side by side below.

## How every window works

* The list shows the current view. Its name and the number of items are read with the list.
* Details of the selected item are below the list. Press Tab to read them, or F4 to read them in a window.
* Enter opens the selected item, in every list. Where there is nothing to open, Enter shows the details in a window.
* The Applications key, Shift+F10 or a right-click opens the item's menu: Open, everything you can do with that item (settings, options, uploads, releases and so on), then copy, read details, filter and refresh, each with its shortcut key. The same items are in the view's menu in the menu bar. The details, the windows that show or edit a text and the list of open windows have such a menu too.
* View menu: Ctrl+1 to Ctrl+0 switch views, F5 refreshes, Ctrl+Shift+M loads more.
* Ctrl+Page Down moves to the next view of the window and Ctrl+Page Up to the previous one; the program says the view's name. A view loads from GitHub only when you first go to it.
* Everything in one window, moved through like a web browser: a repository, an issue, a pull request, a commit, a workflow run, a person or an organization opens in the place of the page you were in, so the taskbar and Alt+Tab show one GitHub Explorer window.
  * Alt+Left goes back to the page you came from, and Alt+Right goes forward again.
  * Ctrl+Tab shows the list of open pages, the one used last first, with the one before already selected. Enter goes there, Delete closes the selected page, Escape stays where you are. Ctrl+Tab and Ctrl+Shift+Tab also move in the list.
  * Alt+Home goes to the main window. Ctrl+W closes the page you are in and goes back to the one before it.
  * The Window menu (Alt+W) has the same commands and lists the open pages.
  * Shift+F1 lists every key of the page you are in, with the menu each command is in.
* Messages never hide: a message or question that comes while you are in another program, or while a window is busy, waits and appears when you come back to GitHub Explorer, in the window it belongs to. While GitHub is slow, the window keeps answering and says "Waiting for GitHub..." after two seconds.
* Each thing opens only once: opening it again (also from another menu, or at another view such as Releases) brings it back at that view, instead of opening it a second time and downloading everything again.
* Edit menu: Ctrl+F filters the list (every word must match), Ctrl+Shift+F clears the filter, Ctrl+Shift+C copies the selected line, Ctrl+Shift+D copies the details.
* The menu after the View menu belongs to the current view: Repository, Notification, Issue, Release and so on.
* Escape does not close windows (it only clears a filter). Switch views with Ctrl+1 to Ctrl+0; close a page with Ctrl+W or Alt+F4. In the main window Alt+F4 ends the program; a page with unsaved changes asks first.
* Uploads: wherever you upload or attach, a list collects files and folders together. Ctrl+O adds files, Ctrl+Shift+O adds folders (several at once), Delete removes one, Enter starts. Folders keep their structure on GitHub; for a release each folder becomes a ZIP file. A file already in a release can be replaced.
* If something goes wrong, the message explains GitHub's reason, and Tools, Open the error log shows what happened.
* Most commands have a shortcut, shown next to them in the menus. Some that come up often:
  * Main window: Ctrl+Shift+S scans a folder for repositories, Shift+F5 checks notifications, Ctrl+F2 adds a bookmark.
  * Repository: Ctrl+J clones it to this computer, Ctrl+D downloads a ZIP, Ctrl+Shift+K forks it, Ctrl+Shift+T opens its settings, Ctrl+F1 reads the README, Ctrl+Shift+B opens it on GitHub, Ctrl+Shift+L copies its link.
  * Work on this computer: F9 stashes changes and Shift+F9 lists stashes, F8 merges a branch and Shift+F8 updates from the main branch, Ctrl+F8 finishes and Ctrl+Shift+F8 cancels a merge, Ctrl+Shift+Z changes the last commit, F12 opens a command prompt there and Ctrl+Shift+E File Explorer.
  * Conflicts: F7 keeps your version, Shift+F7 keeps theirs, Ctrl+F7 marks the file as fixed.
  * Commits and branches: Ctrl+Shift+H copies a commit ID, Ctrl+Shift+N makes a branch from a commit, Enter switches to a branch, Ctrl+M merges it into the current one.
  * Issues and pull requests: Ctrl+E edits, Ctrl+Shift+G edits labels, Ctrl+Shift+A assignees, Ctrl+Shift+O checks out a pull request.
  * Workflow runs: Ctrl+Shift+A runs all jobs again, Ctrl+Shift+X cancels a run.
* In text windows: Ctrl+F finds, F3 finds the next match, Ctrl+G goes to a line. In editors Ctrl+S saves, or commits to GitHub.

## First start and signing in

1. Git: repositories on your computer need git. GitHub Explorer uses Git for Windows, or the git of GitHub Desktop. When neither is there, it asks at start: Download and install, Not now, or Don't ask again. Download and install gets the newest Git for Windows from its official GitHub releases, checks it with its published SHA-256, and installs it silently (Windows may ask for permission). You can do this any time: Tools, Download and install Git for Windows. Everything on GitHub itself works without git. Tools, Set the git path chooses another git.exe.
2. At the first start the program offers to sign in (later: Account, Sign in to GitHub). Choose one way:
   * Device code (recommended): a short code is copied; enter it on GitHub's page and approve. Nothing to set up: GitHub Explorer has its own app built in. An organization allows that app once (organization owner: Grant), and then it works for everyone.
   * Quick: GitHub's page opens with every permission already ticked. Choose the expiration (for example No expiration), press Generate token, then press the Copy button next to the token. The program notices the copied token by itself, checks it, signs you in and clears the clipboard. Pasting into the box also works.
   * Account, Set the OAuth app client ID uses another OAuth app instead of the built-in one.
3. You sign in only once. The sign-in is kept in Windows Credential Manager, never in a file. Every copy of the program on this computer finds it: another folder, a new installation and an update all start signed in, with the settings and the repository list of the copy used last (a new copy whose data folder is empty takes them over). A sign-in of the earlier NVDA add-on is taken over too. You are asked again only when GitHub stops accepting the sign-in (for example when a token you made expires, or after you signed out). At start the program says which account it is signed in as; a copy that finds a sign-in saved earlier on this computer says so in a message. The program and its installer never contain a sign-in: on another computer, or for another Windows user, everyone signs in with their own account.

## Your changes on GitHub

Edit files on your computer as usual (in any program). Then, on the repository (main window, Local repositories, or the Repository menu of the repository window):

* Send changes to GitHub (Ctrl+Shift+U): lists the changed files, asks what you changed (the commit message), commits, gets GitHub's new commits first and sends yours. It never forces anything. If your work and GitHub's change the same lines, nothing is lost or sent, and the program tells you.
* Get changes from GitHub (Ctrl+U): brings GitHub's new commits to your computer.
* Sync with GitHub (Ctrl+Shift+Y): gets and sends in one step.
* Publish to GitHub: a folder that is not on GitHub yet becomes a new GitHub repository (private by default) with everything in it. File, Make a folder a repository prepares any folder first.
* The commit name and email are taken from your GitHub account when git does not know them yet.
* If the commit is made but sending fails, the program says so (the commit stays on your computer); after fixing the problem, Sync with GitHub (Ctrl+Shift+Y) sends it. The message also shows git's own words, and the error log keeps git's whole answer.
* A repository of an organization: an organization must allow GitHub Explorer before it may send to its repositories (GitHub blocks a new sign-in app for organizations until an owner allows it). When GitHub refuses for this reason, the program offers to open the page where you allow it: press Grant (owners) or Request next to the organization, then send again. Signing in the Quick way (a token) is not affected.
* Before a new release, the program checks whether work on your computer is not on GitHub yet and offers to send it first, so the release contains it.
* If your work and GitHub's new commits change the same lines, the program offers to combine them with a merge: you then choose, file by file, which lines to keep (see the next section).

## The GitHub Desktop options (repository window)

Everything GitHub Desktop does with a repository on your computer is in the repository window:

* Changes view: commit some files (tick the files), discard the changes of a file (Del) or of all files (Ctrl+Shift+Del); discarded versions go to the Recycle Bin, so nothing is lost. Ignore a file, all files of its kind or its folder (adds to .gitignore). Leave changes aside (stash). The status bar says the branch, a waiting merge and how many change sets are left aside.
* Switching branch with changes that are not committed asks, like GitHub Desktop: leave them on this branch (they come back when you switch back; the program asks to put them back), or bring them to the new branch.
* Repository menu: undo the last commit (Ctrl+Z; its changes stay in the files), change the last commit (amend: message and the current changes), leave changes aside, changes left aside (put back or delete), merge a branch into the current branch, update from the main branch (gets main from GitHub, or from the original repository in a fork, and merges it), open a command prompt here. Undo and change are refused for a commit that is already on GitHub.
* Conflicts: when a merge, revert or copied commit finds lines changed on both sides, the files show as conflict in the Changes view. For each file choose use my version, use their version, or edit it and mark it as fixed (the program refuses while the <<<<<<< and >>>>>>> lines are still in it). Then Repository, Finish the merge. Repository, Cancel the merge puts everything back as before.
* Commits view: revert a commit (a new commit that takes it back; the safe way for commits already on GitHub), copy a commit to the current branch (cherry-pick), create a tag on a commit (Ctrl+T, optionally sent to GitHub).
* Branches and tags view: merge into the current branch, rename a branch (F2), delete a branch or tag (Del; asks again when commits would be lost, and offers to delete it on GitHub too; on a remote branch it deletes the branch on GitHub), delete merged branches, send a tag to GitHub.
* Delete merged branches (Ctrl+F9 in the repository window; also in the Repository menu of both repository lists): looks at every branch on GitHub and on this computer and shows in one list those whose work is already in the main branch, also when the pull request was merged with Squash or Rebase. Each line says where the branch is and which pull request merged it. The checked ones are deleted, in both places at once, after one question. A second box says which branches stay and why: not merged, commits made after the merge, a pull request still open, protected, or the branch you are on. The main branch is never offered. The report gives the last commit ID of each deleted branch; a new branch from that ID brings it back.
* Pull requests view: check out on this computer, to try someone's pull request; it becomes the branch pr/<number>.

## Suggesting changes to someone else's repository (fork and pull request)

You may not change another person's repository directly. On GitHub you suggest changes with a pull request: your changes go to your own copy (a fork), and the owner decides whether to take them. GitHub Explorer does all of that in one step.

1. Get the repository onto your computer: in a repository window (or Search results), Repository, Fork and clone to this computer. This makes your fork (or uses the one you have), clones it and adds it to Local repositories. A plain clone of the original also works.
2. Change the files in that folder with any program.
3. Repository, Send changes to the owner (pull request) (Ctrl+Shift+G). In a clone of your own fork, Send changes to GitHub also asks at the end whether to send them to the owner now, as GitHub Desktop does. The form says where your changes go, lists the changed files and asks for a title (also the commit message) and an optional description for the owner. The program makes your fork when needed, puts the work on its own branch, sends it to your fork and opens the pull request in the original repository. It offers to open the pull request so you can read the owner's answer.
4. More changes for the same pull request: you stay on that branch, so Send changes to GitHub (Ctrl+Shift+U) adds them to it. Sending changes to the owner again on the same branch also adds to the open pull request.
5. A new, unrelated suggestion: switch back to the main branch (Ctrl+B) first, then send to the owner again; a new branch and a new pull request are made.

* If you choose Send changes to GitHub in a repository you may not write to, the program offers to send to the owner instead.
* If you may write to the repository (your own or as a collaborator), no fork is used: the branch goes to the repository itself and the pull request stays inside it.
* Get the original repository's new changes (update my fork): brings the original's new commits into your fork on GitHub, and to this computer when you are on the main branch. Nothing is merged by force; if your fork's main branch has its own commits, the program says so.
* For a fork that is only on GitHub: Repository, New pull request to the original repository, chooses the branch of your fork and the target branch of the original.

## Main window

Repositories side by side: the first page shows the repositories as lists in columns, three to a row. Tab goes through them in this order: Local repositories, My GitHub repositories (your account's own), one list for each organization you belong to ("Organization" and its name, in alphabetical order), Shared with me (other people's repositories where you are a collaborator; only when there are some), and last the details. Shift+Tab goes back. The menu, the details and the status bar belong to the list that has the focus, and each list keeps its own selection and filter. F5 in any of the GitHub lists downloads them all again. The organization lists are not in the View menu; Tab reaches them.

Views: Local repositories (Ctrl+1), My GitHub repositories (Ctrl+2), Notifications (Ctrl+3), My work (Ctrl+4), Bookmarks (Ctrl+5), Gists (Ctrl+6), Search results (Ctrl+7), Organizations (Ctrl+9).

* File: add a local repository (Ctrl+O), scan a folder, clone (Ctrl+Shift+O), new repository on GitHub (Ctrl+Shift+N), open a link or repository (Ctrl+L), search GitHub (Ctrl+E).
* Repository (local repositories): open, update from GitHub (Ctrl+U: fetch and fast-forward pull; never merges, refuses with local changes), commit all changes (Ctrl+K), open the folder, open on GitHub, remove from the list (Del, files stay).
* Repository (my GitHub repositories): open, clone, star, fork, bookmark, copy links, delete on GitHub (Del, you type the name), sort.
* Notification: open the issue or pull request in the program, mark as read or done, mute, mark all as read, show unread, all or involving me.
* Account: sign in, other accounts, switch account, sign out, my profile (Ctrl+P), find a person, GitHub settings, sign-in status.
* Add-on Store: everything for the NVDA Add-on Store, see below. Nothing of the store is in another menu.
* Tools: settings (language, background notification check, sounds, folders), git path, check notifications now, open the data folder.

## Repository window

Local views: Changes, Commits, Branches and tags, Files. GitHub views: About, Files on GitHub, Commits on GitHub, Issues, Pull requests, Releases, Actions, Notifications. All of a repository is in this one window. The views are lists side by side, three to a row: Tab goes from list to list and then to the details, Shift+Tab goes back. The menu and the details belong to the list that has the focus. Ctrl+Page Down and Ctrl+Page Up, or Ctrl+1 to Ctrl+0, also go to a view.

* Notifications: the unread notifications of this repository only. Enter opens the issue or pull request, mark as read (Ctrl+Shift+R), mark all of this repository as read, open in the browser.

* Repository menu: update from GitHub (Ctrl+U), commit all (Ctrl+K), switch branch (Ctrl+B), new branch, README, upload files or a folder to GitHub, ZIP download, settings, topics, star, fork, bookmark, clone, delete on GitHub.
* Changes: read the changes, edit, commit one file (Ctrl+Shift+K).
* Commits: open a commit (files and their diffs), new branch from a commit, filter by author or path.
* Files (on the computer): open, Backspace goes up, edit (Ctrl+E) and commit, new file (Ctrl+N), new folder, rename or move (F2), copy, Recycle Bin (Del), add from the computer.
* Files on GitHub: the same without cloning; each change is one commit. Switch branch on GitHub (Ctrl+Shift+H), history (Ctrl+H), download, copy links, create a branch, delete the branch whose files are shown, delete merged branches.
* Issues: open (the whole conversation with menus for comments), new issue (Ctrl+N, with the repository's templates and forms), comment (Ctrl+R), close as completed or not planned, filter.
* Pull requests: open (conversation, changed files, reviews, code comments, checks), new (Ctrl+N), merge (Ctrl+M, checked first), submit review, close or reopen.
* Releases: new (Ctrl+N, with files), edit (Ctrl+E), delete (Del), attach files, download, copy a download link.
* Actions: open a run (jobs, steps, logs), re-run failed jobs (Ctrl+Shift+R), cancel, run a workflow (Ctrl+N), filter.
* Add-on Store menu: submit or update this repository's add-on (Ctrl+Shift+S; the selected release in the Releases list, elsewhere the newest one), my submissions, install the add-on in NVDA.

## Websites: preview and GitHub Pages

The Repository menu of the repository lists and of the repository window has a Website submenu.

* Preview on this computer (local repositories only): opens the built website in your browser. GitHub Explorer looks for index.html in the repository folder, then in _site, site, dist, build, public, docs, out and www; when several have one, you choose. If none has one, you can choose the folder yourself. GitHub Explorer does not build the website: build it first with its own tool (for example Jekyll, MkDocs or npm run build). The preview is served from this computer only (127.0.0.1). Like GitHub Pages, /about also finds about.html, and a missing page shows the website's 404.html. Stop the previews stops them; closing GitHub Explorer does too.
* Preview settings (the recommended choice is first in each list):
  * Address of the preview: like GitHub Pages, http://127.0.0.1:8000/repository/ (links such as /repository/css/site.css then work as on GitHub Pages; several repositories share this address, and http://127.0.0.1:8000/ lists them; a name.github.io repository is at the start), or the website at the start, http://127.0.0.1:8000/.
  * Port: the same port every time, so a bookmark keeps working (when another program uses it, the next free port is used and GitHub Explorer says so), or a free port each time. Port number: 8000 at first, 1024 to 65535.
  * Reload the page in the browser when a file of the website changes: after a new build the page reloads by itself (on at first). When it is off, press F5 in the browser.
  * Saving changed settings stops the running previews; start the preview again.
* Publish with GitHub Pages: turns the repository into a website at an address like https://name.github.io/repository/. Choose where it comes from: a branch and folder (/ for the whole repository or /docs; the files are published as they are), or a GitHub Actions workflow (the workflow builds the site; you add that workflow to the repository). Opened again, the same dialog changes these settings or turns the website off.
* Website status: the address, whether it is published, being built or failed, where it comes from, HTTPS, and the last build with its error.
* Open the website, Copy the website address.
* Build the website again: asks GitHub to publish the branch again (for a workflow site, run the workflow again in the Actions view).

A private repository can have a website only with a paid GitHub plan; GitHub then says so.

## Organizations

Main window, Organizations (Ctrl+9, also Account, My organizations) lists your organizations with your role. Enter opens one; an invitation you have not accepted yet is offered for accepting first.

* Organization window views: About, Members, Pending invitations, Teams, Repositories, Outside collaborators.
* Organization menu: edit the organization settings (Ctrl+E: name, description, email, website, location, default permission of members, whether members can create repositories), invite someone by user name or email (Ctrl+I, as member or owner, optionally into teams), new team (Ctrl+Shift+N), new repository in the organization (Ctrl+N), web pages (billing, security, member privileges and more).
* Members: change the role, owner or member (Ctrl+R), add to a team (Ctrl+T), remove from the organization (Del).
* Pending invitations: cancel (Del). Outside collaborators: invite to become a member, remove (Del).
* Teams: Enter opens the team window (Members and Team repositories): add a member (Ctrl+I), maintainer or member (Ctrl+R), give access to a repository (Ctrl+N) with read, triage, write, maintain or admin permission, change the permission (Ctrl+R), remove (Del). Edit or delete a team in the Team menu of the organization window.
* Repositories: give a team access (Ctrl+T), repository settings, clone.
* Creating an organization and leaving one are only possible on GitHub's website; the menus open the right page.
* Managing members and teams needs the owner role. If GitHub refuses, sign out and sign in again once, so the sign-in also allows managing organizations (admin:org).

## The NVDA Add-on Store

Everything is in the Add-on Store menu:

* Update my add-on in the store: a window with your add-ons in the store. Each line says the version in the store and whether your newest release can be sent. Enter shows what will be sent; Submit sends it. Publisher, source, license and the rest are taken from the version before, so nothing has to be typed.
* Submit a new add-on: choose among your repositories that have a release with an .nvda-addon file, read what will be sent, press Submit.
* My submissions and the store's answers (Ctrl+8): Enter opens a submission with the answers of NV Access as comments; you can answer there.
* New release with an add-on file, Install an add-on from a release, Store rules and help.

No browser is needed: the submission goes from the GitHub account you are signed in with, as the store's own form, and the store's automatic checks start by themselves. Before sending, GitHub Explorer checks what the store would refuse: a version that is already there, a version number in another form, a private repository, an NVDA version that is not final on the stable channel, and a file that is already waiting in an open submission. Change the values, in the window that shows what will be sent, changes the publisher, the channel and so on.

Only when GitHub does not let the program send, or NV Access has changed its form, the program says why and offers the filled form in the browser; there you press Create.

## Portable use and safety

* Settings, the repository list and bookmarks are in the data folder next to the program (Tools, Open the data folder). Copy the whole folder to take it along. Sign-ins stay in each computer's Credential Manager, so sign in once on a new computer.
* Changes go to GitHub only when you choose Send changes or Sync, and never with force. Uploads to GitHub make normal commits. Local deletes go to the Recycle Bin. Deleting a GitHub repository needs the typed name.
* Downloads of logs and archives never send your sign-in to the download server.
* Installer: instead of the portable folder, GitHubExplorer-Setup installs the program for your Windows user only (no administrator rights), in Local AppData\Programs\GitHub Explorer, with a Start menu shortcut and an optional desktop shortcut. Uninstalling keeps the data folder with your settings.

License: GNU General Public License version 3.
