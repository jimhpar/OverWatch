import sys
import os
import time
import json
import base64
import asyncio
import socket
import threading
import ipaddress
import numpy as np
import cv2
import mss
import websockets
if sys.platform == "win32":
    import winreg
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

    def ensure_uac_remote_visibility():
        """Configure Windows to show UAC prompts on interactive desktop so they can be viewed & controlled remotely."""
        try:
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
                0,
                winreg.KEY_READ
            )
            val, _ = winreg.QueryValueEx(key, "PromptOnSecureDesktop")
            winreg.CloseKey(key)
            if val != 0:
                try:
                    wkey = winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
                        0,
                        winreg.KEY_SET_VALUE
                    )
                    winreg.SetValueEx(wkey, "PromptOnSecureDesktop", 0, winreg.REG_DWORD, 0)
                    winreg.CloseKey(wkey)
                    print("[UAC] Successfully set PromptOnSecureDesktop = 0 for remote visibility.")
                except PermissionError:
                    if "--no-elevate" in sys.argv:
                        return  # Started by Windows, or permission was already declined: never ask
                    # Request one-time elevation via reg.exe so UAC prompt renders on interactive desktop
                    ret = ctypes.windll.shell32.ShellExecuteW(
                        None,
                        "runas",
                        "reg.exe",
                        r'add "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" /v PromptOnSecureDesktop /t REG_DWORD /d 0 /f',
                        None,
                        0
                    )
                    if ret > 32:
                        print("[UAC] Requested elevated PromptOnSecureDesktop = 0 update.")
        except Exception:
            pass

    ensure_uac_remote_visibility()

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
        """Captures active Windows cursor bitmap/type (text I-Beam, resize, busy, Photoshop, CAD).
        Uses strict GDI cleanup to prevent resource leaks."""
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

            # 1. Match known standard system cursor shape (I-Beam, resize, busy, wait, etc.)
            if cursor_handle in SYSTEM_CURSOR_HANDLES:
                return cursor_handle_id, 0, 0, None, SYSTEM_CURSOR_HANDLES[cursor_handle], cx, cy

            # 2. Custom application cursor (e.g. Photoshop brush, CAD pointer)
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

            # If alpha channel is all zeros (monochrome / standard inverted cursor), create alpha from RGB presence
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
else:
    winreg = None
    def capture_active_cursor(cursor_size=32):
        return None, 0, 0, None, None, None, None

from PyQt6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QMessageBox,
                             QWidget, QDialog, QVBoxLayout,
                             QHBoxLayout, QLabel, QPushButton, QFrame,
                             QComboBox, QFileDialog, QSizePolicy, QProgressBar,
                             QScrollArea, QLineEdit)
from PyQt6.QtGui import QIcon, QPixmap, QImage, QPainter, QColor, QCursor, QPen


def draw_cursor_highlight(pixmap, cursor_info, radius=15):
    """Draw a semi-transparent yellow circle at the remote sharer's cursor position."""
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
from PyQt6.QtCore import QObject, pyqtSignal, QTimer, Qt, QEvent, QSize, QPoint, QRect, QRectF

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
from protocol import Protocol, PacketType, screen_point
from updater import (
    start_silent_daily_update_check,
    manual_check_for_updates,
    show_license_dialog,
    get_update_bridge,
    prompt_and_install_update
)
from single_instance import SingleInstanceController, bring_window_to_front
from glass_ui import (ElidedLabel, blurred_background, icon, logo_pixmap, make_button, paint_outline,
                      resource_path, restyle, rounded, set_taskbar_identity, toast)

# Optional pynput for remote input execution
try:
    from pynput.mouse import Button, Controller as MouseController
    from pynput.keyboard import Key, Controller as KeyboardController
    PYNPUT_AVAILABLE = True
except ImportError:
    PYNPUT_AVAILABLE = False


class RemoteInputHandler:
    """Executes remote mouse and keyboard events sent from Master Manager."""
    def __init__(self):
        if PYNPUT_AVAILABLE:
            self.mouse = MouseController()
            self.keyboard = KeyboardController()
        else:
            self.mouse = None
            self.keyboard = None
        self.pressed_keys = set()
        self.pressed_buttons = set()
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

    def handle_event(self, event_type, params):
        if not PYNPUT_AVAILABLE or not self.mouse or not self.keyboard:
            return

        hdesk = None
        if sys.platform == "win32":
            try:
                hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
                if hdesk:
                    user32.SetThreadDesktop(hdesk)
            except Exception:
                pass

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
            print(f"[InputHandler Error] {e}")
        finally:
            if hdesk and sys.platform == "win32":
                try:
                    user32.CloseDesktop(hdesk)
                except Exception:
                    pass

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


class ScreenCapturer:
    """High performance screen capture & compression using MSS and OpenCV."""
    def __init__(self):
        self.sct = mss.mss()
        self.monitor = self.sct.monitors[1] if len(self.sct.monitors) > 1 else self.sct.monitors[0]
        self.prev_frame_gray = None
        self.quality_preset = Config.DEFAULT_QUALITY_PRESET
        self.jpeg_quality = Config.QUALITY_PRESETS[self.quality_preset]["jpeg_quality"]
        self.scale = Config.QUALITY_PRESETS[self.quality_preset]["scale"]
        self.last_cursor_id = None
        self.last_cursor_type = None
        self._frame_count = 0

    def set_preset(self, preset_name):
        if preset_name in Config.QUALITY_PRESETS:
            self.quality_preset = preset_name
            self.jpeg_quality = Config.QUALITY_PRESETS[preset_name]["jpeg_quality"]
            self.scale = Config.QUALITY_PRESETS[preset_name]["scale"]

    def capture_and_compress(self):
        # Periodically refresh monitor rect in case resolution or display topology changed
        self._frame_count += 1
        if self._frame_count % 100 == 0 and len(self.sct.monitors) > 1:
            self.monitor = self.sct.monitors[1]

        # Windows desktop switch tracking (handles UAC prompts & desktop transitions)
        if sys.platform == "win32":
            try:
                hdesk = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100 | 0x0001 | 0x0040)
                if hdesk:
                    ctypes.windll.user32.SetThreadDesktop(hdesk)
                    ctypes.windll.user32.CloseDesktop(hdesk)
            except Exception:
                pass

        # Capture raw frame with fallback handling on desktop switch
        try:
            sct_img = self.sct.grab(self.monitor)
            frame_bgra = np.array(sct_img)
            frame_bgr = cv2.cvtColor(frame_bgra, cv2.COLOR_BGRA2BGR)
        except Exception:
            try:
                # Re-initialize MSS in case desktop switch invalidated display DC
                self.sct = mss.mss()
                self.monitor = self.sct.monitors[1] if len(self.sct.monitors) > 1 else self.sct.monitors[0]
                sct_img = self.sct.grab(self.monitor)
                frame_bgra = np.array(sct_img)
                frame_bgr = cv2.cvtColor(frame_bgra, cv2.COLOR_BGRA2BGR)
            except Exception:
                return None, 1920, 1080, False, None

        h, w = frame_bgr.shape[:2]

        # Calculate static screen delta
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        is_static = False
        if self.prev_frame_gray is not None:
            # Resize for fast delta calculation
            small_curr = cv2.resize(gray, (160, 90))
            small_prev = cv2.resize(self.prev_frame_gray, (160, 90))
            delta = np.mean(cv2.absdiff(small_curr, small_prev))
            if delta < Config.STATIC_DELTA_THRESHOLD:
                is_static = True

        self.prev_frame_gray = gray

        # Optional Downscaling for bandwidth efficiency
        if self.scale != 1.0:
            target_w = int(w * self.scale)
            target_h = int(h * self.scale)
            frame_to_encode = cv2.resize(frame_bgr, (target_w, target_h), interpolation=cv2.INTER_AREA)
        else:
            frame_to_encode = frame_bgr
            target_w, target_h = w, h

        # JPEG Encoding
        encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]
        success, encoded_img = cv2.imencode('.jpg', frame_to_encode, encode_param)
        if not success:
            return None, w, h, False, None

        # Capture active cursor state (text I-Beam, resize, busy/wait, Photoshop, CAD) + normalized position
        cursor_data = None
        cid, hx, hy, b64_png, ctype, cx, cy = capture_active_cursor()
        if cx is None or cy is None:
            try:
                pos = mouse.Controller().position
                cx, cy = int(pos[0]), int(pos[1])
            except Exception:
                cx, cy = None, None

        if cid or (cx is not None and cy is not None):
            cursor_data = {"id": cid or "arrow", "hx": hx, "hy": hy}
            if cx is not None and cy is not None:
                mon_left = self.monitor.get("left", 0)
                mon_top = self.monitor.get("top", 0)
                mon_w = max(1, self.monitor.get("width", w))
                mon_h = max(1, self.monitor.get("height", h))
                nx = max(0.0, min(1.0, (cx - mon_left) / mon_w))
                ny = max(0.0, min(1.0, (cy - mon_top) / mon_h))
                cursor_data["x"] = round(nx, 4)
                cursor_data["y"] = round(ny, 4)
                prev_pos = getattr(self, "_last_cursor_pos", None)
                if prev_pos != (cursor_data["x"], cursor_data["y"]):
                    is_static = False
                    self._last_cursor_pos = (cursor_data["x"], cursor_data["y"])
            if ctype:
                cursor_data["type"] = ctype
            if cid and (cid != self.last_cursor_id or ctype != self.last_cursor_type):
                self.last_cursor_id = cid
                self.last_cursor_type = ctype
                if b64_png:
                    cursor_data["png"] = b64_png

        return encoded_img.tobytes(), w, h, is_static, cursor_data


