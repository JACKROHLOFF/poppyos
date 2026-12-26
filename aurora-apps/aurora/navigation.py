"""Shared Settings destinations. Each searchable control has a stable page link."""
import importlib.util
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Destination:
    section: str
    title: str
    icon: str
    subtitle: str = ""
    keywords: str = ""


# The sidebar, in order. Sections that belong together sit in one cluster
# (CLUSTERS marks where a new one starts); the design has no dividers.
SECTIONS = {
    "home": ("Home", "go-home-symbolic"),
    "network": ("Network", "network-wireless-symbolic"),
    "battery": ("Battery", "battery-good-symbolic"),
    "displays": ("Displays", "video-display-symbolic"),
    "hardware": ("Hardware", "input-keyboard-symbolic"),
    "appearance": ("Appearance", "applications-graphics-symbolic"),
    "desktop": ("Desktop, Dock & Menu Bar", "user-desktop-symbolic"),
    "security": ("Security & Login", "system-lock-screen-symbolic"),
    "general": ("General", "preferences-system-symbolic"),
}
CLUSTERS = {"network", "displays", "appearance", "security"}

PAGES = {
    "wifi": Destination("network", "Wi-Fi", "network-wireless-symbolic", "Join a network or manage saved connections", "wifi hotspot"),
    "bluetooth": Destination("network", "Bluetooth", "bluetooth-symbolic", "Pair and manage nearby devices"),
    "light": Destination("displays", "Automatic Brightness", "display-brightness-symbolic", "Ambient light, response and learning"),
    "shortcuts": Destination("hardware", "Keyboard Shortcuts", "input-keyboard-symbolic", "System keys and window actions"),
    "motion": Destination("appearance", "Motion", "media-playlist-shuffle-symbolic", "Animations and switches", "reduce motion animation"),
    "colors": Destination("appearance", "Custom Colors", "applications-graphics-symbolic", "Window outline, title bars, menu bar and Dock", "colour outline gradient title bar"),
    "windows": Destination("desktop", "Windows & Workspaces", "view-grid-symbolic", "Title bars, tiling and focus", "window controls desktops header gaps"),
    "menubar": Destination("desktop", "Menu Bar", "preferences-system-time-symbolic", "Status items and the clock in the menu bar", "seconds percentage date"),
    "notifications": Destination("desktop", "Notifications", "preferences-system-notifications-symbolic", "Do Not Disturb", "dnd"),
    "lock": Destination("security", "Lock Screen", "system-lock-screen-symbolic", "Timeout, sleep and appearance", "idle name"),
    "touchid": Destination("security", "Touch ID", "auth-fingerprint-symbolic", "Manage fingerprints", "biometric"),
    "datetime": Destination("general", "Date & Time", "preferences-system-time-symbolic", "Clock, 24-hour time and time zone", "clock timezone"),
    "addons": Destination("general", "Add-ons", "application-x-addon-symbolic", "AirDrop, iPhone, AirPods, dictation and more",
                          "continuity airdrop iphone messages calls airplay mirroring airpods mouse keyboard passkeys dictation voice text ocr plugins"),
    "updates": Destination("general", "Software Update", "software-update-available-symbolic", "New versions of PoppyOS", "upgrade system version restart aurora"),
    "doctor": Destination("general", "Doctor", "utilities-system-monitor-symbolic", "Hardware and service diagnostics", "health recovery"),
    "about": Destination("general", "About", "help-about-symbolic", "Model, storage and system version"),
}

