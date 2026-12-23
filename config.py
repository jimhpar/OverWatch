import socket
import os

class Config:
    # Application Branding & Metadata
    APP_NAME = "Overwatch"
    APP_TITLE = "Overwatch - LAN Live Screen Monitor"
    VERSION = "5.10.1"
    # Name of the app for the Windows taskbar. Never change it: pins and the icon belong to it
    WINDOWS_APP_ID = "Blackbox.Overwatch"
    
    # GitHub Repository & Auto-Update Configuration
    GITHUB_REPO = "jimhpar/OverWatch_Lan_Remote"
    GITHUB_RELEASES_API = "https://api.github.com/repos/jimhpar/OverWatch_Lan_Remote/releases/latest"
    UPDATE_CHECK_INTERVAL_HOURS = 24

    # Network Server Configuration
    DEFAULT_HOST = "0.0.0.0"
    DEFAULT_PORT = 8765
    # Built into every copy, so it does not keep strangers out. Used until an office code is set.
    AUTH_TOKEN = "LAN_GLASS_SECURE_2026"
    OFFICE_CODE = ""           # Chosen by the admin in Settings
    ALLOW_OLD_CODE = True      # Also accept AUTH_TOKEN while PCs are being moved to the office code
    MIN_SECRET_LENGTH = 6      # Shortest office code or admin password
    
    # Master Dashboard Admin Access Password
    # Empty until the admin creates one on first run
    MASTER_ADMIN_PASSWORD = ""
    
    # Settings Persistence Files
    SERVER_SETTINGS_FILE = "server_settings.json"
    CLIENT_SETTINGS_FILE = "client_settings.json"
    
    # Discovery UDP Broadcast
    DISCOVERY_PORT = 8766
    DISCOVERY_MESSAGE = "LAN_MONITOR_DISCOVER_SERVER"
    DISCOVERY_RESPONSE = "LAN_MONITOR_SERVER_HERE"

    # Frame Capture & Compression Settings
    DEFAULT_TARGET_FPS = 10
    MIN_STATIC_FPS = 2
    STATIC_DELTA_THRESHOLD = 1.5  # Mean absolute difference threshold percentage to consider frame static
    
    # Image Quality Presets (JPEG Quality 1-100)
    QUALITY_PRESETS = {
        "Low": {"jpeg_quality": 45, "scale": 0.5},
        "Medium": {"jpeg_quality": 65, "scale": 0.75},
        "High": {"jpeg_quality": 85, "scale": 1.0}
    }
    DEFAULT_QUALITY_PRESET = "Medium"
    
    # Screen Capture Resolution Max Bounds (Width, Height)
    MAX_STREAM_WIDTH = 1920
    MAX_STREAM_HEIGHT = 1080

    @staticmethod
    def get_local_ip():
        """Retrieve local IPv4 address of this machine."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            # Doesn't need to be reachable
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"
