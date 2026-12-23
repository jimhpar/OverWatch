import sys
import os
import time
import uuid
import json
import base64
import hmac
import secrets
import asyncio
import socket
import threading
import traceback
import subprocess
import numpy as np
import cv2
import websockets
import websockets.exceptions

if sys.platform == "win32":
    import ctypes
    import ctypes.wintypes as wintypes

    # Enable Windows Per-Monitor v2 DPI Awareness at earliest entry
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    class POINT(ctypes.Structure):
        _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG)]

    class CURSORINFO(ctypes.Structure):
        _fields_ = [
            ('cbSize', wintypes.DWORD),
            ('flags', wintypes.DWORD),
            ('hCursor', wintypes.HANDLE),
            ('ptScreenPos', POINT)
        ]

    class ICONINFO(ctypes.Structure):
        _fields_ = [
            ('fIcon', wintypes.BOOL),
            ('xHotspot', wintypes.DWORD),
            ('yHotspot', wintypes.DWORD),
            ('hbmMask', wintypes.HBITMAP),
            ('hbmColor', wintypes.HBITMAP)
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ('biSize', wintypes.DWORD),
            ('biWidth', wintypes.LONG),
            ('biHeight', wintypes.LONG),
            ('biPlanes', wintypes.WORD),
            ('biBitCount', wintypes.WORD),
            ('biCompression', wintypes.DWORD),
            ('biSizeImage', wintypes.DWORD),
            ('biXPelsPerMeter', wintypes.LONG),
            ('biYPelsPerMeter', wintypes.LONG),
            ('biClrUsed', wintypes.DWORD),
            ('biClrImportant', wintypes.DWORD)
        ]

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
    user32.GetCursorInfo.restype = wintypes.BOOL
    user32.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ICONINFO)]
    user32.GetIconInfo.restype = wintypes.BOOL
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.DeleteObject.restype = wintypes.BOOL

    # Standard Windows System Cursors
    IDC_SYSTEM_CURSORS = {
        32512: "arrow",
        32513: "ibeam",
        32514: "wait",
        32515: "cross",
        32642: "sizenwse",
        32643: "sizenesw",
        32644: "sizewe",
        32645: "sizens",
        32646: "sizeall",
        32648: "no",
        32649: "hand",
        32650: "appstarting",
        32651: "help"
    }
    SYSTEM_CURSOR_HANDLES = {}
    for _cid, _cname in IDC_SYSTEM_CURSORS.items():
        try:
            _h = user32.LoadCursorW(None, ctypes.c_void_p(_cid))
            if _h:
                SYSTEM_CURSOR_HANDLES[_h] = _cname
        except Exception:
            pass

    def capture_active_cursor(cursor_size=32):
        """Captures active Windows cursor bitmap/type with strict GDI cleanup."""
        hdesk = None
        hdc_screen = None
        hdc_mem = None
        hbmp = None
        old_bmp = None
        ii_hbmColor = None
        ii_hbmMask = None
        try:
            hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
            if hdesk:
                user32.SetThreadDesktop(hdesk)

            ci = CURSORINFO()
            ci.cbSize = ctypes.sizeof(CURSORINFO)
            if not user32.GetCursorInfo(ctypes.byref(ci)) or not ci.hCursor or not (ci.flags & 1):
                return None, 0, 0, None, None, None, None

            cx, cy = int(ci.ptScreenPos.x), int(ci.ptScreenPos.y)
            cursor_handle = ci.hCursor
            cursor_handle_id = str(cursor_handle)

            if cursor_handle in SYSTEM_CURSOR_HANDLES:
                return cursor_handle_id, 0, 0, None, SYSTEM_CURSOR_HANDLES[cursor_handle], cx, cy

            ii = ICONINFO()
            if not user32.GetIconInfo(cursor_handle, ctypes.byref(ii)):
                return cursor_handle_id, 0, 0, None, None, cx, cy

            hx, hy = int(ii.xHotspot), int(ii.yHotspot)
            ii_hbmColor = ii.hbmColor
            ii_hbmMask = ii.hbmMask

            hdc_screen = user32.GetDC(0)
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

            bih = BITMAPINFOHEADER()
            bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bih.biWidth = cursor_size
            bih.biHeight = -cursor_size
            bih.biPlanes = 1
            bih.biBitCount = 32
            bih.biCompression = 0

            p_bits = ctypes.c_void_p()
            hbmp = gdi32.CreateDIBSection(hdc_screen, ctypes.byref(bih), 0, ctypes.byref(p_bits), 0, 0)
            old_bmp = gdi32.SelectObject(hdc_mem, hbmp)

            user32.DrawIconEx(hdc_mem, 0, 0, cursor_handle, cursor_size, cursor_size, 0, 0, 0x0003)

            buf = (ctypes.c_ubyte * (cursor_size * cursor_size * 4)).from_address(p_bits.value)
            arr = np.frombuffer(buf, dtype=np.uint8).reshape((cursor_size, cursor_size, 4)).copy()

            if not np.any(arr[:, :, 3] > 0):
                rgb_sum = np.sum(arr[:, :, :3], axis=2)
                arr[:, :, 3] = np.where(rgb_sum > 0, 255, 0).astype(np.uint8)

            success, png_bytes = cv2.imencode('.png', arr)
            b64_png = base64.b64encode(png_bytes.tobytes()).decode('utf-8') if success else None
            return cursor_handle_id, hx, hy, b64_png, None, cx, cy

        except Exception:
            return None, 0, 0, None, None, None, None
        finally:
            if hdc_mem:
                if old_bmp:
                    gdi32.SelectObject(hdc_mem, old_bmp)
                if hbmp:
                    gdi32.DeleteObject(hbmp)
                gdi32.DeleteDC(hdc_mem)
            if hdc_screen:
                user32.ReleaseDC(0, hdc_screen)
            if ii_hbmColor:
                gdi32.DeleteObject(ii_hbmColor)
            if ii_hbmMask:
                gdi32.DeleteObject(ii_hbmMask)
            if hdesk:
                user32.CloseDesktop(hdesk)

    WH_KEYBOARD_LL = 13
    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    WM_SYSKEYDOWN = 0x0104
    WM_SYSKEYUP = 0x0105
    VK_TAB = 0x09
    VK_ESCAPE = 0x1B
    VK_SPACE = 0x20
    VK_LWIN = 0x5B
    VK_RWIN = 0x5C
    VK_F4 = 0x73
    LLKHF_ALTDOWN = 0x20

    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ('vkCode', wintypes.DWORD),
            ('scanCode', wintypes.DWORD),
            ('flags', wintypes.DWORD),
            ('time', wintypes.DWORD),
            ('dwExtraInfo', ctypes.c_ulong)
        ]

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetKeyState.argtypes = [ctypes.c_int]
    user32.GetKeyState.restype = wintypes.SHORT

    class WindowsKeyboardHook:
        """Low-level Windows keyboard hook (WH_KEYBOARD_LL) to intercept and isolate
        system shortcuts (Alt+Tab, Win key, Alt+F4, Ctrl+Esc) so they execute exclusively
        on the remote client and do NOT trigger locally on the Admin PC."""

        def __init__(self, key_callback):
            self.key_callback = key_callback
            self.hook = None
            self._c_callback = None
            self.active = False
            self.target_window_hwnd = None

        def set_target_hwnd(self, hwnd):
            self.target_window_hwnd = hwnd

        def install(self):
            if self.hook:
                return
            try:
                def _proc(nCode, wParam, lParam):
                    if nCode >= 0 and self.active:
                        try:
                            fg_hwnd = user32.GetForegroundWindow()
                            if self.target_window_hwnd and fg_hwnd != self.target_window_hwnd:
                                return user32.CallNextHookEx(None, nCode, wParam, lParam)

                            kb = KBDLLHOOKSTRUCT.from_address(lParam)
                            is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                            vk = kb.vkCode
                            flags = kb.flags
                            alt_down = bool(flags & LLKHF_ALTDOWN)

                            # 1. Windows Key (VK_LWIN = 0x5B, VK_RWIN = 0x5C)
                            if vk in (VK_LWIN, VK_RWIN):
                                self.key_callback("win", is_down)
                                return 1

                            # 2. Alt+Tab
                            if vk == VK_TAB and alt_down:
                                self.key_callback("tab", is_down)
                                return 1

                            # 3. Alt+F4
                            if vk == VK_F4 and alt_down:
                                self.key_callback("f4", is_down)
                                return 1

                            # 4. Alt+Space
                            if vk == VK_SPACE and alt_down:
                                self.key_callback("space", is_down)
                                return 1

                            # 5. Ctrl+Esc
                            ctrl_down = bool(user32.GetKeyState(0x11) & 0x8000)
                            if vk == VK_ESCAPE and (ctrl_down or alt_down):
                                self.key_callback("esc", is_down)
                                return 1

                        except Exception:
                            pass

                    return user32.CallNextHookEx(None, nCode, wParam, lParam)

                self._c_callback = HOOKPROC(_proc)
                self.hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._c_callback, None, 0)
                self.active = bool(self.hook)
            except Exception as e:
                print(f"[WindowsKeyboardHook Install Error] {e}")

        def uninstall(self):
            if self.hook:
                try:
                    user32.UnhookWindowsHookEx(self.hook)
                except Exception:
                    pass
                self.hook = None
                self._c_callback = None
                self.active = False
else:
    def capture_active_cursor(cursor_size=32):
        return None, 0, 0, None, None, None, None
    WindowsKeyboardHook = None

from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QGridLayout, QLabel, QPushButton,
                             QScrollArea, QFrame, QDialog, QSlider,
                             QSpinBox, QFormLayout, QMenu, QInputDialog,
                             QFileDialog, QMessageBox, QLineEdit, QStackedWidget,
                             QSizePolicy)
from PyQt6.QtGui import (QPixmap, QImage, QColor, QIcon, QPainter, QCursor, QDrag, QPen,
                         QFont, QKeySequence, QShortcut)


