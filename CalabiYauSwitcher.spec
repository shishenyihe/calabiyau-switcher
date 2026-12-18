# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

ROOT = Path(SPECPATH)

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[(str(ROOT / "assets"), "assets"), (str(ROOT / "LICENSE"), ".")],
    hiddenimports=[
        "detect",
        "app",
        "controller",
        "paths",
        "processes",
        "profiles",
        "snapshot",
        "ui",
        "tkinter",
        "tkinter.filedialog",
        "tkinter.messagebox",
        "tkinter.simpledialog",
        "tkinter.ttk",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
# onefile 退出时，引导进程仍映射着解压目录里的 VC 运行库。这两份删不掉，
# 窗口模式就会弹出 “Failed to remove temporary directory”。
# 系统里已有更新的 VCRUNTIME140，不打进包，临时目录才能删干净。
# 目标机器需要已安装 VC++ 2015-2022 x64；卡拉比丘本身会带上这份运行库。
_excluded_binaries = {"vcruntime140.dll", "vcruntime140_1.dll"}
a.binaries = [
    entry
    for entry in a.binaries
    if Path(entry[0]).name.lower() not in _excluded_binaries
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="CalabiYauSwitcher",
    icon=str(ROOT / "assets" / "app.ico"),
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
    uac_admin=False,
)
