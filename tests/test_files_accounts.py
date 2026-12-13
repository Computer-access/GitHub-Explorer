"""Local file operations, several accounts, settings and the Markdown renderer.

The Recycle Bin test moves one small temporary file (gdx-recycle-test.txt) to the Windows Recycle Bin.
Run: python tests/test_files_accounts.py
"""
import sys
import tempfile
from pathlib import Path

from helpers import check

from ghx import fileops as fo
from ghx import mdrender
from ghx.accounts import AccountManager
from ghx.auth import CREDENTIAL_TARGET, CredentialStore
from ghx.store import AddonSettings, StoreError

root = Path(tempfile.mkdtemp(prefix="gdx-files-"))
(root / ".git").mkdir()
(root / "docs").mkdir()
(root / "docs" / "a.md").write_bytes(b"# Title\r\nline\r\n")
(root / "big.txt").write_text("x" * 250_000, encoding="utf-8")
(root / "bin.dat").write_bytes(b"\0\1\2" * 10)
(root / "pic.png").write_bytes(b"\x89PNG")

check([e[1] for e in fo.listDirectory(root)] == ["docs", "big.txt", "bin.dat", "pic.png"],
      "list hides .git, folders first")
check(fo.listDirectory(root, "docs") == [("file", "a.md", "docs/a.md")], "list sub folder")
for bad in ("../x", "docs/../../x", ".git/config", "a<b"):
    try:
        fo.resolveInside(root, bad)
        raise AssertionError("path accepted: " + bad)
    except fo.FileOpError:
        pass
print("ok: paths outside the repository or into .git refused")
text, page, count = fo.readPage(root, "big.txt")
check(count == 3 and len(text) == fo.PAGE_CHARS and page == 0, "large file in parts")
check(fo.readPage(root, "big.txt", 9)[1] == 2, "page number is clamped")
for name, expected in (("bin.dat", "binary"), ("pic.png", "image")):
    try:
        fo.readPage(root, name)
        raise AssertionError(name)
    except fo.FileOpError as error:
        check(expected in str(error), f"{name} refused as {expected}")
check(fo.fileKind("README.md") == "markdown" and fo.fileKind("x.JPG") == "image", "file kinds")

text, info = fo.readForEdit(root, "docs/a.md")
check(text == "# Title\nline\n" and info["newline"] == "\r\n", "edit keeps line ending info")
fo.writeText(root, "docs/a.md", text + "more\n", info)
check((root / "docs" / "a.md").read_bytes() == b"# Title\r\nline\r\nmore\r\n", "save keeps Windows line endings")
(root / "bom.txt").write_bytes(b"\xef\xbb\xbfhello\n")
text, info = fo.readForEdit(root, "bom.txt")
fo.writeText(root, "bom.txt", text + "x\n", info)
check((root / "bom.txt").read_bytes() == b"\xef\xbb\xbfhello\nx\n", "save keeps the BOM")

check(fo.newFile(root, "docs", "b.txt", "hi") == "docs/b.txt" and (root / "docs" / "b.txt").exists(), "new file")
check(fo.newFolder(root, "", "src") == "src" and (root / "src").is_dir(), "new folder")
for bad in ("con", "a:b", "", "x.", ".git"):
    try:
        fo.newFile(root, "", bad)
        raise AssertionError("name accepted: " + bad)
    except fo.FileOpError:
        pass
print("ok: invalid Windows names refused")
try:
    fo.newFile(root, "docs", "b.txt")
    raise AssertionError("duplicate")
except fo.FileOpError:
    print("ok: existing name refused")
check(fo.renameOrMove(root, "docs/b.txt", "src/c.txt") == "src/c.txt" and (root / "src" / "c.txt").exists(),
      "move to another folder")
check(fo.renameOrMove(root, "src/c.txt", "src/C.txt") == "src/C.txt"
      and [p.name for p in (root / "src").iterdir()] == ["C.txt"], "rename that only changes letter case")
try:
    fo.renameOrMove(root, "docs", "docs/inner")
    raise AssertionError("folder into itself")
except fo.FileOpError:
    print("ok: folder cannot move into itself")
check(fo.copyItem(root, "docs", "docs-copy") == "docs-copy" and (root / "docs-copy" / "a.md").exists(),
      "copy folder")