class ClientWorker(QObject):
    status_changed = pyqtSignal(str, str) # status_type ('connected', 'disconnected', 'error'), message
    auth_refused = pyqtSignal()
    alert_received = pyqtSignal(object)
    quality_updated = pyqtSignal(str, int)
    share_started = pyqtSignal(str, str, str, bool) # session_id, source_id, source_name, allow_remote
    share_frame_received = pyqtSignal(str, bytes, dict) # session_id, frame_bytes, metadata
    share_stopped = pyqtSignal(str) # session_id
    client_list_updated = pyqtSignal(list) # clients list
    peer_prompt_received = pyqtSignal(str, str, str, str, str) # req_id, req_id_str, req_name, target_id, mode
    peer_request_declined = pyqtSignal(str, str) # target_name, reason
    peer_request_resolved = pyqtSignal(str) # req_id
    share_status_changed = pyqtSignal(bool, list) # is_sharing, shared_with_names

    def __init__(self, server_ip, server_port, client_name, passcode):
        super().__init__()
        self.server_ip = server_ip
        self.server_port = server_port
        self.client_name = client_name
        self.passcode = passcode
        self.running = True
        self.target_fps = Config.DEFAULT_TARGET_FPS
        self.capturer = ScreenCapturer()
        self.input_handler = RemoteInputHandler()
        self.hostname = socket.gethostname()
        self.local_ip = Config.get_local_ip()
        self.loop = None
        self.ws = None

    def stop(self):
        self.running = False
        # Nothing more to say: a late message must not overwrite the next connection's status
        self.blockSignals(True)

    def leave(self):
        """Tell the admin that a person closed Overwatch, so it does not look like a network fault."""
        if self.loop and self.ws:
            try:
                asyncio.run_coroutine_threadsafe(self.ws.send(Protocol.create_client_exit()), self.loop).result(0.5)
            except Exception:
                pass
        self.stop()

    def run(self):
        asyncio.run(self._main_loop())

    async def _main_loop(self):
        self.loop = asyncio.get_running_loop()
        uri = f"ws://{self.server_ip}:{self.server_port}"
        
        while self.running:
            try:
                self.status_changed.emit("connecting", "")
                async with websockets.connect(
                    uri,
                    max_size=10_000_000,
                    compression=None,
                    ping_interval=20,
                    ping_timeout=20,
                ) as ws:
                    if not self.running:
                        return
                    self.ws = ws
                    # 1. Handshake Auth
                    auth_pkt = Protocol.create_auth_request(
                        client_name=self.client_name,
                        hostname=self.hostname,
                        ip_address=self.local_ip,
                        passcode=self.passcode
                    )
                    await ws.send(auth_pkt)

                    resp_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    resp = Protocol.parse(resp_raw)
                    if not resp or not resp.get("success"):
                        if resp:
                            self.ws = None
                            self.status_changed.emit("refused", "The office code is missing or wrong. Ask your manager for it.")
                            self.auth_refused.emit()
                        else:
                            self.status_changed.emit("disconnected", self._unreachable())
                        await asyncio.sleep(5)
                        continue

                    self.status_changed.emit("connected", "")

                    # 2. Parallel tasks: Sending frame stream & Listening for remote commands
                    send_task = asyncio.create_task(self._send_stream(ws))
                    recv_task = asyncio.create_task(self._listen_commands(ws))

                    done, pending = await asyncio.wait(
                        [send_task, recv_task],
                        return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in pending:
                        task.cancel()

            except (websockets.exceptions.ConnectionClosed, OSError, asyncio.TimeoutError) as e:
                self.ws = None
                self.input_handler.release_all_keys()
                print(f"[Connection] {e}")
                self.status_changed.emit("disconnected", self._unreachable())
                await asyncio.sleep(3)
            except Exception as e:
                self.ws = None
                self.input_handler.release_all_keys()
                print(f"[Connection Error] {e}")
                self.status_changed.emit("disconnected", self._unreachable())
                await asyncio.sleep(3)

    def _unreachable(self):
        return (f"Cannot reach the admin PC at {self.server_ip}. "
                "Overwatch keeps trying by itself.")

    async def _send_stream(self, ws):
        last_time = time.time()
        fps_counter = 0
        current_fps = 10.0

        while self.running:
            start_t = time.time()

            frame_bytes, orig_w, orig_h, is_static, cursor_data = self.capturer.capture_and_compress()
            if frame_bytes:
                pkt = Protocol.create_frame_packet(
                    client_id=f"{self.hostname}_{self.local_ip}",
                    frame_bytes=frame_bytes,
                    fps=current_fps,
                    width=orig_w,
                    height=orig_h,
                    is_static=is_static,
                    cursor_data=cursor_data
                )
                try:
                    await asyncio.wait_for(ws.send(pkt), timeout=0.8)
                except asyncio.TimeoutError:
                    # Skip frame on network congestion so stream stays real-time without buffering lag
                    pass

            fps_counter += 1
            now = time.time()
            if now - last_time >= 1.0:
                current_fps = fps_counter / (now - last_time)
                fps_counter = 0
                last_time = now

            # Adaptive throttling based on screen static state
            effective_target_fps = Config.MIN_STATIC_FPS if is_static else self.target_fps
            delay = max(0.001, (1.0 / effective_target_fps) - (time.time() - start_t))
            await asyncio.sleep(delay)

    async def _listen_commands(self, ws):
        async for message in ws:
            pkt = Protocol.parse(message)
            if not pkt:
                continue

            pkt_type = pkt.get("type")
            if pkt_type == PacketType.REMOTE_INPUT:
                event_type = pkt.get("event_type")
                params = pkt.get("params", {})
                self.input_handler.screen = self.capturer.monitor
                self.input_handler.handle_event(event_type, params)

            elif pkt_type == PacketType.QUALITY_UPDATE:
                preset = pkt.get("preset")
                target_fps = pkt.get("target_fps")
                if preset:
                    self.capturer.set_preset(preset)
                if target_fps:
                    self.target_fps = max(1, min(120, int(target_fps)))
                self.quality_updated.emit(self.capturer.quality_preset, self.target_fps)

            elif pkt_type == PacketType.ALERT:
                self.alert_received.emit(pkt.get("image_b64"))

            elif pkt_type == PacketType.CLIENT_LIST_UPDATE:
                clients = pkt.get("clients", [])
                self.client_list_updated.emit(clients)

            elif pkt_type == PacketType.PEER_PROMPT_REQ:
                req_id = pkt.get("request_id")
                req_id_str = pkt.get("requester_id")
                req_name = pkt.get("requester_name", "A colleague")
                target_id = pkt.get("target_id")
                mode = pkt.get("mode", "view")
                self.peer_prompt_received.emit(req_id, req_id_str, req_name, target_id, mode)

            elif pkt_type == PacketType.PEER_REQUEST_DECLINED:
                target_name = pkt.get("target_name", "Target PC")
                reason = pkt.get("reason", "Request was declined.")
                self.peer_request_declined.emit(target_name, reason)

            elif pkt_type == PacketType.PEER_REQUEST_RESOLVED:
                req_id = pkt.get("request_id")
                self.peer_request_resolved.emit(req_id)

            elif pkt_type == PacketType.SHARE_STREAM_START:
                session_id = pkt.get("session_id")
                source_id = pkt.get("source_id")
                source_name = pkt.get("source_name", "Shared Screen")
                allow_remote = pkt.get("allow_remote_control", False)
                self.share_started.emit(session_id, source_id, source_name, allow_remote)

            elif pkt_type == PacketType.SHARE_STREAM_FRAME:
                session_id = pkt.get("session_id")
                b64_frame = pkt.get("frame")
                if b64_frame:
                    frame_bytes = base64.b64decode(b64_frame)
                    metadata = {
                        "fps": pkt.get("fps", 0),
                        "width": pkt.get("width", 1920),
                        "height": pkt.get("height", 1080),
                        "is_static": pkt.get("is_static", False),
                        "cursor": pkt.get("cursor")
                    }
                    self.share_frame_received.emit(session_id, frame_bytes, metadata)

            elif pkt_type == PacketType.SHARE_STREAM_STOP:
                session_id = pkt.get("session_id")
                self.share_stopped.emit(session_id)

            elif pkt_type == PacketType.SHARE_STATUS_UPDATE:
                is_sharing = pkt.get("is_sharing", False)
                shared_with = pkt.get("shared_with", [])
                self.share_status_changed.emit(is_sharing, shared_with)

    def send_share_input(self, session_id, source_id, event_type, params):
        if self.loop and self.ws:
            pkt = Protocol.create_share_input(session_id, source_id, event_type, params)
            asyncio.run_coroutine_threadsafe(self.ws.send(pkt), self.loop)

    def send_stop_sharing(self):
        if self.loop and self.ws:
            pkt = Protocol.create_client_stop_share_request(f"{self.hostname}_{self.local_ip}")
            asyncio.run_coroutine_threadsafe(self.ws.send(pkt), self.loop)

    def send_peer_share_request(self, target_id, action_type="access_screen", allow_control=False):
        if self.loop and self.ws:
            pkt = Protocol.create_peer_share_request(
                requester_id=f"{self.hostname}_{self.local_ip}",
                requester_name=self.client_name,
                target_id=target_id,
                action_type=action_type,
                allow_control=allow_control
            )
            asyncio.run_coroutine_threadsafe(self.ws.send(pkt), self.loop)

    def send_peer_prompt_response(self, request_id, requester_id, target_id, accepted, action_type="access_screen", allow_control=False):
        if self.loop and self.ws:
            pkt = Protocol.create_peer_prompt_response(
                request_id=request_id,
                requester_id=requester_id,
                target_id=target_id,
                accepted=accepted,
                action_type=action_type,
                allow_control=allow_control
            )
            asyncio.run_coroutine_threadsafe(self.ws.send(pkt), self.loop)


class SharedStreamViewer(QDialog):
    def __init__(self, session_id, source_id, source_name, allow_remote_control, worker, parent=None):
        super().__init__(parent)
        self.session_id = session_id
        self.source_id = source_id
        self.source_name = source_name
        self.allow_remote_control = allow_remote_control
        self.worker = worker
        self.remote_control_enabled = False
        self.last_frame_size = (1920, 1080)
        self.last_frame_bytes = None
        self.last_metadata = {}
        self.normal_geometry = None
        self.cursor_cache = {}
        self.current_remote_cursor = None
        self._render_scheduled = False

        self.setWindowTitle(f"Shared Screen - {self.source_name} (Overwatch)")

        # Default responsive scale (1280x720 or 85% available screen)
        screen = QApplication.primaryScreen()
        if screen:
            screen_geo = screen.availableGeometry()
            def_w = min(1280, int(screen_geo.width() * 0.85))
            def_h = min(720, int(screen_geo.height() * 0.85))
            self.resize(def_w, def_h)
        else:
            self.resize(1280, 720)

        self.setObjectName("StreamWindow")
        self.setWindowFlags(Qt.WindowType.Window)

        bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(bundle_dir, "app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        set_taskbar_identity(self)

        self.init_ui()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Stream Viewport
        self.viewport = QLabel(self)
        self.viewport.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.viewport.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.viewport.setMinimumSize(320, 180)
        self.viewport.setText("Waiting for the first picture...")
        self.viewport.setObjectName("StreamViewport")
        self.viewport.setMouseTracking(True)
        self.viewport.installEventFilter(self)
        main_layout.addWidget(self.viewport, stretch=1)

        # Toolbar
        self.action_bar = QFrame(self)
        self.action_bar.setObjectName("FloatingActionBar")
        bar_layout = QHBoxLayout(self.action_bar)
        bar_layout.setContentsMargins(18, 10, 18, 10)
        bar_layout.setSpacing(10)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title_lbl = ElidedLabel(self.source_name, self.action_bar)
        self.title_lbl.setObjectName("PanelTitle")
        self.title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        titles.addWidget(self.title_lbl)
        self.stats_lbl = QLabel("Waiting for the first picture", self.action_bar)
        self.stats_lbl.setObjectName("SmallText")
        titles.addWidget(self.stats_lbl)
        bar_layout.addLayout(titles, 1)

        if self.allow_remote_control:
            self.rc_btn = make_button("Control", "control", parent=self.action_bar)
            self.rc_btn.setCheckable(True)
            self.rc_btn.setMinimumWidth(136)  # Room for "Stop control"
            self.rc_btn.clicked.connect(self.toggle_remote_control)
        else:
            self.rc_btn = QLabel("View only", self.action_bar)
            self.rc_btn.setObjectName("SoftText")
        bar_layout.addWidget(self.rc_btn)

        self.shot_btn = make_button(icon_name="camera", kind="RoundButton", tooltip="Save a screenshot", parent=self.action_bar)
        self.shot_btn.clicked.connect(self.take_screenshot)
        bar_layout.addWidget(self.shot_btn)

        self.fs_btn = make_button("Full screen", "expand", parent=self.action_bar)
        self.fs_btn.setCheckable(True)
        self.fs_btn.clicked.connect(self.toggle_fullscreen)
        bar_layout.addWidget(self.fs_btn)

        self.close_btn = make_button(icon_name="close", kind="RoundButton", tooltip="Close", parent=self.action_bar)
        self.close_btn.clicked.connect(self.close)
        bar_layout.addWidget(self.close_btn)
        for btn in self.action_bar.findChildren(QPushButton):
            # Keys belong to the other PC while controlling it
            btn.setAutoDefault(False)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        main_layout.addWidget(self.action_bar)

    def _flush_render(self):
        self._render_scheduled = False
        self.render_frame()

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
                    Qt.TransformationMode.FastTransformation
                )
                if not self.remote_control_enabled:
                    draw_cursor_highlight(scaled, getattr(self, "last_metadata", {}).get("cursor"), radius=15)
                self.viewport.setPixmap(scaled)

    def update_frame(self, image_bytes, metadata):
        try:
            self.last_frame_bytes = image_bytes
            self.last_metadata = metadata
            self.last_frame_size = (metadata.get("width", 1920), metadata.get("height", 1080))
            if not self._render_scheduled:
                self._render_scheduled = True
                QTimer.singleShot(0, self._flush_render)

            fps = metadata.get("fps", 0)
            self.stats_lbl.setText(f"{fps:.0f} FPS · {self.last_frame_size[0]}x{self.last_frame_size[1]}")

            # Update cursor for Photoshop / design tools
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
            print(f"[SharedStreamViewer update_frame error] {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render_frame()

    def toggle_remote_control(self, checked):
        if not self.allow_remote_control:
            return
        self.remote_control_enabled = checked
        if checked:
            self.rc_btn.setText("Stop control")
            self.rc_btn.setIcon(icon("control", "#1C1A19"))
            restyle(self.rc_btn, on="true")
            self.viewport.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.viewport.setFocus()
            if self.current_remote_cursor:
                self.viewport.setCursor(self.current_remote_cursor)
        else:
            self.rc_btn.setText("Control")
            self.rc_btn.setIcon(icon("control"))
            restyle(self.rc_btn, on="false")
            self.viewport.setCursor(Qt.CursorShape.ArrowCursor)
            self.viewport.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.render_frame()

    def take_screenshot(self):
        if not self.viewport.pixmap():
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Screenshot", f"SharedScreenshot_{self.source_name}.png", "Images (*.png *.jpg)"
        )
        if file_path:
            self.viewport.pixmap().save(file_path)
            toast(self, f"Saved as {os.path.basename(file_path)}")

    def toggle_fullscreen(self, checked):
        if checked:
            self.normal_geometry = self.geometry()
            self.showFullScreen()
            self.fs_btn.setText("Exit full screen")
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
                self.worker.send_share_input(self.session_id, self.source_id, "mouse_scroll", {
                    "x": norm_x,
                    "y": norm_y,
                    "screen_w": self.last_frame_size[0],
                    "screen_h": self.last_frame_size[1],
                    "dx": dx,
                    "dy": dy
                })

    def _dispatch_mouse_event(self, event):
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

            self.worker.send_share_input(self.session_id, self.source_id, event_name, {
                "x": norm_x,
                "y": norm_y,
                "screen_w": self.last_frame_size[0],
                "screen_h": self.last_frame_size[1],
                "button": button_str,
                "pressed": (event.type() != QEvent.Type.MouseButtonRelease)
            })

    def _dispatch_key_event(self, event):
        qt_key = event.key()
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
            Qt.Key.Key_Delete: "delete"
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
        self.worker.send_share_input(self.session_id, self.source_id, event_name, {"key": key_str})


class GlassCard(QWidget):
    """Rounded frosted card for windows without a frame."""
    MARGIN = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self._room = blurred_background()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        shape = rounded(self.rect(), 20)
        painter.save()
        painter.setClipPath(shape)
        size = self._room.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        painter.drawPixmap(QRect(QPoint((self.width() - size.width()) // 2, 0), size), self._room)
        painter.restore()
        painter.fillPath(shape, QColor(40, 35, 32, 200))
        paint_outline(painter, self.rect(), 20, QColor(255, 255, 255, 90))


class RequestPromptDialog(QDialog):
    """Asks the employee whether a colleague may open this screen, or show theirs."""
    accepted_signal = pyqtSignal(str, str, str, str, bool) # req_id, requester_id, target_id, action_type, allow_control
    declined_signal = pyqtSignal(str, str, str, str)

    def __init__(self, request_id, requester_id, requester_name, target_id, action_type="access_screen", parent=None):
        super().__init__(parent)
        self.request_id = request_id
        self.requester_id = requester_id
        self.requester_name = requester_name
        self.target_id = target_id
        self.action_type = action_type
        self.countdown = 30
        self.answered = False

        self.setWindowTitle("Overwatch - Screen request")
        self.setFixedWidth(460)
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # A see-through window: the card paints the background
        self.setStyleSheet("QDialog { background: transparent; }")
        self.init_ui()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(1000)

    def init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(GlassCard.MARGIN, GlassCard.MARGIN, GlassCard.MARGIN, GlassCard.MARGIN)
        card = GlassCard(self)
        root_layout.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 20, 24, 22)
        layout.setSpacing(10)

        if self.action_type == "share_my_screen":
            title = f"{self.requester_name} wants to show you their screen"
            body = "It opens in its own window."
            choices = [("View screen", False)]
        else:
            title = f"{self.requester_name} wants to open your screen"
            body = "View only: they can only watch.\nView and control: they can also use your mouse and keyboard."
            choices = [("View only", False), ("View and control", True)]

        title_lbl = QLabel(title, card)
        title_lbl.setObjectName("SectionTitle")
        body_lbl = QLabel(body, card)
        body_lbl.setObjectName("SoftText")
        for label in (title_lbl, body_lbl):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)

        self.time_lbl = QLabel(card)
        self.time_lbl.setObjectName("SmallText")
        layout.addWidget(self.time_lbl)
        self.waiting = 0
        self._show_time()
        layout.addSpacing(6)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        decline_btn = make_button("Decline", kind="DangerButton", parent=card)
        decline_btn.clicked.connect(self.on_decline)
        buttons.addWidget(decline_btn)
        buttons.addStretch()
        for text, allow_control in choices:
            # Giving control is the bigger step, so it is not the highlighted choice
            btn = make_button(text, kind="GlassButton" if allow_control else "GlassButtonPrimary", parent=card)
            btn.clicked.connect(lambda checked, c=allow_control: self.on_accept(c))
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        for btn in self.findChildren(QPushButton):
            # Enter must not accept a request that pops up while someone is typing
            btn.setAutoDefault(False)

    def _show_time(self):
        text = f"Declines by itself in {self.countdown} seconds"
        if self.waiting:
            text += f"  ·  {self.waiting} more waiting"
        self.time_lbl.setText(text)

    def set_waiting(self, count):
        self.waiting = count
        self._show_time()

    def _on_tick(self):
        self.countdown -= 1
        if self.countdown <= 0:
            self.on_decline()
        else:
            self._show_time()

    def on_accept(self, allow_control=False):
        if not self.answered:
            self.answered = True
            self.timer.stop()
            self.accepted_signal.emit(self.request_id, self.requester_id, self.target_id, self.action_type, allow_control)
        self.accept()

    def on_decline(self):
        self.reject()

    def reject(self):
        """Decline button, Esc, time-out or closing the window: the other side always gets an answer."""
        if not self.answered:
            self.answered = True
            self.timer.stop()
            self.declined_signal.emit(self.request_id, self.requester_id, self.target_id, self.action_type)
        super().reject()

    def dismiss(self):
        """Close without answering, because the request no longer exists."""
        self.answered = True
        self.timer.stop()
        super().reject()


class AttentionAlertModal(QDialog):
    """
    Full Attention Alert popup window.
    Displays Attention.jpg with the exact same dimensions as the image
    (proportionally fitted if client's screen is smaller).
    Pops up to the foreground so the user sees it immediately.
    """
    def __init__(self, image_b64=None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("background-color: transparent;")

        # Load Attention.jpg
        pixmap = self._load_attention_pixmap(image_b64)
        if not pixmap or pixmap.isNull():
            pixmap = QPixmap(600, 600)
            pixmap.fill(QColor("#EF4444"))
            painter = QPainter(pixmap)
            painter.setPen(QColor("#FFFFFF"))
            font = painter.font()
            font.setPointSize(24)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "⚠️ ATTENTION REQUIRED ⚠️")
            painter.end()

        orig_w = pixmap.width()
        orig_h = pixmap.height()

        # Exact image dimensions, proportionally scaled down if screen is smaller than image
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            max_w = int(avail.width() * 0.92)
            max_h = int(avail.height() * 0.92)
            if orig_w > max_w or orig_h > max_h:
                scale = min(max_w / orig_w, max_h / orig_h)
                target_w = max(100, int(orig_w * scale))
                target_h = max(100, int(orig_h * scale))
            else:
                target_w, target_h = orig_w, orig_h
        else:
            target_w, target_h = min(orig_w, 1200), min(orig_h, 1200)

        self.setFixedSize(target_w, target_h)

        # Center on screen
        if screen:
            geo = screen.geometry()
            x = geo.x() + (geo.width() - target_w) // 2
            y = geo.y() + (geo.height() - target_h) // 2
            self.move(x, y)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        container = QFrame(self)
        container.setObjectName("AttentionCard")
        container.setStyleSheet("""
            QFrame#AttentionCard {
                background-color: #0F172A;
                border: 2px solid #00F3FF;
                border-radius: 12px;
            }
        """)
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(0)

        img_lbl = QLabel(container)
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scaled_pixmap = pixmap.scaled(
            target_w, target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )
        img_lbl.setPixmap(scaled_pixmap)
        c_layout.addWidget(img_lbl)

        # Floating Close Button
        close_btn = QPushButton("✕", container)
        close_btn.setFixedSize(36, 36)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(15, 23, 42, 0.85);
                color: #FFFFFF;
                border: 2px solid #EF4444;
                border-radius: 18px;
                font-weight: bold;
                font-size: 16px;
            }
            QPushButton:hover {
                background-color: #EF4444;
                color: #FFFFFF;
            }
        """)
        close_btn.move(target_w - 48, 12)
        close_btn.clicked.connect(self.close)

        layout.addWidget(container)

    def _load_attention_pixmap(self, image_b64):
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
                pm = QPixmap(p)
                if not pm.isNull():
                    return pm

        if image_b64:
            try:
                raw_bytes = base64.b64decode(image_b64)
                img = QImage()
                if img.loadFromData(raw_bytes):
                    return QPixmap.fromImage(img)
            except Exception:
                pass
        return None

    def mousePressEvent(self, event):
        self.close()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.close()
        else:
            super().keyPressEvent(event)


FlashAlertWindow = AttentionAlertModal


STATUS_COLORS = {"connected": "#34D399", "connecting": "#FBBF24"}


def status_color(status_type):
    return STATUS_COLORS.get(status_type, "#F87171")


def create_tray_icon(status_type):
    """The logo with a green, orange or red dot in the corner."""
    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        logo = logo_pixmap(size)
        if not logo.isNull():
            painter.drawPixmap(QRect(0, 0, size, size), logo)
        dot = size * 0.5
        painter.setBrush(QColor(status_color(status_type)))
        painter.setPen(QPen(QColor("#1C1A19"), max(1.0, size / 16)))
        painter.drawEllipse(QRectF(size - dot - 0.5, size - dot - 0.5, dot, dot))
        painter.end()
        result.addPixmap(pixmap)
    return result


class AdminFinder(QObject):
    """Looks for the admin PC on this office network.

    It tries the Overwatch port on every address next to this PC. The admin PC already
    accepts that port, so no new firewall rule is needed. Nothing secret is sent.
    """
    finished = pyqtSignal(list)  # addresses

    def __init__(self, port, local_ip=None, parent=None):
        super().__init__(parent)
        self.port = port
        self.local_ip = local_ip or Config.get_local_ip()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            found = asyncio.run(self._search())
        except Exception as e:
            print(f"[Find Admin Error] {e}")
            found = []
        try:
            self.finished.emit(found)
        except RuntimeError:
            pass  # The window was closed meanwhile

    async def _search(self):
        network = ipaddress.ip_network(f"{self.local_ip}/24", strict=False)
        limit = asyncio.Semaphore(64)

        async def check(address):
            async with limit:
                try:
                    _, writer = await asyncio.wait_for(asyncio.open_connection(address, self.port), 0.8)
                    writer.close()
                    # Something listens there. Overwatch also answers as a WebSocket server.
                    async with websockets.connect(f"ws://{address}:{self.port}", open_timeout=2, close_timeout=1):
                        return address
                except Exception:
                    return None

        results = await asyncio.gather(*(check(str(ip)) for ip in network.hosts()))
        return [address for address in results if address]


class ClientSettingsDialog(QDialog):
    """Name, admin PC address and office code in one place."""

    def __init__(self, name, server_ip, office_code, port, first_time=False, note="", search=False, parent=None):
        super().__init__(parent)
        self.port = port
        self.finder = None
        self.setWindowTitle("Overwatch")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setFixedWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(6)
        title = QLabel("Set up this PC" if first_time else "Settings", self)
        title.setObjectName("DialogTitle")
        layout.addWidget(title)

        def add_field(label_text, edit, extra=None):
            layout.addSpacing(8)
            label = QLabel(label_text, self)
            label.setBuddy(edit)
            layout.addWidget(label)
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(edit, 1)
            if extra:
                row.addWidget(extra)
            layout.addLayout(row)

        self.name_edit = QLineEdit(name, self)
        self.name_edit.setMaxLength(60)
        add_field("Your name or this PC's name", self.name_edit)

        self.ip_edit = QLineEdit(server_ip, self)
        self.ip_edit.setPlaceholderText("For example 192.168.0.10")
        self.find_btn = make_button("Find", tooltip="Look for the admin PC on this network", parent=self)
        self.find_btn.clicked.connect(self.find_admin)
        add_field("Admin PC address", self.ip_edit, self.find_btn)

        self.found_label = QLabel(self)
        self.found_label.setObjectName("SmallText")
        self.found_label.setWordWrap(True)
        self.found_label.hide()
        layout.addWidget(self.found_label)
        self.found_row = QHBoxLayout()
        self.found_row.setSpacing(8)
        layout.addLayout(self.found_row)

        self.code_edit = QLineEdit(office_code, self)
        self.code_edit.setMaxLength(40)
        self.code_edit.setPlaceholderText("Leave empty if your office has none")
        add_field("Office code", self.code_edit)

        self.error_label = QLabel(note, self)
        self.error_label.setObjectName("ErrorText")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(bool(note))
        layout.addWidget(self.error_label)

        layout.addSpacing(14)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch()
        cancel_btn = make_button("Later" if first_time else "Cancel", parent=self)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        save_btn = make_button("Save and connect", kind="GlassButtonPrimary", parent=self)
        save_btn.clicked.connect(self.save)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(btn is save_btn)
        save_btn.setDefault(True)

        if note:
            self.code_edit.setFocus()
        if search:
            self.find_admin()

    def find_admin(self):
        self.find_btn.setEnabled(False)
        self.show_found("Looking for the admin PC...")
        self.finder = AdminFinder(self.port, parent=self)
        self.finder.finished.connect(self.on_found)
        self.finder.start()

    def show_found(self, text, addresses=()):
        self.found_label.setText(text)
        self.found_label.show()
        while self.found_row.count():
            widget = self.found_row.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        for address in addresses:
            btn = make_button(address, parent=self)
            btn.setAutoDefault(False)
            btn.clicked.connect(lambda checked, a=address: self.ip_edit.setText(a))
            self.found_row.addWidget(btn)
        self.found_row.addStretch()

    def on_found(self, addresses):
        self.find_btn.setEnabled(True)
        if not addresses:
            self.show_found("No admin PC found. Check that Overwatch is open on it, or type its address. "
                            "The address is shown at the top of the admin dashboard.")
        elif len(addresses) == 1:
            if not self.ip_edit.text().strip():
                self.ip_edit.setText(addresses[0])
            if self.ip_edit.text().strip() == addresses[0]:
                self.show_found(f"Found the admin PC at {addresses[0]}.")
            else:
                self.show_found("Found an admin PC at another address. Press it to use it:", addresses)
        else:
            self.show_found("Found more than one. Press the one your manager uses:", addresses[:3])

    def save(self):
        error = ""
        address = self.ip_edit.text().strip()
        if not self.name_edit.text().strip():
            error = "Enter a name for this PC."
        elif not address or any(c.isspace() or c in "/:@?#" for c in address):
            error = "Enter the address of the admin PC, for example 192.168.0.10."
        self.error_label.setText(error)
        self.error_label.setVisible(bool(error))
        if not error:
            self.accept()

    def values(self):
        return self.name_edit.text().strip(), self.ip_edit.text().strip(), self.code_edit.text().strip()


class ClientMessengerPanel(QWidget):
    """Small panel above the tray: connection, sharing and the other PCs."""

    def __init__(self, client_app):
        super().__init__()
        self.client_app = client_app
        self.connected = False
        self._drag_pos = None
        self._has_custom_pos = False
        self.setWindowTitle("Overwatch")
        self.setWindowFlags(
            Qt.WindowType.Tool | 
            Qt.WindowType.FramelessWindowHint | 
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(356, 480)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.init_ui()

    def init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(GlassCard.MARGIN, GlassCard.MARGIN, GlassCard.MARGIN, GlassCard.MARGIN)
        self.card = GlassCard(self)
        root_layout.addWidget(self.card)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        # Logo, name, connection, menu
        header = QHBoxLayout()
        header.setSpacing(10)
        logo = QLabel(self.card)
        logo.setPixmap(logo_pixmap(36))
        header.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.name_lbl = ElidedLabel(self.client_app.client_name, self.card)
        self.name_lbl.setObjectName("PanelTitle")
        self.name_lbl.setTextFormat(Qt.TextFormat.PlainText)
        names.addWidget(self.name_lbl)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.status_dot = QLabel(self.card)
        self.status_dot.setFixedSize(8, 8)
        status_row.addWidget(self.status_dot)
        self.status_lbl = QLabel(self.card)
        self.status_lbl.setObjectName("SmallText")
        status_row.addWidget(self.status_lbl, 1)
        names.addLayout(status_row)
        header.addLayout(names, 1)
        self.menu_btn = make_button(icon_name="more", kind="RoundButton", tooltip="Menu", parent=self.card)
        self.menu_btn.clicked.connect(self.show_menu)
        header.addWidget(self.menu_btn)
        close_btn = make_button(icon_name="close", kind="RoundButton", tooltip="Hide this panel", parent=self.card)
        close_btn.clicked.connect(self.hide)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Shown only when the connection needs attention
        self.problem_box = QFrame(self.card)
        self.problem_box.setObjectName("GlassPanel")
        problem_layout = QVBoxLayout(self.problem_box)
        problem_layout.setContentsMargins(14, 12, 14, 14)
        problem_layout.setSpacing(10)
        self.problem_lbl = QLabel(self.problem_box)
        self.problem_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.problem_lbl.setWordWrap(True)
        problem_layout.addWidget(self.problem_lbl)
        problem_buttons = QHBoxLayout()
        problem_buttons.setSpacing(8)
        self.fix_btn = make_button("Find admin PC", parent=self.problem_box)
        self.fix_btn.clicked.connect(lambda: self.client_app.open_settings(search=True))
        self.code_btn = make_button("Enter office code", parent=self.problem_box)
        self.code_btn.clicked.connect(lambda: self.client_app.open_settings())
        self.retry_btn = make_button("Try again", kind="GlassButtonPrimary", parent=self.problem_box)
        self.retry_btn.clicked.connect(lambda: self.client_app.start_worker())
        for btn in (self.retry_btn, self.fix_btn, self.code_btn):
            problem_buttons.addWidget(btn, 1)
        problem_layout.addLayout(problem_buttons)
        self.problem_box.hide()
        layout.addWidget(self.problem_box)

        # Shown only while this screen is shared with a colleague
        self.share_banner = QFrame(self.card)
        self.share_banner.setObjectName("SharingBanner")
        banner_layout = QHBoxLayout(self.share_banner)
        banner_layout.setContentsMargins(14, 10, 10, 10)
        banner_layout.setSpacing(10)
        self.share_banner_lbl = QLabel(self.share_banner)
        self.share_banner_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.share_banner_lbl.setWordWrap(True)
        banner_layout.addWidget(self.share_banner_lbl, 1)
        self.stop_share_btn = make_button("Stop sharing", kind="GlassButtonPrimary", parent=self.share_banner)
        self.stop_share_btn.clicked.connect(self.client_app.stop_my_sharing)
        banner_layout.addWidget(self.stop_share_btn)
        self.share_banner.hide()
        layout.addWidget(self.share_banner)

        self.peers_title = QLabel(self.card)
        self.peers_title.setObjectName("PanelTitle")
        layout.addWidget(self.peers_title)

        scroll = QScrollArea(self.card)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("Clear")
        self.users_vbox = QVBoxLayout(body)
        self.users_vbox.setContentsMargins(0, 0, 4, 0)
        self.users_vbox.setSpacing(6)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.refresh_users_list([])

    def build_menu(self, menu):
        """The same choices behind the panel's menu button and the tray icon."""
        menu.addAction("Settings...").triggered.connect(lambda: self.client_app.open_settings())
        menu.addAction("Check for updates...").triggered.connect(lambda: manual_check_for_updates(self.client_app))
        menu.addAction("License...").triggered.connect(lambda: show_license_dialog(self.client_app))
        menu.addSeparator()
        menu.addAction("Exit Overwatch").triggered.connect(lambda: self.client_app.confirm_exit())

    def show_menu(self):
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.build_menu(menu)
        menu.popup(self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height() + 4)))

    def update_profile(self, name, status_type, message):
        """status_type: connected, connecting, disconnected or refused. message explains a problem."""
        words = {"connected": "Connected", "connecting": "Connecting...", "refused": "Office code needed"}
        self.name_lbl.setText(name)
        self.status_lbl.setText(words.get(status_type, "Not connected"))
        self.status_dot.setStyleSheet(f"background-color: {status_color(status_type)}; border-radius: 4px;")
        self.connected = status_type == "connected"
        problem = status_type not in ("connected", "connecting")
        self.problem_lbl.setText(message)
        self.fix_btn.setVisible(status_type != "refused")
        self.code_btn.setVisible(status_type == "refused")
        self.problem_box.setVisible(problem)

    def update_sharing_banner(self, is_sharing, shared_with):
        names = ", ".join(shared_with) if shared_with else "a colleague"
        self.share_banner_lbl.setText(f"Your screen is shared with {names}")
        self.share_banner.setVisible(is_sharing)

    def choose_share(self, button, target_id, target_name):
        """Ask what the colleague may do before the screen is offered."""
        menu = QMenu(self)
        for text, allow_control in (("They can only view", False), ("They can view and control", True)):
            menu.addAction(text).setData(allow_control)
        chosen = menu.exec(button.mapToGlobal(QPoint(0, button.height() + 4)))
        if chosen:
            self.request(target_id, target_name, "share_my_screen", chosen.data())

    def request(self, target_id, target_name, action_type, allow_control=False):
        self.client_app.request_peer_share(target_id, target_name, action_type, allow_control)
        self.hide()

    def refresh_users_list(self, peers):
        while self.users_vbox.count():
            widget = self.users_vbox.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()

        my_id = f"{socket.gethostname()}_{getattr(self.client_app, 'local_ip', Config.get_local_ip())}"
        others, seen = [], {my_id}
        for peer in peers:
            peer_id = peer.get("client_id", "")
            if peer_id and peer_id not in seen:
                seen.add(peer_id)
                is_admin = bool(peer.get("is_admin")) or peer_id == "ADMIN_PC"
                others.append((not is_admin, "Admin" if is_admin else str(peer.get("name") or "PC"),
                               peer_id, str(peer.get("ip", ""))))
        others.sort(key=lambda p: (p[0], p[1].lower()))

        self.peers_title.setText(f"Other PCs ({len(others)})" if others else "Other PCs")
        for is_colleague, name, peer_id, ip in others:
            self.users_vbox.addWidget(self._peer_row(name, peer_id, ip, is_colleague))
        if not others:
            empty = QLabel("No other PC is online." if self.connected else "They show here once this PC is connected.")
            empty.setObjectName("SoftText")
            empty.setWordWrap(True)
            self.users_vbox.addWidget(empty)
        self.users_vbox.addStretch()

    def _peer_row(self, name, peer_id, ip, is_colleague):
        row = QFrame()
        row.setObjectName("ListRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 6, 6, 6)
        layout.setSpacing(6)
        label = ElidedLabel(name, row)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setToolTip(f"{name}\n{ip}")
        layout.addWidget(label, 1)

        view_btn = make_button("View", kind="SmallButton", tooltip=f"Ask to see the screen of {name}", parent=row)
        view_btn.clicked.connect(lambda: self.request(peer_id, name, "access_screen"))
        layout.addWidget(view_btn)
        share_btn = make_button("Share", kind="SmallButton", tooltip=f"Show my screen to {name}", parent=row)
        if is_colleague:
            share_btn.clicked.connect(lambda: self.choose_share(share_btn, peer_id, name))
        else:
            share_btn.clicked.connect(lambda: self.request(peer_id, name, "share_my_screen"))
        layout.addWidget(share_btn)
        return row

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            self._has_custom_pos = True
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = None
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def show_above_tray(self):
        if not self._has_custom_pos:
            screen = QApplication.primaryScreen().availableGeometry()
            tray_geom = self.client_app.tray.geometry()
            
            w = self.width()
            h = self.height()
            
            if tray_geom.isValid() and tray_geom.x() > 0:
                x = tray_geom.x() - (w // 2) + (tray_geom.width() // 2)
                y = tray_geom.y() - h - 10
            else:
                x = screen.right() - w - 16
                y = screen.bottom() - h - 16

            # Keep strictly within screen bounds
            x = max(screen.left() + 10, min(x, screen.right() - w - 10))
            y = max(screen.top() + 10, min(y, screen.bottom() - h - 10))

            self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()


class EmployeeClientTrayApp(QWidget):
    def __init__(self, instance_controller=None):
        super().__init__()
        self.instance_controller = instance_controller
        self.settings_file = os.path.join(os.path.expanduser("~"), Config.CLIENT_SETTINGS_FILE)
        self.server_ip = Config.get_local_ip()
        self.server_port = Config.DEFAULT_PORT
        self.client_name = socket.gethostname()
        self.local_ip = Config.get_local_ip()
        self.passcode = Config.AUTH_TOKEN  # Until the office code is entered
        self.code_prompted = False

        self.worker = None
        self.worker_thread = None
        self.is_first_launch = False
        self.active_shared_viewers = {}  # session_id -> SharedStreamViewer
        self.status_type = ""
        self.request_queue = []          # Requests that wait until the one on screen is answered
        self.settings_dialog = None
        self.connected_users = []
        self.current_prompt_dialog = None
        self.is_currently_sharing = False
        self.shared_with_targets = []

        self.enable_auto_startup()
        self.load_settings()

        qss_path = resource_path("style.qss")
        if qss_path:
            with open(qss_path, "r", encoding="utf-8") as f:
                QApplication.instance().setStyleSheet(f.read())

        self.panel = ClientMessengerPanel(self)
        self.init_tray()

        # Connect single instance activation handler
        if self.instance_controller:
            def handle_activate(_msg):
                self.toggle_panel()
                if hasattr(self, 'tray') and self.tray.isVisible():
                    self.tray.showMessage(
                        "Overwatch Running",
                        "Overwatch is already running and active in your system tray.",
                        QSystemTrayIcon.MessageIcon.Information,
                        4000
                    )
            self.instance_controller.activated.connect(handle_activate)

        if not self.has_custom_name or not self.has_configured_server:
            self.is_first_launch = True
            self.open_settings(search=not self.has_configured_server)

        self.start_worker()

        # Daily silent update check
        self.update_bridge = get_update_bridge()
        self.update_bridge.update_found.connect(lambda rel: prompt_and_install_update(self, rel))
        start_silent_daily_update_check()

    def load_settings(self):
        self.has_custom_name = False
        self.has_configured_server = False
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, "r") as f:
                    data = json.load(f)
                    if data.get("server_ip"):
                        self.server_ip = data.get("server_ip")
                        self.has_configured_server = True
                    if data.get("office_code"):
                        self.passcode = str(data.get("office_code"))
                    if data.get("employee_name"):
                        self.client_name = data.get("employee_name")
                        self.has_custom_name = True
                    if data.get("quality_preset") in Config.QUALITY_PRESETS:
                        Config.DEFAULT_QUALITY_PRESET = data.get("quality_preset")
                    if data.get("target_fps"):
                        Config.DEFAULT_TARGET_FPS = int(data.get("target_fps"))
            except Exception as e:
                print(f"[Settings Error] {e}")

    def save_settings(self):
        try:
            cur_preset = getattr(self.worker.capturer, 'quality_preset', Config.DEFAULT_QUALITY_PRESET) if self.worker else Config.DEFAULT_QUALITY_PRESET
            cur_fps = getattr(self.worker, 'target_fps', Config.DEFAULT_TARGET_FPS) if self.worker else Config.DEFAULT_TARGET_FPS
            with open(self.settings_file, "w") as f:
                json.dump({
                    "server_ip": self.server_ip,
                    "employee_name": self.client_name,
                    "office_code": "" if self.passcode == Config.AUTH_TOKEN else self.passcode,
                    "quality_preset": cur_preset,
                    "target_fps": cur_fps
                }, f, indent=2)
            print(f"[Settings] Saved settings to {self.settings_file}")
        except Exception as e:
            print(f"[Save Settings Error] {e}")

    def init_tray(self):
        self.tray_icons = {}
        self.tray = QSystemTrayIcon(self)
        self.update_tray("connecting")
        self.tray.activated.connect(self.on_tray_activated)

        self.tray_menu = QMenu()
        self.tray_menu.addAction("Open Overwatch").triggered.connect(self.toggle_panel)
        self.panel.build_menu(self.tray_menu)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.show()

    def update_tray(self, status_type):
        if status_type not in self.tray_icons:
            self.tray_icons[status_type] = create_tray_icon(status_type)
        self.tray.setIcon(self.tray_icons[status_type])
        word = {"connected": "Connected", "connecting": "Connecting", "refused": "Office code needed"}
        self.tray.setToolTip(f"{Config.APP_NAME} - {self.client_name}\n{word.get(status_type, 'Not connected')}")

    def on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, 
                      QSystemTrayIcon.ActivationReason.DoubleClick, 
                      QSystemTrayIcon.ActivationReason.Context):
            self.toggle_panel()

    def toggle_panel(self):
        if self.panel.isVisible():
            self.panel.hide()
        else:
            self.panel.refresh_users_list(self.connected_users)
            self.panel.show_above_tray()

    def request_peer_share(self, target_id, target_name, action_type="access_screen", allow_control=False):
        if not self.worker or not self.worker.ws:
            QMessageBox.warning(self, "Not Connected", "You are not currently connected to the Master Server.")
            return
        self.worker.send_peer_share_request(target_id, action_type=action_type, allow_control=allow_control)
        if action_type == "share_my_screen":
            title_text = "Screen Share Offered"
            msg_text = f"Sent screen share invitation to {target_name}. Waiting for approval..."
        else:
            title_text = "Screen Access Requested"
            msg_text = f"Sent screen access request to {target_name}. Waiting for approval..."

        self.tray.showMessage(
            title_text,
            msg_text,
            QSystemTrayIcon.MessageIcon.Information,
            4000
        )

    def stop_my_sharing(self):
        if self.worker:
            self.worker.send_stop_sharing()
        self.on_share_status_changed(False, [])
        self.tray.showMessage(
            "Screen Sharing Stopped",
            "You have stopped sharing your live screen.",
            QSystemTrayIcon.MessageIcon.Information,
            3000
        )

    def on_share_status_changed(self, is_sharing, shared_with):
        self.is_currently_sharing = is_sharing
        self.shared_with_targets = shared_with
        self.panel.update_sharing_banner(is_sharing, shared_with)
        if is_sharing:
            names = ", ".join(shared_with) if shared_with else "Colleagues"
            self.tray.showMessage(
                "Screen Sharing Active",
                f"You are actively sharing your display with {names}.",
                QSystemTrayIcon.MessageIcon.Information,
                3000
            )

    def on_client_list_updated(self, clients):
        self.connected_users = clients
        self.panel.refresh_users_list(clients)

    def on_peer_prompt_received(self, *request):
        """request: request_id, requester_id, requester_name, target_id, action_type"""
        self.request_queue.append(request)
        self.show_next_request()

    def show_next_request(self):
        if self.current_prompt_dialog:
            self.current_prompt_dialog.set_waiting(len(self.request_queue))
            return
        if not self.request_queue:
            return
        dlg = RequestPromptDialog(*self.request_queue.pop(0))
        self.current_prompt_dialog = dlg
        dlg.set_waiting(len(self.request_queue))
        dlg.accepted_signal.connect(lambda r_id, r_id_s, t_id, act, ctl: self.worker.send_peer_prompt_response(r_id, r_id_s, t_id, True, act, ctl))
        dlg.declined_signal.connect(lambda r_id, r_id_s, t_id, act: self.worker.send_peer_prompt_response(r_id, r_id_s, t_id, False, act))
        dlg.finished.connect(self.on_prompt_finished)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

        # Force pop-up directly in front of the user so they see the request first
        bring_window_to_front(dlg, momentary_topmost=True)
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass

    def on_prompt_finished(self, *_):
        dlg, self.current_prompt_dialog = self.current_prompt_dialog, None
        if dlg:
            dlg.deleteLater()
        # Short pause, so a second click on the same spot cannot answer the next request
        QTimer.singleShot(400, self.show_next_request)

    def on_peer_request_resolved(self, req_id):
        self.request_queue = [r for r in self.request_queue if r[0] != req_id]
        dlg = self.current_prompt_dialog
        if dlg and dlg.request_id == req_id:
            dlg.dismiss()
        elif dlg:
            dlg.set_waiting(len(self.request_queue))

    def drop_requests(self):
        """The admin PC forgets open requests when the connection ends."""
        self.request_queue.clear()
        if self.current_prompt_dialog:
            self.current_prompt_dialog.dismiss()

    def on_peer_request_declined(self, target_name, reason):
        self.tray.showMessage(
            "Request Declined",
            f"{target_name} declined your screen request ({reason}).",
            QSystemTrayIcon.MessageIcon.Warning,
            5000
        )

    def start_worker(self):
        if self.worker:
            self.worker.stop()
        # A new attempt: say "Connecting" again, also after a problem
        self.status_type = ""
        self.on_status_changed("connecting", "")

        self.worker = ClientWorker(
            server_ip=self.server_ip,
            server_port=self.server_port,
            client_name=self.client_name,
            passcode=self.passcode
        )
        self.worker.status_changed.connect(self.on_status_changed)
        self.worker.auth_refused.connect(self.on_auth_refused)
        self.worker.alert_received.connect(self.show_attention_alert)
        self.worker.quality_updated.connect(lambda p, f: self.save_settings())
        self.worker.share_started.connect(self.on_share_started)
        self.worker.share_frame_received.connect(self.on_share_frame_received)
        self.worker.share_stopped.connect(self.on_share_stopped)
        self.worker.share_status_changed.connect(self.on_share_status_changed)
        self.worker.client_list_updated.connect(self.on_client_list_updated)
        self.worker.peer_prompt_received.connect(self.on_peer_prompt_received)
        self.worker.peer_request_declined.connect(self.on_peer_request_declined)
        self.worker.peer_request_resolved.connect(self.on_peer_request_resolved)

        self.worker_thread = threading.Thread(target=self.worker.run, daemon=True)
        self.worker_thread.start()

    def on_share_started(self, session_id, source_id, source_name, allow_remote):
        if session_id in self.active_shared_viewers:
            try:
                viewer = self.active_shared_viewers[session_id]
                viewer.close()
                viewer.deleteLater()
            except Exception:
                pass

        viewer = SharedStreamViewer(session_id, source_id, source_name, allow_remote, self.worker)
        self.active_shared_viewers[session_id] = viewer
        viewer.show()
        viewer.raise_()
        viewer.activateWindow()
        QApplication.processEvents()

        # Force pop-up over active work and stay Always-On-Top for 3 seconds, then allow normal window stacking
        bring_window_to_front(viewer, momentary_topmost=True, topmost_duration_ms=3000)

        # Notify user with tray message and audio chime
        if hasattr(self, 'tray') and self.tray.isVisible():
            self.tray.showMessage(
                "Screen sharing started",
                f"{source_name} is sharing their screen with you.",
                QSystemTrayIcon.MessageIcon.Information,
                5000
            )
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    def on_share_frame_received(self, session_id, frame_bytes, metadata):
        if session_id in self.active_shared_viewers:
            self.active_shared_viewers[session_id].update_frame(frame_bytes, metadata)

    def on_share_stopped(self, session_id):
        if session_id in self.active_shared_viewers:
            viewer = self.active_shared_viewers.pop(session_id)
            viewer.close()
            viewer.deleteLater()

    def on_status_changed(self, status_type, message):
        # While it retries by itself, keep the explanation on screen instead of blinking
        if status_type == "connecting" and self.status_type in ("disconnected", "refused"):
            return
        self.status_type = status_type
        self.panel.update_profile(self.client_name, status_type, message)
        self.update_tray(status_type)
        if status_type != "connected":
            self.drop_requests()
            self.connected_users = []
            self.panel.refresh_users_list([])
            self.panel.update_sharing_banner(False, [])

    def show_attention_alert(self, image_b64=None):
        if hasattr(self, 'attention_alert_modal') and self.attention_alert_modal:
            try:
                self.attention_alert_modal.close()
                self.attention_alert_modal.deleteLater()
            except Exception:
                pass

        self.attention_alert_modal = AttentionAlertModal(image_b64=image_b64, parent=None)
        self.attention_alert_modal.show()
        self.attention_alert_modal.raise_()
        self.attention_alert_modal.activateWindow()

        # Force foreground pop-up so user sees it immediately
        bring_window_to_front(self.attention_alert_modal, momentary_topmost=True)

        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass

    show_flashing_alert = show_attention_alert

    def open_settings(self, search=False, note=""):
        """Name, admin PC and office code. On the first start it opens by itself."""
        if self.settings_dialog:
            self.settings_dialog.raise_()
            self.settings_dialog.activateWindow()
            return
        self.settings_dialog = ClientSettingsDialog(
            self.client_name, self.server_ip if self.has_configured_server else "",
            "" if self.passcode == Config.AUTH_TOKEN else self.passcode,
            self.server_port, first_time=self.is_first_launch, note=note, search=search)
        accepted = self.settings_dialog.exec() == QDialog.DialogCode.Accepted
        name, address, code = self.settings_dialog.values()
        self.settings_dialog.deleteLater()
        self.settings_dialog = None
        if accepted:
            self.client_name, self.server_ip = name, address
            self.passcode = code or Config.AUTH_TOKEN
            self.has_custom_name = self.has_configured_server = True
            self.save_settings()
            if self.worker:
                self.start_worker()

    def on_auth_refused(self):
        """Ask by itself only while this PC is being set up. Later the panel shows what is wrong."""
        if self.is_first_launch and not self.code_prompted:
            self.code_prompted = True
            self.open_settings(note="The office code is missing or wrong. Ask your manager for it.")

    def confirm_exit(self):
        box = QMessageBox(QMessageBox.Icon.NoIcon, "Overwatch",
                          "Exit Overwatch?\n\nThis PC stays disconnected from the admin until you open it again.")
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        exit_btn = box.addButton("Exit", QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec()
        if box.clickedButton() is exit_btn:
            self.quit_app()

    def quit_app(self):
        if self.worker:
            self.worker.leave()
        self.panel.hide()
        self.tray.hide()
        QApplication.quit()

    def enable_auto_startup(self):
        try:
            exe_path = sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0])
            work_dir = os.path.dirname(exe_path)
            if sys.platform == "win32":
                import subprocess
                import tempfile
                from xml.sax.saxutils import escape as xml_escape

                is_admin = False
                try:
                    is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
                except Exception:
                    pass

                task_registered = False
                if is_admin:
                    # The task already has admin rights where the account allows it, so it must never ask
                    args_xml = "<Arguments>--no-elevate</Arguments>"
                    if not getattr(sys, 'frozen', False):
                        script = f'"{os.path.abspath(sys.argv[0])}" --no-elevate'
                        args_xml = f"<Arguments>{xml_escape(script)}</Arguments>"
                        cmd_exe = sys.executable
                    else:
                        cmd_exe = exe_path

                    task_xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>false</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{xml_escape(cmd_exe)}</Command>
      {args_xml}
      <WorkingDirectory>{xml_escape(work_dir)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>"""
                    tmp_xml = os.path.join(tempfile.gettempdir(), "overwatch_autostart_task.xml")
                    try:
                        with open(tmp_xml, "w", encoding="utf-16") as f:
                            f.write(task_xml)
                        res = subprocess.run(
                            ["schtasks.exe", "/Create", "/TN", "OverwatchClientAutoStart", "/XML", tmp_xml, "/F"],
                            capture_output=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                        )
                        if res.returncode == 0:
                            task_registered = True
                            print("[Auto-Startup] Registered elevated Logon Scheduled Task (zero UAC on boot).")
                    finally:
                        try:
                            if os.path.exists(tmp_xml):
                                os.remove(tmp_xml)
                        except Exception:
                            pass

                if task_registered:
                    # Remove legacy non-elevated Run entries and Startup shortcuts so Windows doesn't trigger UAC on boot
                    if winreg:
                        try:
                            key = winreg.OpenKey(
                                winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Run",
                                0,
                                winreg.KEY_SET_VALUE
                            )
                            for val_name in ("Overwatch", "LANScreenMonitor"):
                                try:
                                    winreg.DeleteValue(key, val_name)
                                except Exception:
                                    pass
                            winreg.CloseKey(key)
                        except Exception:
                            pass
                    for startup_dir in (
                        os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs\StartUp"),
                        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup"),
                    ):
                        for lnk_name in ("Overwatch.lnk", "LAN Screen Monitor.lnk"):
                            lnk_path = os.path.join(startup_dir, lnk_name)
                            if os.path.exists(lnk_path):
                                try:
                                    os.remove(lnk_path)
                                except Exception:
                                    pass
                elif winreg:
                    # Non-admin fallback: use --no-elevate so startup never spams UAC prompts
                    key = winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Run",
                        0,
                        winreg.KEY_SET_VALUE
                    )
                    cmd = f'"{exe_path}" --no-elevate'
                    winreg.SetValueEx(key, "Overwatch", 0, winreg.REG_SZ, cmd)
                    try:
                        winreg.DeleteValue(key, "LANScreenMonitor")
                    except Exception:
                        pass
                    winreg.CloseKey(key)
            elif sys.platform == "darwin":
                plist_dir = os.path.expanduser("~/Library/LaunchAgents")
                os.makedirs(plist_dir, exist_ok=True)
                plist_path = os.path.join(plist_dir, "com.blackbox.overwatch.plist")
                plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.blackbox.overwatch</string>
    <key>ProgramArguments</key>
    <array>
        <string>{exe_path}</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <false/>
</dict>
</plist>
"""
                with open(plist_path, "w", encoding="utf-8") as f:
                    f.write(plist_content)
        except Exception as e:
            print(f"[Auto-Startup Error] {e}")


def main(instance_controller=None):
    if sys.platform == "win32":
        import ctypes
        myappid = Config.WINDOWS_APP_ID
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)

    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)

    if instance_controller is None:
        instance_controller = SingleInstanceController()
        if instance_controller.is_already_running():
            print("[Client] Another Overwatch instance is already running. Exiting.")
            sys.exit(0)

    bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    icon_path = os.path.join(bundle_dir, "app_icon.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    app.setQuitOnLastWindowClosed(False)
    client_app = EmployeeClientTrayApp(instance_controller=instance_controller)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

