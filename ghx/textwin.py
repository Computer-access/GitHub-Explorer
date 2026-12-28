# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""Text windows, all driven by menus: a viewer (long text in parts), an editor (local file or a file on
GitHub) and a web page view for Markdown such as README files.

Keys: Ctrl+F find, F3 find next, Ctrl+G go to line, Ctrl+S save (or commit), Escape or Ctrl+W close.
"""

import os
import tempfile

import ui
import wx

from . import ctxmenu, mdrender
from .common import copyAndSay, runAsync
from .forms import askText, messageBox, showError
from .pages import PageMixin, currentPage as pagesCurrent, modalOpen
from . import winfocus


class _TextWindow(PageMixin, wx.Frame):
    """Shared parts: one text box, Edit menu with find and go to line. A page of the one window (pages.py)."""

    def __init__(self, parent, title, text, readOnly=True, size=(900, 650)):
        owner = self._initPage(parent)
        super().__init__(owner, title=title, size=size)
        self._findText = ""
        self._fileItems = []        # the File menu, also in the menu of the Applications key
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._label = wx.StaticText(panel, label=title)
        sizer.Add(self._label, 0, wx.ALL, 6)
        style = wx.TE_MULTILINE | wx.TE_RICH2 | wx.HSCROLL | (wx.TE_READONLY if readOnly else wx.TE_PROCESS_TAB)
        self._text = wx.TextCtrl(panel, style=style)
        winfocus.fastRichText(self._text)  # before the text: Kannada in a rich text box is slow otherwise
        self._text.SetValue(text)
        sizer.Add(self._text, 1, wx.EXPAND | wx.ALL, 6)
        panel.SetSizer(sizer)
        self.CreateStatusBar()
        self.Bind(wx.EVT_CHAR_HOOK, self._onKey)
        ctxmenu.bind(self._text, self._textMenu)
        self._pageReady()

    def _windowMenu(self, bar):
        menu = wx.Menu()
        bar.Append(menu, _("&Window"))
        self.Bind(wx.EVT_MENU_OPEN, lambda e: self.fillWindowMenu(menu) if e.GetMenu() is menu else e.Skip())

    def pageFocus(self):
        return self._text

    def _menu(self, bar, title, items):
        menu = wx.Menu()
        for entry in items:
            if entry is None:
                menu.AppendSeparator()
                continue
            label, handler = entry
            item = menu.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, lambda e, h=handler: h(), item)
        bar.Append(menu, title)
        return menu

    def _editItems(self):
        return [
            (_("Copy all\tCtrl+Shift+C"), lambda: copyAndSay(self._text.GetValue())),
            None,
            (_("Find...\tCtrl+F"), self.findText),
            (_("Find next\tF3"), self.findNext),
            (_("Go to line...\tCtrl+G"), self.goToLine),
        ]

    def _textMenu(self):
        """The menu of the Applications key: the text, then the File menu of the window."""
        box = self._text
        selected = box.GetStringSelection()
        entries = []
        if box.IsEditable():
            entries = [(_("Undo") + "\tCtrl+Z", box.Undo, box.CanUndo()), (_("Redo") + "\tCtrl+Y", box.Redo, box.CanRedo()),
                       None, (_("Cut") + "\tCtrl+X", box.Cut, box.CanCut())]
        entries.append((_("Copy the selected text") + "\tCtrl+C", lambda: copyAndSay(selected), bool(selected)))
        if box.IsEditable():
            entries.append((_("Paste") + "\tCtrl+V", box.Paste, box.CanPaste()))
        return entries + [(_("Select all") + "\tCtrl+A", box.SelectAll)] + self._editItems() + [None] + self._fileItems

    def _onKey(self, event):
        if self.handlePageKey(event):  # Ctrl+Tab, Alt+Left, Alt+Right, Alt+Home
            return
        event.Skip()  # Escape does not close; Ctrl+W does

    def Show(self, show=True):
        return self._showPage(show, super().Show)

    def findText(self):
        text = askText(self, _("Text to find"), _("Find"), default=self._findText)
        if text:
            self._findText = text
            self.findNext()

    def findNext(self):
        if not self._findText:
            self.findText()
            return
        value = self._text.GetValue()
        start = self._text.GetInsertionPoint() + 1
        index = value.lower().find(self._findText.lower(), start)
        if index < 0:
            index = value.lower().find(self._findText.lower())
            if index >= 0:
                ui.message(_("Search started again from the top."))
        if index < 0:
            ui.message(_("{text} not found.").format(text=self._findText))
            return
        self._text.SetFocus()
        self._text.SetSelection(index, index + len(self._findText))
        lineStart = value.rfind("\n", 0, index) + 1
        lineEnd = value.find("\n", index)
        ui.message(value[lineStart:lineEnd if lineEnd >= 0 else len(value)])

    def goToLine(self):
        lines = self._text.GetNumberOfLines()
        answer = askText(self, _("Line number (1 to {n})").format(n=lines), _("Go to line"))
        if not answer or not answer.strip().isdigit():
            return
        line = min(max(int(answer.strip()), 1), lines)
        self._text.SetFocus()
        self._text.SetInsertionPoint(self._text.XYToPosition(0, line - 1))
        ui.message(self._text.GetLineText(line - 1) or _("blank"))


class TextFrame(_TextWindow):
    """Read-only text. pager(page) -> (text, page, pageCount) shows long text in parts."""

    def __init__(self, parent, title, text="", pager=None):
        super().__init__(parent, title, text)
        self._pager = pager
        self._page, self._count = 0, 1
        bar = wx.MenuBar()
        self._fileItems = [(_("Save as text file...\tCtrl+S"), self._saveAs), None, (_("&Close\tCtrl+W"), self.Close)]
        self._menu(bar, _("&File"), self._fileItems)
        self._menu(bar, _("&Edit"), self._editItems())
        self._menu(bar, _("&View"), [(_("Next part\tCtrl+PageDown"), lambda: self._show(self._page + 1)),
                                     (_("Previous part\tCtrl+PageUp"), lambda: self._show(self._page - 1))])
        self._windowMenu(bar)
        self.SetMenuBar(bar)
        self.Bind(wx.EVT_CLOSE, self._onCloseText)
        if pager:
            self._show(0)
        self.Show()
        self._text.SetFocus()
        self._text.SetInsertionPoint(0)

    def _onCloseText(self, event):
        self.leavePage()
        event.Skip()

    def _show(self, page):
        if not self._pager:
            ui.message(_("This text has only one part."))
            return
        if not 0 <= page < self._count and self._text.GetValue():
            ui.message(_("No more parts."))
            return
        try:
            text, self._page, self._count = self._pager(page)
        except Exception as error:
            showError(self, str(error))
            return
        self._text.SetValue(text)
        self._text.SetInsertionPoint(0)
        if self._count > 1:
            label = _("Part {n} of {count}").format(n=self._page + 1, count=self._count)
            self.SetStatusText(label)
            ui.message(label)

    def _saveAs(self):
        with wx.FileDialog(self, _("Save as"), wildcard=_("Text files (*.txt)|*.txt|All files|*.*"),
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(self._text.GetValue())
        ui.message(_("Saved."))


class EditorFrame(_TextWindow):
    """Edit text. save(text) writes it (and may raise); commit(text, message) is optional.

    remote=True: saving means committing to GitHub (Ctrl+S asks for the commit message).
    onClosed() runs after the window closes, so lists can refresh.
    """

    def __init__(self, parent, title, text, save=None, commit=None, defaultMessage="", remote=False,
                 readOnly=False, onClosed=None):
        super().__init__(parent, title, text, readOnly=readOnly)
        self._save, self._commit = save, commit
        self._defaultMessage = defaultMessage
        self._remote = remote
        self._readOnly = readOnly
        self._saved = text
        self._busy = False
        self._onClosed = onClosed
        bar = wx.MenuBar()
        fileItems = []
        if remote:
            fileItems.append((_("Commit changes to GitHub...\tCtrl+S"), lambda: self._commitRemote()))
        else:
            fileItems.append((_("Save\tCtrl+S"), self._saveLocal))
            if commit:
                fileItems.append((_("Save and commit...\tCtrl+Shift+S"), self._saveAndCommit))
        fileItems += [None, (_("&Close\tCtrl+W"), self.Close)]
        self._fileItems = fileItems
        self._menu(bar, _("&File"), fileItems)
        self._menu(bar, _("&Edit"), self._editItems())
        self._windowMenu(bar)
        self.SetMenuBar(bar)
        self.Bind(wx.EVT_CLOSE, self._onClose)
        if readOnly:
            self.SetStatusText(_("Read only."))
        self.Show()
        self._text.SetFocus()
        self._text.SetInsertionPoint(0)

    def _current(self):
        return self._text.GetValue().replace("\r\n", "\n")

    def _changed(self):
        return not self._readOnly and self._current() != self._saved

    def _saveLocal(self):
        if self._readOnly:
            return False
        try:
            self._save(self._text.GetValue())
        except Exception as error:
            showError(self, str(error))
            return False
        self._saved = self._current()
        self.SetStatusText(_("Saved."))
        ui.message(_("Saved."))
        return True

    def _saveAndCommit(self):
        if not self._saveLocal():
            return
        message = askText(self, _("Commit message"), _("Commit this file"), default=self._defaultMessage)
        if message and message.strip():
            try:
                self._commit(self._current(), message.strip())
            except Exception as error:
                showError(self, str(error))
                return
            ui.message(_("Committed. To put it on GitHub, use Send changes to GitHub (Ctrl+Shift+U)."))

    def _commitRemote(self, closeAfter=False):
        if self._readOnly or self._busy:
            return
        if not self._changed():
            ui.message(_("Nothing changed."))
            return
        message = askText(self, _("Commit message"), _("Commit changes"), default=self._defaultMessage)
        if not message or not message.strip():
            return
        text = self._current()
        self._busy = True
        self.SetStatusText(_("Saving to GitHub..."))
        ui.message(_("Saving to GitHub..."))

        def done(result, error):
            self._busy = False
            if error:
                showError(self, error)
                return
            self._saved = text
            self.SetStatusText(_("Committed to GitHub."))
            ui.message(_("Committed to GitHub."))
            if closeAfter:
                self._closed()
        runAsync(self, lambda: self._commit(text, message.strip()), done)

    def _onClose(self, event):
        if self._busy:
            ui.message(_("Please wait until the current operation finishes."))
            event.Veto()
            return
        if self._changed() and event.CanVeto():
            question = _("Commit the changes before closing?") if self._remote else _("Save the changes before closing?")
            if (not self.IsShown() or not self.IsActive()) and not modalOpen():
                self.bringToFront()  # the question is about this text: show it first
            # the title says which text is asked about, also when it is closed from the list of open windows
            answer = messageBox(question, wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, self, self.GetTitle())
            if answer == wx.CANCEL:
                event.Veto()
                return
            if answer == wx.YES:
                if self._remote:
                    event.Veto()
                    self._commitRemote(closeAfter=True)
                    return
                if not self._saveLocal():
                    event.Veto()
                    return
        self._closed()

    def _closed(self):
        self.leavePage()
        self.Destroy()
        if self._onClosed:
            try:
                self._onClosed()
            except RuntimeError:
                pass  # the window that asked to be told has closed meanwhile


class HtmlFrame(PageMixin, wx.Frame):
    """A web page inside the program (Edge WebView2), so NVDA's browse mode works: H for headings, K for links."""

    def __init__(self, parent, title, html):
        owner = self._initPage(parent)
        super().__init__(owner, title=title, size=(950, 700))
        import wx.html2
        self._html = html
        self._view = wx.html2.WebView.New(self)
        bar = wx.MenuBar()
        menu = wx.Menu()
        browser = menu.Append(wx.ID_ANY, _("Open in the web browser\tCtrl+Shift+B"))
        close = menu.Append(wx.ID_ANY, _("&Close\tCtrl+W"))
        self.Bind(wx.EVT_MENU, lambda e: _openPageInBrowser(self._html), browser)
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), close)
        bar.Append(menu, _("&File"))
        windowMenu = wx.Menu()
        bar.Append(windowMenu, _("&Window"))
        self.Bind(wx.EVT_MENU_OPEN, lambda e: self.fillWindowMenu(windowMenu) if e.GetMenu() is windowMenu
                  else e.Skip())
        self.SetMenuBar(bar)
        self.Bind(wx.EVT_CLOSE, self._onCloseHtml)
        self.Bind(wx.EVT_CHAR_HOOK, lambda e: None if self.handlePageKey(e) else e.Skip())
        self._view.Bind(wx.html2.EVT_WEBVIEW_LOADED, lambda e: wx.CallLater(200, self._loaded))
        self._pageReady()
        self._view.SetPage(html, "")
        self.Show()

    def Show(self, show=True):
        return self._showPage(show, super().Show)

    def pageFocus(self):
        return self._view

    def _onCloseHtml(self, event):
        self.leavePage()
        event.Skip()

    def _loaded(self):
        try:
            if self.IsShown() and (not self._inPlace or self is pagesCurrent()):
                self._focusPage()
                ui.message(self.GetTitle())
        except RuntimeError:
            pass


def _openPageInBrowser(page):
    handle, path = tempfile.mkstemp(prefix="ghx-", suffix=".html")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(page)
    wx.LaunchDefaultBrowser("file:///" + path.replace("\\", "/"))


PAGE = """<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:"Segoe UI","Nirmala UI",sans-serif;line-height:1.5;max-width:50em;margin:1em auto;padding:0 1em}}
pre{{white-space:pre-wrap}}</style></head><body>{body}</body></html>"""


def showHtml(parent, title, body, lang="en"):
    import html as htmlLib
    page = PAGE.format(lang=lang, title=htmlLib.escape(title), body=body)
    try:
        import wx.html2
        if wx.html2.WebView.IsBackendAvailable(wx.html2.WebViewBackendEdge) or \
                wx.html2.WebView.IsBackendAvailable(wx.html2.WebViewBackendDefault):
            return HtmlFrame(parent, title, page)
    except Exception:
        pass
    _openPageInBrowser(page)  # no web view here: use the default browser
    return None


def showMarkdown(parent, title, text):
    return showHtml(parent, title, mdrender.toHtml(text or ""))