# Search and command-line shortcuts to groups or rows inside larger pages.
# Older ids (input, sound, camera) stay here so links from elsewhere still land.
TARGETS = {
    "brightness": ("displays", "Brightness", "screen backlight"),
    "scale": ("displays", "Size of text and windows", "scale resolution layout retina monitor"),
    "refresh": ("displays", "Adaptive refresh (ProMotion)", "vrr refresh rate"),
    "color": ("displays", "Color profile", "colour hdr gamut"),
    "wallpaper-motion": ("motion", "Move wallpaper between desktops", "workspace motion"),
    "switches": ("motion", "Switches", "toggle style dewdrop stem monkeyflower"),
    "tile": ("windows", "Windows", "tile tiling parked restore"),
    "overview": ("windows", "Overview", "mission control f3"),
    "wallpaper": ("appearance", "Wallpaper", "picture background"),
    "theme": ("appearance", "Theme", "palette dark light mode"),
    "accent": ("appearance", "Accent color", "colour"),
    "signs": ("appearance", "Signs and Wording", "flowers words playful density"),
    "effects": ("appearance", "Effects", "blur shadows rounded corners"),
    "outline": ("colors", "Window Outline", "border gradient"),
    "dock": ("desktop", "Dock", "position size hide"),
    "clock": ("menubar", "Clock in the Menu Bar", "time date seconds"),
    "time-format": ("datetime", "24-hour time", "clock 12-hour am pm"),
    "app-controls": ("windows", "Window Controls", "app header system title bar"),
    "control-center": ("windows", "Control Center", "menu notifications"),
    "input": ("hardware", "Keyboard", "layout"),
    "keyboard-light": ("hardware", "Keyboard backlight", "brightness"),
    "gestures": ("hardware", "Trackpad", "swipe scrolling tap"),
    "pointer": ("hardware", "Pointer speed", "mouse acceleration"),
    "sound": ("hardware", "Sound Output", "audio"),
    "output": ("hardware", "Sound Output", "volume speakers headphones"),
    "microphone": ("hardware", "Sound Input", "mic volume"),
    "app-volume": ("hardware", "App Volume", "app volume"),
    "camera": ("hardware", "Camera", "facetime webcam video denoise raw"),
    "setup": ("general", "Run Setup Again", "first time choices"),
    "charge": ("battery", "Charge limit", "charging health 80%"),
    "usage": ("battery", "Battery Usage", "consumption power history watts"),
    "power": ("battery", "Power mode", "performance saver"),
    "sleep": ("battery", "Sleep", "suspend lid"),
    "login": ("security", "Password login", "keyring"),
}


def load_plugin():
    root = os.environ.get("POPPY_STORE_PLUGIN_DIR", "/run/current-system/sw/share/poppy-store/plugin")
    path = Path(root) / "poppy_store_ui.py"
    try:
        if not path.is_file():
            return None, {}
        spec = importlib.util.spec_from_file_location("poppy_store_ui", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        if module.API_VERSION != 1 or not callable(module.build_page):
            raise ValueError
        extra = {}
        for item in module.DESTINATIONS:
            pid = item["id"]
            if (not re.fullmatch("[a-z0-9_-]+", pid) or pid in SECTIONS or pid in TARGETS
                    or pid in PAGES or pid in extra):
                raise ValueError
            fields = [item["title"], item["icon"], item.get("subtitle", ""), " ".join(item.get("keywords", []))]
            if not all(isinstance(v, str) for v in fields):
                raise ValueError
            extra[pid] = Destination("general", *fields)
        return module, extra
    except (Exception, SystemExit):
        sys.modules.pop("poppy_store_ui", None)
        return None, {}


def results(query, pages):
    words = query.casefold().split()
    for pid, (parent, title, keywords) in TARGETS.items():
        section = pages[parent].section if parent in pages else parent
        if all(w in f"{title} {keywords} {pid}".casefold() for w in words):
            yield pid, title, SECTIONS[section][1]
    for pid, dest in pages.items():
        if all(w in f"{dest.title} {dest.subtitle} {dest.keywords} {pid}".casefold() for w in words):
            yield pid, dest.title, dest.icon
    for pid, (title, icon) in SECTIONS.items():
        if all(w in title.casefold() for w in words):
            yield pid, title, icon
