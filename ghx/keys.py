# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Keyboard shortcuts for most commands (2.9.0).

One table: the same command has the same key in every window (Open in browser is Ctrl+Shift+B everywhere, a filter
of which items to show is Ctrl+Shift+I everywhere). A key written next to a command in the code wins; a key from this
table is used only when it is still free in that window, so two commands never share a key. Shift+F1 lists the keys
of the window you are in.

Kept clear of: Ctrl+Alt (AltGr on Indian and many other keyboards types letters with it), F10 (the menu bar),
F6 and the NVDA key combinations.
"""

# English menu label (exactly as in the code) -> key
DEFAULTS = {
    # main window
    "Scan a folder for repositories...": "Ctrl+Shift+S",
    "Check for new notifications now": "Shift+F5",
    # a repository (the Repository menu and the repository lists)
    "Get the original repository's new changes (update my fork)": "Ctrl+Shift+J",
    "Change the last commit (amend)...": "Ctrl+Shift+Z",
    "Leave changes aside (stash)...": "F9",
    "Changes left aside (stashes)...": "Shift+F9",
    "Merge a branch into the current branch...": "F8",
    "Update from the main branch": "Shift+F8",
    "Finish the merge (after fixing conflicts)": "Ctrl+F8",
    "Cancel the merge": "Ctrl+Shift+F8",
    "Open a command prompt here": "F12",
    "Open the folder in File Explorer": "Ctrl+Shift+E",
    "Read the README": "Ctrl+F1",
    "Upload files and folders to GitHub...": "Ctrl+I",
    "Upload files and folders here...": "Ctrl+I",
    "Download as ZIP...": "Ctrl+D",
    "Repository settings...": "Ctrl+Shift+T",
    "Fork to your account...": "Ctrl+Shift+K",
    "Add or remove bookmark": "Ctrl+F2",
    "Clone to this computer...": "Ctrl+J",
    # changes
    "Ignore this file (add to .gitignore)...": "Ctrl+Shift+I",
    "Conflict: use my version": "F7",
    "Conflict: use their version": "Shift+F7",
    "Conflict: mark as fixed (after editing)": "Ctrl+F7",
    # commits and branches
    "New branch from this commit...": "Ctrl+Shift+N",
    "Copy commit ID": "Ctrl+Shift+H",
    "Copy this commit to the current branch (cherry-pick)...": "Ctrl+Shift+P",
    "Switch to this branch": "Ctrl+Shift+S",
    "Merge into the current branch": "Ctrl+M",
    # files
    "Show the changes of this file": "Ctrl+H",
    "Copy the path": "Ctrl+Shift+P",
    "Download...": "Ctrl+D",
    "Properties": "Alt+Enter",
    # which items a list shows: always Ctrl+Shift+I
    "Filter by author or path...": "Ctrl+Shift+I",
    "Show open, closed or all...": "Ctrl+Shift+I",
    "Show all, published, drafts or pre-releases...": "Ctrl+Shift+I",
    "Filter by branch or result...": "Ctrl+Shift+I",
    "Show unread, all, or involving me...": "Ctrl+Shift+I",
    "Show...": "Ctrl+Shift+I",
    "Sort by...": "Ctrl+Shift+I",
    # pull requests, releases and runs
    "Check out on this computer (to try it)": "Ctrl+Shift+O",
    "Read the notes as a web page": "Ctrl+Shift+W",
    "Re-run all jobs": "Ctrl+Shift+A",
    "Cancel the run": "Ctrl+Shift+X",
    # notifications and invitations
    "Mark all of this repository as read": "Ctrl+Shift+A",
    "Mark all as read...": "Ctrl+Shift+A",
    "Accept the invitation": "Ctrl+Shift+A",
    "Accept": "Ctrl+Shift+A",
    # issues and pull requests
    "Edit labels...": "Ctrl+Shift+G",
    "Edit assignees...": "Ctrl+Shift+A",
    "Lock or unlock the conversation...": "Ctrl+Shift+K",
    # gists, organizations, profiles and settings
    "Edit...": "Ctrl+E",
    "New repository in this organization...": "Ctrl+N",
    "Edit profile (name, bio, company, location, website, X, available for hire)...": "Ctrl+E",
    "Edit status...": "Ctrl+Shift+E",
    "Follow or unfollow": "Ctrl+Shift+O",
    "Copy key": "Ctrl+Shift+K",
    "Copy link": "Ctrl+Shift+L",
    "Open in browser": "Ctrl+Shift+B",
    "Open on GitHub": "Ctrl+Shift+B",
}

# Keys that work in every list window without a menu entry of their own (or with one built elsewhere)
FIXED = {
    "ctrl+1", "ctrl+2", "ctrl+3", "ctrl+4", "ctrl+5", "ctrl+6", "ctrl+7", "ctrl+8", "ctrl+9", "ctrl+0",
    "ctrl+f", "ctrl+shift+f", "ctrl+shift+c", "ctrl+shift+d", "f4", "f5", "ctrl+shift+m", "ctrl+w", "f1",
    "shift+f1", "ctrl+tab", "ctrl+shift+tab", "alt+left", "alt+right", "alt+home", "ctrl+pagedown", "ctrl+pageup",
    "alt+f4", "f6", "f10", "enter", "back", "del",
}

_translated = {}


def normal(key):
    return key.replace(" ", "").lower()


def defaultKey(label):
    """The table's key for a (translated) menu label, or ""."""
    language = _("Open in browser")
    table = _translated.get(language)
    if table is None:
        table = {_(english): key for english, key in DEFAULTS.items()}
        _translated.clear()
        _translated[language] = table
    return table.get(label, "")


def explicitKeys(actions):
    """The keys written in the code for these actions (submenus included)."""
    found = set()
    for action in actions or ():
        if action is None:
            continue
        if isinstance(action, tuple):
            found |= explicitKeys(action[1])
        elif getattr(action, "key", ""):
            found.add(normal(action.key))
    return found
