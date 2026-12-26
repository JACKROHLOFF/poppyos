"""Resolve desktop entry IDs and StartupWMClass aliases in one decoration policy."""
import re

from . import core, preferences

TITLE_HEIGHT = 22

APP_HEADERS = {"dev.aurora.settings", "dev.aurora.monitor", "dev.poppyos.store", "org.gnome.nautilus"}
# Include common apps in Settings even when they are not running.
OWN_BUTTONS = {"chatgpt", "com.anthropic.claude", "antigravity", "firefox", "org.mozilla.firefox",
               "google-chrome", "google-chrome-stable", "chromium", "code", "code-oss", "discord",
               "com.visualstudio.code", "com.google.chrome", "org.chromium.chromium"}
OPTIONS = [("Auto", "auto"), ("App header", "app"), ("System title bar", "system")]


def entries():
    """Canonical ID -> (display name, window class). No running session required."""
    try:
        from gi.repository import Gio
    except ImportError:
        return {}
    return {a.get_id().removesuffix(".desktop").lower(): (a.get_name(), a.get_startup_wm_class())
            for a in Gio.AppInfo.get_all() if isinstance(a, Gio.DesktopAppInfo) and a.get_id()}


def get(app_id):
    return core.load()["windows"]["appControls"].get(preferences.app_id(app_id), "auto")


def set_mode(app_id, mode):
    preferences.update(core.SETTINGS_PATH, core.LEGACY_SETTINGS, core.defaults()["settings"],
                       "windows.appControls", mode, application=preferences.app_id(app_id))


def uses_header(settings, ident):
    w = settings["windows"]
    mode = w["appControls"].get(ident.lower(), "auto")
    return not w["titleBars"] or mode == "app"


def header_pattern(settings):
    # RE2 matches class names, which may differ from desktop IDs. Keep any
    # punctuation literal, including dots in reverse-DNS identifiers.
    overrides = settings["windows"]["appControls"]
    if settings["windows"]["titleBars"] and "app" not in overrides.values():
        return "a^"
    catalog = entries()
    names = APP_HEADERS | OWN_BUTTONS | set(overrides) | set(catalog)
    classes = {i for i in names if uses_header(settings, i)}
    for ident in sorted(classes) + sorted(overrides):
        wm = catalog.get(ident, ("", None))[1]
        if wm:
            if uses_header(settings, ident):
                classes.add(wm.lower())
            else:
                classes.discard(wm.lower())
    return "(?i)^(" + "|".join(re.escape(i) for i in sorted(classes)) + ")$" if classes else "a^"
