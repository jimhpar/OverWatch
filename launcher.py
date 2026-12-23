"""
LAN Screen Monitor - Unified Launcher
Displays a role selection screen on first launch, then starts the selected mode.
"""

import sys
import os
import re
import json
import traceback

from config import Config

# Ensure bundled modules are importable (PyInstaller _MEIPASS / cx_Freeze exe dir)
_bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(__file__)))
if _bundle_dir not in sys.path:
    sys.path.insert(0, _bundle_dir)

# Ensure Qt6 & VC++ runtime DLL directories are registered before importing PyQt6 (fixes cx_Freeze DLL load failed on client PCs)
if sys.platform == "win32" and getattr(sys, 'frozen', False):
    _dll_candidates = [
        _bundle_dir,
        os.path.join(_bundle_dir, "lib"),
        os.path.join(_bundle_dir, "lib", "PyQt6", "Qt6", "bin"),
        os.path.join(_bundle_dir, "PyQt6", "Qt6", "bin"),
    ]
    for _d in _dll_candidates:
        if os.path.isdir(_d):
            try:
                os.add_dll_directory(_d)
            except Exception:
                pass
            if _d not in os.environ.get("PATH", ""):
                os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")


def get_app_dir():
    """Get the directory where the application is installed/running."""
    if getattr(sys, 'frozen', False):
        # Running as compiled executable (PyInstaller or cx_Freeze)
        return os.path.dirname(sys.executable)
    else:
        # Running as script
        return os.path.dirname(os.path.abspath(__file__))


def cleanup_installation_residue():
    """Purges only temporary leftover files (.tmp, .bak, tmp_*) from the top-level
    installation directory. Never touches .pyc/.pyo or lib/ which contain cx_Freeze modules."""
    app_dir = get_app_dir()
    if not os.path.exists(app_dir):
        return

    try:
        for f in os.listdir(app_dir):
            full_path = os.path.join(app_dir, f)
            if os.path.isfile(full_path) and (f.endswith(('.tmp', '.bak')) or f.startswith('tmp_')):
                try:
                    os.remove(full_path)
                except Exception:
                    pass
    except Exception:
        pass


def cleanup_older_installations():
    """Detects and uninstalls any legacy/duplicate versions of Overwatch or
    LAN Screen Monitor from Windows Installer so users never have two versions installed."""
    # Running from source must never uninstall the copy that is in use on this PC
    if sys.platform != "win32" or not getattr(sys, 'frozen', False):
        return

    try:
        import winreg
        import subprocess

        def as_numbers(version):
            return [int(n) for n in re.findall(r"\d+", str(version))]

        current_ver = as_numbers(Config.VERSION)
        roots = [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]
        subpaths = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ]

        for root in roots:
            for subpath in subpaths:
                try:
                    key = winreg.OpenKey(root, subpath, 0, winreg.KEY_READ)
                    num_subkeys = winreg.QueryInfoKey(key)[0]
                    for i in range(num_subkeys):
                        try:
                            subkey_name = winreg.EnumKey(key, i)
                            sub = winreg.OpenKey(key, subkey_name, 0, winreg.KEY_READ)
                            try:
                                display_name, _ = winreg.QueryValueEx(sub, "DisplayName")
                                display_version = ""
                                try:
                                    display_version, _ = winreg.QueryValueEx(sub, "DisplayVersion")
                                except Exception:
                                    pass

                                name_lower = display_name.lower()
                                if ("overwatch" in name_lower or "lan screen monitor" in name_lower) and display_version and as_numbers(display_version) < current_ver:
                                    print(f"[Launcher] Found older version: {display_name} v{display_version} ({subkey_name}). Triggering silent removal...")
                                    if subkey_name.startswith("{") and subkey_name.endswith("}"):
                                        subprocess.Popen(f'msiexec.exe /x {subkey_name} /qn', shell=True)
                            finally:
                                winreg.CloseKey(sub)
                        except Exception:
                            pass
                    winreg.CloseKey(key)
                except Exception:
                    pass
    except Exception as e:
        print(f"[Launcher] Error during older versions check: {e}")


def get_role_config_path():
    """Path to the role configuration file."""
    return os.path.join(os.path.expanduser("~"), "lan_monitor_role.json")


