# -*- mode: python ; coding: utf-8 -*-
import argparse
from PyInstaller.utils.hooks import collect_all
from pathlib import PurePath

parser = argparse.ArgumentParser()
parser.add_argument('--single-file', action='store_true', help='Embed the Windows app and its dependencies in one executable')
options = parser.parse_args()

datas = [('assets/fonts', 'assets/fonts')]
binaries = []
hiddenimports = []
tmp_ret = collect_all('winsdk')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', 'unittest', 'pytest', 'pydoc', 'doctest', 'xmlrpc',
        'pdb', 'ftplib', 'imaplib', 'poplib', 'smtplib', 'telnetlib',
        'turtle', 'lib2to3', 'distutils', 'setuptools', 'pip', 'wheel',
    ],
    noarchive=False,
    optimize=0,
)
# Qt6Core uses the Windows ICU shim's unsuffixed exports. A third-party
# icuuc.dll can be found through the build host's PATH (e.g. Poppler), but
# exports version-suffixed symbols and makes the packaged UI fail at startup.
# Windows 10/11 supply the matching shim; do not shadow it in this bundle.
a.binaries = [entry for entry in a.binaries
              if PurePath(entry[0]).name.lower() not in {'icuuc.dll', 'icudt78.dll'}]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    *([a.binaries, a.datas] if options.single_file else []),
    [],
    exclude_binaries=not options.single_file,
    name='DATOfferBuilder',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='distribution/version.txt',
    icon=['assets/app.ico'],
)
if not options.single_file:
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name='DATOfferBuilder',
    )
