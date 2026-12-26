"""aurora-desktop: run the desktop's parts from settings.json.

    aurora-desktop session          start everything (Hyprland runs this at login)
    aurora-desktop refresh [PART…]  rewrite configs and restart parts (all if none given)
    aurora-desktop restart [PART…]  start parts afresh, as after an update (all if none given)
    aurora-desktop set KEY VALUE    change a setting and apply it, e.g. set dock.enabled false
    aurora-desktop reset SECTION   restore a settings section to its defaults
    aurora-desktop get [KEY]        show a setting (or all of them)
    aurora-desktop window-control get APP_ID
    aurora-desktop window-control set APP_ID auto|app|system|reset
    aurora-desktop display-report   what the built-in screen is doing (mode, adaptive refresh, HDR)
    aurora-desktop display-check    each screen's scale, and which apps are drawn sharp (Wayland)
    aurora-desktop doctor [--json]  read-only system, desktop and hardware health check
    aurora-desktop retina [ID]      open ChatGPT / Codex on Wayland, so it's sharp
    aurora-desktop generate         only rewrite the config files
    aurora-desktop start|stop PART  start or stop one part
    aurora-desktop panel            open or close the Control Center
    aurora-desktop window close|minimize|zoom|float|focus [ADDRESS]
                                    the red-orange, gold and purple window buttons
    aurora-desktop app new-window|settings|hide|hide-others|show-all|quit|force-quit [ADDRESS]
                                    the app menu under the app's name in the menu bar
    aurora-desktop edit undo|redo|cut|copy|paste|select-all|find|save|zoom-in… [ADDRESS]
                                    the Edit menu PoppyOS shows for apps that have none
    aurora-desktop restore-all      bring back parked windows
    aurora-desktop status wifi|bluetooth|dnd|notifications
    aurora-desktop switch wifi|bluetooth|dnd [on|off]
    aurora-desktop addon list|open ID|apply
                                    the add-ons (AirDrop, iPhone link…) and what each is doing
    aurora-desktop lock             lock the screen
    aurora-desktop lock-info        redraw the Hillside lock screen's corner and song
    aurora-desktop power sleep|restart|shutdown|logout

Parts: hyprland, menus, bar, dock, notifications, wallpaper, idle, icons, launchpad.
"""

import datetime
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import addons, controls, core, generate, hw

PIDS = core.STATE / "pids"
PARTS = ["idle", "wallpaper", "menus", "bar", "dock", "notifications", "icons", "launchpad"]
# Old copies of a part started some other way (before aurora-desktop).
STRAYS = {
    "bar": r"(^|/)\.?(waybar|aurora-menubar)(-wrapped)?( |$)",
    "dock": r"(^|/)\.?nwg-dock-hyprland(-wrapped)?( |$)",
    # The Control Center is the notification service when it's turned on.
    "notifications": r"(^|/)(\.?swaync(-wrapped)?|mako|\.aurora-controlcenter-wrapped)( |$)",
    "wallpaper": r"(^|/)\.?hyprpaper(-wrapped)?( |$)",
    "idle": r"(^|/)\.?swayidle(-wrapped)?( |$)",
    "icons": r"/\.aurora-icons-wrapped( |$)",
}


def _command(part, s):
    st = core.STATE
    if part == "launchpad":
        return ["aurora-launchpad", "--gapplication-service"]
    if part == "menus":
        return ["aurora-menus"]
    if part == "bar":
        if core.own_bar(s):
            return ["aurora-menubar"]
        return ["waybar", "--config", str(st / "waybar/config.json"), "--style", str(st / "waybar/style.css")]
    if part == "wallpaper":
        if core.daylight_blend(s):
            return ["aurora-daylight"]
        return ["hyprpaper", "--config", str(st / "hyprpaper.conf")]
    if part == "dock":
        return ["nwg-dock-hyprland", *generate.dock_args(s, core.theme(s))] if s["dock"]["enabled"] else None
    if part == "notifications":
        if s["controlCenter"]["enabled"]:
            # Shows notifications and keeps the list; also waits in the
            # background so Control Center and the menu-bar menus open instantly.
            return ["aurora-controlcenter", "--gapplication-service"]
        return ["mako", "--config", str(st / "mako.conf")]
    if part == "icons":
        return ["aurora-icons"] if s["desktopIcons"]["enabled"] else None
    if part == "idle":
        lk = s["lock"]
        if not lk["enabled"]:
            return None
        lock = "/run/current-system/sw/bin/aurora-desktop lock"
        cmd = ["swayidle", "-w", "lock", lock, "timeout", str(int(lk["afterMinutes"]) * 60), lock]
        if lk["beforeSleep"]:
            cmd += ["before-sleep", lock]
        return cmd
    raise SystemExit(f"Unknown part: {part}")


def _unit(part):
    if part not in PARTS:
        raise SystemExit(f"Unknown desktop component: {part}")
    return f"poppyos-{part}.service"


def run_part(part):
    _unit(part)
    settings = core.load()
    command = _command(part, settings)
    if not command:
        raise SystemExit(77)
    env = core.clean_env()
    if part == "dock":
        motion = settings["motion"]
        intensity = {"quiet": 0.4, "gentle": 0.7, "lively": 1.0}[motion["intensity"]]
        for part in ("dock", "launch"):
            speed = motion[part + "Speed"] / generate.MOTION_SCALE[motion["speed"]]
            env[f"POPPY_{part.upper()}_SPEED"] = str(speed if motion["enabled"] else 0)
            env[f"POPPY_{part.upper()}_STRENGTH"] = str(motion[part + "Strength"] * intensity)
        env["POPPY_VISITORS"] = str(core.DESIGN / "Visitors")
    env["PATH"] = "/run/wrappers/bin:/run/current-system/sw/bin:" + env.get("PATH", "")
    os.execve("/run/current-system/sw/bin/" + command[0], command, env)