def draw_cursor_highlight(pixmap, cursor_info, radius=14):
    """Draw a semi-transparent yellow circle at the remote user's cursor position."""
    if not cursor_info or not isinstance(cursor_info, dict):
        return
    nx = cursor_info.get("x")
    ny = cursor_info.get("y")
    if nx is None or ny is None:
        return
    try:
        cx = int(float(nx) * pixmap.width())
        cy = int(float(ny) * pixmap.height())
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(255, 220, 0, 110))
        painter.setPen(QPen(QColor(255, 190, 0, 210), max(1, radius // 6)))
        painter.drawEllipse(cx - radius, cy - radius, radius * 2, radius * 2)
        painter.end()
    except Exception:
        pass
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QEvent, QMimeData, QTimer, QPoint, QPointF, QRectF
import mss

CURSOR_SHAPE_MAP = {
    "arrow": Qt.CursorShape.ArrowCursor,
    "ibeam": Qt.CursorShape.IBeamCursor,
    "wait": Qt.CursorShape.WaitCursor,
    "cross": Qt.CursorShape.CrossCursor,
    "sizenwse": Qt.CursorShape.SizeFDiagCursor,
    "sizenesw": Qt.CursorShape.SizeBDiagCursor,
    "sizewe": Qt.CursorShape.SizeHorCursor,
    "sizens": Qt.CursorShape.SizeVerCursor,
    "sizeall": Qt.CursorShape.SizeAllCursor,
    "no": Qt.CursorShape.ForbiddenCursor,
    "hand": Qt.CursorShape.PointingHandCursor,
    "appstarting": Qt.CursorShape.BusyCursor,
    "help": Qt.CursorShape.WhatsThisCursor,
}

from config import Config
from glass_ui import (TEXT, TEXT_SOFT, Backdrop, CheckBox, ComboBox, DashboardState, ElidedLabel, PcListPanel,
                      decode_scaled, fit_rect, icon, icon_pixmap, logo_pixmap, make_button,
                      paint_font, paint_outline, paint_status_pill, resource_path, restyle,
                      rounded, set_taskbar_identity, toast)
from protocol import Protocol, PacketType, screen_point
from updater import (
    start_silent_daily_update_check,
    manual_check_for_updates,
    show_license_dialog,
    get_update_bridge,
    prompt_and_install_update
)
from single_instance import SingleInstanceController, bring_window_to_front

# Optional pynput for admin remote input execution
try:
    from pynput.mouse import Button, Controller as MouseController
    from pynput.keyboard import Key, Controller as KeyboardController
    PYNPUT_AVAILABLE = True
except ImportError:
    PYNPUT_AVAILABLE = False


_attention_b64_cache = None

def get_attention_image_b64():
    """Load and cache base64 encoded Attention.jpg for alert popups."""
    global _attention_b64_cache
    if _attention_b64_cache is not None:
        return _attention_b64_cache
    candidates = [
        getattr(sys, '_MEIPASS', ''),
        os.path.dirname(sys.executable),
        os.path.dirname(os.path.abspath(__file__)),
        os.getcwd(),
    ]
    for c in candidates:
        if not c:
            continue
        p = os.path.join(c, "Attention.jpg")
        if os.path.exists(p):
            try:
                with open(p, "rb") as f:
                    _attention_b64_cache = base64.b64encode(f.read()).decode("utf-8")
                    return _attention_b64_cache
            except Exception as e:
                print(f"[Attention Image] Error reading Attention.jpg: {e}")
    return None

def get_server_settings_path():
    return os.path.join(os.path.expanduser("~"), Config.SERVER_SETTINGS_FILE)

def load_server_settings():
    path = get_server_settings_path()
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                data = json.load(f)
                Config.OFFICE_CODE = str(data.get("office_code") or "")
                # Without an office code the built-in one is the only way in
                Config.ALLOW_OLD_CODE = not Config.OFFICE_CODE or data.get("allow_old_code", True) is not False
                if data.get("admin_password"):
                    Config.MASTER_ADMIN_PASSWORD = data.get("admin_password")
                if data.get("quality_preset") in Config.QUALITY_PRESETS:
                    Config.DEFAULT_QUALITY_PRESET = data.get("quality_preset")
                if data.get("target_fps"):
                    Config.DEFAULT_TARGET_FPS = int(data.get("target_fps"))
                if data.get("server_port"):
                    Config.DEFAULT_PORT = int(data.get("server_port"))
        except Exception as e:
            print(f"[Settings Error] {e}")

def save_server_settings():
    path = get_server_settings_path()
    try:
        with open(path, "w") as f:
            json.dump({
                "admin_password": Config.MASTER_ADMIN_PASSWORD,
                "office_code": Config.OFFICE_CODE,
                "allow_old_code": Config.ALLOW_OLD_CODE,
                "quality_preset": Config.DEFAULT_QUALITY_PRESET,
                "target_fps": Config.DEFAULT_TARGET_FPS,
                "server_port": Config.DEFAULT_PORT
            }, f, indent=2)
    except Exception as e:
        print(f"[Save Settings Error] {e}")


AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "OverwatchAdmin"  # The client uses its own entry, named Overwatch


def autostart_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --role manager --at-login'
    python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    launcher = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher.py")
    return f'"{python if os.path.exists(python) else sys.executable}" "{launcher}" --role manager --at-login'


def autostart_enabled():
    """True when this copy of the dashboard opens at Windows sign-in."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
            return winreg.QueryValueEx(key, AUTOSTART_NAME)[0] == autostart_command()
    except OSError:
        return False


def set_autostart(enabled):
    """Returns False when Windows refused the change."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as e:
        print(f"[Startup Error] {e}")
        return False


def same_secret(given, expected):
    return bool(expected) and hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def passcode_allowed(passcode):
    """The office code, or the built-in code while the admin still allows it."""
    if same_secret(passcode, Config.OFFICE_CODE):
        return True
    return (Config.ALLOW_OLD_CODE or not Config.OFFICE_CODE) and same_secret(passcode, Config.AUTH_TOKEN)


def admin_password_is_set():
    """The old default 'admin' counts as no password."""
    return Config.MASTER_ADMIN_PASSWORD.strip().lower() not in ("", "admin")


def new_secret_error(text, what):
    """Why a new password or office code cannot be used, or an empty string."""
    if len(text) < Config.MIN_SECRET_LENGTH:
        return f"The {what} needs at least {Config.MIN_SECRET_LENGTH} characters"
    if text == Config.AUTH_TOKEN:
        return f"Choose a different {what}"
    return ""


def new_office_code():
    """Easy to read aloud and type: no 0/O, 1/I/L."""
    letters = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(letters) for _ in range(8))
    return f"{code[:4]}-{code[4:]}"


class RemoteInputHandler:
    """Executes remote mouse and keyboard events on Admin PC when Admin screen is shared."""
    def __init__(self):
        if PYNPUT_AVAILABLE:
            self.mouse = MouseController()
            self.keyboard = KeyboardController()
        else:
            self.mouse = None
            self.keyboard = None
        self.pressed_keys = set()
        self.pressed_buttons = set()
        self.placed = None      # Where the last remote event left the pointer
        self.local_until = 0.0  # Remote input waits until then
        self.screen = None  # The captured monitor, set by the screen capturer

    def release_all_keys(self):
        """Release all currently pressed keys and mouse buttons so nothing stays stuck."""
        if not self.keyboard:
            return
        for btn in list(self.pressed_buttons):
            try:
                self.mouse.release(btn)
            except Exception:
                pass
        self.pressed_buttons.clear()
        for key in list(self.pressed_keys):
            try:
                self.keyboard.release(key)
            except Exception:
                pass
        self.pressed_keys.clear()

    def local_user_active(self):
        """The person at this PC goes first. If the pointer is not where the last remote event
        left it, they moved it, so remote input waits for a second."""
        now, here = time.time(), self.mouse.position
        if self.placed is not None and here != self.placed:
            self.local_until = now + 1.0
        self.placed = here
        return now < self.local_until

    def handle_event(self, event_type, params):
        if not PYNPUT_AVAILABLE or not self.mouse or not self.keyboard:
            return

        letting_go = event_type in ("key_release", "release_all") or (
            event_type == "mouse_click" and not params.get("pressed", True))
        if self.local_user_active():
            if letting_go:
                self.release_all_keys()  # Never leave anything held down
            return

        try:
            if event_type == "mouse_move":
                self.mouse.position = screen_point(params, self.screen)

            elif event_type == "mouse_click":
                button_name = params.get("button", "left")
                pressed = params.get("pressed", True)

                btn = Button.left
                if button_name == "right":
                    btn = Button.right
                elif button_name == "middle":
                    btn = Button.middle

                self.mouse.position = screen_point(params, self.screen)
                if pressed:
                    self.mouse.press(btn)
                    self.pressed_buttons.add(btn)
                else:
                    self.mouse.release(btn)
                    self.pressed_buttons.discard(btn)

            elif event_type == "mouse_scroll":
                norm_x = params.get("x")
                norm_y = params.get("y")
                if norm_x is not None and norm_y is not None:
                    self.mouse.position = screen_point(params, self.screen)

                dx = params.get("dx", 0)
                dy = params.get("dy", 0)
                if self.mouse:
                    self.mouse.scroll(dx, dy)
                elif sys.platform == "win32":
                    import ctypes
                    if dy:
                        ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(dy * 120), 0)
                    if dx:
                        ctypes.windll.user32.mouse_event(0x01000, 0, 0, int(dx * 120), 0)

            elif event_type == "release_all":
                self.release_all_keys()

            elif event_type in ("key_press", "key_release"):
                key_str = params.get("key", "")
                key_obj = self._parse_key(key_str)
                if key_obj:
                    if event_type == "key_press":
                        self.keyboard.press(key_obj)
                        self.pressed_keys.add(key_obj)
                    else:
                        self.keyboard.release(key_obj)
                        self.pressed_keys.discard(key_obj)
        except Exception as e:
            print(f"[Admin InputHandler Error] {e}")
        finally:
            self.placed = self.mouse.position

    def _parse_key(self, key_str):
        if not key_str:
            return None
        key_lower = key_str.lower()
        if len(key_str) == 1 and key_lower not in ("\n", "\r", "\t", " "):
            return key_str

        special_keys = {
            "space": Key.space,
            "enter": Key.enter,
            "return": Key.enter,
            "backspace": Key.backspace,
            "tab": Key.tab,
            "esc": Key.esc,
            "escape": Key.esc,
            "shift": Key.shift,
            "shift_l": getattr(Key, "shift_l", Key.shift),
            "shift_r": getattr(Key, "shift_r", Key.shift),
            "ctrl": Key.ctrl,
            "ctrl_l": getattr(Key, "ctrl_l", Key.ctrl),
            "ctrl_r": getattr(Key, "ctrl_r", Key.ctrl),
            "alt": Key.alt,
            "alt_l": getattr(Key, "alt_l", Key.alt),
            "alt_r": getattr(Key, "alt_r", Key.alt),
            "alt_gr": getattr(Key, "alt_gr", Key.alt),
            "cmd": Key.cmd,
            "win": Key.cmd,
            "windows": Key.cmd,
            "lwin": getattr(Key, "cmd_l", Key.cmd),
            "rwin": getattr(Key, "cmd_r", Key.cmd),
            "delete": Key.delete,
            "up": Key.up,
            "down": Key.down,
            "left": Key.left,
            "right": Key.right,
            "home": Key.home,
            "end": Key.end,
            "page_up": Key.page_up,
            "page_down": Key.page_down,
            "pageup": Key.page_up,
            "pagedown": Key.page_down,
            "insert": Key.insert,
            "caps_lock": Key.caps_lock,
            "num_lock": Key.num_lock,
            "print_screen": Key.print_screen,
            "scroll_lock": Key.scroll_lock,
            "f1": Key.f1,
            "f2": Key.f2,
            "f3": Key.f3,
            "f4": Key.f4,
            "f5": Key.f5,
            "f6": Key.f6,
            "f7": Key.f7,
            "f8": Key.f8,
            "f9": Key.f9,
            "f10": Key.f10,
            "f11": Key.f11,
            "f12": Key.f12,
        }
        return special_keys.get(key_lower, None)


class AdminScreenCapturer(threading.Thread):
    """Captures and compresses the Admin/Master PC screen when Admin sharing is active."""
    def __init__(self, server_thread):
        super().__init__(daemon=True)
        self.server_thread = server_thread
        self.running = True
        self.last_cursor_id = None
        self.last_cursor_type = None

    def stop(self):
        self.running = False

    def run(self):
        sct = mss.mss()
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        last_time = time.time()
        fps_counter = 0
        current_fps = 12.0
        frame_idx = 0
        prev_gray = None
        last_cursor_pos = None

        while self.running:
            start_t = time.time()
            if not self.server_thread.has_active_admin_share():
                prev_gray = None
                time.sleep(0.2)
                continue

            try:
                frame_idx += 1
                if frame_idx % 100 == 0 and len(sct.monitors) > 1:
                    monitor = sct.monitors[1]
                self.server_thread.admin_input_handler.screen = monitor

                sct_img = sct.grab(monitor)
                frame_bgra = np.array(sct_img)
                frame_bgr = cv2.cvtColor(frame_bgra, cv2.COLOR_BGRA2BGR)
                h, w = frame_bgr.shape[:2]

                # Preserve Full HD (1920x1080) broadcast resolution; only downscale if display > FHD
                max_w, max_h = 1920, 1080
                if w > max_w or h > max_h:
                    ratio = min(max_w / w, max_h / h)
                    tw, th = int(w * ratio), int(h * ratio)
                    frame_to_encode = cv2.resize(frame_bgr, (tw, th), interpolation=cv2.INTER_AREA)
                else:
                    frame_to_encode = frame_bgr

                # Lightweight static-screen detection to save LAN bandwidth when idle
                small_gray = cv2.resize(cv2.cvtColor(frame_to_encode, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA)
                is_static = False
                if prev_gray is not None and prev_gray.shape == small_gray.shape:
                    diff = float(np.mean(cv2.absdiff(prev_gray, small_gray)))
                    if diff < Config.STATIC_DELTA_THRESHOLD:
                        is_static = True
                prev_gray = small_gray

                # Capture active cursor + normalized position
                cursor_data = None
                cid, hx, hy, b64_png, ctype, cx, cy = capture_active_cursor()
                if cx is None or cy is None:
                    try:
                        from pynput import mouse as _pmouse
                        pos = _pmouse.Controller().position
                        cx, cy = int(pos[0]), int(pos[1])
                    except Exception:
                        cx, cy = None, None
                if cid or (cx is not None and cy is not None):
                    cursor_data = {"id": cid or "arrow", "hx": hx, "hy": hy}
                    if cx is not None and cy is not None:
                        mon_left = monitor.get("left", 0)
                        mon_top = monitor.get("top", 0)
                        mon_w = max(1, monitor.get("width", w))
                        mon_h = max(1, monitor.get("height", h))
                        nx = max(0.0, min(1.0, (cx - mon_left) / mon_w))
                        ny = max(0.0, min(1.0, (cy - mon_top) / mon_h))
                        cursor_data["x"] = round(nx, 4)
                        cursor_data["y"] = round(ny, 4)
                        if last_cursor_pos != (cursor_data["x"], cursor_data["y"]):
                            is_static = False
                            last_cursor_pos = (cursor_data["x"], cursor_data["y"])
                    if ctype:
                        cursor_data["type"] = ctype
                    if cid and (cid != self.last_cursor_id or ctype != self.last_cursor_type):
                        self.last_cursor_id = cid
                        self.last_cursor_type = ctype
                        if b64_png:
                            cursor_data["png"] = b64_png

                encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), 70]
                success, encoded_img = cv2.imencode('.jpg', frame_to_encode, encode_param)
                if success:
                    frame_bytes = encoded_img.tobytes()
                    enc_h, enc_w = frame_to_encode.shape[:2]
                    self.server_thread.broadcast_admin_frame(
                        frame_bytes, current_fps, enc_w, enc_h,
                        cursor_data=cursor_data, is_static=is_static
                    )

                fps_counter += 1
                now = time.time()
                if now - last_time >= 1.0:
                    current_fps = fps_counter / (now - last_time)
                    fps_counter = 0
                    last_time = now

                target_fps = Config.MIN_STATIC_FPS if is_static else max(12, Config.DEFAULT_TARGET_FPS)
                delay = max(0.001, (1.0 / target_fps) - (time.time() - start_t))
                time.sleep(delay)
            except Exception:
                time.sleep(0.1)


# --- WEBSOCKET SERVER THREAD ---