def load_saved_role():
    """Load previously saved role selection."""
    config_path = get_role_config_path()
    if os.path.exists(config_path):
        try:
            with open(config_path, "r") as f:
                data = json.load(f)
                return data.get("role")
        except Exception:
            pass
    return None


def save_role(role):
    """Save role selection to config file."""
    config_path = get_role_config_path()
    try:
        with open(config_path, "w") as f:
            json.dump({"role": role}, f, indent=2)
    except Exception as e:
        print(f"[Launcher] Could not save role: {e}")


def show_role_selector():
    """Show a beautiful role selection window and return the chosen role."""
    from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                                 QLabel, QPushButton, QFrame, QGraphicsDropShadowEffect)
    from PyQt6.QtGui import QColor, QIcon
    from PyQt6.QtCore import Qt
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    icon_path = os.path.join(bundle_dir, "app_icon.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    selected_role = [None]  # mutable container for closure

    # --- Main Window ---
    window = QWidget()
    window.setWindowTitle(f"{Config.APP_NAME} - Setup")
    if os.path.exists(icon_path):
        window.setWindowIcon(QIcon(icon_path))
    from glass_ui import set_taskbar_identity
    set_taskbar_identity(window)

    window.setFixedSize(700, 480)
    window.setStyleSheet("""
        QWidget {
            background-color: #0F172A;
            font-family: 'Segoe UI', 'Inter', sans-serif;
            color: #F8FAFC;
        }
    """)

    main_layout = QVBoxLayout(window)
    main_layout.setContentsMargins(40, 36, 40, 36)
    main_layout.setSpacing(20)

    # Title
    title = QLabel(f"🛡️ {Config.APP_NAME}", window)
    title.setStyleSheet("font-size: 26px; font-weight: 800; color: #FF9C00;")
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    main_layout.addWidget(title)

    subtitle = QLabel("Choose your installation mode", window)
    subtitle.setStyleSheet("font-size: 14px; color: #94A3B8; margin-bottom: 8px;")
    subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
    main_layout.addWidget(subtitle)

    # Publisher
    pub_lbl = QLabel("by Blackbox THC", window)
    pub_lbl.setStyleSheet("font-size: 11px; color: #475569;")
    pub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    main_layout.addWidget(pub_lbl)

    # Cards Row
    cards_row = QHBoxLayout()
    cards_row.setSpacing(24)

    def make_role_card(icon, title_text, desc_text, role_value, accent_color):
        card = QFrame(window)
        card.setFixedSize(280, 240)
        card.setStyleSheet(f"""
            QFrame {{
                background-color: rgba(30, 41, 59, 0.85);
                border: 2px solid rgba({accent_color}, 0.3);
                border-radius: 16px;
            }}
            QFrame:hover {{
                border: 2px solid rgba({accent_color}, 0.8);
                background-color: rgba(30, 41, 59, 0.95);
            }}
        """)

        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(25)
        shadow.setColor(QColor(0, 0, 0, 100))
        shadow.setOffset(0, 6)
        card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 24, 24, 24)
        card_layout.setSpacing(12)
        card_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_lbl = QLabel(icon, card)
        icon_lbl.setStyleSheet("font-size: 40px;")
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(icon_lbl)

        title_lbl = QLabel(title_text, card)
        title_lbl.setStyleSheet(f"font-size: 18px; font-weight: 700; color: rgb({accent_color});")
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title_lbl)

        desc_lbl = QLabel(desc_text, card)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("font-size: 12px; color: #94A3B8;")
        desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(desc_lbl)

        select_btn = QPushButton(f"Select {title_text}", card)
        select_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: rgba({accent_color}, 0.2);
                border: 1px solid rgb({accent_color});
                border-radius: 10px;
                color: rgb({accent_color});
                padding: 10px;
                font-weight: 700;
                font-size: 13px;
            }}
            QPushButton:hover {{
                background-color: rgba({accent_color}, 0.4);
                color: #FFFFFF;
            }}
        """)
        select_btn.clicked.connect(lambda: (selected_role.__setitem__(0, role_value), save_role(role_value), window.close()))
        card_layout.addWidget(select_btn)

        return card

    # Manager Card
    manager_card = make_role_card(
        "\U0001f441\ufe0f", "Manager Mode",
        "Monitor all employee screens in real-time. View, control, and manage connected PCs.",
        "manager",
        "0, 243, 255"  # Cyan
    )
    cards_row.addWidget(manager_card)

    # Client Card
    client_card = make_role_card(
        "\U0001f4bb", "Client Mode",
        "Stream this PC's screen to the Master Dashboard. Runs silently in system tray.",
        "client",
        "16, 185, 129"  # Green
    )
    cards_row.addWidget(client_card)

    main_layout.addLayout(cards_row)
    main_layout.addStretch()

    # Footer
    footer = QLabel(f"v{Config.VERSION} | This software monitors LAN-connected PC screens", window)
    footer.setStyleSheet("font-size: 11px; color: #475569;")
    footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
    main_layout.addWidget(footer)

    window.show()
    app.exec()

    return selected_role[0]


def launch_manager(instance_controller=None):
    """Start the Master Dashboard."""
    from master_dashboard import main as master_main
    master_main(instance_controller=instance_controller)


def launch_client(instance_controller=None):
    """Start the Employee Client (request elevation on Windows so UAC prompts are controllable)."""
    if sys.platform == "win32" and "--no-elevate" not in sys.argv:
        try:
            import ctypes
            if not ctypes.windll.shell32.IsUserAnAdmin():
                if instance_controller:
                    instance_controller.cleanup()
                if getattr(sys, 'frozen', False):
                    exe = sys.executable
                    params = " ".join([f'"{a}"' for a in sys.argv[1:]] + ["--no-elevate"])
                    work_dir = os.path.dirname(exe)
                else:
                    exe = sys.executable
                    params = " ".join([f'"{os.path.abspath(__file__)}"'] + [f'"{a}"' for a in sys.argv[1:]] + ["--no-elevate"])
                    work_dir = os.path.dirname(os.path.abspath(__file__))
                ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, work_dir, 1)
                if ret > 32:
                    sys.exit(0)
                # Declined: carry on without admin rights, and do not ask a second time
                sys.argv.append("--no-elevate")
        except Exception:
            pass
    from employee_client import main as client_main
    client_main(instance_controller=instance_controller)


def main():
    try:
        if sys.platform == "win32":
            import ctypes
            try:
                # Per-Monitor v2 DPI Awareness (prevents zoom/cropping artifacts)
                ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                try:
                    ctypes.windll.shcore.SetProcessDpiAwareness(2)
                except Exception:
                    try:
                        ctypes.windll.user32.SetProcessDPIAware()
                    except Exception:
                        pass

            myappid = Config.WINDOWS_APP_ID
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)

        # Clean any old leftover files or residue from previous installations/upgrades
        cleanup_installation_residue()
        cleanup_older_installations()

        # Single Instance Protection: ensure QApplication exists for IPC socket
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance()
        if not app:
            app = QApplication(sys.argv)

        from single_instance import SingleInstanceController
        instance_controller = SingleInstanceController()
        if instance_controller.is_already_running():
            print("[Launcher] Another Overwatch instance is already running. Signaled existing instance to activate. Exiting cleanly.")
            sys.exit(0)

        # Check for --switch-role or --role <manager|client> flag
        force_select = "--switch-role" in sys.argv
        role = None
        if "--role" in sys.argv:
            idx = sys.argv.index("--role")
            if idx + 1 < len(sys.argv) and sys.argv[idx + 1] in ("manager", "client"):
                role = sys.argv[idx + 1]
        if not role and not force_select:
            role = load_saved_role()

        if not role:
            role = show_role_selector()

        if not role:
            # User closed the selector without choosing
            sys.exit(0)

        if role == "manager":
            launch_manager(instance_controller)
        elif role == "client":
            launch_client(instance_controller)
        else:
            print(f"[Launcher] Unknown role: {role}")
            sys.exit(1)

    except Exception as exc:
        crash_log = os.path.join(os.path.expanduser("~"), "overwatch_crash_log.txt")
        try:
            with open(crash_log, "w", encoding="utf-8") as f:
                traceback.print_exc(file=f)
        except Exception:
            pass
        traceback.print_exc()
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"Overwatch failed to start:\n\n{exc}\n\nDetails saved to:\n{crash_log}",
                    "Overwatch Startup Error",
                    0x10
                )
            except Exception:
                pass
        raise


if __name__ == "__main__":
    main()
