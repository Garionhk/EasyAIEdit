# -*- mode: python ; coding: utf-8 -*-
"""EasyAIEdit - the program itself.

Built by "Build EXE.bat". A spec rather than a command line because the unused
Qt libraries can only be dropped after PyInstaller has finished collecting
them - see build_common.py for what is left out and why.
"""
import os
import sys

sys.path.insert(0, SPECPATH)
from app import __version__ as VERSION
from build_common import EXCLUDES, strip_unused, version_file

APP_NAME = 'EasyAIEdit'

a = Analysis(
    ['EasyAIEdit.py'],
    pathex=[],
    binaries=[],
    # The layout has to match what app/paths.py resolve_dir() expects: the
    # workflows are read from resource_dir()/workflows at run time.
    # lang/ holds the translation catalogues; app/i18n.py reads them from
    # resource_dir()/lang, so the name here has to match.
    datas=[('workflows', 'workflows'), ('assets/icons', 'assets/icons'),
           ('lang', 'lang')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # A photo editor plays nothing, so Qt Multimedia and its 14 MB of video
    # decoder stay out of the program too.
    excludes=EXCLUDES + ['PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets'],
    noarchive=False,
    optimize=0,
)
a.binaries = strip_unused(a.binaries)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icons/EasyAIEdit.ico'],
    # So Explorer can tell one build from another: Properties -> Details shows
    # the version and when it was built.
    version=version_file(os.path.join(SPECPATH, 'build'), APP_NAME,
                         'Photo edits with Qwen Image 2.1 and FLUX 3 Klein', VERSION),
)