class MasterWebSocketServer(QThread):
    client_connected = pyqtSignal(str, dict)       # client_id, client_info
    client_disconnected = pyqtSignal(str)          # client_id
    client_refused = pyqtSignal(str, str)          # name, ip
    client_exited = pyqtSignal(str)                # client_id, a person closed Overwatch there
    frame_received = pyqtSignal(str, bytes, dict)  # client_id, image_bytes, metadata
    log_emitted = pyqtSignal(str)
    share_state_changed = pyqtSignal()
    peer_requests_updated = pyqtSignal()
    open_stream_requested = pyqtSignal(str)        # client_id to open single modal view on dashboard

    def __init__(self, host=Config.DEFAULT_HOST, port=Config.DEFAULT_PORT):
        super().__init__()
        self.host = host
        self.port = port
        self.running = True
        self.active_clients = {} # client_id -> websocket
        self.client_info = {}    # client_id -> {"name": str, "hostname": str, "ip": str}
        self.share_sessions = {} # session_id -> { "source_id": str, "source_name": str, "targets": set([client_id, ...]), "allow_remote": bool }
        self.pending_peer_requests = {} # req_id -> dict
        self.admin_input_handler = RemoteInputHandler()
        self.loop = None
        self._share_sending = set()     # client_ids currently sending a SHARE_STREAM_FRAME
        self._share_pending = {}        # client_id -> newest pending SHARE_STREAM_FRAME packet_str

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._start_server())

    async def _start_server(self):
        self.log_emitted.emit(f"Starting WebSocket server on {self.host}:{self.port}...")
        async with websockets.serve(
            self._handle_client,
            self.host,
            self.port,
            max_size=10_000_000,
            compression=None,
            ping_interval=20,
            ping_timeout=20,
        ):
            self.log_emitted.emit(f"Master Dashboard Server listening at ws://{Config.get_local_ip()}:{self.port}")
            while self.running:
                await asyncio.sleep(1)

    async def _handle_client(self, websocket):
        client_id = None
        try:
            # 1. Read Auth Handshake
            raw_msg = await asyncio.wait_for(websocket.recv(), timeout=10.0)
            pkt = Protocol.parse(raw_msg)
            if not pkt or pkt.get("type") != PacketType.AUTH_REQ:
                await websocket.send(Protocol.create_auth_response(False, "Invalid initial packet"))
                await websocket.close()
                return

            passcode = str(pkt.get("passcode", ""))
            if not passcode_allowed(passcode):
                self.client_refused.emit(str(pkt.get("client_name", "Unknown PC")), str(pkt.get("ip_address", "")))
                await websocket.send(Protocol.create_auth_response(False, "Unauthorized Passcode"))
                await websocket.close()
                return

            client_name = pkt.get("client_name", "Unknown PC")
            hostname = pkt.get("hostname", "Host")
            ip_address = pkt.get("ip_address", "0.0.0.0")
            client_id = f"{hostname}_{ip_address}"

            # Accept auth
            await websocket.send(Protocol.create_auth_response(True, "Authenticated Successfully"))

            # Send current server quality and fps settings so client immediately syncs with master's configured bandwidth settings
            quality_pkt = Protocol.create_quality_update(preset_name=Config.DEFAULT_QUALITY_PRESET, target_fps=Config.DEFAULT_TARGET_FPS)
            await websocket.send(quality_pkt)

            self.active_clients[client_id] = websocket
            self.client_info[client_id] = {
                "name": client_name,
                "hostname": hostname,
                "ip": ip_address,
                "passcode": passcode,
                "old_code": not same_secret(passcode, Config.OFFICE_CODE)
            }
            self.client_connected.emit(client_id, self.client_info[client_id])
            self.log_emitted.emit(f"Client connected: {client_id} ({ip_address})")

            # Broadcast updated client list to all peers
            self.broadcast_client_list()

            # 2. Main Receive Loop
            async for message in websocket:
                data = Protocol.parse(message)
                if not data:
                    continue

                pkt_type = data.get("type")
                if pkt_type == PacketType.FRAME_DATA:
                    b64_frame = data.get("frame")
                    if b64_frame:
                        frame_bytes = base64.b64decode(b64_frame)
                        cursor_data = data.get("cursor")
                        metadata = {
                            "fps": data.get("fps", 0),
                            "width": data.get("width", 1920),
                            "height": data.get("height", 1080),
                            "is_static": data.get("is_static", False),
                            "cursor": cursor_data,
                            "timestamp": data.get("timestamp", time.time())
                        }
                        self.frame_received.emit(client_id, frame_bytes, metadata)

                        # Relay frame if this client is being shared
                        for sess_id, sess_data in list(self.share_sessions.items()):
                            if sess_data.get("source_id") == client_id:
                                share_pkt = Protocol.create_share_frame(
                                    session_id=sess_id,
                                    source_id=client_id,
                                    frame_bytes=frame_bytes,
                                    fps=metadata.get("fps", 0),
                                    width=metadata.get("width", 1920),
                                    height=metadata.get("height", 1080),
                                    is_static=metadata.get("is_static", False),
                                    cursor_data=cursor_data
                                )
                                for tid in list(sess_data.get("targets", [])):
                                    self.send_share_frame_to_client(tid, share_pkt)

                elif pkt_type == PacketType.CLIENT_EXIT:
                    self.client_exited.emit(client_id)

                elif pkt_type == PacketType.CLIENT_STOP_SHARE_REQ:
                    self.stop_all_shares_for_source(client_id)

                elif pkt_type == PacketType.PEER_SHARE_REQ:
                    req_id = f"req_{int(time.time()*1000)}"
                    # Use the identity of this connection, so nobody can ask in another person's name
                    req_src = client_id
                    req_name = self.client_info.get(client_id, {}).get("name", "User")
                    target_id = data.get("target_id")
                    action_type = data.get("action_type", data.get("mode", "access_screen"))
                    target_name = "👑 Master Admin" if target_id == "ADMIN_PC" else self.client_info.get(target_id, {}).get("name", target_id)

                    if target_id == "ADMIN_PC" or (target_id and target_id in self.active_clients):
                        self.pending_peer_requests[req_id] = {
                            "request_id": req_id,
                            "requester_id": req_src,
                            "requester_name": req_name,
                            "target_id": target_id,
                            "target_name": target_name,
                            "action_type": action_type,
                            "mode": action_type,
                            "allow_control": data.get("allow_control") is True,
                            "timestamp": time.time()
                        }
                        self.peer_requests_updated.emit()
                        if target_id != "ADMIN_PC":
                            prompt_pkt = Protocol.create_peer_prompt_request(
                                request_id=req_id,
                                requester_id=req_src,
                                requester_name=req_name,
                                target_id=target_id,
                                target_name=target_name,
                                action_type=action_type
                            )
                            self.send_to_client(target_id, prompt_pkt)

                elif pkt_type == PacketType.PEER_PROMPT_RESP:
                    # Only the PC that was asked may answer, and only while the request is waiting.
                    # Who gets access comes from the stored request, never from the reply.
                    req_id = data.get("request_id")
                    req = self.pending_peer_requests.get(req_id)
                    if not req or req.get("target_id") != client_id:
                        self.log_emitted.emit(f"Ignored a sharing reply from {client_id}: no matching request")
                        continue
                    del self.pending_peer_requests[req_id]
                    self.peer_requests_updated.emit()

                    if data.get("accepted") is True:
                        self._start_requested_share(req, data.get("allow_control") is True)
                    else:
                        dec_pkt = Protocol.create_peer_request_declined(req.get("target_name"), "User declined the request.")
                        self.send_to_client(req.get("requester_id"), dec_pkt)

                elif pkt_type == PacketType.SHARE_STREAM_INPUT:
                    # Only a PC that this screen is shared with, and only when control was allowed
                    sess_data = self.share_sessions.get(data.get("session_id"))
                    if sess_data and sess_data.get("allow_remote") and client_id in sess_data.get("targets", ()):
                        source_id = sess_data.get("source_id")
                        event_type = data.get("event_type")
                        params = data.get("params", {})
                        if source_id == "ADMIN_PC":
                            self.admin_input_handler.handle_event(event_type, params)
                        else:
                            input_pkt = Protocol.create_remote_input_packet(event_type, params)
                            self.send_to_client(source_id, input_pkt)

        except (websockets.exceptions.ConnectionClosed, asyncio.TimeoutError):
            pass
        except Exception as e:
            self.log_emitted.emit(f"Client connection error ({client_id}): {e}")
        finally:
            # After a dropped network the PC may be back already on a new connection.
            # The end of the old connection must not remove the new one.
            if self.active_clients.get(client_id, websocket) is websocket:
                if client_id and client_id in self.active_clients:
                    del self.active_clients[client_id]
                if client_id and client_id in self.client_info:
                    del self.client_info[client_id]

                # Clear pending requests related to this client
                for r_id, r in list(self.pending_peer_requests.items()):
                    if r.get("requester_id") == client_id or r.get("target_id") == client_id:
                        del self.pending_peer_requests[r_id]

                self.peer_requests_updated.emit()
                if client_id:
                    self.stop_all_shares_for_client(client_id)
                    self.client_disconnected.emit(client_id)
                    self.log_emitted.emit(f"Client disconnected: {client_id}")
                self.broadcast_client_list()

    def old_code_clients(self):
        """Names of connected PCs that still use the built-in code."""
        return [info.get("name", cid) for cid, info in list(self.client_info.items()) if info.get("old_code")]

    def recheck_codes(self):
        """After a new office code, find out again who is using it."""
        for info in list(self.client_info.values()):
            info["old_code"] = not same_secret(info.get("passcode", ""), Config.OFFICE_CODE)

    def disconnect_old_code_clients(self):
        for cid, info in list(self.client_info.items()):
            ws = self.active_clients.get(cid)
            if info.get("old_code") and ws and self.loop:
                asyncio.run_coroutine_threadsafe(ws.close(), self.loop)

    def broadcast_client_list(self):
        """Dispatch list of all active online clients (including Admin PC) to all connected peers."""
        c_list = [
            {
                "client_id": "ADMIN_PC",
                "name": "👑 Master Admin",
                "hostname": socket.gethostname(),
                "ip": Config.get_local_ip(),
                "is_admin": True
            }
        ]
        for cid, info in self.client_info.items():
            if cid in self.active_clients:
                c_list.append({
                    "client_id": cid,
                    "name": info.get("name", "Employee PC"),
                    "hostname": info.get("hostname", "Host"),
                    "ip": info.get("ip", "0.0.0.0"),
                    "is_admin": False
                })
        pkt = Protocol.create_client_list_update(c_list)
        self.broadcast(pkt)

    def send_to_client(self, client_id, packet_str):
        """Thread-safe call to dispatch message to client."""
        if self.loop and client_id in self.active_clients:
            ws = self.active_clients[client_id]
            asyncio.run_coroutine_threadsafe(ws.send(packet_str), self.loop)

    def send_share_frame_to_client(self, client_id, packet_str):
        """Drop-stale latest-frame dispatcher for SHARE_STREAM_FRAME.
        Ensures slow clients never accumulate stale frame queues or stall other clients."""
        if self.loop and client_id in self.active_clients:
            self.loop.call_soon_threadsafe(self._enqueue_share_frame, client_id, packet_str)

    def _enqueue_share_frame(self, client_id, packet_str):
        if client_id not in self.active_clients:
            self._share_pending.pop(client_id, None)
            return
        self._share_pending[client_id] = packet_str
        if client_id not in self._share_sending:
            self._share_sending.add(client_id)
            asyncio.ensure_future(self._drain_share_frames(client_id))

    async def _drain_share_frames(self, client_id):
        try:
            while client_id in self._share_pending and client_id in self.active_clients:
                pkt = self._share_pending.pop(client_id)
                ws = self.active_clients.get(client_id)
                if not ws:
                    break
                try:
                    await asyncio.wait_for(ws.send(pkt), timeout=0.6)
                except Exception:
                    break
        finally:
            self._share_sending.discard(client_id)
            if client_id not in self.active_clients:
                self._share_pending.pop(client_id, None)

    def broadcast(self, packet_str):
        if self.loop:
            for ws in list(self.active_clients.values()):
                asyncio.run_coroutine_threadsafe(ws.send(packet_str), self.loop)

    def notify_source_sharing_status(self, source_id):
        if source_id == "ADMIN_PC" or source_id not in self.active_clients:
            return
        target_names = []
        for sess in self.share_sessions.values():
            if sess.get("source_id") == source_id:
                for tid in sess.get("targets", []):
                    if tid == "ADMIN_PC":
                        target_names.append("👑 Master Admin")
                    else:
                        target_names.append(self.client_info.get(tid, {}).get("name", tid))
        is_sharing = len(target_names) > 0
        pkt = Protocol.create_share_status_update(is_sharing, target_names)
        self.send_to_client(source_id, pkt)

    def start_share_session(self, source_id, source_name, target_ids, allow_remote=True):
        # A PC sees a screen once: a new share replaces the one it already had
        for old_id, old in list(self.share_sessions.items()):
            if old.get("source_id") == source_id:
                again = old["targets"] & set(target_ids)
                if again == old["targets"]:
                    self.stop_share_session(old_id)
                elif again:
                    old["targets"] -= again
                    for tid in again:
                        self.send_to_client(tid, Protocol.create_share_stop(old_id, source_id))
        session_id = f"share_{uuid.uuid4().hex}"
        self.share_sessions[session_id] = {
            "source_id": source_id,
            "source_name": source_name,
            "targets": set(target_ids),
            "allow_remote": allow_remote
        }
        start_pkt = Protocol.create_share_start(session_id, source_id, source_name, allow_remote)
        for tid in target_ids:
            self.send_to_client(tid, start_pkt)
        self.share_state_changed.emit()
        self.notify_source_sharing_status(source_id)
        return session_id

    def stop_share_session(self, session_id):
        if session_id in self.share_sessions:
            sess_data = self.share_sessions.pop(session_id)
            source_id = sess_data.get("source_id")
            if source_id == "ADMIN_PC":
                self.admin_input_handler.release_all_keys()
            stop_pkt = Protocol.create_share_stop(session_id, source_id)
            for tid in sess_data.get("targets", []):
                self.send_to_client(tid, stop_pkt)
            self.share_state_changed.emit()
            if source_id:
                self.notify_source_sharing_status(source_id)

    def stop_all_shares_for_source(self, source_id):
        for sess_id, sess in list(self.share_sessions.items()):
            if sess.get("source_id") == source_id:
                self.stop_share_session(sess_id)
        self.notify_source_sharing_status(source_id)

    def stop_all_shares_for_client(self, client_id):
        # Stop shares where this client is the source or one of the targets
        for sess_id, sess in list(self.share_sessions.items()):
            if sess.get("source_id") == client_id:
                self.stop_share_session(sess_id)
            elif client_id in sess.get("targets", set()):
                sess.get("targets", set()).discard(client_id)
                if not sess.get("targets"):
                    self.stop_share_session(sess_id)
                else:
                    self.share_state_changed.emit()
        self.notify_source_sharing_status(client_id)

    def get_shares_for_source(self, source_id):
        """Every running share of one screen. PCs that asked for access each have their own."""
        return [s for s in list(self.share_sessions.values()) if s.get("source_id") == source_id]

    def has_active_admin_share(self):
        return any(s.get("source_id") == "ADMIN_PC" for s in self.share_sessions.values())

    def broadcast_admin_frame(self, frame_bytes, fps, width, height, cursor_data=None, is_static=False):
        for sess_id, sess in list(self.share_sessions.items()):
            if sess.get("source_id") == "ADMIN_PC":
                pkt = Protocol.create_share_frame(
                    sess_id, "ADMIN_PC", frame_bytes, fps, width, height,
                    is_static=is_static, cursor_data=cursor_data
                )
                for tid in list(sess.get("targets", [])):
                    self.send_share_frame_to_client(tid, pkt)

    def _start_requested_share(self, req, allow_control):
        """Start what a stored request asked for. allow_control is the answer to an access request;
        when someone shows their own screen, they already chose it themselves."""
        target_id = req.get("target_id")
        requester_id = req.get("requester_id")
        if req.get("action_type") == "share_my_screen":
            if target_id == "ADMIN_PC":
                self.open_stream_requested.emit(requester_id)
                self.notify_source_sharing_status(requester_id)
                return
            self.start_share_session(
                source_id=requester_id,
                source_name=f"{req.get('requester_name')}'s Screen",
                target_ids=[target_id],
                allow_remote=req.get("allow_control", False)
            )
        else:
            self.start_share_session(
                source_id=target_id,
                source_name="👑 Master Admin Screen" if target_id == "ADMIN_PC" else req.get("target_name"),
                target_ids=[requester_id],
                allow_remote=allow_control
            )

    def admin_approve_peer_request(self, req_id, allow_control=False):
        if req_id in self.pending_peer_requests:
            req = self.pending_peer_requests.pop(req_id)
            self.peer_requests_updated.emit()
            target_id = req.get("target_id")

            # Close popup on target client if target is not Admin
            if target_id != "ADMIN_PC":
                resolved_pkt = Protocol.create_peer_request_resolved(req_id)
                self.send_to_client(target_id, resolved_pkt)

            self._start_requested_share(req, allow_control)

    def admin_reject_peer_request(self, req_id):
        if req_id in self.pending_peer_requests:
            req = self.pending_peer_requests.pop(req_id)
            self.peer_requests_updated.emit()
            target_id = req.get("target_id")
            requester_id = req.get("requester_id")
            target_name = req.get("target_name")

            # Close popup on target client
            resolved_pkt = Protocol.create_peer_request_resolved(req_id)
            self.send_to_client(target_id, resolved_pkt)

            # Send decline to requester
            dec_pkt = Protocol.create_peer_request_declined(target_name, "Admin declined the request.")
            self.send_to_client(requester_id, dec_pkt)

    def stop(self):
        self.running = False


# --- STREAM CARD WIDGET ---