def _migrate(part):
    # Retire only the previous launcher's recorded process. PIDs can be
    # recycled, so check the owner and executable before signalling it.
    pidfile = PIDS / part
    if not pidfile.exists() or part not in STRAYS:
        return
    try:
        pid = int(pidfile.read_text())
        proc = Path("/proc") / str(pid)
        if pid > 1 and proc.stat().st_uid == os.getuid():
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if any(re.search(STRAYS[part], os.fsdecode(arg)) for arg in args[:2]):
                os.kill(pid, signal.SIGTERM)
                for _ in range(20):
                    if not proc.exists():
                        break
                    time.sleep(0.05)
    except (ValueError, ProcessLookupError, FileNotFoundError):
        pass
    pidfile.unlink(missing_ok=True)


def _manage(parts, settings, action):
    if not parts:
        return
    enabled, disabled = [], []
    for part in parts:
        unit = _unit(part)
        _migrate(part)
        if action == "stop" or not _command(part, settings):
            disabled.append(unit)
        else:
            enabled.append(unit)
    if disabled:
        subprocess.run(["systemctl", "--user", "stop", *disabled], check=True)
    if enabled:
        subprocess.run(["systemctl", "--user", action, *enabled], check=True)


def refresh(parts=None):
    everything = not parts
    parts = parts or ["hyprland", *PARTS]
    s = generate.generate(parts)
    if "hyprland" in parts and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        subprocess.run(["hyprctl", "reload"], check=True, stdout=subprocess.DEVNULL)
    if "notifications" in parts or "bar" in parts:
        subprocess.run(["pkill", "-u", str(os.getuid()), "-f", r"/\.aurora-volume-wrapped( |$)"], check=False)
    asked = parts
    parts = [part for part in parts if part in PARTS]
    # Our menu bar changes its look in place, so it never leaves the screen.
    if "bar" in parts and core.own_bar(s) and _reload_bar():
        parts.remove("bar")
    _manage(parts, s, "restart")
    if everything or "addons" in asked:
        # A full refresh follows an update, so they pick up their new versions.
        addons.apply(s, restart=everything)
    if "system" in parts:
        from . import battery
        error = battery.apply_limit(s["battery"]["chargeLimitPercent"], persist=False)
        if error:
            raise SystemExit(error)


def restart(parts=None):
    """Start parts afresh. Unlike refresh, this replaces a menu bar that still runs an older version."""
    parts = [part for part in parts or PARTS if part in PARTS]
    _manage(parts, generate.generate(parts), "restart")


def _reload_bar():
    """Ask the running menu bar to read the settings again. False if it isn't up."""
    return core.ok(["busctl", "--user", "--auto-start=no", "call", "dev.aurora.TopBar", "/dev/aurora/TopBar",
                    "org.freedesktop.Application", "ActivateAction", "sava{sv}", "reload", "0", "0"],
                   timeout=3).returncode == 0


DAYLIGHT_MARK = "daylight-mode"


