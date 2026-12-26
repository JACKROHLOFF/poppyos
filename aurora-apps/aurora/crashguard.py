"""Keep a crashing desktop plugin out of the next Hyprland start.

Hyprland writes a crash report with a backtrace. When the topmost frame that
belongs to one of our plugins is in that backtrace, the plugin's exact file is
set aside, and hyprland.lua skips it: the desktop comes back without that
feature instead of crashing again. The key is the full /nix/store path, so a
rebuilt plugin (a new path) is tried again by itself.
"""
import json
import os
import re
import time
from pathlib import Path

from . import core

PLUGIN = re.compile(r"(/nix/store/[^\s()]+/lib/lib(?:hyprbars|poppy_[a-z_]+)\.so)")


def _reports():
    cache = os.environ.get("XDG_CACHE_HOME") or str(core.HOME / ".cache")
    return sorted(Path(cache, "hyprland").glob("hyprlandCrashReport*.txt"),
                  key=lambda p: p.stat().st_mtime)


def culprit(text):
    """The plugin file nearest the top of the crash backtrace, or None."""
    backtrace = text.split("Backtrace:", 1)[1] if "Backtrace:" in text else ""
    backtrace = backtrace.split("Log tail:", 1)[0]
    m = PLUGIN.search(backtrace)
    return m.group(1) if m else None


def update(state_file=None):
    """Read new crash reports and return the plugin files to skip."""
    state_file = state_file or core.STATE / "plugin-quarantine.json"
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {"seen": [], "quarantine": {}}
    changed = False
    for report in _reports():
        if report.name in state["seen"]:
            continue
        state["seen"] = (state["seen"] + [report.name])[-50:]
        changed = True
        try:
            plugin = culprit(report.read_text(errors="replace"))
        except OSError:
            continue
        if plugin:
            state["quarantine"][plugin] = {"report": str(report), "when": int(time.time())}
    # Forget files that no longer exist: that plugin was rebuilt or removed.
    live = {p: v for p, v in state["quarantine"].items() if os.path.exists(p)}
    if changed or live != state["quarantine"]:
        state["quarantine"] = live
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state, indent=1))
    return sorted(live)


def clear(state_file=None):
    """Try every plugin again at the next start."""
    state_file = state_file or core.STATE / "plugin-quarantine.json"
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        return
    state["quarantine"] = {}
    state_file.write_text(json.dumps(state, indent=1))
