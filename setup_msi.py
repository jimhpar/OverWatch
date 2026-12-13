"""
cx_Freeze setup script to build native MSI installer for Windows deployment.
Installs LAN Screen Monitor to C:\\Program Files\\LAN Screen Monitor.
Publisher: Blackbox THC

Usage:
  python setup_msi.py bdist_msi
"""

import os
import sys
from cx_Freeze import setup, Executable

# Collect Visual C++ Redistributable DLLs so client PCs without VC++ Redistributable can load PyQt6
_vcredist_files = []
if sys.platform == "win32":
    _sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    for _dll in (
        "vcruntime140.dll",
        "vcruntime140_1.dll",
        "msvcp140.dll",
        "msvcp140_1.dll",
        "msvcp140_2.dll",
    ):
        _p = os.path.join(_sys32, _dll)
        if os.path.exists(_p):
            _vcredist_files.append((_p, _dll))

# Include all required data files and packages
build_exe_options = {
    "include_msvcr": True,
    "zip_include_packages": ["*"],
    "zip_exclude_packages": ["PyQt6", "cv2", "numpy", "pynput", "mss", "websockets"],
    "packages": [
        "os", "sys", "json", "asyncio", "socket", "threading", "traceback", "re",
        "PyQt6", "websockets", "mss", "cv2", "pynput", "numpy",
    ],
    "include_files": [
        "app_icon.ico",
        "style.qss",
        "config.py",
        "protocol.py",
        "master_dashboard.py",
        "employee_client.py",
        "updater.py",
        "single_instance.py",
        "Attention.jpg",
        "LICENSE",
        "logo",
    ] + _vcredist_files,
    "excludes": ["tkinter", "unittest"],
}

# Base for Windows GUI application (no console window)
base = "gui" if sys.platform == "win32" else None

# MSI directory definitions
msi_directories = [
    ("ProgramMenuFolder", "TARGETDIR", "."),
    ("DesktopFolder", "TARGETDIR", "."),
    ("StartupFolder", "TARGETDIR", "."),
]

# MSI custom tables for Desktop, Start Menu (Search indexable), and Startup shortcuts
msi_data = {
    "Shortcut": [
        (
            "DesktopShortcut",
            "DesktopFolder",
            "Overwatch",
            "TARGETDIR",
            "[TARGETDIR]Overwatch.exe",
            None,
            "Overwatch LAN Live Screen Monitoring System",
            None,
            "InstallIcon",
            None,
            None,
            "TARGETDIR",
        ),
        (
            "ProgramMenuShortcut",
            "ProgramMenuFolder",
            "Overwatch",
            "TARGETDIR",
            "[TARGETDIR]Overwatch.exe",
            None,
            "Overwatch LAN Live Screen Monitoring System",
            None,
            "InstallIcon",
            None,
            None,
            "TARGETDIR",
        ),
        (
            "StartupShortcut",
            "StartupFolder",
            "Overwatch",
            "TARGETDIR",
            "[TARGETDIR]Overwatch.exe",
            None,
            "Overwatch LAN Live Screen Monitoring System",
            None,
            "InstallIcon",
            None,
            None,
            "TARGETDIR",
        ),
    ]
}

# MSI installer options
bdist_msi_options = {
    "all_users": True,
    "initial_target_dir": r"[ProgramFiles64Folder]\Overwatch",
    "install_icon": "app_icon.ico",
    "upgrade_code": "{7A82987E-127E-4E76-A833-89945D081977}",
    "launch_on_finish": True,
    "directories": msi_directories,
    "data": msi_data,
}

executables = [
    Executable(
        "launcher.py",
        base=base,
        target_name="Overwatch.exe",
        copyright="Copyright 2026 Blackbox THC",
        icon="app_icon.ico",
    ),
]

setup(
    name="Overwatch",
    version="4.8.0",
    description="Overwatch LAN Live Screen Monitoring System v4.8.0",
    author="Blackbox THC",
    author_email="",
    options={
        "build_exe": build_exe_options,
        "bdist_msi": bdist_msi_options,
    },
    executables=executables,
)