def next_daylight_switch(now=None):
    """When light and dark next change over: the middle of the next dawn or dusk."""
    now = now or datetime.datetime.now()
    for offset in (0, 1):
        day = (now + datetime.timedelta(days=offset)).date()
        midnight = datetime.datetime.combine(day, datetime.time())
        for start, end in core.twilight(day):
            at = midnight + datetime.timedelta(minutes=(start + end) // 2)
            if at > now:
                return at
    return now + datetime.timedelta(hours=12)


def daylight(force=False):
    """Switch the menu bar (and a plain wallpaper) between light and dark, but
    only when the time of day has crossed over, then wait for the next one."""
    s = core.load()
    if not (s["appearance"]["daylight"] and s["appearance"]["wallpaper"] in core.pairs("light")):
        return
    mode = core.wallpaper_mode(s)
    mark = core.STATE / DAYLIGHT_MARK
    try:
        last = mark.read_text().strip()
    except OSError:
        last = None
    if force or mode != last:
        refresh(["bar"] if core.daylight_blend(s) else ["wallpaper", "bar"])
    try:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(mode + "\n")
    except OSError:
        pass
    schedule_daylight()


def schedule_daylight():
    """A one-off user timer for the next crossover; the fixed timer stays as a fallback."""
    at = next_daylight_switch()
    exe = shutil.which("aurora-desktop") or "/run/current-system/sw/bin/aurora-desktop"
    subprocess.run(["systemctl", "--user", "stop", "poppyos-daylight-next.timer"],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit=poppyos-daylight-next",
                    f"--on-calendar={at:%Y-%m-%d %H:%M:%S}", exe, "daylight"],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def session():
    settings = generate.generate()
    subprocess.run(["systemctl", "--user", "import-environment", "WAYLAND_DISPLAY",
                    "HYPRLAND_INSTANCE_SIGNATURE", "XDG_CURRENT_DESKTOP"], check=True)
    _manage(PARTS, settings, "restart")
    # Remember today's light or dark, and wake at the next dawn or dusk.
    if settings["appearance"]["daylight"]:
        try:
            (core.STATE / DAYLIGHT_MARK).write_text(core.wallpaper_mode(settings) + "\n")
        except OSError:
            pass
        schedule_daylight()
    # Last, and never in the way: the desktop is already up.
    core.spawn(["aurora-desktop", "addon", "apply"])
    # The first sign-in shows Setup once. It saves nothing unless a choice is made.
    if not core.setup_done():
        core.spawn(["aurora-settings", "--setup", "--if-new"])


LOCK_TIMEOUT_S = 4.0
LOCK_READY_MARKER = "onLockLocked called"


def _run_swaylock_fallback(s, deadline):
    """Start swaylock -f and verify it is alive before returning."""
    try:
        res = subprocess.run(
            ["swaylock", "-f", "-c", core.theme(s)["colors"]["base"]],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=max(0.01, deadline - time.monotonic()),
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"aurora-desktop lock: swaylock fallback failed: {e}", file=sys.stderr)
        return False
    if res.returncode != 0:
        err = (res.stderr or "").strip()
        print(f"aurora-desktop lock: swaylock exited {res.returncode}" + (f": {err}" if err else ""), file=sys.stderr)
        return False
    return core.session_locked() is True


def lock(timeout=LOCK_TIMEOUT_S):
    """Lock the screen, and return once the compositor confirms lock acquisition.

    Serializes duplicate requests via a file lock, waits for hyprlock's
    compositor-confirmed `onLockLocked called` log entry (writing directly to
    lock.log so hyprlock never hits SIGPIPE after we exit), and falls back to
    swaylock if hyprlock is unavailable or exits before acquiring the lock.
    """
    core.STATE.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    core.STATE.chmod(0o700)
    with (core.STATE / "lock.lock").open("a") as guard:
        while True:
            try:
                fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise SystemExit("Lock request timed out.")
                time.sleep(0.025)

        for name in ("hyprlock", "swaylock"):
            if subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", name],
                              stdout=subprocess.DEVNULL).returncode == 0:
                # Another invocation may have timed out while the locker is
                # still starting. Never treat its mere existence as readiness.
                while time.monotonic() < deadline:
                    if core.session_locked() is True:
                        return
                    time.sleep(0.05)
                raise SystemExit("Existing locker has no confirmed session lock.")
        s = core.load()
        try:
            generate.lock_screen(s, core.theme(s))
            log_path = core.STATE / "lock.log"
            with log_path.open("w") as log:
                proc = subprocess.Popen(
                    ["hyprlock", "--config", str(core.STATE / "hyprlock.conf")],
                    stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
                    env=core.clean_env(),
                )
        except OSError:
            if _run_swaylock_fallback(s, deadline):
                return
            raise SystemExit("No locker could acquire the session.")
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                if _run_swaylock_fallback(s, deadline):
                    return
                raise SystemExit("Both lockers failed to acquire the session.")
            try:
                if LOCK_READY_MARKER in log_path.read_text(errors="replace") and core.session_locked() is True:
                    return
            except OSError:
                pass
            time.sleep(0.025)
        raise SystemExit("Hyprlock did not confirm a lock before the deadline.")


def _parse(value):
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value  # plain text, e.g. a wallpaper name


def power(action, now=False):
    if action == "sleep":
        lock()
        if core.session_locked() is not True:
            raise SystemExit("Sleep canceled because the session lock could not be confirmed.")
        subprocess.run(["systemctl", "suspend"], check=True)
        return
    if action not in ("restart", "shutdown", "logout"):
        raise SystemExit("Usage: aurora-desktop power sleep|restart|shutdown|logout [--now]")
    if now:
        core.execute_power(action)
        return
    if core.load()["controlCenter"]["enabled"]:
        core.spawn(["aurora-controlcenter", "--power", action])
        return
    # Fallback when Control Center is disabled in settings.json.
    labels = {"restart": ("Restart now?", "Restart"),
              "shutdown": ("Shut down now?", "Shut Down"),
              "logout": ("Log out now?", "Log Out")}
    ask, yes = labels[action]
    pick = subprocess.run(
        ["fuzzel", "--config", str(core.STATE / "fuzzel.ini"), "--dmenu", "--lines", "2", "--width", "18",
         "--no-exit-on-keyboard-focus-loss", "--prompt", ask + "  "],
        input=f"{yes}\nCancel\n", capture_output=True, text=True).stdout.strip()
    if pick == yes:
        core.execute_power(action)


def force_quit():
    """Open the macOS-style Force Quit Applications picker window."""
    core.spawn(["aurora-controlcenter", "--force-quit"])