class StreamCard(QFrame):
    """One PC: sharp live picture on top, name and actions below."""
    FOOTER = 54

    selected = pyqtSignal(str)                # client_id
    expand_requested = pyqtSignal(str)        # client_id
    menu_requested = pyqtSignal(str, object)  # client_id, global position
    swap_requested = pyqtSignal(str, str)     # source_id, target_id

    def __init__(self, client_id, info, parent=None):
        super().__init__(parent)
        self.client_id = client_id
        self.info = info
        self.last_frame_bytes = None
        self.last_metadata = {}
        self.pixmap = QPixmap()
        self.status = "waiting"
        self.offline_reason = ""
        self.is_sharing = False
        self.is_selected = False
        self.group = ""
        self._last_decode = 0.0
        self._press_pos = None

        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.menu_requested.emit(self.client_id, self.mapToGlobal(pos)))

        self.more_btn = make_button(icon_name="more", kind="CardButton", tooltip="More actions", parent=self)
        self.more_btn.clicked.connect(lambda: self.menu_requested.emit(
            self.client_id, self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft())))
        self.open_btn = make_button(icon_name="expand", kind="CardButtonPrimary", tooltip="Open full view",
                                    icon_color="#1C1A19", parent=self)
        self.open_btn.clicked.connect(lambda: self.expand_requested.emit(self.client_id))
        self.set_info(info)
        self.set_width(232)

    def set_info(self, info):
        self.info = info
        self.setToolTip(f"{info.get('name')}\n{info.get('hostname')} • {info.get('ip')}")
        self.setAccessibleName(str(info.get("name", "PC")))
        self.update()

    def set_width(self, width):
        self.setFixedSize(width, round(width * 9 / 16) + self.FOOTER)
        self.more_btn.move(width - 40, 10)
        self.open_btn.move(width - 44, self.height() - 43)
        if self.last_frame_bytes and self.status != "offline":
            self._decode()

    def _picture_rect(self):
        return QRectF(0, 0, self.width(), self.height() - self.FOOTER)

    def _decode(self):
        self._last_decode = time.monotonic()
        pixmap = decode_scaled(self.last_frame_bytes, self._picture_rect(), self.devicePixelRatioF())
        if not pixmap.isNull():
            draw_cursor_highlight(pixmap, self.last_metadata.get("cursor"),
                                  radius=int(8 * self.devicePixelRatioF()))
            self.pixmap = pixmap
        self.update()

    def set_share_active(self, active):
        if active != self.is_sharing:
            self.is_sharing = active
            self.update()

    def set_selected(self, active):
        if active != self.is_selected:
            self.is_selected = active
            self.update()

    def update_frame(self, image_bytes, metadata):
        self.last_frame_bytes = image_bytes
        self.last_metadata = metadata
        self.status = "idle" if metadata.get("is_static", False) else "active"
        # Cards that are scrolled away or filtered out only need a slow refresh
        if not self.visibleRegion().isEmpty() or time.monotonic() - self._last_decode > 2:
            self._decode()

    def set_active(self):
        self.status = "active" if self.last_frame_bytes else "waiting"
        self.update()

    def offline_note(self):
        """Short reason beside the word Offline."""
        if self.status != "offline":
            return ""
        return {"closed": " · Closed", "lost": " · Lost connection"}.get(self.offline_reason, "")

    def set_offline(self, reason="lost"):
        """reason: 'closed' when a person exited Overwatch, 'lost' when the connection ended."""
        self.status = "offline"
        self.offline_reason = reason
        self.last_frame_bytes = None
        self.pixmap = QPixmap()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        shape = rounded(self.rect(), 16)
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(self.rect(), QColor(28, 25, 23, 150))
        picture = self._picture_rect()
        painter.fillRect(picture, QColor(18, 16, 15, 190))
        if not self.pixmap.isNull():
            painter.drawPixmap(fit_rect(self.pixmap.size(), picture), self.pixmap, QRectF(self.pixmap.rect()))
        else:
            size = 34
            painter.drawPixmap(QPointF(picture.center().x() - size / 2, picture.center().y() - size / 2),
                               icon_pixmap("monitor", "#A8A29E", size))
        painter.restore()

        paint_status_pill(painter, 10, 11, self.status, " · Sharing" if self.is_sharing else self.offline_note())

        top = picture.bottom()
        width = self.width() - 66
        paint_font(painter, 14, QFont.Weight.DemiBold)
        painter.setPen(QColor(TEXT))
        painter.drawText(QRectF(14, top + 7, width, 21), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(str(self.info.get("name", "PC")),
                                                          Qt.TextElideMode.ElideRight, width))
        detail = self.group or str(self.info.get("ip", ""))
        paint_font(painter, 12)
        painter.setPen(QColor(TEXT_SOFT))
        painter.drawText(QRectF(14, top + 27, width, 18), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideRight, width))

        if self.is_selected or self.hasFocus():
            paint_outline(painter, self.rect(), 16, "#FFFFFF", 2)
        else:
            paint_outline(painter, self.rect(), 16, QColor(255, 255, 255, 90 if self.underMouse() else 45))

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.expand_requested.emit(self.client_id)
        elif event.key() == Qt.Key.Key_Space:
            self.selected.emit(self.client_id)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._press_pos is not None:
            self._press_pos = None
            self.selected.emit(self.client_id)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
            self.expand_requested.emit(self.client_id)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._press_pos is None:
            return
        if (event.position() - self._press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        self._press_pos = None

        drag = QDrag(self)
        mime_data = QMimeData()
        mime_data.setText(self.client_id)
        drag.setMimeData(mime_data)
        pixmap = self.grab()
        drag.setPixmap(pixmap.scaled(pixmap.width() // 2, pixmap.height() // 2,
                                     Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
        drag.setHotSpot(event.position().toPoint() / 2)
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, event):
        if event.mimeData().hasText() and event.mimeData().text() != self.client_id:
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasText() and event.mimeData().text() != self.client_id:
            event.acceptProposedAction()

    def dropEvent(self, event):
        source_id = event.mimeData().text()
        if source_id and source_id != self.client_id:
            event.acceptProposedAction()
            # Let the drag finish before the cards are moved around
            QTimer.singleShot(0, lambda: self.swap_requested.emit(source_id, self.client_id))


# --- LARGE VIEW OF THE SELECTED PC ---

class FocusView(QFrame):
    """The big picture on the home screen. The live screen is never cropped or blurred."""
    control_requested = pyqtSignal(str)
    expand_requested = pyqtSignal(str)
    menu_requested = pyqtSignal(str, object)
    step_requested = pyqtSignal(int)          # -1 previous, +1 next

    SIDE = 268

    def __init__(self, server_address, parent=None):
        super().__init__(parent)
        self.card = None
        self.pixmap = QPixmap()
        self._ambient = QPixmap()
        self._ambient_time = 0.0
        self.setMinimumHeight(230)

        self.side = QWidget(self)
        layout = QVBoxLayout(self.side)
        layout.setContentsMargins(24, 58, 8, 22)
        layout.setSpacing(6)
        layout.addStretch()
        self.name_lbl = QLabel(self.side)
        self.name_lbl.setObjectName("HeroTitle")
        self.name_lbl.setWordWrap(True)
        self.name_lbl.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.name_lbl)
        self.detail_lbl = QLabel(self.side)
        self.detail_lbl.setObjectName("SoftText")
        self.detail_lbl.setWordWrap(True)
        self.detail_lbl.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detail_lbl)
        layout.addSpacing(10)

        self.control_btn = make_button("Control", "control", "GlassButtonPrimary",
                                       "Open this PC with mouse and keyboard control", parent=self.side)
        self.control_btn.clicked.connect(lambda: self.card and self.control_requested.emit(self.card.client_id))
        self.open_btn = make_button("Open", "expand", tooltip="Open full view", parent=self.side)
        self.open_btn.clicked.connect(lambda: self.card and self.expand_requested.emit(self.card.client_id))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.control_btn)
        buttons.addWidget(self.open_btn)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.prev_btn = make_button(icon_name="left", kind="RoundButton", tooltip="Previous PC", parent=self.side)
        self.prev_btn.clicked.connect(lambda: self.step_requested.emit(-1))
        self.next_btn = make_button(icon_name="right", kind="RoundButton", tooltip="Next PC", parent=self.side)
        self.next_btn.clicked.connect(lambda: self.step_requested.emit(1))
        self.more_btn = make_button(icon_name="more", kind="RoundButton", tooltip="More actions", parent=self.side)
        self.more_btn.clicked.connect(lambda: self.card and self.menu_requested.emit(
            self.card.client_id, self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft())))
        steps = QHBoxLayout()
        steps.setSpacing(8)
        steps.addWidget(self.prev_btn)
        steps.addWidget(self.next_btn)
        steps.addWidget(self.more_btn)
        steps.addStretch()
        layout.addSpacing(4)
        layout.addLayout(steps)

        self.empty_lbl = QLabel(
            "<div style='font-size:24px; font-weight:600;'>No PCs connected yet</div>"
            "<div style='font-size:14px; color:#D9D5D3; line-height:150%; margin-top:12px;'>"
            "1. Open Overwatch on an employee's PC and choose Client Mode.<br>"
            f"2. When it asks for the server IP, type <b style='color:#FFFFFF;'>{server_address}</b>.<br>"
            "3. The PC appears here by itself.</div>", self)
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_card(None)

    def set_card(self, card):
        self.card = card
        self.pixmap = QPixmap()
        self._ambient = QPixmap()
        self._ambient_time = 0.0
        self.side.setVisible(card is not None)
        self.empty_lbl.setVisible(card is None)
        self.refresh()

    def refresh(self):
        """Update the text, buttons and picture from the selected card."""
        if self.card:
            info = self.card.info
            online = self.card.status != "offline"
            self.name_lbl.setText(str(info.get("name", "PC")))
            self.detail_lbl.setText("\n".join(filter(None, (
                self.card.group, str(info.get("hostname", "")), str(info.get("ip", ""))))))
            self.control_btn.setEnabled(online)
            self.open_btn.setEnabled(online)
            if online and self.card.last_frame_bytes:
                self._decode()
            else:
                self.pixmap = QPixmap()
                self._ambient = QPixmap()
        self.update()

    def update_frame(self):
        if self.isVisible():
            self._decode()
            self.update()

    def _picture_area(self):
        return QRectF(self.rect()).adjusted(self.SIDE, 12, -12, -12)

    def _decode(self):
        ratio = self.devicePixelRatioF()
        pixmap = decode_scaled(self.card.last_frame_bytes, self._picture_area(), ratio)
        if pixmap.isNull():
            return
        now = time.monotonic()
        if self._ambient.isNull() or now - self._ambient_time > 2:
            smooth = Qt.TransformationMode.SmoothTransformation
            ignore = Qt.AspectRatioMode.IgnoreAspectRatio
            self._ambient = pixmap.scaled(12, 7, ignore, smooth).scaled(240, 135, ignore, smooth)
            self._ambient_time = now
        draw_cursor_highlight(pixmap, self.card.last_metadata.get("cursor"), radius=int(13 * ratio))
        self.pixmap = pixmap

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.side.setGeometry(0, 0, self.SIDE, self.height())
        self.empty_lbl.setGeometry(self.rect())
        if self.card and self.card.last_frame_bytes:
            self._decode()

    def mouseDoubleClickEvent(self, event):
        if self.card and self.card.status != "offline" and self._picture_area().contains(event.position()):
            self.expand_requested.emit(self.card.client_id)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.save()
        painter.setClipPath(rounded(self.rect(), 20))
        painter.fillRect(self.rect(), QColor(28, 25, 23, 150))
        if not self._ambient.isNull():
            painter.drawPixmap(self.rect(), self._ambient)
            painter.fillRect(self.rect(), QColor(22, 19, 17, 165))
        painter.restore()

        if self.card:
            area = self._picture_area()
            if not self.pixmap.isNull():
                target = fit_rect(self.pixmap.size(), area)
                target.moveRight(area.right())
                painter.save()
                painter.setClipPath(rounded(target, 12))
                painter.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
                painter.restore()
            else:
                painter.drawPixmap(QPointF(area.center().x() - 32, area.center().y() - 52),
                                   icon_pixmap("monitor", "#A8A29E", 64))
                paint_font(painter, 15)
                painter.setPen(QColor(TEXT_SOFT))
                text = {"closed": "Overwatch was closed on this PC", "lost": "The connection to this PC was lost"}.get(
                    self.card.offline_reason, "This PC is offline") if self.card.status == "offline" else "Waiting for the first picture..."
                painter.drawText(QRectF(area.x(), area.center().y() + 20, area.width(), 26),
                                 Qt.AlignmentFlag.AlignCenter, text)
            fps = self.card.last_metadata.get("fps", 0)
            extra = f" · {fps:.0f} FPS" if self.card.status in ("active", "idle") else ""
            paint_status_pill(painter, 22, 20, self.card.status, extra)
        paint_outline(painter, self.rect(), 20, QColor(255, 255, 255, 45))


