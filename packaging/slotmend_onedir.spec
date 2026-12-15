# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller fast-start onedir spec for SlotMend Windows portable bundle (zero %TEMP% unpack)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

repo_root = Path(SPECPATH).parent
tzdata_files = collect_data_files("tzdata")

datas = [
    (str(repo_root / "src" / "slotmend" / "web"), "slotmend/web"),
    (str(repo_root / "src" / "slotmend" / "demo_data" / "demo_calendar.ics"), "slotmend/demo_data"),
    *tzdata_files,
]

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "multipart",
    "tzdata",
    "httpx",
    "cryptography.exceptions",
    "cryptography.hazmat.primitives.ciphers.aead",
]

a = Analysis(
    [str(repo_root / "packaging" / "slotmend_entry.py")],
    pathex=[str(repo_root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "scipy",
        "pandas",
        "PIL",
        "playwright",
        "pytest",
        "_pytest",
        "mypy",
        "ruff",
        "unittest",
        "pydoc",
        "doctest",
        "lib2to3",
        "pdb",
        "bdb",
        "turtle",
        "curses",
        "idlelib",
        "setuptools",
        "pkg_resources",
        "pip",
        "wheel",
        "ensurepip",
        "xmlrpc",
        "ftplib",
        "imaplib",
        "poplib",
        "smtplib",
        "telnetlib",
        "uvicorn.protocols.websockets",
        "websockets",
        "wsproto",
        "watchfiles",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="slotmend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="slotmend-portable",
)