def media(action):
    """Handle volume, mic-mute, and brightness keys with on-screen indicators."""
    ts = time.monotonic()

    def _volume_osd(vol, muted):
        if not core.send_hud({"op": "osd", "ts": ts, "kind": "volume", "value": vol, "muted": muted}):
            # Fallback to standalone aurora-volume when Control Center is disabled.
            if core.ok(["busctl", "--user", "call", "dev.aurora.Volume", "/dev/aurora/Volume",
                        "org.freedesktop.Application", "Activate", "a{sv}", "0"], timeout=1).returncode != 0:
                core.spawn(["aurora-volume"])

    if action == "volume-up":
        core.ok(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], timeout=3)
        core.ok(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"], timeout=3)
        _volume_osd(*core.volume())
    elif action == "volume-down":
        core.ok(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"], timeout=3)
        _volume_osd(*core.volume())
    elif action == "volume-mute":
        core.ok(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"], timeout=3)
        _volume_osd(*core.volume())
    elif action == "mic-mute":
        core.ok(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"], timeout=3)
        _vol, muted = core.volume("@DEFAULT_AUDIO_SOURCE@")
        core.send_hud({
            "op": "osd", "ts": ts, "kind": "mic", "muted": muted,
            "label": "Microphone Muted" if muted else "Microphone On",
        })
    elif action in ("brightness-up", "brightness-down"):
        step = "5%+" if action == "brightness-up" else "5%-"
        if core.ok(core.panel_command("-e4", "-n2", "set", step), timeout=3).returncode == 0:
            value = core.brightness()
            if value is not None:
                core.send_hud({"op": "osd", "ts": ts, "kind": "brightness", "value": value})
    else:
        raise SystemExit(
            "Usage: aurora-desktop media volume-up|volume-down|volume-mute|mic-mute|brightness-up|brightness-down"
        )


def screenshot(mode):
    """Capture screen, active window, or area (⇧⌘3, ⇧⌘4, ⇧⌘5)."""
    clip = mode.endswith("-clip")
    base_mode = mode[:-5] if clip else mode
    if base_mode not in ("full", "window", "area"):
        raise SystemExit("Usage: aurora-desktop screenshot full|window|area|full-clip|area-clip")
    geom = None
    if base_mode == "area":
        res = core.ok(["slurp"], timeout=60)
        geom = res.stdout.strip()
        if res.returncode != 0 or not geom:
            return
    elif base_mode == "window":
        w = _window()
        if not w:
            return
        bar = _title_bar(w)
        border = core.theme()["outline"]["width"]
        wx, wy = w["at"]
        ww, wh = w["size"]
        geom = f"{wx - border},{wy - bar - border} {ww + 2 * border}x{wh + bar + 2 * border}"

    if clip:
        cmd = ["grim", *(["-g", geom] if geom else []), "-"]
        p1 = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        p2 = subprocess.Popen(["wl-copy", "--type", "image/png"], stdin=p1.stdout)
        p1.stdout.close()
        p2.wait()
        if p1.wait() == 0:
            core.spawn(["notify-send", "-a", "Screenshot", "-i", "camera-photo-symbolic",
                        "Screenshot Copied", "Saved to the clipboard"])
        return

    dest = core.HOME / "Downloads"
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d at %H.%M.%S")
    out = dest / f"Screenshot {stamp}.png"
    cmd = ["grim", *(["-g", geom] if geom else []), str(out)]
    if core.ok(cmd, timeout=10).returncode == 0:
        with out.open("rb") as fh:
            subprocess.Popen(["wl-copy", "--type", "image/png"], stdin=fh,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=core.clean_env())
        core.spawn(["notify-send", "-a", "Screenshot", "-i", str(out),
                    "Screenshot", "Saved to Downloads and copied"])


def _out(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _status(what):
    """Whether Wi-Fi, Bluetooth or Do Not Disturb is on (for the Control Center)."""
    if what == "wifi":
        return _out(["nmcli", "radio", "wifi"]).strip() == "enabled"
    if what == "bluetooth":
        return "Powered: yes" in core.run(["bluetoothctl", "show"], timeout=5)
    if what == "dnd":
        if core.load()["controlCenter"]["enabled"]:
            return core.notification_state()["dnd"]
        return "do-not-disturb" in _out(["makoctl", "mode"]).split()
    raise SystemExit("Usage: aurora-desktop status|switch wifi|bluetooth|dnd")


def _bell():
    """The menu bar's bell, as waybar wants it: shown while notifications
    wait or Do Not Disturb is on."""
    n = core.notification_state()
    # The bar draws the lily (Do Not Disturb) or the shooting star before the
    # count itself (generate.BAR_GLYPHS); the text is only the number.
    if n["dnd"]:
        text, cls = " ", "dnd"
    elif n["count"]:
        text, cls = str(n["count"]), "notification"
    else:
        text, cls = "", "none"
    return json.dumps({"text": text, "class": cls})


# --- window buttons ----------------------------------------------------------------
#
# Red, yellow and green, in our title bars, our apps' own, and the green
# (maximize) button of any app, all come here so they behave the same way:
#   close     closes the window.
#   minimize  hides it in the Dock (the special "minimized" desktop); clicking
#             it in the Dock brings it back (hyprland.lua calls `restore`).
#   zoom      overlapping windows: the window grows to fill the space between
#             the menu bar and the Dock, and stays an ordinary window (rounded,
#             with its title bar, and you can still drag it). Zoom again to
#             put it back where it was. Like macOS, not full screen.
#             tiled windows: it moves to a desktop of its own, so its
#             neighbours aren't hidden behind it. Zoom again to go back.
#   float     overlapping windows only: makes a window that ended up tiled
#             float again, centred at the usual size.

ZOOMED = core.STATE / "zoomed.json"


def _dispatch(*lua):
    """Run Hyprland dispatchers, in order, in one go."""
    code = "; ".join(f"hl.dispatch({d})" for d in lua)
    subprocess.run(["hyprctl", "eval", code], check=False, stdout=subprocess.DEVNULL)


def _window(address=None):
    clients = core.hyprctl_json("clients") or []
    if address:
        return next((c for c in clients if c["address"] == address), None)
    active = core.hyprctl_json("activewindow") or {}
    return active if active.get("address") else None


def _zoomed():
    try:
        return json.loads(ZOOMED.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _screen(w):
    """The monitor a window is on, in logical pixels: (x, y, width, height, reserved)."""
    monitors = core.hyprctl_json("monitors") or []
    m = next((m for m in monitors if m["id"] == w.get("monitor")), monitors[0] if monitors else None)
    if not m:
        return 0, 0, *hw.panel_size(), [0, 0, 0, 0]
    w_px, h_px = (m["height"], m["width"]) if m.get("transform", 0) % 2 else (m["width"], m["height"])
    return m["x"], m["y"], round(w_px / m["scale"]), round(h_px / m["scale"]), m["reserved"]


def _title_bar(w):
    """Height of the title bar Hyprland draws above the window (0 if none)."""
    s = core.load()
    if not s["windows"]["titleBars"] or re.match(controls.header_pattern(s), w.get("class") or ""):
        return 0
    return controls.TITLE_HEIGHT


def _place(a, box):
    x, y, width, height = box
    # Resizing keeps the centre, so size first, then position.
    _dispatch(f"hl.dsp.window.float({{ action = 'enable', window = '{a}' }})",
              f"hl.dsp.window.resize({{ x = {width}, y = {height}, window = '{a}' }})",
              f"hl.dsp.window.move({{ x = {x}, y = {y}, window = '{a}' }})")


def _usable(w):
    """The space between the menu bar and the Dock, with the usual gap at every side."""
    mx, my, mw, mh, (left, top, right, bottom) = _screen(w)
    s, t = core.load(), core.theme()
    edge = generate._gaps(s, t)[1] + t["outline"]["width"]  # the gap, plus the outline
    bar = _title_bar(w)
    return [mx + left + edge, my + top + edge + bar,
            mw - left - right - 2 * edge, mh - top - bottom - 2 * edge - bar]


def _usual(w):
    """Where a new window opens: 70% x 75% of the screen (the same size as
    the `overlapping-window-size` rule in hyprland.lua), centred in the
    usable space."""
    x, y, width, height = _usable(w)
    _, _, mw, mh, _ = _screen(w)
    nw, nh = min(round(mw * 0.7), width), min(round(mh * 0.75), height)
    return [x + (width - nw) // 2, y + (height - nh) // 2, nw, nh]


def _fit(box, area, center=False):
    x, y, width, height = area
    bx, by, bw, bh = box
    bw, bh = min(width, bw), min(height, bh)
    if center:
        return [x + (width - bw) // 2, y + (height - bh) // 2, bw, bh]
    return [max(x, min(bx, x + width - bw)), max(y, min(by, y + height - bh)), bw, bh]


def _half(area, side, gap):
    axis = 0 if side in ("left", "right") else 1
    extent = area[axis + 2]
    gap = min(gap, max(0, extent - 2))
    first = max(1, (extent - gap) // 2)
    box = list(area)
    if side in ("left", "top"):
        box[axis + 2] = first
    else:
        box[axis] += first + gap
        box[axis + 2] = max(1, extent - gap - first)
    return box


def _arrange_floating(w, action, a, zoomed):
    """Handle zoom, half-screen snaps (left/right/top/bottom), and center reversibly."""
    if w.get("fullscreen"):
        mode = "maximized" if w["fullscreen"] == 1 else "fullscreen"
        _dispatch(f"hl.dsp.window.fullscreen({{ mode = '{mode}', action = 'unset', window = '{a}' }})")
        w = _window(w["address"]) or w
    s, t = core.load(), core.theme()
    area = _usable(w)
    here = [*w["at"], *w["size"]]
    entry = zoomed.get(w["address"])
    if (not isinstance(entry, dict)
            or (entry.get("pid") is not None and entry.get("pid") != w.get("pid"))
            or not isinstance(entry.get("box"), list) or len(entry["box"]) != 4):
        entry = None
    if entry and entry.get("area") in (None, area):
        if any(abs(x - y) > 24 for x, y in zip(here[2:], entry["box"][2:])):
            entry = None
    usual = _usual(w)
    before = here if w.get("floating") else usual
    if entry and isinstance(entry.get("before"), list) and len(entry["before"]) == 4:
        before = list(entry["before"])
        if isinstance(entry.get("area"), list) and len(entry["area"]) == 4:
            for i in (0, 1):
                before[i] += area[i] - entry["area"][i]
    kind = entry.get("kind", "zoom") if entry else None
    if action == "center" or (entry and action == kind):
        zoomed.pop(w["address"], None)
        _place(a, _fit(before, area, center=(action == "center")))
        return
    gap = 2 * (generate._gaps(s, t)[0] + t["outline"]["width"])
    if action in ("top", "bottom"):
        gap += _title_bar(w)
    box = area if action == "zoom" else _half(area, action, gap)
    zoomed[w["address"]] = {
        "kind": action, "box": box, "area": area, "before": before, "pid": w.get("pid"),
    }
    _place(a, box)


def _zoom_floating(w, a, zoomed):
    _arrange_floating(w, "zoom", a, zoomed)


def _zoom_tiled(w, a, zoomed):
    if w["address"] in zoomed:
        # Back to the desktop it came from, beside its neighbours.
        back = zoomed.pop(w["address"])
        _dispatch(f"hl.dsp.window.fullscreen({{ mode = 'maximized', action = 'unset', window = '{a}' }})",
                  f"hl.dsp.window.move({{ workspace = {back}, window = '{a}' }})")
    else:
        used = {ws["id"] for ws in core.hyprctl_json("workspaces") or [] if ws.get("id", 0) > 0}
        free = next(i for i in range(1, 100) if i not in used)
        zoomed[w["address"]] = w["workspace"]["id"]
        _dispatch(f"hl.dsp.window.move({{ workspace = {free}, window = '{a}' }})",
                  f"hl.dsp.window.fullscreen({{ mode = 'maximized', action = 'set', window = '{a}' }})")


def window(action, address=None):
    w = _window(address)
    if not w:
        return
    a = f"address:{w['address']}"
    overlapping = core.load()["windows"]["style"] != "tiled"
    if action == "close":
        _dispatch(f"hl.dsp.window.close({{ window = '{a}' }})")
    elif action == "minimize":
        _dispatch(f"hl.dsp.window.move({{ workspace = 'special:minimized', window = '{a}', follow = false }})")
    elif action == "restore":
        here = (core.hyprctl_json("activeworkspace") or {}).get("id", 1)
        _dispatch(f"hl.dsp.window.move({{ workspace = {here}, window = '{a}' }})")
        if overlapping and not w["floating"]:
            _place(a, _usual(_window(w["address"]) or w))
        if w["workspace"]["name"] == "special:parked" and not overlapping:
            _dispatch(f"hl.dsp.window.float({{action='disable', window='{a}'}})")
        for m in core.hyprctl_json("monitors") or []:
            name = m.get("specialWorkspace", {}).get("name")
            if name in ("special:minimized", "special:parked"):
                _dispatch(f"hl.dsp.workspace.toggle_special('{name.split(':')[1]}')")
        _dispatch(f"hl.dsp.focus({{ window = '{a}' }})")
    elif action == "focus":
        # Bring a window forward (from the app menu's window list), even one
        # hidden in the Dock.
        if (w.get("workspace") or {}).get("name") in ("special:minimized", "special:parked"):
            window("restore", w["address"])
        _dispatch(f"hl.dsp.focus({{ window = '{a}' }})", "hl.dsp.window.bring_to_top()")
    elif action == "fullscreen":
        _dispatch(f"hl.dsp.window.fullscreen({{ mode = 'fullscreen', window = '{a}' }})")
    elif action == "float":
        if overlapping and not w["floating"] and not w.get("fullscreen"):
            _place(a, _usual(w))
    elif action == "tuck":
        # A window dragged up under the menu bar hid its own title bar there,
        # with nothing left to grab it by. As on the Mac, it comes back down
        # so its title bar sits just below the menu bar. Only the height
        # changes; it stays where it was across the screen.
        if overlapping and w["floating"] and not w.get("fullscreen") and w["workspace"].get("id", 0) > 0:
            top = _usable(w)[1]
            if w["at"][1] < top:
                _dispatch(f"hl.dsp.window.move({{ x = {w['at'][0]}, y = {top}, window = '{a}' }})")
    elif action in ("zoom", "left", "right", "top", "bottom", "center"):
        zoomed = _zoomed()
        entry = zoomed.get(w["address"])
        if entry is not None and isinstance(entry, dict) != overlapping:
            zoomed.pop(w["address"])
        if overlapping:
            _arrange_floating(w, action, a, zoomed)
        elif action == "zoom":
            _zoom_tiled(w, a, zoomed)
        live = {c["address"] for c in core.hyprctl_json("clients") or []}
        ZOOMED.parent.mkdir(parents=True, exist_ok=True)
        tmp = ZOOMED.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({k: v for k, v in zoomed.items() if k in live}))
        tmp.replace(ZOOMED)
    else:
        raise SystemExit(
            "Usage: aurora-desktop window close|minimize|zoom|fullscreen|left|right|top|bottom|center|float|focus|restore|tuck [ADDRESS]"
        )


# --- the app menu ----------------------------------------------------------------
#
# The menu under the app's name in the menu bar (aurora-controlcenter
# --app-menu) does what macOS's app menu does, through these:
#   new-window   ⌘N in the app (a terminal opens a new one itself)
#   settings     the app's own settings (⌘, in most apps)
#   hide         sends all its windows to the Dock, like ⌘H
#   hide-others  hides every other app's windows on this desktop, like ⌥⌘H
#   show-all     brings every hidden window back to this desktop
#   quit         closes all its windows at once, like ⌘Q
#   force-quit   stops it straight away, for an app that stopped answering

# Apps whose settings open some other way than ⌘, (Ctrl + comma).
APP_SETTINGS = {
    "google-chrome": ["google-chrome-stable", "chrome://settings"],
    "foot": ["gnome-text-editor", str(core.HOME / ".config" / "foot" / "foot.ini")],
}
NEW_WINDOW = {
    "foot": ["foot"],
    "google-chrome": ["google-chrome-stable", "--new-window"],
    "org.gnome.Nautilus": ["nautilus", "--new-window"],
}


def _visible(c):
    return c.get("mapped", True) and not (c.get("workspace") or {}).get("name", "").startswith("special:")


def _send(a, mods, key):
    """Press a shortcut in one window: bring it forward first, then send it."""
    _dispatch(f"hl.dsp.focus({{ window = '{a}' }})",
              f"hl.dsp.send_shortcut({{ mods = '{mods}', key = '{key}', window = '{a}' }})")


def app(action, address=None):
    w = _window(address)
    if not w:
        return
    cls, a = w.get("class") or "", f"address:{w['address']}"
    clients = core.hyprctl_json("clients") or []
    mine = [c for c in clients if c.get("class") == cls and c.get("mapped", True)]
    hide = lambda c: f"hl.dsp.window.move({{ workspace = 'special:minimized', window = 'address:{c['address']}', follow = false }})"
    if action in ("new-window", "settings"):
        time.sleep(0.15)  # let the menu close, so the shortcut reaches the app
    if action == "new-window":
        if cls.lower() == "chatgpt":
            # Accelerator for the packaged Electron File > New Window item.
            _send(a, "CTRL + ALT + SHIFT", "n")
        elif cls in NEW_WINDOW:
            core.spawn(NEW_WINDOW[cls])
        else:
            _send(a, "CTRL", "n")
    elif action == "settings":
        if cls in APP_SETTINGS:
            path = Path(APP_SETTINGS[cls][-1])
            if path.is_absolute() and not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# foot (Terminal) settings: https://codeberg.org/dnkl/foot\n")
            core.spawn(APP_SETTINGS[cls])
        elif cls.startswith("dev.aurora."):
            core.spawn(["aurora-settings"])
        else:
            _send(a, "CTRL", "comma")
    elif action == "hide":
        if mine:
            _dispatch(*(hide(c) for c in mine if _visible(c)))
    elif action == "hide-others":
        ws = (w.get("workspace") or {}).get("id")
        others = [c for c in clients if c.get("class") != cls and _visible(c)
                  and (c.get("workspace") or {}).get("id") == ws]
        if others:
            _dispatch(*(hide(c) for c in others))
    elif action == "show-all":
        here = (core.hyprctl_json("activeworkspace") or {}).get("id", 1)
        hidden = [c for c in clients if (c.get("workspace") or {}).get("name") == "special:minimized"]
        if hidden:
            _dispatch(*(f"hl.dsp.window.move({{ workspace = {here}, window = 'address:{c['address']}', follow = false }})"
                        for c in hidden))
    elif action == "quit":
        if cls.lower() == "chatgpt":
            return _send(a, "CTRL", "q")
        _dispatch(*(f"hl.dsp.window.close({{ window = 'address:{c['address']}' }})" for c in mine))
    elif action == "force-quit":
        for pid in {c.get("pid") for c in mine if c.get("pid", 0) > 0}:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    else:
        raise SystemExit("Usage: aurora-desktop app new-window|settings|hide|hide-others|show-all|quit|force-quit [ADDRESS]")


# --- the Edit menu for apps that have no menus of their own ------------------------
#
# The same keys ⌘Z ⌘C ⌘V… send (hyprland.lua's app_key): Ctrl in apps, Ctrl +
# Shift in a terminal, and the old Insert keys in the Claude app.
EDIT_KEYS = {"undo": ("CTRL", "z"), "redo": ("CTRL + SHIFT", "z"), "cut": ("CTRL", "x"),
             "copy": ("CTRL", "c"), "paste": ("CTRL", "v"), "select-all": ("CTRL", "a"),
             "find": ("CTRL", "f"), "open": ("CTRL", "o"), "save": ("CTRL", "s"), "print": ("CTRL", "p"),
             "zoom-in": ("CTRL", "equal"), "zoom-out": ("CTRL", "minus"), "zoom-reset": ("CTRL", "0")}
TERMINALS = {"foot"}
TERMINAL_KEYS = {"undo": ("CTRL", "slash"), "cut": ("CTRL + SHIFT", "x"), "copy": ("CTRL + SHIFT", "c"),
                 "paste": ("CTRL + SHIFT", "v"), "select-all": ("CTRL + SHIFT", "a"),
                 "find": ("CTRL + SHIFT", "r")}
INSERT_APPS = {"com.anthropic.Claude"}
INSERT_KEYS = {"cut": ("SHIFT", "Delete"), "copy": ("CTRL", "Insert"), "paste": ("SHIFT", "Insert")}


def edit_keys(action, cls):
    if action not in EDIT_KEYS:
        raise SystemExit(f"Usage: aurora-desktop edit {'|'.join(EDIT_KEYS)} [ADDRESS]")
    if cls in TERMINALS:
        return TERMINAL_KEYS.get(action, EDIT_KEYS[action])
    if cls in INSERT_APPS:
        return INSERT_KEYS.get(action, EDIT_KEYS[action])
    return EDIT_KEYS[action]


def edit(action, address=None):
    w = _window(address)
    mods, key = edit_keys(action, (w or {}).get("class") or "")
    if w:
        time.sleep(0.15)  # let the menu close, so the keys reach the app
        _send(f"address:{w['address']}", mods, key)


def _switch(what, on):
    value = "on" if on else "off"
    if what == "wifi":
        cmd = ["nmcli", "radio", "wifi", value]
    elif what == "bluetooth":
        cmd = ["bluetoothctl", "power", value]
    elif what == "dnd":
        if core.load()["controlCenter"]["enabled"]:
            cmd = ["aurora-controlcenter", "--dnd", value]
        else:
            cmd = ["makoctl", "mode", "-a" if on else "-r", "do-not-disturb"]
    else:
        raise SystemExit("Usage: aurora-desktop switch wifi|bluetooth|dnd on|off")
    if core.ok(cmd, timeout=8).returncode:
        raise SystemExit(f"Could not switch {what} {value}.")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return
    cmd, args = argv[0], argv[1:]
    quiet = cmd == "refresh" and "--quiet" in args
    if quiet:
        args = [a for a in args if a != "--quiet"]

    if cmd == "display-report":
        print(core.display_report(core.hyprctl_json("monitors all")))
    elif cmd == "watch-display" and len(args) == 1:
        from . import display_preview
        display_preview.watch(args[0])
    elif cmd == "window-control":
        try:
            if len(args) == 2 and args[0] == "get":
                print(controls.get(args[1]))
            elif len(args) == 3 and args[0] == "set":
                controls.set_mode(args[1], args[2])
                refresh(["hyprland"])
            else:
                raise SystemExit("Use window-control get ID or window-control set ID auto|app|system|reset")
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise SystemExit(f"Window control change failed: {exc}") from exc
    elif cmd == "display-check":
        from . import retina
        retina.report()
    elif cmd == "doctor":
        from . import doctor
        doctor.run(args)
    elif cmd == "retina":
        from . import retina
        retina.launch(args)
    elif cmd == "generate":
        generate.generate(args or None)
    elif cmd == "session":
        session()
    elif cmd == "daylight":
        daylight()
    elif cmd == "refresh":
        refresh(args or None)
        if not quiet:
            print("Desktop refreshed.")
    elif cmd == "restart":
        restart(args or None)
    elif cmd == "run-part" and len(args) == 1:
        run_part(args[0])
    elif cmd in ("start", "stop"):
        if cmd == "start" and args:
            generate.generate(args)
        _manage(args, core.load(), cmd)
    elif cmd == "set":
        if len(args) != 2:
            raise SystemExit("Usage: aurora-desktop set KEY VALUE   (e.g. set dock.enabled false)")
        key, value = args[0], _parse(args[1])
        try:
            current = core.get(core.load(), key)
        except (KeyError, TypeError):
            raise SystemExit(f"There's no setting called {key}. `aurora-desktop get` lists them all.")
        numbers = (int, float)
        same_kind = (current is None or value is None or type(current) is type(value)
                     or (isinstance(current, numbers) and isinstance(value, numbers)
                         and not isinstance(value, bool) and not isinstance(current, bool)))
        if not same_kind:
            raise SystemExit(f"{key} should be like {json.dumps(current)}, not {json.dumps(value)}.")
        if key == "windows.style" and value == "tiled" and os.getenv("HYPRLAND_INSTANCE_SIGNATURE"):
            core.spawn(["aurora-settings", "--page", "tile"])
            return
        if key == "battery.chargeLimitPercent":
            from . import battery
            error = battery.apply_limit(value)
            if error:
                raise SystemExit(error)
            print(f"{key} = {json.dumps(value)}")
            return
        if key == "battery":
            raise SystemExit("Use battery.chargeLimitPercent.")
        try:
            core.set_value(key, value)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Could not save {key}: {exc}")
        if parts := core.parts_for(key):
            refresh(parts)
        print(f"{key} = {json.dumps(value)}")
    elif cmd == "reset":
        if len(args) != 1 or args[0] not in core.defaults()["settings"]:
            raise SystemExit("Usage: aurora-desktop reset SECTION")
        if args[0] == "battery":
            from . import battery
            error = battery.apply_limit(None, reset=True)
            if error:
                raise SystemExit(error)
            return
        core.reset_section(args[0])
        refresh(core.parts_for(args[0]))
    elif cmd == "get":
        s = core.load()
        print(json.dumps(core.get(s, args[0]) if args else s, indent=2))
    elif cmd == "panel":
        if core.load()["controlCenter"]["enabled"]:
            subprocess.Popen(["aurora-controlcenter"], start_new_session=True)
        else:
            subprocess.Popen(["aurora-settings"], start_new_session=True)
    elif cmd in ("restore-all", "reconcile"):
        from . import layout
        layout.restore(all_parked=cmd == "restore-all")
    elif cmd == "window":
        window(args[0] if args else "", args[1] if len(args) > 1 else None)
    elif cmd == "app":
        app(args[0] if args else "", args[1] if len(args) > 1 else None)
    elif cmd == "edit":
        edit(args[0] if args else "", args[1] if len(args) > 1 else None)
    elif cmd == "status":
        if args[:1] == ["notifications"]:
            print(_bell())
        else:
            print("true" if _status(args[0] if args else "") else "false")
    elif cmd == "switch":
        if len(args) > 2 or (len(args) == 2 and args[1] not in ("on", "off")):
            raise SystemExit("Expected on or off.")
        what = args[0] if args else ""
        on = args[1] == "on" if len(args) > 1 else not _status(what)
        _switch(what, on)
    elif cmd == "addon":
        addons.command(args)
    elif cmd == "settings":
        subprocess.Popen(["aurora-settings", *args], start_new_session=True)
    elif cmd == "lock-info":
        from . import lockinfo
        lockinfo.main()
    elif cmd == "lock":
        lock()
    elif cmd == "power":
        power(args[0] if args else "", now="--now" in args[1:])
    elif cmd == "force-quit":
        force_quit()
    elif cmd == "media":
        media(args[0] if args else "")
    elif cmd == "screenshot":
        screenshot(args[0] if args else "")
    else:
        raise SystemExit(f"Unknown command: {cmd}\n\n{__doc__.strip()}")


if __name__ == "__main__":
    main()
