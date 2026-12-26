# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/dylan/Desktop/PS4 JB/CreatorSniper/outfit-slots-github-upload/main.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/dylan/Desktop/PS4 JB/CreatorSniper/outfit-slots-github-upload/outfit-slots.html', '.'), ('C:/Users/dylan/Desktop/PS4 JB/CreatorSniper/outfit-slots-github-upload/gta-chalet-font.css', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Max1382OutfitSlots',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
