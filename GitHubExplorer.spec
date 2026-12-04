# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: the portable GitHub Explorer in ONE folder  dist\GitHubExplorer\
#   python -m PyInstaller --noconfirm --clean GitHubExplorer.spec        (see build_exe.bat)
# The docs and locale folders are placed next to GitHubExplorer.exe, where the program looks for them.
import os

root = os.path.abspath(SPECPATH)
datas, binaries, hiddenimports = [], [], []
try:
    from PyInstaller.utils.hooks import collect_all
    for module in ("accessible_output2", "libloader", "platform_utils"):
        try:
            d, b, h = collect_all(module)
            datas += d
            binaries += b
            hiddenimports += h
        except Exception:
            pass
except Exception:
    pass

a = Analysis([os.path.join(root, "app.py")], pathex=[root], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports + ["wx.html2"], excludes=["tkinter", "matplotlib", "numpy", "scipy", "PIL"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="GitHubExplorer", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="GitHubExplorer")

# docs and translations beside the exe (sys.executable's folder), not inside _internal
import shutil
dist = os.path.join(DISTPATH, "GitHubExplorer")
for folder in ("docs", "locale"):
    target = os.path.join(dist, folder)
    if os.path.isdir(target):
        shutil.rmtree(target)
    shutil.copytree(os.path.join(root, folder), target, ignore=shutil.ignore_patterns("*.po"))
for name in ("README.md", "LICENSE"):
    if os.path.exists(os.path.join(root, name)):
        shutil.copy2(os.path.join(root, name), dist)
# git is not included: at the first start the program offers to download and install Git for Windows