class SingleStreamModal(QDialog):
    def __init__(self, client_id, info, server_thread, parent=None):
        super().__init__(parent)
        self.client_id = client_id
        self.info = info
        self.server_thread = server_thread
        self.remote_control_enabled = False
        self.last_frame_size = (1920, 1080)
        self.last_frame_bytes = None
        self.last_metadata = {}
        self.normal_geometry = None
        self.cursor_cache = {}
        self.current_remote_cursor = None
        self.chosen_quality = None
        self.kb_hook = WindowsKeyboardHook(self._on_hook_key_event) if WindowsKeyboardHook else None

        self.setWindowTitle(f"Live Stream - {self.info.get('name')} ({self.info.get('ip')})")
        
        # Calculate clean default scale (1280x720 or 85% of available screen)
        screen = QApplication.primaryScreen()
        if screen:
            screen_geo = screen.availableGeometry()
            def_w = min(1280, int(screen_geo.width() * 0.85))
            def_h = min(720, int(screen_geo.height() * 0.85))
            self.resize(def_w, def_h)
        else:
            self.resize(1280, 720)

        bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(bundle_dir, "app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        set_taskbar_identity(self)

        self.init_ui()

    def _on_hook_key_event(self, key_str, is_down):
        """Called by WindowsKeyboardHook when a system shortcut (Alt+Tab, Win, Alt+F4) is intercepted."""
        if not self.remote_control_enabled:
            return
        event_name = "key_press" if is_down else "key_release"
        pkt = Protocol.create_remote_input_packet(event_name, {"key": key_str})
        self.server_thread.send_to_client(self.client_id, pkt)

    def closeEvent(self, event):
        if self.kb_hook:
            self.kb_hook.uninstall()
        if self.remote_control_enabled:
            pkt = Protocol.create_remote_input_packet("release_all", {})
            self.server_thread.send_to_client(self.client_id, pkt)
        self.render_frame()
        super().closeEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ActivationChange:
            if not self.isActiveWindow() and self.remote_control_enabled:
                # Release keys if window loses focus to avoid stuck modifiers
                pkt = Protocol.create_remote_input_packet("release_all", {})
                self.server_thread.send_to_client(self.client_id, pkt)
        super().changeEvent(event)

    def init_ui(self):
        self.setObjectName("StreamWindow")
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Main Stream Viewport
        self.viewport = QLabel(self)
        self.viewport.setObjectName("StreamViewport")
        self.viewport.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.viewport.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.viewport.setMinimumSize(320, 180)
        self.viewport.setText("Waiting for the first picture...")
        self.viewport.setMouseTracking(True)
        self.viewport.installEventFilter(self)
        main_layout.addWidget(self.viewport, stretch=1)

        # Action Bar
        self.action_bar = QFrame(self)
        self.action_bar.setObjectName("FloatingActionBar")
        bar_layout = QHBoxLayout(self.action_bar)
        bar_layout.setContentsMargins(18, 9, 14, 9)
        bar_layout.setSpacing(10)

        names = QVBoxLayout()
        names.setSpacing(0)
        self.title_lbl = ElidedLabel(str(self.info.get("name", "PC")), self)
        self.title_lbl.setObjectName("PanelTitle")
        names.addWidget(self.title_lbl)
        self.stats_lbl = QLabel(str(self.info.get("ip", "")), self)
        self.stats_lbl.setObjectName("SmallText")
        names.addWidget(self.stats_lbl)
        bar_layout.addLayout(names, stretch=1)

        # Android Navigation Controls, shown for Android devices only
        self.nav_frame = QFrame(self)
        nav_layout = QHBoxLayout(self.nav_frame)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(6)
        for icon_name, tip, action in (("back", "Android Back (Esc)", "back"),
                                       ("circle", "Android Home (Home key)", "home"),
                                       ("square", "Android Recent apps (F2)", "recents"),
                                       ("down", "Pull down Android notifications", "notifications")):
            button = make_button(icon_name=icon_name, kind="RoundButton", tooltip=tip, parent=self)
            button.clicked.connect(lambda _checked, a=action: self.send_global_action(a))
            nav_layout.addWidget(button)
        self.nav_frame.setVisible("android" in str(self.info.get("hostname", "")).lower())
        bar_layout.addWidget(self.nav_frame)

        # Remote Control Toggle Button
        self.rc_btn = make_button("Take control", "control", "GlassButtonPrimary",
                                  "Use this PC with your mouse and keyboard", parent=self)
        self.rc_btn.setCheckable(True)
        self.rc_btn.clicked.connect(self.toggle_remote_control)
        bar_layout.addWidget(self.rc_btn)

        # Fullscreen Toggle Button
        self.fs_btn = make_button("Full screen", "expand", tooltip="Fill the whole screen", parent=self)
        self.fs_btn.setCheckable(True)
        self.fs_btn.clicked.connect(self.toggle_fullscreen)
        bar_layout.addWidget(self.fs_btn)

        # Everything used less often
        self.more_btn = make_button(icon_name="more", kind="RoundButton",
                                    tooltip="Share, alert, screenshot, quality", parent=self)
        self.more_btn.clicked.connect(self.show_more_menu)
        bar_layout.addWidget(self.more_btn)

        self.close_btn = make_button(icon_name="close", kind="RoundButton", tooltip="Close", parent=self)
        self.close_btn.clicked.connect(self.close)
        bar_layout.addWidget(self.close_btn)

        # Keys must reach the remote PC, not the buttons
        for button in self.action_bar.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        main_layout.addWidget(self.action_bar)

    def show_more_menu(self):
        menu = QMenu(self)
        menu.addAction(icon("share"), "Share this screen...", self.open_share_dialog)
        menu.addAction(icon("alert"), "Alert this user", self.alert_this_user)
        menu.addAction(icon("camera"), "Save screenshot...", self.take_screenshot)
        menu.addSeparator()
        quality = menu.addMenu(icon("bandwidth"), "Picture quality")
        for preset in Config.QUALITY_PRESETS:
            action = quality.addAction(preset, lambda p=preset: self.on_quality_changed(p))
            action.setCheckable(True)
            action.setChecked(self.chosen_quality == preset)
        android = menu.addAction("Show Android buttons")
        android.setCheckable(True)
        android.setChecked(self.nav_frame.isVisible())
        android.toggled.connect(self.nav_frame.setVisible)
        menu.exec(self.more_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 6)))

    def send_global_action(self, action_name):
        pkt = Protocol.create_remote_input_packet("global_action", {"action": action_name})
        self.server_thread.send_to_client(self.client_id, pkt)

    def open_share_dialog(self):
        if self.parent() and hasattr(self.parent(), 'open_share_client_dialog'):
            self.parent().open_share_client_dialog(self.client_id)

    def render_frame(self):
        if not self.last_frame_bytes:
            return
        image = QImage()
        if image.loadFromData(self.last_frame_bytes):
            pixmap = QPixmap.fromImage(image)
            vp_size = self.viewport.size()
            if vp_size.width() > 10 and vp_size.height() > 10:
                scaled = pixmap.scaled(
                    vp_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                )
                if not self.remote_control_enabled:
                    draw_cursor_highlight(scaled, self.last_metadata.get("cursor"), radius=15)
                self.viewport.setPixmap(scaled)

    def update_frame(self, image_bytes, metadata):
        try:
            self.last_frame_bytes = image_bytes
            self.last_metadata = metadata
            self.last_frame_size = (metadata.get("width", 1920), metadata.get("height", 1080))
            self.render_frame()

            fps = metadata.get("fps", 0)
            self.stats_lbl.setText(f"{self.info.get('ip')} · {fps:.0f} FPS · {self.last_frame_size[0]}x{self.last_frame_size[1]}")

            # Update remote cursor for typing, resizing, busy/wait, Photoshop / design tools
            cursor_info = metadata.get("cursor")
            if cursor_info:
                ctype = cursor_info.get("type")
                if ctype and ctype in CURSOR_SHAPE_MAP:
                    self.current_remote_cursor = CURSOR_SHAPE_MAP[ctype]
                else:
                    cid = cursor_info.get("id")
                    hx = cursor_info.get("hx", 0)
                    hy = cursor_info.get("hy", 0)
                    png_b64 = cursor_info.get("png")
                    if png_b64:
                        try:
                            png_data = base64.b64decode(png_b64)
                            qimg = QImage.fromData(png_data)
                            if not qimg.isNull():
                                qpix = QPixmap.fromImage(qimg)
                                qcur = QCursor(qpix, hx, hy)
                                self.cursor_cache[cid] = qcur
                                self.current_remote_cursor = qcur
                        except Exception:
                            pass
                    elif cid in self.cursor_cache:
                        self.current_remote_cursor = self.cursor_cache[cid]

                if self.remote_control_enabled and self.current_remote_cursor:
                    self.viewport.setCursor(self.current_remote_cursor)
        except Exception as e:
            print(f"[SingleStreamModal update_frame error] {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render_frame()

    def on_quality_changed(self, preset):
        self.chosen_quality = preset
        # Picture quality only. The FPS limit from Bandwidth stays as it is.
        pkt = Protocol.create_quality_update(preset_name=preset, target_fps=None)
        self.server_thread.send_to_client(self.client_id, pkt)

    def toggle_remote_control(self, checked):
        self.remote_control_enabled = checked
        if checked:
            self.rc_btn.setText("Stop control")
            restyle(self.rc_btn, on="true")
            self.viewport.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.viewport.setFocus()
            if self.current_remote_cursor:
                self.viewport.setCursor(self.current_remote_cursor)
            if self.kb_hook:
                self.kb_hook.set_target_hwnd(int(self.winId()))
                self.kb_hook.install()
        else:
            self.rc_btn.setText("Take control")
            restyle(self.rc_btn, on="false")
            self.viewport.setCursor(Qt.CursorShape.ArrowCursor)
            self.viewport.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if self.kb_hook:
                self.kb_hook.uninstall()
            pkt = Protocol.create_remote_input_packet("release_all", {})
            self.server_thread.send_to_client(self.client_id, pkt)
        self.render_frame()

    def alert_this_user(self):
        pkt = Protocol.create_alert_packet(image_b64=get_attention_image_b64())
        self.server_thread.send_to_client(self.client_id, pkt)
        toast(self, f"Alert sent to {self.info.get('name', 'User')}")

    ping_alert = alert_this_user

    def take_screenshot(self):
        if not self.viewport.pixmap():
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Screenshot", f"Screenshot_{self.client_id}.png", "Images (*.png *.jpg)"
        )
        if file_path:
            self.viewport.pixmap().save(file_path)
            toast(self, f"Saved {os.path.basename(file_path)}")

    def toggle_fullscreen(self, checked):
        if checked:
            self.normal_geometry = self.geometry()
            self.showFullScreen()
            self.fs_btn.setText("Exit full screen")
            self.fs_btn.setIcon(icon("shrink"))
            self.fs_btn.setChecked(True)
        else:
            self.showNormal()
            if self.normal_geometry and not self.normal_geometry.isEmpty():
                self.setGeometry(self.normal_geometry)
            else:
                screen = QApplication.primaryScreen()
                if screen:
                    screen_geo = screen.availableGeometry()
                    w = min(1280, int(screen_geo.width() * 0.85))
                    h = min(720, int(screen_geo.height() * 0.85))
                    x = screen_geo.x() + (screen_geo.width() - w) // 2
                    y = screen_geo.y() + (screen_geo.height() - h) // 2
                    self.setGeometry(x, y, w, h)
                else:
                    self.resize(1280, 720)
            self.fs_btn.setText("Full screen")
            self.fs_btn.setIcon(icon("expand"))
            self.fs_btn.setChecked(False)
            QTimer.singleShot(50, self.render_frame)

    def keyPressEvent(self, event):
        if not self.remote_control_enabled:
            if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
                self.toggle_fullscreen(False)
                return
            super().keyPressEvent(event)
            return

        if not event.isAutoRepeat():
            self._dispatch_key_event(event)

    def keyReleaseEvent(self, event):
        if not self.remote_control_enabled:
            super().keyReleaseEvent(event)
            return

        if not event.isAutoRepeat():
            self._dispatch_key_event(event)

    def eventFilter(self, obj, event):
        if self.remote_control_enabled and obj == self.viewport:
            if event.type() in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress,
                                QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease):
                self._dispatch_mouse_event(event)
                return True
            elif event.type() == QEvent.Type.Wheel:
                self._dispatch_wheel_event(event)
                return True
        return super().eventFilter(obj, event)

    def _dispatch_wheel_event(self, event):
        pixmap = self.viewport.pixmap()
        if not pixmap:
            return

        vp_rect = self.viewport.rect()
        pm_size = pixmap.size()
        
        offset_x = (vp_rect.width() - pm_size.width()) / 2
        offset_y = (vp_rect.height() - pm_size.height()) / 2

        pos = event.position()
        rel_x = pos.x() - offset_x
        rel_y = pos.y() - offset_y

        if 0 <= rel_x <= pm_size.width() and 0 <= rel_y <= pm_size.height():
            norm_x = rel_x / pm_size.width()
            norm_y = rel_y / pm_size.height()

            angle_delta = event.angleDelta()
            dx = angle_delta.x() / 120.0
            dy = angle_delta.y() / 120.0

            if dx == 0 and dy == 0:
                pixel_delta = event.pixelDelta()
                dx = pixel_delta.x() / 20.0
                dy = pixel_delta.y() / 20.0

            if dx != 0 or dy != 0:
                pkt = Protocol.create_remote_input_packet("mouse_scroll", {
                    "x": norm_x,
                    "y": norm_y,
                    "screen_w": self.last_frame_size[0],
                    "screen_h": self.last_frame_size[1],
                    "dx": dx,
                    "dy": dy
                })
                self.server_thread.send_to_client(self.client_id, pkt)

    def _dispatch_mouse_event(self, event):
        pixmap = self.viewport.pixmap()
        if not pixmap:
            return

        vp_rect = self.viewport.rect()
        pm_size = pixmap.size()
        
        # Calculate image offsets inside QLabel
        offset_x = (vp_rect.width() - pm_size.width()) / 2
        offset_y = (vp_rect.height() - pm_size.height()) / 2

        pos = event.position()
        rel_x = pos.x() - offset_x
        rel_y = pos.y() - offset_y

        if 0 <= rel_x <= pm_size.width() and 0 <= rel_y <= pm_size.height():
            norm_x = rel_x / pm_size.width()
            norm_y = rel_y / pm_size.height()

            event_name = "mouse_move"
            button_str = "left"
            if event.type() != QEvent.Type.MouseMove:
                event_name = "mouse_click"
                if event.button() == Qt.MouseButton.LeftButton:
                    button_str = "left"
                elif event.button() == Qt.MouseButton.RightButton:
                    button_str = "right"
                elif event.button() == Qt.MouseButton.MiddleButton:
                    button_str = "middle"

            pkt = Protocol.create_remote_input_packet(event_name, {
                "x": norm_x,
                "y": norm_y,
                "screen_w": self.last_frame_size[0],
                "screen_h": self.last_frame_size[1],
                "button": button_str,
                "pressed": (event.type() != QEvent.Type.MouseButtonRelease)
            })
            self.server_thread.send_to_client(self.client_id, pkt)

    def _dispatch_key_event(self, event):
        qt_key = event.key()

        # Android Gesture Hotkeys: Esc -> Back, Home -> Home, F2 -> Recents
        if qt_key == Qt.Key.Key_Escape and event.type() == QEvent.Type.KeyPress:
            self.send_global_action("back")
            return
        elif qt_key == Qt.Key.Key_Home and event.type() == QEvent.Type.KeyPress:
            self.send_global_action("home")
            return
        elif qt_key == Qt.Key.Key_F2 and event.type() == QEvent.Type.KeyPress:
            self.send_global_action("recents")
            return

        key_str = ""
        
        special_keys = {
            Qt.Key.Key_Space: "space",
            Qt.Key.Key_Return: "enter",
            Qt.Key.Key_Enter: "enter",
            Qt.Key.Key_Backspace: "backspace",
            Qt.Key.Key_Tab: "tab",
            Qt.Key.Key_Escape: "esc",
            Qt.Key.Key_Shift: "shift",
            Qt.Key.Key_Control: "ctrl",
            Qt.Key.Key_Alt: "alt",
            Qt.Key.Key_Meta: "cmd",
            Qt.Key.Key_Up: "up",
            Qt.Key.Key_Down: "down",
            Qt.Key.Key_Left: "left",
            Qt.Key.Key_Right: "right",
            Qt.Key.Key_Delete: "delete",
            Qt.Key.Key_Home: "home",
            Qt.Key.Key_End: "end",
            Qt.Key.Key_PageUp: "page_up",
            Qt.Key.Key_PageDown: "page_down",
            Qt.Key.Key_Insert: "insert",
            Qt.Key.Key_CapsLock: "caps_lock",
            Qt.Key.Key_NumLock: "num_lock",
            Qt.Key.Key_ScrollLock: "scroll_lock",
            Qt.Key.Key_Print: "print_screen",
            Qt.Key.Key_F1: "f1",
            Qt.Key.Key_F2: "f2",
            Qt.Key.Key_F3: "f3",
            Qt.Key.Key_F4: "f4",
            Qt.Key.Key_F5: "f5",
            Qt.Key.Key_F6: "f6",
            Qt.Key.Key_F7: "f7",
            Qt.Key.Key_F8: "f8",
            Qt.Key.Key_F9: "f9",
            Qt.Key.Key_F10: "f10",
            Qt.Key.Key_F11: "f11",
            Qt.Key.Key_F12: "f12",
        }
        
        if qt_key in special_keys:
            key_str = special_keys[qt_key]
        elif 0x20 <= qt_key <= 0x7E:
            key_str = chr(qt_key).lower()
        else:
            key_str = event.text()
            
        if not key_str:
            return

        event_name = "key_press" if event.type() == QEvent.Type.KeyPress else "key_release"
        pkt = Protocol.create_remote_input_packet(event_name, {"key": key_str})
        self.server_thread.send_to_client(self.client_id, pkt)


# --- SHARE SCREEN DIALOG ---

def dialog_layout(dialog, title, description=""):
    """Common heading and spacing for the dashboard dialogs."""
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(26, 24, 26, 24)
    layout.setSpacing(14)
    title_lbl = QLabel(title, dialog)
    title_lbl.setObjectName("DialogTitle")
    layout.addWidget(title_lbl)
    if description:
        desc_lbl = QLabel(description, dialog)
        desc_lbl.setObjectName("SoftText")
        desc_lbl.setTextFormat(Qt.TextFormat.PlainText)
        desc_lbl.setWordWrap(True)
        layout.addWidget(desc_lbl)
    return layout


def scroll_list(dialog):
    """Transparent scrolling list. Returns (scroll area, layout for the rows)."""
    scroll = QScrollArea(dialog)
    scroll.setWidgetResizable(True)
    body = QWidget()
    body.setObjectName("Clear")
    rows = QVBoxLayout(body)
    rows.setContentsMargins(0, 0, 6, 0)
    rows.setSpacing(6)
    scroll.setWidget(body)
    return scroll, rows


class ShareScreenDialog(QDialog):
    def __init__(self, source_id, source_name, server_thread, cards, parent=None):
        super().__init__(parent)
        self.source_id = source_id
        self.source_name = source_name
        self.server_thread = server_thread
        self.cards = cards # client_id -> StreamCard

        self.setWindowTitle(f"Share Screen - {self.source_name}")
        self.resize(480, 540)
        self.init_ui()

    def init_ui(self):
        layout = dialog_layout(self, "Share screen",
                               f"Show {self.source_name} live on other PCs, in its own window.")

        # Check existing active share for this source
        shares = self.server_thread.get_shares_for_source(self.source_id)
        active_targets = set().union(*(s["targets"] for s in shares))
        scroll, rows = scroll_list(self)

        self.target_checkboxes = {} # client_id -> QCheckBox
        available_clients = [c for c in self.cards.values() if c.client_id != self.source_id and c.status != "offline"]

        if available_clients:
            self.select_all_cb = CheckBox("Select all connected PCs", self)
            self.select_all_cb.toggled.connect(
                lambda checked: [cb.setChecked(checked) for cb in self.target_checkboxes.values()])
            layout.addWidget(self.select_all_cb)

            for card in available_clients:
                row = QFrame(self)
                row.setObjectName("ListRow")
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(12, 6, 12, 6)
                cb = CheckBox(card.info.get('name', 'Employee PC').replace("&", "&&"), row)
                cb.setChecked(card.client_id in active_targets)
                self.target_checkboxes[card.client_id] = cb
                row_layout.addWidget(cb, stretch=1)
                ip_lbl = QLabel(card.info.get('ip', ''), row)
                ip_lbl.setObjectName("SmallText")
                row_layout.addWidget(ip_lbl)
                rows.addWidget(row)
        else:
            empty_lbl = QLabel("No other PC is connected right now.", self)
            empty_lbl.setObjectName("SoftText")
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            rows.addWidget(empty_lbl)
        rows.addStretch()
        layout.addWidget(scroll, stretch=1)

        self.control_cb = CheckBox("Let them control this screen", self)
        self.control_cb.setChecked(any(s["allow_remote"] for s in shares) if shares else True)
        layout.addWidget(self.control_cb)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        if shares:
            stop_btn = make_button(f"Stop sharing ({len(active_targets)})",
                                   kind="DangerButton", parent=self)
            def on_stop():
                self.server_thread.stop_all_shares_for_source(self.source_id)
                toast(self.parent(), f"Stopped sharing {self.source_name}")
                self.accept()
            stop_btn.clicked.connect(on_stop)
            btn_layout.addWidget(stop_btn)
        btn_layout.addStretch()
        cancel_btn = make_button("Cancel", parent=self)
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)

        apply_btn = make_button("Update sharing" if shares else "Start sharing",
                                kind="GlassButtonPrimary", parent=self)
        apply_btn.setDefault(True)
        apply_btn.setEnabled(bool(available_clients))

        def on_start():
            selected = [cid for cid, cb in self.target_checkboxes.items() if cb.isChecked()]
            if not selected:
                toast(self, "Choose at least one PC first")
                return

            self.server_thread.stop_all_shares_for_source(self.source_id)

            allow_control = self.control_cb.isChecked()
            self.server_thread.start_share_session(self.source_id, self.source_name, selected, allow_remote=allow_control)
            toast(self.parent(), f"Sharing {self.source_name} with {len(selected)} PC(s)")
            self.accept()

        apply_btn.clicked.connect(on_start)
        btn_layout.addWidget(apply_btn)
        layout.addLayout(btn_layout)


# --- SETTINGS DIALOG ---

