"""Reversible tiling. Persist only compositor IDs and geometry, never titles."""
import json
import os
from pathlib import Path
import re

from . import core, preferences

PARKED = "special:parked"


def path():
    return Path(os.getenv("XDG_RUNTIME_DIR", core.STATE)) / "aurora" / "layout.json"


def read():
    session = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    try:
        state = json.loads(path().read_text())
        if state["session"] == session and isinstance(state["windows"], dict):
            return state
    except (KeyError, TypeError, ValueError, OSError):
        pass
    return {"session": session, "windows": {}}


def save(state):
    preferences.atomic_write(path(), json.dumps(state))


def clients():
    data = core.hyprctl_json("clients")
    if data is None:
        raise OSError("Hyprland is unavailable")
    return {w["stableId"]: w for w in data if w.get("mapped") and w.get("stableId")}


def eligible(w, workspace, protected):
    return (w["workspace"].get("id", 0) == workspace and workspace > 0 and
            not w["workspace"]["name"].startswith("special:") and
            w.get("class") not in ("dev.aurora.Settings", "aurora-apply", "") and
            not any(w.get(k) for k in ("pinned", "hidden", "fullscreen", "grouped", "modal", "parent")) and
            w.get("acceptsInput", True) and w["stableId"] not in protected)


def snapshot():
    ws = core.hyprctl_json("activeworkspace") or {}
    live = clients()
    protected = core.hyprctl_json("poppy-protected")
    if protected is None:
        # Without parent metadata leave small utility windows and dialogs alone.
        protected = {k for k, w in live.items() if min(w["size"]) < 320}
    choices = {k: w for k, w in live.items() if eligible(w, ws.get("id"), protected)}
    focus = min(choices, key=lambda k: choices[k].get("focusHistoryID", 9999), default=None)
    return ws.get("id"), choices, focus


def dispatch(*commands):
    if not commands:
        return
    result = core.ok(["hyprctl", "eval", "; ".join(f"hl.dispatch({c})" for c in commands)])
    if result.returncode or result.stdout.lower().startswith(("error", "failed")):
        raise OSError("Could not arrange windows")


def selector(w):
    address = w["address"]
    if not re.fullmatch("0x[0-9a-fA-F]+", address):
        raise ValueError("Invalid window")
    return f"window='address:{address}'"


def move(w, target):
    dest = "'special:parked'" if target == PARKED else str(int(target))
    return f"hl.dsp.window.move({{{selector(w)},workspace={dest},follow=false}})"


def floating(w, enabled):
    return f"""hl.dsp.window.float({{{selector(w)},action='{"enable" if enabled else "disable"}'}})"""


def apply(preview, selected):
    """Only move windows present in both the approved preview and the current workspace."""
    try:
        _commit(preview, selected)
    except OSError:
        # A failed batch may already have moved some windows. Reconcile
        # against the previous style after releasing the journal lock. If
        # IPC is down the pending record survives for reload or Restore All.
        if read().get("pending"):
            try:
                restore()
            except OSError:
                pass
        raise


def _commit(preview, selected):
    with preferences.locked(path()):
        ws, current, _ = snapshot()
        original, choices, focus = preview
        if not ws or ws != original or core.session_locked() is not False:
            raise ValueError("Desktop changed. Preview again.")
        keys = [k for k in choices if k in current]
        if choices and not set(selected).intersection(keys):
            raise ValueError("Choose a window that is still open.")
        state = read()
        monitors = {m["id"]: m for m in core.hyprctl_json("monitors") or []}
        commands = []
        for key in keys:
            w = current[key]
            m = monitors.get(w["monitor"])
            if not m:
                raise ValueError("Display changed. Preview again.")
            state["windows"].setdefault(key, dict(workspace=ws, monitor=m["name"],
                at=[w["at"][0] - m["x"], w["at"][1] - m["y"]], size=w["size"], floating=w["floating"]))
            commands.append(floating(w, False) if key in selected else move(w, PARKED))
        state.setdefault("focus", focus)
        state["pending"] = True
        save(state)
        if focus in keys and focus in selected:
            commands.append(f"hl.dsp.focus({{{selector(current[focus])}}})")
        dispatch(*commands)
        core.set_value("windows.style", "tiled")
        state.pop("pending")
        save(state)


def clamp(saved, m, bar):
    """Translate relative geometry to a surviving display, respecting its transform and struts."""
    width, height = m["width"], m["height"]
    if m.get("transform", 0) % 2:
        width, height = height, width
    left, top, right, bottom = m["reserved"]
    x0, y0 = left + 4, top + bar + 4
    x1, y1 = round(width / m["scale"]) - right - 4, round(height / m["scale"]) - bottom - 4
    width = max(1, min(int(saved["size"][0]), x1 - x0))
    height = max(1, min(int(saved["size"][1]), y1 - y0))
    x = max(x0, min(int(saved["at"][0]), x1 - width))
    y = max(y0, min(int(saved["at"][1]), y1 - height))
    return m["x"] + x, m["y"] + y, width, height


def restore(all_parked=False):
    """Recover parked windows even when the journal is missing or the output vanished."""
    from . import desktop
    with preferences.locked(path()):
        state = read()
        tiled = core.load()["windows"]["style"] == "tiled"
        live = clients()
        saved = {k: v for k, v in state["windows"].items() if k in live}
        monitors = {m["name"]: m for m in core.hyprctl_json("monitors") or []}
        if not monitors:
            raise OSError("No active display")
        fallback = next((m for m in monitors.values() if m.get("focused")), next(iter(monitors.values())))
        workspaces = {ws["id"]: ws["monitor"] for ws in core.hyprctl_json("workspaces") or [] if ws.get("id")}
        commands = []
        for key, w in live.items():
            record = saved.get(key)
            parked = w["workspace"]["name"] == PARKED
            if not parked:
                if w["workspace"].get("id", 0) <= 0 or tiled or w.get("fullscreen"):
                    continue
                if not record:
                    # A normal window opened after the original selection.
                    if not w["floating"] and not w.get("pinned"):
                        x, y, width, height = desktop._usual(w)
                        commands.extend([floating(w, True),
                            f"hl.dsp.window.resize({{{selector(w)},x={width},y={height}}})",
                            f"hl.dsp.window.move({{{selector(w)},x={x},y={y}}})"])
                    continue
            if parked and tiled and record and record["monitor"] in monitors and not (all_parked or state.get("pending")):
                continue
            m = monitors.get(record["monitor"], fallback) if record else fallback
            dest = int(record["workspace"]) if record else m["activeWorkspace"].get("id", 1)
            if dest <= 0 or workspaces.get(dest, m["name"]) != m["name"]:
                dest = m["activeWorkspace"].get("id", 1)
            if parked or dest != w["workspace"].get("id", 0):
                commands.append(move(w, dest))
            if tiled:
                commands.append(floating(w, False))
            elif record and record["floating"]:
                x, y, width, height = clamp(record, m, desktop._title_bar(w))
                commands.extend([floating(w, True),
                    f"hl.dsp.window.resize({{{selector(w)},x={width},y={height}}})",
                    f"hl.dsp.window.move({{{selector(w)},x={x},y={y}}})"])
            elif not record:
                commands.append(floating(w, True))
        key = state.get("focus")
        if not tiled and key in live and key in saved and live[key]["workspace"]["name"] != "special:minimized":
            commands.append(f"hl.dsp.focus({{{selector(live[key])}}})")
        dispatch(*commands)
        if tiled:
            state["windows"] = saved
            state.pop("pending", None)
            if saved or path().exists():
                save(state)
        else:
            path().unlink(missing_ok=True)