check(fo.copyItem(root, "src/C.txt", "src/D.txt") == "src/D.txt", "copy file")
outside = Path(tempfile.mkdtemp()) / "ext.txt"
outside.write_text("e", encoding="utf-8")
check(fo.copyFromOutside(root, "src", str(outside)) == "src/ext.txt", "add a file from the computer")
if sys.platform == "win32":
    victim = root / "gdx-recycle-test.txt"
    victim.write_text("delete me", encoding="utf-8")
    fo.moveToRecycleBin(root, "gdx-recycle-test.txt")
    check(not victim.exists(), "moved to the Recycle Bin")
try:
    fo.moveToRecycleBin(root, "")
    raise AssertionError("root deleted")
except fo.FileOpError:
    print("ok: the repository folder itself cannot be deleted")
check(fo.formatSize(1536) == "1.5 KB", "size text")

# settings
config = Path(tempfile.mkdtemp())
settings = AddonSettings(config)
settings.setClientId("Iv1.abcdef123456")
check(settings.clientId() == "Iv1.abcdef123456", "client id")
try:
    settings.setClientId("bad id!")
    raise AssertionError("bad client id")
except StoreError:
    print("ok: bad client id refused")
try:
    settings.setGitPath(str(root / "docs" / "a.md"))
    raise AssertionError("non-git file accepted")
except StoreError:
    print("ok: git path must be git.exe")
settings.setGitPath("")
check(settings.gitPath() == "" and settings.clientId() == "Iv1.abcdef123456", "settings keep other keys")


# accounts
class Mem:
    def __init__(self): self.d = {}
    def write(self, t, v): self.d[t] = v
    def read(self, t): return self.d.get(t)
    def delete(self, t): self.d.pop(t, None)


mem = Mem()
CredentialStore(CREDENTIAL_TARGET, backend=mem).saveToken("old-token")
acc = AccountManager(settings, backend=mem)
check(acc.loadToken() == "old-token" and acc.hasLegacyToken(), "token of earlier versions still works")
check(acc.migrateLegacy(lambda token: "alice" if token == "old-token" else "") == "alice", "migrate to a name")
check(acc.accounts() == ["alice"] and acc.activeLogin() == "alice" and acc.loadToken() == "old-token"
      and CREDENTIAL_TARGET not in mem.d, "migrated token moved to its own entry")
acc.addAccount("bob", "bob-token")
check(acc.activeLogin() == "bob" and acc.loadToken() == "bob-token", "second account becomes active")
acc.setActive("alice")
check(acc.loadToken() == "old-token", "switch account")
acc.deleteToken()
check(acc.accounts() == ["bob"] and acc.activeLogin() == "bob" and acc.loadToken() == "bob-token",
      "sign out of one account keeps the other")
acc.removeAccount("bob")
check(acc.accounts() == [] and acc.loadToken() is None, "no accounts left")
check(not any("token" in str(v) for v in AddonSettings(config)._read().values()), "no token in settings.json")

# a sign-in found in Credential Manager is reported, so the start can say where it came from
class Listed(Mem):
    def listTargets(self, prefix): return [t for t in self.d if t.startswith(prefix)]


listed = Listed()
listed.write(CREDENTIAL_TARGET + "/carol", "carol-token")
fresh = AccountManager(AddonSettings(Path(tempfile.mkdtemp())), backend=listed)
check(fresh.activeLogin() == "carol" and fresh.foundOnComputer == ["carol"],
      "a new copy reports the sign-in it found on this computer")
keeps = AccountManager(AddonSettings(Path(tempfile.mkdtemp())), backend=listed)
keeps._settings.set("accounts", ["carol"])
keeps._settings.set("activeAccount", "carol")
check(keeps.activeLogin() == "carol" and keeps.foundOnComputer == [], "a copy with its own account list found nothing new")
empty = AccountManager(AddonSettings(Path(tempfile.mkdtemp())), backend=Listed())
check(empty.activeLogin() == "" and empty.foundOnComputer == [], "nothing saved: nothing found")

# markdown
page = mdrender.toHtml("# Head\n\nText **bold** [link](https://x.y) [bad](javascript:alert(1))\n\n"
                       "- [x] done\n- item\n\n```\ncode <b>\n```\n<script>alert(1)</script>\n| a | b |\n|---|---|\n| 1 | 2 |")
check("<h1>Head</h1>" in page and "<strong>bold</strong>" in page and '<a href="https://x.y">' in page,
      "markdown headings, bold, links")
check("javascript:" not in page and "<script>" not in page and "&lt;b&gt;" in page, "unsafe HTML removed")
check("[done] done" in page and "<table>" in page, "task lists and tables")
print("ALL FILE AND ACCOUNT TESTS RAN")