class SettingsDialog(QDialog):
    def __init__(self, current_port, background="", old_code_pcs=(), parent=None):
        super().__init__(parent)
        self.background = background
        self.setWindowTitle("Settings")
        self.resize(520, 650)

        layout = dialog_layout(self, "Settings")
        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.port_spin = QSpinBox(self)
        self.port_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(current_port)
        form.addRow("Server port", self.port_spin)

        self.preset_combo = ComboBox(self)
        self.preset_combo.addItems(["Low", "Medium", "High"])
        self.preset_combo.setCurrentText(Config.DEFAULT_QUALITY_PRESET)
        form.addRow("Picture quality", self.preset_combo)

        self.fps_spin = QSpinBox(self)
        self.fps_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.fps_spin.setRange(1, 120)
        self.fps_spin.setValue(Config.DEFAULT_TARGET_FPS)
        form.addRow("Highest FPS", self.fps_spin)

        self.pass_edit = QLineEdit(self)
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_edit.setPlaceholderText("Leave empty to keep the current one")
        form.addRow("New password", self.pass_edit)

        code_row = QHBoxLayout()
        self.code_edit = QLineEdit(Config.OFFICE_CODE, self)
        self.code_edit.setPlaceholderText("Not set")
        self.code_edit.setMaxLength(40)
        code_row.addWidget(self.code_edit, stretch=1)
        code_btn = make_button("Create", tooltip="Create a new office code", parent=self)
        code_btn.clicked.connect(lambda: self.code_edit.setText(new_office_code()))
        code_row.addWidget(code_btn)
        form.addRow("Office code", code_row)

        self.old_code_cb = CheckBox("Also let in PCs without the office code", self)
        self.old_code_cb.setChecked(Config.ALLOW_OLD_CODE)
        form.addRow("", self.old_code_cb)
        self.code_note = QLabel(self)
        self.code_note.setObjectName("SmallText")
        self.code_note.setTextFormat(Qt.TextFormat.PlainText)
        self.code_note.setWordWrap(True)
        self.old_code_pcs = list(old_code_pcs)
        self.code_edit.textChanged.connect(self.update_code_note)
        self.old_code_cb.toggled.connect(self.update_code_note)
        self.update_code_note()
        form.addRow("", self.code_note)

        picture_row = QHBoxLayout()
        self.background_lbl = ElidedLabel("", self)
        self.background_lbl.setObjectName("SoftText")
        picture_row.addWidget(self.background_lbl, stretch=1)
        choose_btn = make_button("Choose...", tooltip="Choose a background picture", parent=self)
        choose_btn.clicked.connect(self.choose_background)
        picture_row.addWidget(choose_btn)
        self.default_btn = make_button("Default", tooltip="Use the built-in background", parent=self)
        self.default_btn.clicked.connect(lambda: self.set_background(""))
        picture_row.addWidget(self.default_btn)
        form.addRow("Background", picture_row)

        self.autostart_was = autostart_enabled()
        self.autostart_cb = CheckBox("Open this dashboard when I sign in to Windows", self)
        self.autostart_cb.setChecked(self.autostart_was)
        if sys.platform == "win32":
            form.addRow("Startup", self.autostart_cb)
        else:
            self.autostart_cb.hide()
        self.set_background(background)
        layout.addLayout(form)

        # Software Maintenance & License
        actions_box = QHBoxLayout()
        check_update_btn = make_button("Check for updates", parent=self)
        check_update_btn.clicked.connect(lambda: manual_check_for_updates(self))
        actions_box.addWidget(check_update_btn)
        license_btn = make_button("View license", parent=self)
        license_btn.clicked.connect(lambda: show_license_dialog(self))
        actions_box.addWidget(license_btn)
        actions_box.addStretch()
        layout.addLayout(actions_box)
        layout.addStretch()

        btn_box = QHBoxLayout()
        version_lbl = QLabel(f"Version {Config.VERSION}", self)
        version_lbl.setObjectName("SmallText")
        btn_box.addWidget(version_lbl)
        btn_box.addStretch()
        cancel_btn = make_button("Cancel", parent=self)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)
        save_btn = make_button("Save", kind="GlassButtonPrimary", parent=self)
        save_btn.clicked.connect(self.on_save)
        btn_box.addWidget(save_btn)
        layout.addLayout(btn_box)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        save_btn.setDefault(True)

    def update_code_note(self, *_):
        has_code = bool(self.code_edit.text().strip())
        self.old_code_cb.setEnabled(has_code)
        if not has_code:
            self.old_code_cb.setChecked(True)
            note = "Without an office code, any copy of Overwatch on your network can connect."
        elif not self.old_code_pcs:
            note = "Every connected PC uses the office code."
        else:
            shown = ", ".join(self.old_code_pcs[:4])
            if len(self.old_code_pcs) > 4:
                shown += f" and {len(self.old_code_pcs) - 4} more"
            note = (f"Still without the code: {shown}. " +
                    ("Enter it on those PCs, then untick this." if self.old_code_cb.isChecked()
                     else "They will be disconnected when you save."))
        self.code_note.setText(note)

    def choose_background(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose background picture", "",
                                              "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            if QImage(path).isNull():
                toast(self, "That picture could not be opened")
            else:
                self.set_background(path)

    def set_background(self, path):
        self.background = path
        self.background_lbl.setText(os.path.basename(path) if path else "Office (default)")
        self.default_btn.setEnabled(bool(path))

    def on_save(self):
        new_pass = self.pass_edit.text().strip()
        code = self.code_edit.text().strip()
        error = new_secret_error(new_pass, "password") if new_pass else ""
        if not error and new_pass and code == new_pass:
            error = "Use a different password and office code"
        if not error and code and code != Config.OFFICE_CODE:
            error = new_secret_error(code, "office code")
        autostart = self.autostart_cb.isChecked()
        if not error and autostart != self.autostart_was:
            if set_autostart(autostart):
                self.autostart_was = autostart
            else:
                error = "Windows did not allow the startup change"
                self.autostart_cb.setChecked(self.autostart_was)
        if error:
            toast(self, error, 5)
            return
        if new_pass:
            Config.MASTER_ADMIN_PASSWORD = new_pass
        self.code_changed = code != Config.OFFICE_CODE
        Config.OFFICE_CODE = code
        Config.ALLOW_OLD_CODE = not code or self.old_code_cb.isChecked()
        Config.DEFAULT_QUALITY_PRESET = self.preset_combo.currentText()
        Config.DEFAULT_TARGET_FPS = self.fps_spin.value()
        Config.DEFAULT_PORT = self.port_spin.value()
        save_server_settings()
        self.accept()


# --- GROUPS DIALOG ---

class GroupsDialog(QDialog):
    """Create groups and put PCs in them. Groups become tabs on the dashboard."""
    def __init__(self, groups, members, parent=None):
        """members: list of (key, name, ip, group)."""
        super().__init__(parent)
        self.groups = list(groups)
        self.members = members
        self.setWindowTitle("Groups")
        self.resize(560, 560)

        layout = dialog_layout(self, "Groups", "Each group gets its own tab at the top of the dashboard.")
        add_row = QHBoxLayout()
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("New group name, for example Design")
        self.name_edit.setMaxLength(30)
        self.name_edit.returnPressed.connect(self.add_group)
        add_row.addWidget(self.name_edit, stretch=1)
        add_btn = make_button("Add group", parent=self)
        add_btn.setAutoDefault(False)
        add_btn.clicked.connect(self.add_group)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        self.delete_combo = ComboBox(self)
        self.delete_btn = make_button("Delete group", kind="DangerButton", parent=self)
        self.delete_btn.setAutoDefault(False)
        self.delete_btn.clicked.connect(self.delete_group)
        delete_row = QHBoxLayout()
        delete_row.addWidget(self.delete_combo, stretch=1)
        delete_row.addWidget(self.delete_btn)
        layout.addLayout(delete_row)

        scroll, rows = scroll_list(self)
        self.combos = {}
        for key, name, ip, group in members:
            row = QFrame(self)
            row.setObjectName("ListRow")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(14, 8, 10, 8)
            row_layout.addWidget(ElidedLabel(name, row), stretch=1)
            ip_lbl = QLabel(ip, row)
            ip_lbl.setObjectName("SmallText")
            row_layout.addWidget(ip_lbl)
            combo = ComboBox(row)
            combo.setFixedWidth(170)
            combo.setAccessibleName(f"Group for {name}")
            row_layout.addWidget(combo)
            self.combos[key] = combo
            rows.addWidget(row)
        if not members:
            empty = QLabel("Connected PCs will be listed here.", self)
            empty.setObjectName("SoftText")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            rows.addWidget(empty)
        rows.addStretch()
        layout.addWidget(scroll, stretch=1)
        self._fill({key: group for key, _name, _ip, group in members})

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        cancel_btn = make_button("Cancel", parent=self)
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)
        save_btn = make_button("Save", kind="GlassButtonPrimary", parent=self)
        save_btn.setAutoDefault(False)
        save_btn.clicked.connect(self.accept)
        btn_box.addWidget(save_btn)
        layout.addLayout(btn_box)

    def _fill(self, chosen):
        for key, combo in self.combos.items():
            combo.clear()
            combo.addItem("No group", "")
            for group in self.groups:
                combo.addItem(group, group)
            combo.setCurrentIndex(max(0, combo.findData(chosen.get(key, ""))))
        self.delete_combo.clear()
        self.delete_combo.addItems(self.groups or ["No groups yet"])
        self.delete_combo.setEnabled(bool(self.groups))
        self.delete_btn.setEnabled(bool(self.groups))

    def assignments(self):
        return {key: combo.currentData() for key, combo in self.combos.items()}

    def add_group(self):
        name = self.name_edit.text().strip()
        if not name:
            return
        if name.casefold() in (g.casefold() for g in self.groups):
            toast(self, "That group already exists")
            return
        chosen = self.assignments()
        self.groups.append(name)
        self._fill(chosen)
        self.delete_combo.setCurrentText(name)
        self.name_edit.clear()

    def delete_group(self):
        chosen = self.assignments()
        self.groups.remove(self.delete_combo.currentText())
        self._fill(chosen)


class PeerRequestNotificationPopup(QFrame):
    """Dropdown overlay panel attached beneath the bell icon showing active pending peer requests."""
    def __init__(self, server_thread, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.server_thread = server_thread
        self.setObjectName("NotificationPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(430)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(16, 16, 16, 16)
        self.body = None
        self.refresh_ui()

    def refresh_ui(self):
        if self.body:
            self.outer.removeWidget(self.body)
            self.body.hide()
            self.body.deleteLater()
        self.body = QWidget(self)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        title_lbl = QLabel("Screen requests", self.body)
        title_lbl.setObjectName("PanelTitle")
        layout.addWidget(title_lbl)

        if not self.server_thread.pending_peer_requests:
            empty_lbl = QLabel("Nothing is waiting.", self.body)
            empty_lbl.setObjectName("SoftText")
            layout.addWidget(empty_lbl)
        for req_id, req in list(self.server_thread.pending_peer_requests.items()):
            req_card = QFrame(self.body)
            req_card.setObjectName("ListRow")
            card_vbox = QVBoxLayout(req_card)
            card_vbox.setContentsMargins(12, 10, 12, 12)
            card_vbox.setSpacing(10)

            who, target = req.get('requester_name'), req.get('target_name')
            if req.get("action_type", req.get("mode", "access_screen")) == "share_my_screen":
                text = f"{who} wants to show their screen to {target}"
                if req.get("allow_control"):
                    text += " and let them control it"
                choices = [("Approve", False)]
            else:
                text = f"{who} wants to open the screen of {target}"
                choices = [("View only", False), ("View and control", True)]
            info_lbl = QLabel(text, req_card)
            info_lbl.setTextFormat(Qt.TextFormat.PlainText)
            info_lbl.setWordWrap(True)
            card_vbox.addWidget(info_lbl)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            reject_btn = make_button("Reject", kind="DangerButton", parent=req_card)
            reject_btn.clicked.connect(lambda checked, rid=req_id: self.reject_request(rid))
            btn_row.addWidget(reject_btn)
            for label, control in choices:
                # Giving control is the bigger step, so it is not the highlighted choice
                approve_btn = make_button(label, kind="GlassButton" if control else "GlassButtonPrimary", parent=req_card)
                approve_btn.clicked.connect(lambda checked, rid=req_id, c=control: self.approve_request(rid, c))
                btn_row.addWidget(approve_btn)
            card_vbox.addLayout(btn_row)
            layout.addWidget(req_card)

        self.outer.addWidget(self.body)
        self.adjustSize()

    def paintEvent(self, event):
        # A see-through popup window does not get its background from the stylesheet
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(rounded(self.rect(), 16), QColor("#35302D"))
        paint_outline(painter, self.rect(), 16, "#6B6460")

    def approve_request(self, req_id, allow_control=False):
        self.server_thread.admin_approve_peer_request(req_id, allow_control)
        self.refresh_ui()
        if not self.server_thread.pending_peer_requests:
            self.hide()

    def reject_request(self, req_id):
        self.server_thread.admin_reject_peer_request(req_id)
        self.refresh_ui()
        if not self.server_thread.pending_peer_requests:
            self.hide()


# --- MASTER DASHBOARD WINDOW WITH EMBEDDED LOGIN OVERLAY ---

class MasterDashboardWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{Config.APP_NAME} - LAN Live Screen Monitor Master v{Config.VERSION}")
        self.resize(1366, 768)
        self.setMinimumSize(1120, 640)

        # Set App Icon
        bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(bundle_dir, "app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        set_taskbar_identity(self)

        self.cards = {} # client_id -> StreamCard
        self.state = DashboardState()
        self.focused_id = None
        self.current_tab = "all"      # "all", "offline" or "group:<name>"
        self.show_all = False         # True while the full grid is open
        self.active_modal = None
        self.notif_popup = None
        self._group_tab_count = 0
        self._refused = set()         # PCs already reported for a wrong office code
        self._exited = set()          # PCs where a person closed Overwatch

        # Load QSS Glassmorphism Stylesheet
        self.load_stylesheet()

        # Blurred background behind both the login and the dashboard
        self.backdrop = Backdrop(self.state["background"], self)
        backdrop_layout = QVBoxLayout(self.backdrop)
        backdrop_layout.setContentsMargins(0, 0, 0, 0)
        self.setCentralWidget(self.backdrop)
        self.stacked_widget = QStackedWidget(self.backdrop)
        backdrop_layout.addWidget(self.stacked_widget)

        # 1. Login Page
        self.login_page = self.create_login_page()
        self.stacked_widget.addWidget(self.login_page)

        # 2. Dashboard Page
        self.dashboard_page = QWidget(self)
        self.init_dashboard_ui(self.dashboard_page)
        self.stacked_widget.addWidget(self.dashboard_page)

        # Show Login Page First
        self.stacked_widget.setCurrentWidget(self.login_page)
        self.login_pass_input.setFocus()

        # Start WebSocket Server Thread
        self.server_thread = MasterWebSocketServer(host=Config.DEFAULT_HOST, port=Config.DEFAULT_PORT)
        self.server_thread.client_connected.connect(self.on_client_connected)
        self.server_thread.client_disconnected.connect(self.on_client_disconnected)
        self.server_thread.client_refused.connect(self.on_client_refused)
        self.server_thread.client_exited.connect(self._exited.add)
        self.server_thread.frame_received.connect(self.on_frame_received)
        self.server_thread.share_state_changed.connect(self.update_share_indicators)
        self.server_thread.peer_requests_updated.connect(self.update_bell_indicator)
        self.server_thread.open_stream_requested.connect(self.open_single_view_modal)
        self.server_thread.log_emitted.connect(print)
        self.server_thread.start()

        # Start Admin Screen Capturer
        self.admin_capturer = AdminScreenCapturer(self.server_thread)
        self.admin_capturer.start()

        # Daily silent update check
        self.update_bridge = get_update_bridge()
        self.update_bridge.update_found.connect(lambda rel: prompt_and_install_update(self, rel))
        start_silent_daily_update_check()

    def load_stylesheet(self):
        qss_path = resource_path("style.qss")
        if qss_path:
            with open(qss_path, "r", encoding="utf-8") as f:
                self.setStyleSheet(f.read())

    def create_login_page(self):
        login_container = QWidget()
        outer_layout = QVBoxLayout(login_container)
        outer_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame(login_container)
        card.setObjectName("LoginCard")
        card.setFixedWidth(400)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(34, 34, 34, 30)
        card_layout.setSpacing(12)

        logo_lbl = QLabel(card)
        logo_lbl.setPixmap(logo_pixmap(76))
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(logo_lbl)

        title = QLabel(Config.APP_NAME, card)
        title.setObjectName("LoginTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title)

        # First run, or still the old default: create a password instead of asking for one
        self.creating_password = not admin_password_is_set()
        subtitle = QLabel("Create an admin password" if self.creating_password else "Enter the admin password", card)
        subtitle.setObjectName("SoftText")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(subtitle)
        card_layout.addSpacing(6)

        self.login_pass_input = QLineEdit(card)
        self.login_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_pass_input.setPlaceholderText(
            f"New password (at least {Config.MIN_SECRET_LENGTH} characters)" if self.creating_password else "Password")
        self.login_pass_input.returnPressed.connect(self.verify_login_password)
        card_layout.addWidget(self.login_pass_input)

        self.login_repeat_input = QLineEdit(card)
        self.login_repeat_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_repeat_input.setPlaceholderText("Same password again")
        self.login_repeat_input.returnPressed.connect(self.verify_login_password)
        self.login_repeat_input.setVisible(self.creating_password)
        card_layout.addWidget(self.login_repeat_input)

        self.login_err_msg = QLabel("", card)
        self.login_err_msg.setObjectName("ErrorText")
        self.login_err_msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.login_err_msg.hide()
        card_layout.addWidget(self.login_err_msg)

        unlock_btn = make_button("Save and open" if self.creating_password else "Open dashboard", kind="GlassButtonPrimary", parent=card)
        unlock_btn.clicked.connect(self.verify_login_password)
        card_layout.addWidget(unlock_btn)

        outer_layout.addWidget(card)
        return login_container

    def verify_login_password(self):
        entered = self.login_pass_input.text().strip()
        error = ""
        if self.creating_password:
            error = new_secret_error(entered, "password")
            if not error and entered != self.login_repeat_input.text().strip():
                error = "The two passwords are not the same"
            if not error:
                Config.MASTER_ADMIN_PASSWORD = entered
                save_server_settings()
                self.creating_password = False
        elif not same_secret(entered, Config.MASTER_ADMIN_PASSWORD):
            error = "That password is not correct. Capital letters matter."
        self.login_err_msg.setText(error)
        self.login_err_msg.setVisible(bool(error))
        if error:
            self.login_pass_input.selectAll()
            self.login_pass_input.setFocus()
        else:
            self.login_pass_input.clear()
            self.login_repeat_input.clear()
            self.stacked_widget.setCurrentIndex(1)

    # --- Layout ---

    def init_dashboard_ui(self, page_widget):
        root_layout = QHBoxLayout(page_widget)
        root_layout.setContentsMargins(14, 16, 16, 16)
        root_layout.setSpacing(12)

        # 1. Floating icon strip
        strip = QFrame(page_widget)
        strip.setObjectName("NavStrip")
        strip_layout = QVBoxLayout(strip)
        strip_layout.setContentsMargins(7, 12, 7, 12)
        strip_layout.setSpacing(8)
        logo_lbl = QLabel(strip)
        logo_lbl.setPixmap(logo_pixmap(36))
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        strip_layout.addWidget(logo_lbl)
        strip_layout.addSpacing(6)
        self.sidebar_buttons = []
        for icon_name, tip, action in (("home", "Home", self.go_home),
                                       ("groups", "Groups", self.open_group_rooms),
                                       ("alert", "Alert all users", self.alert_all_users),
                                       ("bandwidth", "Bandwidth", self.open_bandwidth_control),
                                       ("settings", "Settings", self.open_settings)):
            button = make_button(icon_name=icon_name, kind="NavButton", tooltip=tip, parent=strip)
            button.clicked.connect(lambda _checked, b=button, a=action: self._run_nav(b, a))
            strip_layout.addWidget(button)
            self.sidebar_buttons.append(button)
        self.sidebar_buttons[0].setProperty("active", "true")
        root_layout.addWidget(strip, alignment=Qt.AlignmentFlag.AlignVCenter)

        # 2. Main glass panel
        panel = QFrame(page_widget)
        panel.setObjectName("MainPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(12)
        root_layout.addWidget(panel, stretch=1)

        # Top row: search, tabs, share, bell, server
        top = QHBoxLayout()
        top.setSpacing(12)
        self.search_box = QLineEdit(panel)
        self.search_box.setObjectName("SearchBox")
        self.search_box.setFixedWidth(240)
        self.search_box.setPlaceholderText("Search PCs (Ctrl+F)")
        self.search_box.setAccessibleName("Search PCs")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.addAction(icon("search", TEXT_SOFT), QLineEdit.ActionPosition.LeadingPosition)
        self.search_box.textChanged.connect(self.rearrange_grid)
        self.search_box.returnPressed.connect(self.open_first_match)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._focus_search)
        top.addWidget(self.search_box)

        self.tabs_layout = QHBoxLayout()
        self.tabs_layout.setSpacing(4)
        top.addLayout(self.tabs_layout)
        top.addStretch()

        self.top_share_admin_btn = make_button("Share my screen", "share",
                                               tooltip="Show the admin screen on other PCs", parent=panel)
        self.top_share_admin_btn.clicked.connect(self.open_share_admin_screen)
        top.addWidget(self.top_share_admin_btn)

        self.bell_btn = make_button(icon_name="bell", kind="RoundButton", tooltip="Screen requests", parent=panel)
        self.bell_btn.setObjectName("BellButton")
        self.bell_btn.clicked.connect(self.toggle_notification_popup)
        top.addWidget(self.bell_btn)

        profile = QFrame(panel)
        profile.setObjectName("ProfilePill")
        profile.setToolTip("Employees type this address when they set up their PC")
        profile_layout = QVBoxLayout(profile)
        profile_layout.setContentsMargins(18, 5, 18, 5)
        profile_layout.setSpacing(0)
        self.badge_connected = QLabel("0 PCs online", profile)
        self.badge_connected.setStyleSheet("font-weight: 600;")
        profile_layout.addWidget(self.badge_connected)
        self.server_address = f"{Config.get_local_ip()}:{Config.DEFAULT_PORT}"
        address_lbl = QLabel(f"Server {self.server_address}", profile)
        address_lbl.setObjectName("SmallText")
        address_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        profile_layout.addWidget(address_lbl)
        top.addWidget(profile)
        panel_layout.addLayout(top)

        # Body: pinned and recent on the left, large view and cards on the right
        body = QHBoxLayout()
        body.setSpacing(14)
        self.left_column = QWidget(panel)
        self.left_column.setFixedWidth(240)
        left_layout = QVBoxLayout(self.left_column)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)
        self.pinned_panel = PcListPanel("Pinned", "Pin the PCs you open most from a card's menu.", self.left_column)
        self.recent_panel = PcListPanel("Recent", "PCs you open will show here.", self.left_column)
        for list_panel in (self.pinned_panel, self.recent_panel):
            list_panel.opened.connect(self.open_by_key)
            left_layout.addWidget(list_panel, stretch=1)
        body.addWidget(self.left_column)

        right = QVBoxLayout()
        right.setSpacing(10)
        self.focus_view = FocusView(Config.get_local_ip(), panel)
        self.focus_view.control_requested.connect(lambda cid: self.open_single_view_modal(cid, control=True))
        self.focus_view.expand_requested.connect(self.open_single_view_modal)
        self.focus_view.menu_requested.connect(self.show_card_menu)
        self.focus_view.step_requested.connect(self.step_focus)
        right.addWidget(self.focus_view, stretch=1)

        self.section_bar = QWidget(panel)
        section = QHBoxLayout(self.section_bar)
        section.setContentsMargins(4, 0, 0, 0)
        self.section_lbl = QLabel("All PCs", self.section_bar)
        self.section_lbl.setObjectName("SectionTitle")
        section.addWidget(self.section_lbl)
        section.addStretch()
        self.see_all_btn = make_button("See all", parent=self.section_bar)
        self.see_all_btn.clicked.connect(lambda: self.set_show_all(not self.show_all))
        section.addWidget(self.see_all_btn)
        right.addWidget(self.section_bar)

        self.scroll_area = QScrollArea(panel)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_container = QWidget()
        self.grid_container.setObjectName("Clear")
        self.grid_layout = QGridLayout(self.grid_container)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setSpacing(12)
        self.grid_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.no_match_lbl = QLabel("", self.grid_container)
        self.no_match_lbl.setObjectName("SoftText")
        self.no_match_lbl.hide()
        self.scroll_area.setWidget(self.grid_container)
        self.scroll_area.viewport().installEventFilter(self)
        right.addWidget(self.scroll_area)
        body.addLayout(right, stretch=1)
        panel_layout.addLayout(body, stretch=1)

        # The small pictures in the lists do not need every frame
        self.list_timer = QTimer(self)
        self.list_timer.timeout.connect(lambda: (self.pinned_panel.refresh(), self.recent_panel.refresh()))
        self.list_timer.start(1500)

        self.rebuild_tabs()
        self.rebuild_lists()
        self.rearrange_grid()

    def eventFilter(self, obj, event):
        if obj is self.scroll_area.viewport() and event.type() == QEvent.Type.Resize \
                and event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self.rearrange_grid)
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._visible_group_tabs() != self._group_tab_count:
            self.rebuild_tabs()

    def _run_nav(self, button, action):
        """Highlight a strip button while its window is open, then return to Home."""
        self._set_active_sidebar(button)
        action()
        self._set_active_sidebar(self.sidebar_buttons[0])

    def _set_active_sidebar(self, active_btn):
        for btn in self.sidebar_buttons:
            restyle(btn, active="true" if btn is active_btn else "false")

    def go_home(self):
        self.search_box.clear()
        self.select_tab("all")
        self.set_show_all(False)

    def set_show_all(self, show_all):
        self.show_all = show_all
        self.see_all_btn.setText("Back" if show_all else "See all")
        self.rearrange_grid()

    # --- Names, groups, pins and recent PCs ---

    def _key(self, card):
        return DashboardState.key_for(card.client_id, card.info)

    def _card_by_key(self, key):
        matches = [c for c in self.cards.values() if self._key(c) == key]
        return next((c for c in matches if c.status != "offline"), matches[0] if matches else None)

    def _apply_saved_info(self, card, info):
        """Use the admin's own name and group for this PC, when there is one."""
        key = DashboardState.key_for(card.client_id, info)
        info = dict(info)
        info.pop("passcode", None)
        info["original_name"] = info.get("name", "PC")
        info["name"] = self.state["names"].get(key) or info["original_name"]
        card.group = self.state["group_of"].get(key, "")
        card.set_info(info)
        if self.state["known"].get(key) != info["name"]:
            self.state["known"][key] = info["name"]
            self.state.save()

    def rebuild_lists(self):
        def rows(keys):
            result = []
            for key in keys:
                card = self._card_by_key(key)
                name = card.info.get("name") if card else self.state["known"].get(key, key)
                result.append((key, name, card))
            return result
        self.pinned_panel.set_rows(rows(self.state["pinned"]))
        self.recent_panel.set_rows(rows(self.state["recent"]))

    def toggle_pin(self, client_id):
        key = self._key(self.cards[client_id])
        if key in self.state["pinned"]:
            self.state["pinned"].remove(key)
        else:
            self.state["pinned"].append(key)
        self.state.save()
        self.rebuild_lists()

    def rename_pc(self, client_id):
        card = self.cards[client_id]
        name, ok = QInputDialog.getText(self, "Rename PC", "Name on this dashboard (leave empty for the original):",
                                        text=card.info.get("name", ""))
        if not ok:
            return
        key, name = self._key(card), name.strip()
        original = card.info.get("original_name", "PC")
        if name and name != original:
            self.state["names"][key] = name
        else:
            self.state["names"].pop(key, None)
        self._apply_saved_info(card, dict(card.info, name=original))
        self.state.save()
        self._refresh_views()

    def set_group(self, client_id, group):
        card = self.cards[client_id]
        self.state["group_of"][self._key(card)] = group
        card.group = group
        self.state.save()
        self._refresh_views()

    def _refresh_views(self):
        self.rebuild_lists()
        self.rearrange_grid()
        self.focus_view.refresh()

    # --- Tabs, search and cards ---

    def _visible_group_tabs(self):
        return 2 if self.width() < 1400 else 4

    def rebuild_tabs(self):
        while self.tabs_layout.count():
            widget = self.tabs_layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self._group_tab_count = self._visible_group_tabs()
        groups = self.state["groups"]
        if self.current_tab.startswith("group:") and self.current_tab[6:] not in groups:
            self.current_tab = "all"

        def add(text, tab):
            label = self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 110).replace("&", "&&")
            button = make_button(label, kind="Tab")
            button.setToolTip(text)
            button.setProperty("active", "true" if tab == self.current_tab else "false")
            button.clicked.connect(lambda: self.select_tab(tab))
            self.tabs_layout.addWidget(button)

        add("All", "all")
        for group in groups[:self._group_tab_count]:
            add(group, f"group:{group}")
        hidden = groups[self._group_tab_count:]
        if hidden:
            more = make_button("More", kind="Tab", tooltip="More groups")
            chosen = self.current_tab.startswith("group:") and self.current_tab[6:] in hidden
            more.setProperty("active", "true" if chosen else "false")
            menu = QMenu(more)
            for group in hidden:
                menu.addAction(group.replace("&", "&&"), lambda g=group: self.select_tab(f"group:{g}"))
            more.setMenu(menu)
            self.tabs_layout.addWidget(more)
        add("Offline", "offline")

    def select_tab(self, tab):
        self.current_tab = tab
        # The clicked tab is rebuilt too, so wait until its click has finished
        QTimer.singleShot(0, self.rebuild_tabs)
        if self.search_box.text():
            self.search_box.clear()
        self.rearrange_grid()

    def visible_cards(self):
        """Cards for the current search, or the current tab when nothing is typed."""
        query = self.search_box.text().strip().casefold()
        cards = list(self.cards.values())
        if query:
            return [c for c in cards if any(query in str(value).casefold() for value in (
                c.info.get("name"), c.info.get("original_name"), c.info.get("hostname"),
                c.info.get("ip"), c.group))]
        if self.current_tab == "offline":
            return [c for c in cards if c.status == "offline"]
        if self.current_tab.startswith("group:"):
            return [c for c in cards if c.group == self.current_tab[6:]]
        return cards

    def rearrange_grid(self, *_):
        """Rows of cards that scroll up and down, under the large view or alone after 'See all'."""
        while self.grid_layout.count():
            self.grid_layout.takeAt(0)
        shown = self.visible_cards()
        show_all = self.show_all and bool(self.cards)

        self.left_column.setVisible(not show_all)
        self.focus_view.setVisible(not show_all)
        self.section_bar.setVisible(bool(self.cards))
        self.scroll_area.setVisible(bool(self.cards))

        gap = self.grid_layout.spacing()
        # Always leave room for the scroll bar, so the cards do not jump when it appears
        room = max(300, self.scroll_area.width() - 12)
        columns = max(1, (room + gap) // ((290 if show_all else 230) + gap))
        card_width = (room - gap * (columns - 1)) // columns
        row_height = round(card_width * 9 / 16) + StreamCard.FOOTER
        # One turn of the mouse wheel moves one row
        self.scroll_area.verticalScrollBar().setSingleStep((row_height + gap) // 3)
        if show_all:
            self.scroll_area.setMinimumHeight(0)
            self.scroll_area.setMaximumHeight(16777215)
        else:
            # Let the next row show a little, so it is clear that there is more below
            peek = gap + 28 if len(shown) > columns else 0
            self.scroll_area.setFixedHeight(row_height + peek)

        visible_ids = {card.client_id for card in shown}
        for card in self.cards.values():
            if card.client_id not in visible_ids:
                card.hide()
        for i, card in enumerate(shown):
            if card.width() != card_width:
                card.set_width(card_width)
            self.grid_layout.addWidget(card, i // columns, i % columns)
            card.show()

        if self.search_box.text().strip():
            title, empty = "Search results", "No PC matches your search."
        elif self.current_tab == "offline":
            title, empty = "Offline", "Every PC is online."
        elif self.current_tab.startswith("group:"):
            title, empty = self.current_tab[6:], "No PC is in this group yet. Use a card's menu to add one."
        else:
            title, empty = "All PCs", ""
        self.section_lbl.setText(f"{title} ({len(shown)})")
        self.no_match_lbl.setText(empty)
        self.no_match_lbl.setVisible(not shown and bool(self.cards))
        if not shown and self.cards:
            self.grid_layout.addWidget(self.no_match_lbl, 0, 0)

    def _focus_search(self):
        self.search_box.setFocus()
        self.search_box.selectAll()

    def open_first_match(self):
        """Type a name and press Enter to open that PC."""
        if not self.search_box.text().strip():
            return
        shown = self.visible_cards()
        online = [c for c in shown if c.status != "offline"]
        if online:
            self.open_single_view_modal(online[0].client_id)
        else:
            toast(self, "That PC is offline" if shown else "No PC matches your search")

    def select_pc(self, client_id):
        if client_id not in self.cards:
            return
        self.focused_id = client_id
        for cid, card in self.cards.items():
            card.set_selected(cid == client_id)
        self.focus_view.set_card(self.cards[client_id])

    def step_focus(self, step):
        ids = [c.client_id for c in self.visible_cards()]
        if not ids:
            return
        index = ids.index(self.focused_id) + step if self.focused_id in ids else 0
        self.select_pc(ids[index % len(ids)])
        self.scroll_area.ensureWidgetVisible(self.cards[self.focused_id])

    def show_card_menu(self, client_id, position):
        if client_id not in self.cards:
            return
        card = self.cards[client_id]
        online = card.status != "offline"
        menu = QMenu(self)
        for icon_name, text, action in (
            ("expand", "Open full view", lambda: self.open_single_view_modal(client_id)),
            ("control", "Control", lambda: self.open_single_view_modal(client_id, control=True)),
            ("share", "Share this screen...", lambda: self.open_share_client_dialog(client_id)),
            ("alert", "Alert this user", lambda: self.alert_user(client_id)),
        ):
            menu.addAction(icon(icon_name), text, action).setEnabled(online)
        menu.addSeparator()
        pinned = self._key(card) in self.state["pinned"]
        menu.addAction(icon("pin"), "Unpin" if pinned else "Pin", lambda: self.toggle_pin(client_id))
        menu.addAction(icon("edit"), "Rename...", lambda: self.rename_pc(client_id))
        group_menu = menu.addMenu(icon("groups"), "Group")
        for group in ["", *self.state["groups"]]:
            action = group_menu.addAction(group.replace("&", "&&") or "No group",
                                          lambda g=group: self.set_group(client_id, g))
            action.setCheckable(True)
            action.setChecked(card.group == group)
        group_menu.addSeparator()
        group_menu.addAction("Edit groups...", self.open_group_rooms)
        menu.exec(position)

    # --- Requests ---

    def update_bell_indicator(self):
        count = len(self.server_thread.pending_peer_requests)
        self.bell_btn.setIcon(icon("bell", "#1C1A19" if count else TEXT))
        self.bell_btn.setText(str(count) if count else "")
        tip = f"{count} screen request(s) waiting" if count else "Screen requests"
        self.bell_btn.setToolTip(tip)
        self.bell_btn.setAccessibleName(tip)
        restyle(self.bell_btn, waiting="true" if count else "false")

        if self.notif_popup and self.notif_popup.isVisible():
            self.notif_popup.refresh_ui()

    def toggle_notification_popup(self):
        if self.notif_popup is None:
            self.notif_popup = PeerRequestNotificationPopup(self.server_thread, self)

        if self.notif_popup.isVisible():
            self.notif_popup.hide()
        else:
            self.notif_popup.refresh_ui()
            # Position right under bell button
            bell_pos = self.bell_btn.mapToGlobal(self.bell_btn.rect().bottomRight())
            self.notif_popup.move(bell_pos.x() - self.notif_popup.width(), bell_pos.y() + 8)
            self.notif_popup.show()
            self.notif_popup.raise_()

    # --- Server events ---

    def on_client_connected(self, client_id, info):
        if client_id in self.cards:
            card = self.cards[client_id]
            self._apply_saved_info(card, info)
            card.set_active()
        else:
            card = StreamCard(client_id=client_id, info=info, parent=self.grid_container)
            card.selected.connect(self.select_pc)
            card.expand_requested.connect(self.open_single_view_modal)
            card.menu_requested.connect(self.show_card_menu)
            card.swap_requested.connect(self.swap_cards)
            self._apply_saved_info(card, info)

            # Same PC back with a new IP address: replace its old offline card
            key = self._key(card)
            for old_id, old in list(self.cards.items()):
                if old.status == "offline" and self._key(old) == key:
                    del self.cards[old_id]
                    if self.focused_id == old_id:
                        self.focused_id = None
                    old.hide()
                    old.deleteLater()

            self.cards[client_id] = card
            order = {k: i for i, k in enumerate(self.state["order"])}
            self.cards = dict(sorted(self.cards.items(),
                                     key=lambda item: order.get(self._key(item[1]), len(order))))

        focused = self.cards.get(self.focused_id)
        if focused is None or (focused.status == "offline" and focused is not card):
            self.select_pc(client_id)
        elif focused is card:
            self.focus_view.refresh()
        self.rebuild_lists()
        self.rearrange_grid()
        self.update_header_stats()
        self.update_share_indicators()

    def on_client_refused(self, name, ip):
        """Refused PCs try again every few seconds, so say it once for each."""
        if ip not in self._refused:
            self._refused.add(ip)
            toast(self, f"{name} ({ip}) could not connect: wrong office code", 8)

    def swap_cards(self, source_id, target_id):
        if source_id not in self.cards or target_id not in self.cards:
            return
        items = list(self.cards.items())
        ids = [cid for cid, _card in items]
        a, b = ids.index(source_id), ids.index(target_id)
        items[a], items[b] = items[b], items[a]
        self.cards = dict(items)

        # Keep the places of PCs that are not connected right now
        keys = [self._key(card) for card in self.cards.values()]
        self.state["order"] = keys + [k for k in self.state["order"] if k not in keys]
        self.state.save()
        self.rearrange_grid()

    def on_client_disconnected(self, client_id):
        if client_id in self.cards:
            card = self.cards[client_id]
            closed = client_id in self._exited
            self._exited.discard(client_id)
            card.set_offline("closed" if closed else "lost")
            if client_id == self.focused_id:
                self.focus_view.refresh()
            if self.active_modal and self.active_modal.client_id == client_id:
                toast(self.active_modal, f"{card.info.get('name')} went offline", 6)
            self.rebuild_lists()
            self.rearrange_grid()
        self.update_header_stats()
        self.update_share_indicators()

    def on_frame_received(self, client_id, frame_bytes, metadata):
        if client_id in self.cards:
            card = self.cards[client_id]
            was_offline = card.status == "offline"
            card.update_frame(frame_bytes, metadata)
            if was_offline:
                self.update_header_stats()
                self._refresh_views()
            elif client_id == self.focused_id:
                self.focus_view.update_frame()

        # Update modal stream if active
        if self.active_modal and self.active_modal.client_id == client_id:
            self.active_modal.update_frame(frame_bytes, metadata)

    def update_header_stats(self):
        online = sum(1 for c in self.cards.values() if c.status != "offline")
        total = len(self.cards)
        self.badge_connected.setText(f"{online} of {total} online" if total else "0 PCs online")

    # --- Actions ---

    def open_by_key(self, key):
        card = self._card_by_key(key)
        if card and card.status != "offline":
            # The clicked row is rebuilt when the PC opens, so wait until its click has finished
            QTimer.singleShot(0, lambda: self.open_single_view_modal(card.client_id))
        else:
            if card:
                self.select_pc(card.client_id)
            toast(self, f"{self.state['known'].get(key, key)} is offline")

    def open_single_view_modal(self, client_id, control=False):
        if client_id not in self.cards:
            return

        card = self.cards[client_id]
        if card.status == "offline":
            self.select_pc(client_id)
            toast(self, f"{card.info.get('name')} is offline")
            return
        self.select_pc(client_id)
        key = self._key(card)
        self.state["recent"] = [key, *(k for k in self.state["recent"] if k != key)][:8]
        self.state.save()
        self.rebuild_lists()

        modal = SingleStreamModal(
            client_id=client_id,
            info=card.info,
            server_thread=self.server_thread,
            parent=self
        )
        if card.last_frame_bytes:
            modal.update_frame(card.last_frame_bytes, card.last_metadata or {})
        previous_modal = self.active_modal
        self.active_modal = modal
        if control:
            QTimer.singleShot(0, modal.rc_btn.click)
        modal.exec()
        self.active_modal = previous_modal
        modal.deleteLater()

    def open_share_client_dialog(self, client_id):
        if client_id not in self.cards:
            return
        card = self.cards[client_id]
        dlg = ShareScreenDialog(
            source_id=client_id,
            source_name=card.info.get('name', client_id),
            server_thread=self.server_thread,
            cards=self.cards,
            parent=self
        )
        dlg.exec()
        self.update_share_indicators()

    def open_share_admin_screen(self):
        dlg = ShareScreenDialog(
            source_id="ADMIN_PC",
            source_name="Admin / Master Screen",
            server_thread=self.server_thread,
            cards=self.cards,
            parent=self
        )
        dlg.exec()
        self.update_share_indicators()

    def update_share_indicators(self):
        active_source_ids = set(s.get("source_id") for s in self.server_thread.share_sessions.values())
        for cid, card in self.cards.items():
            card.set_share_active(cid in active_source_ids)
        sharing = "ADMIN_PC" in active_source_ids
        self.top_share_admin_btn.setText("Sharing my screen" if sharing else "Share my screen")
        self.top_share_admin_btn.setIcon(icon("share", "#1C1A19" if sharing else TEXT))
        restyle(self.top_share_admin_btn, on="true" if sharing else "false")

    def open_group_rooms(self):
        members = [(self._key(c), c.info.get("name", "PC"), str(c.info.get("ip", "")), c.group)
                   for c in self.cards.values()]
        dlg = GroupsDialog(self.state["groups"], members, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.state["groups"] = dlg.groups
        group_of = {**self.state["group_of"], **dlg.assignments()}
        self.state["group_of"] = {k: g for k, g in group_of.items() if g in dlg.groups}
        for card in self.cards.values():
            card.group = self.state["group_of"].get(self._key(card), "")
        self.state.save()
        self.rebuild_tabs()
        self._refresh_views()

    def open_bandwidth_control(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Bandwidth")
        dlg.resize(460, 300)
        layout = dialog_layout(dlg, "Bandwidth", "Lower quality and FPS use less of your office network.")

        form = QFormLayout()
        form.setSpacing(14)
        quality_combo = ComboBox(dlg)
        presets = ["Low", "Medium", "High"]
        for preset in presets:
            values = Config.QUALITY_PRESETS[preset]
            quality_combo.addItem(f"{preset} (size {int(values['scale'] * 100)}%, JPEG {values['jpeg_quality']})", preset)
        quality_combo.setCurrentIndex(max(0, quality_combo.findData(Config.DEFAULT_QUALITY_PRESET)))
        form.addRow("Picture quality", quality_combo)

        fps_slider = QSlider(Qt.Orientation.Horizontal, dlg)
        fps_slider.setRange(5, 60)
        fps_slider.setValue(Config.DEFAULT_TARGET_FPS)
        fps_lbl = QLabel(f"{fps_slider.value()} FPS", dlg)
        fps_lbl.setMinimumWidth(52)
        fps_slider.valueChanged.connect(lambda v: fps_lbl.setText(f"{v} FPS"))
        fps_box = QHBoxLayout()
        fps_box.addWidget(fps_slider)
        fps_box.addWidget(fps_lbl)
        form.addRow("Highest FPS", fps_box)
        layout.addLayout(form)
        layout.addStretch()

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        cancel_btn = make_button("Cancel", parent=dlg)
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(dlg.reject)
        btn_box.addWidget(cancel_btn)
        apply_btn = make_button("Apply to all PCs", kind="GlassButtonPrimary", parent=dlg)
        apply_btn.setDefault(True)
        def on_apply():
            Config.DEFAULT_QUALITY_PRESET = quality_combo.currentData()
            Config.DEFAULT_TARGET_FPS = fps_slider.value()
            save_server_settings()
            pkt = Protocol.create_quality_update(preset_name=Config.DEFAULT_QUALITY_PRESET, target_fps=Config.DEFAULT_TARGET_FPS)
            self.server_thread.broadcast(pkt)
            toast(self, f"{Config.DEFAULT_QUALITY_PRESET} quality, {Config.DEFAULT_TARGET_FPS} FPS sent to all PCs")
            dlg.accept()
        apply_btn.clicked.connect(on_apply)
        btn_box.addWidget(apply_btn)
        layout.addLayout(btn_box)
        dlg.exec()

    def open_settings(self):
        dlg = SettingsDialog(current_port=self.server_thread.port, background=self.state["background"],
                             old_code_pcs=self.server_thread.old_code_clients(), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.code_changed:
                self.server_thread.recheck_codes()
                self._refused.clear()
            if not Config.ALLOW_OLD_CODE:
                self.server_thread.disconnect_old_code_clients()
            if dlg.background != self.state["background"]:
                self.state["background"] = dlg.background
                self.state.save()
                self.backdrop.set_image(dlg.background)
            if Config.DEFAULT_PORT != self.server_thread.port:
                toast(self, "Saved. Restart Overwatch to use the new port.", 6)
            else:
                toast(self, "Settings saved")

    def alert_user(self, client_id):
        pkt = Protocol.create_alert_packet(image_b64=get_attention_image_b64())
        self.server_thread.send_to_client(client_id, pkt)
        toast(self, f"Alert sent to {self.cards[client_id].info.get('name')}")

    def alert_all_users(self):
        online = sum(1 for c in self.cards.values() if c.status != "offline")
        if not online:
            toast(self, "No PC is online")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Alert all users")
        box.setText(f"Show the attention alert on all {online} online PC(s)?")
        send_btn = box.addButton("Send alert", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not send_btn:
            return
        pkt = Protocol.create_alert_packet(image_b64=get_attention_image_b64())
        self.server_thread.broadcast(pkt)
        toast(self, f"Alert sent to {online} PC(s)")

    ping_all_clients = alert_all_users

    def closeEvent(self, event):
        if hasattr(self, 'admin_capturer') and self.admin_capturer:
            self.admin_capturer.stop()
        if hasattr(self, 'server_thread') and self.server_thread:
            self.server_thread.stop()
        super().closeEvent(event)


def ensure_firewall_rule():
    """Ensure Windows Firewall allows incoming connections on the server port.
    Creates the rule via an elevated subprocess (UAC prompt) if it doesn't exist.
    Returns False when the rule is missing and Windows opened the dashboard at sign-in:
    nobody asked for a permission popup then, so the dashboard shows a message instead."""
    if sys.platform != "win32":
        return True

    rule_name = "LAN Screen Monitor Server"
    port = str(Config.DEFAULT_PORT)

    try:
        # Check if rule already exists
        result = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule_name}"],
            capture_output=True, text=True, timeout=10
        )
        if rule_name in result.stdout:
            return True  # Rule already exists
    except Exception:
        pass

    if "--at-login" in sys.argv:
        return False

    try:
        # Inform the user before UAC prompt appears
        QMessageBox.information(
            None, 
            "Firewall Setup Required", 
            "LAN Screen Monitor needs to add a Windows Firewall rule to allow employee PCs to connect to this dashboard.\n\n"
            "Please click 'Yes' on the administrator prompt that appears next."
        )

        # Build the netsh command arguments
        cmd_args = (
            f'advfirewall firewall add rule '
            f'name="{rule_name}" dir=in action=allow protocol=TCP '
            f'localport={port} profile=any'
        )

        # Use ShellExecuteW with 'runas' verb for UAC elevation
        # 1 = SW_SHOWNORMAL (Avoids silent failures on some Windows versions)
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "netsh", cmd_args, None, 1  
        )
        
        # ShellExecuteW returns > 32 on success
        if ret > 32:
            print(f"[Firewall] Rule '{rule_name}' created for port {port}.")
        else:
            print(f"[Firewall] Could not create rule (user may have declined UAC).")
            QMessageBox.warning(
                None,
                "Firewall Setup Failed",
                "The firewall rule was not created because the administrator prompt was declined or failed. "
                "Employee PCs may not be able to connect."
            )
    except Exception as e:
        print(f"[Firewall] Error creating rule: {e}")
    return True


def main(instance_controller=None):
    try:
        if sys.platform == "win32":
            import ctypes
            myappid = Config.WINDOWS_APP_ID
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)

        load_server_settings()
        app = QApplication.instance()
        if not app:
            app = QApplication(sys.argv)

        if instance_controller is None:
            instance_controller = SingleInstanceController()
            if instance_controller.is_already_running():
                print("[Master] Another Overwatch instance is already running. Exiting.")
                sys.exit(0)

        bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(bundle_dir, "app_icon.ico")
        if os.path.exists(icon_path):
            app.setWindowIcon(QIcon(icon_path))

        firewall_ready = ensure_firewall_rule()
        window = MasterDashboardWindow()
        window.show()
        if not firewall_ready:
            toast(window, "PCs cannot connect yet: close Overwatch and open it yourself once to allow it in the firewall", 20)

        if instance_controller:
            def handle_activate(_msg):
                window.showNormal()
                window.raise_()
                window.activateWindow()
                bring_window_to_front(window, momentary_topmost=True)

            instance_controller.activated.connect(handle_activate)

        sys.exit(app.exec())
    except Exception:
        # Log crash to file next to the executable for debugging
        crash_log = os.path.join(os.path.dirname(sys.executable), "crash_log.txt")
        with open(crash_log, "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        raise


if __name__ == "__main__":
    main()
