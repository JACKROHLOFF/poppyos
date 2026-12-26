"""Shared preferences, services and theme for the PoppyOS desktop."""

from . import preferences, hw

import colorsys
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# Our apps' wrapper preloads gtk4-layer-shell for Aurora's popups. Nothing we
# start (the Dock, apps from the App Library) should inherit it: the Dock
# turns into a normal window if it does.
os.environ.pop("LD_PRELOAD", None)

HOME = Path.home()
REPO = Path(os.environ.get("AURORA_MAC_CONFIG_DIR", HOME / "aurora-mac-config"))
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "aurora"
SETTINGS_PATH = Path(os.environ.get("AURORA_SETTINGS", CONFIG / "settings.json"))
LEGACY_SETTINGS = None if "AURORA_SETTINGS" in os.environ else REPO / "nixos" / "settings.json"
STATE = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local" / "state")) / "aurora"
DEFAULTS_PATH = Path(__file__).with_name("defaults.json")
# The PoppyOS logo files (branding.nix).
BRANDING = Path(os.environ.get("POPPYOS_BRANDING", "/run/current-system/sw/share/poppyos"))

DESIGN = BRANDING / "design"
# The symbol on a window button (×, −, +): the same see-through dark on all
# three colours, in our apps' header bars and in other apps' title strips.
BUTTON_GLYPH = "00000080"

WALLPAPER_DIRS = [
    Path("/run/current-system/sw/share/backgrounds/nixos"),
    Path("/run/current-system/sw/share/backgrounds"),
    HOME / "Pictures" / "Wallpapers",
]
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}

# Apps' names in the menu bar where their own entry's name isn't the one
# you'd expect (window class pattern -> name).
APP_NAMES = {
    "^google-chrome$": "Chrome",
    "^org\\.gnome\\.Nautilus$": "Files",
    "^foot$": "Terminal",
    "^firefox$": "Firefox",
    "^dev\\.aurora\\.Settings$": "Settings",
    "^dev\\.aurora\\.Setup$": "Setup",
    "^dev\\.aurora\\.Launchpad$": "App Library",
    "^dev\\.aurora\\.Monitor$": "Activity Monitor",
    "^antigravity$": "Antigravity",
    "^com\\.anthropic\\.Claude$": "Claude",
    "^chatgpt$": "ChatGPT",
    "^org\\.gnome\\.DiskUtility$": "Disk Utility",
    "^org\\.gnome\\.baobab$": "Disk Usage",
    "^org\\.gnome\\.Calculator$": "Calculator",
    "^org\\.gnome\\.FileRoller$": "Archive Manager",
    "^org\\.gnome\\.Logs$": "System Logs",
    "^org\\.gnome\\.Papers$": "Document Viewer",
    "^org\\.gnome\\.font-viewer$": "Font Viewer",
    "^org\\.gnome\\.Characters$": "Characters",
    "^org\\.gnome\\.seahorse\\.Application$": "Passwords & Keys",
    "^com\\.github\\.finefindus\\.eyedropper$": "Color Picker",
    "^com\\.saivert\\.pwvucontrol$": "Audio Mixer",
}


def app_names():
    """{window class: app name} for every installed app, from its desktop entry."""
    try:
        from gi.repository import Gio
    except ImportError:
        return {}
    names = {}
    for a in Gio.AppInfo.get_all():
        if not isinstance(a, Gio.DesktopAppInfo) or not a.get_name():
            continue
        ident = (a.get_id() or "").removesuffix(".desktop")
        for key in (a.get_startup_wm_class(), ident):
            if key:
                names.setdefault(key, a.get_name())
    return names


def app_name(cls, names=None):
    """The name to show for a window's app, as macOS shows it in the menu bar."""
    cls = cls or ""
    for pattern, name in APP_NAMES.items():
        if re.match(pattern, cls):
            return name
    names = app_names() if names is None else names
    lower = {k.lower(): v for k, v in names.items()}
    return names.get(cls) or lower.get(cls.lower()) or cls[:1].upper() + cls[1:]


def defaults():
    with open(DEFAULTS_PATH) as f:
        return json.load(f)


def _merge(base, override):
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def read_preferences():
    return preferences.read(SETTINGS_PATH, LEGACY_SETTINGS, defaults()["settings"])


def load():
    return _merge(defaults()["settings"], read_preferences()[0])


def get(settings, dotted):
    node = settings
    for part in dotted.split("."):
        node = node[part]
    return node


def set_value(dotted, value):
    preferences.update(SETTINGS_PATH, LEGACY_SETTINGS, defaults()["settings"], dotted, value)


def reset_section(section):
    preferences.update(SETTINGS_PATH, LEGACY_SETTINGS, defaults()["settings"], section, None, reset=True)


def _valid_hex(value, fallback):
    if isinstance(value, str):
        v = value.lstrip("#").lower()
        if re.fullmatch(r"[0-9a-f]{6}", v):
            return v
    return fallback


def theme(settings=None):
    """The shared look, with the owner's accent colour."""
    settings = settings or load()
    t = copy.deepcopy(defaults()["theme"])
    c = t["colors"]
    mode = settings["appearance"]["theme"]
    with DEFAULTS_PATH.with_name("tokens.json").open() as source:
        tokens = json.load(source)
    palette = {v["name"]: v["value"][mode].lstrip("#") for v in tokens["color"]["tokens"]}
    t["palette"] = palette
    for section in ("radius", "spacing"):
        for v in tokens[section]["tokens"]:
            t[v["name"]] = int(v["value"].removesuffix("px"))
    t["shadow"] = {v["name"]: v["value"][mode] for v in tokens["shadow"]["tokens"]}
    for name, role in dict(base="paper", mantle="paper-side", crust="paper-side",
                           surface="paper-raised", surfaceHigh="button-paper", text="ink",
                           subtext="ink-soft", overlay="control-edge", red="careful-text",
                           yellow="goldfield", green="baby-blue", minimize="poppy-gold",
                           zoom="lupine").items():
        c[name] = palette[role]
    c["close"] = "f0501e"
    c["accent"] = _valid_hex(settings["appearance"].get("accent"), "7aa2f7")
    if c["accent"] == "fab387":  # pre-1.0 seed
        c["accent"] = palette["poppy"]
    # The owner's own colours (Settings → Appearance → Colours). Each one
    # left empty follows the theme: the outline a hairline, the title bar
    # the window's own paper (the design has no separate title strip), the
    # rest the base colour.
    own = settings["appearance"].get("colors") or {}

    def pick(key, fallback):
        return _valid_hex(own.get(key), fallback)
    c["outline"] = pick("outline", _mix(c["base"], c["text"], 0.22))
    c["outlineEnd"] = pick("outlineEnd", c["outline"])
    c["titleBar"] = pick("titleBar", c["base"])
    # Window buttons on a window that isn't in front turn gray (design: Window).
    c["buttonIdle"] = _mix(c["base"], c["text"], 0.22)
    c["menuBar"] = pick("menuBar", c["base"])
    c["dock"] = pick("dock", c["base"])
    c["panels"] = pick("panels", c["base"])
    c["folderColor"] = _valid_hex(settings["appearance"].get("folderColor"), palette.get("baby-blue", "5f95ee"))
    # Text on each colour the owner can pick: dark on light colours, light on
    # dark ones, whichever reads better (titleBarText, menuBarText...).
    for key in ("titleBar", "menuBar", "dock", "panels", "accent"):
        c[key + "Text"] = ink(c[key], "fdfbf6", "2b2620")
    if c["accent"] == palette["poppy"]:
        c["accentText"] = palette["on-poppy"]
    t["outline"] = {
        "width": max(1, min(3, int(own.get("outlineWidth") or 1))),
        "gradient": c["outlineEnd"] != c["outline"],
        "turning": bool(own.get("outlineTurning")),
    }
    # Compact rows are one small step shorter; every other size stays a token.
    t["row"] = t["control"] - (t["space"]["xs"] if settings["appearance"].get("density") == "compact" else 0)
    if not settings["appearance"]["roundedCorners"]:
        t["radius"] = 0
        t["radiusSmall"] = 4
    return t


def _luminance(hexv):
    """How bright a colour looks (WCAG relative luminance, 0 to 1)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hexv[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a, b):
    """WCAG contrast ratio between two colours: 1 (none) to 21 (black on white)."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def ink(background, light, dark):
    """The light or the dark text colour, whichever reads better on background."""
    return light if contrast(background, light) >= contrast(background, dark) else dark


# A filled button's 1 px edge is a shade darker than its fill (design: Button).
BUTTON_EDGES = {"poppy": "c95d06", "lupine": "4b3192", "careful": "8f1913"}


def button_edge(t, fill):
    """The edge for a button filled with `fill` (a palette name or the accent)."""
    p = t["palette"]
    colour = t["colors"]["accent"] if fill == "accent" else p[fill]
    if colour == p["poppy"]:
        return BUTTON_EDGES["poppy"]
    return BUTTON_EDGES.get(fill) or _mix(colour, "000000", 0.2)


def _mix(a, b, k):
    """Colour a moved k of the way towards colour b."""
    return "".join(f"{round(int(a[i:i + 2], 16) * (1 - k) + int(b[i:i + 2], 16) * k):02x}" for i in (0, 2, 4))


def on(t, surface):
    """The theme for things drawn on one of the theme's colours (\"menuBar\",
    \"dock\", \"panels\"...). On a light colour, text, dim text and the greys
    behind buttons turn dark, so everything on it stays readable. On a dark
    colour nothing changes."""
    c = t["colors"]
    bg = c[surface]
    if contrast(bg, c["text"]) >= 4.5:
        return t
    t = copy.deepcopy(t)
    c = t["colors"]
    c["crust"] = ink(bg, "ffffff", "17120c")
    c.update(text=c["crust"], subtext=_mix(bg, c["crust"], 0.7), overlay=_mix(bg, c["crust"], 0.5),
             surface=_mix(bg, c["crust"], 0.1), surfaceHigh=_mix(bg, c["crust"], 0.2))
    return t


def gtk_colors(t):
    """GTK CSS colour names (@accent, @base...) for every stylesheet."""
    return "".join(f"@define-color {k} #{v};\n" for k, v in t["colors"].items())


def px(t, name):
    """A size from the theme's layout scale: "md" -> 12, "edge" -> 8."""
    return t["space"][name] if name in t["space"] else t[name]


# --- talking to system services --------------------------------------------------
# Settings and Control Center both use these, so they behave the same way.

SYSTEM_BUS = "unix:path=/run/dbus/system_bus_socket"
# Tools that crash (abort with a core dump) instead of failing politely when
# the system message bus isn't there. bluez's bluetoothctl does: it never
# checks its D-Bus connection, so it dies inside libdbus.
_NEEDS_SYSTEM_BUS = {"bluetoothctl"}


def system_bus_up(env=None):
    """Whether the system message bus (D-Bus) answers right now.

    False in test sandboxes and while the system is shutting down, which is
    when bluetoothctl used to crash."""
    import socket
    address = (os.environ if env is None else env).get("DBUS_SYSTEM_BUS_ADDRESS") or SYSTEM_BUS
    for entry in address.split(";"):
        kind, _, rest = entry.partition(":")
        opts = dict(kv.split("=", 1) for kv in rest.split(",") if "=" in kv)
        if kind != "unix":
            if kind:
                return True  # tcp and friends: let the tool find out itself
            continue
        target = opts.get("path") or (("\0" + opts["abstract"]) if "abstract" in opts else None)
        if not target:
            continue
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.5)
        try:
            s.connect(target)
            return True
        except OSError:
            continue
        finally:
            s.close()
    return False


def _bus_missing(cmd):
    return bool(cmd) and os.path.basename(str(cmd[0])) in _NEEDS_SYSTEM_BUS and not system_bus_up()


def run(cmd, timeout=8):
    """A command's output, or "" if it failed."""
    if _bus_missing(cmd):
        return ""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ok(cmd, timeout=20):
    """Run a command and return the finished process (returncode, stdout, stderr)."""
    if _bus_missing(cmd):
        return subprocess.CompletedProcess(cmd, 1, "", "The system message bus isn't running.")
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


_WRAPPER_DROP_VARS = (
    "LD_PRELOAD",
    "GI_TYPELIB_PATH",
    "PYTHONPATH",
    "GDK_PIXBUF_MODULE_FILE",
    "GIO_EXTRA_MODULES",
)
_WRAPPER_STORE_RE = re.compile(
    r"^/nix/store/[^/]+-(?:aurora-apps|nwg-dock-hyprland|python3|gobject-introspection|"
    r"glib|gettext|gtk4|gtk\+3|gsettings-desktop-schemas)-"
)


def clean_env(env=None):
    """Environment for external apps: strips our Nix/GTK wrapper pollution so
    launched terminals, browsers and scripts never pin stale store paths."""
    cleaned = dict(os.environ if env is None else env)
    for var in _WRAPPER_DROP_VARS:
        cleaned.pop(var, None)
    for var in ("PATH", "XDG_DATA_DIRS"):
        raw = cleaned.get(var)
        if not raw:
            continue
        kept = [p for p in raw.split(":") if p and not _WRAPPER_STORE_RE.match(p)]
        if kept:
            cleaned[var] = ":".join(kept)
        else:
            cleaned.pop(var, None)
    return cleaned


def launch_context(display=None):
    """A Gdk/Gio AppLaunchContext with wrapper env vars cleaned for child apps."""
    from gi.repository import Gdk, Gio
    disp = display or Gdk.Display.get_default()
    ctx = disp.get_app_launch_context() if disp is not None else Gio.AppLaunchContext.new()
    cleaned = clean_env()
    for var in _WRAPPER_DROP_VARS:
        ctx.unsetenv(var)
    for var in ("PATH", "XDG_DATA_DIRS"):
        if var in cleaned:
            ctx.setenv(var, cleaned[var])
        else:
            ctx.unsetenv(var)
    return ctx


def spawn(cmd, cwd=None):
    """Start a program and forget about it."""
    subprocess.Popen(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=clean_env(),
    )


def copy_text(text):
    """Copy plain text to the Wayland clipboard so it survives window close."""
    if not os.environ.get("WAYLAND_DISPLAY"):
        return False
    wl_copy = shutil.which("wl-copy") or "/run/current-system/sw/bin/wl-copy"
    try:
        with tempfile.TemporaryFile() as data:
            data.write(text.encode("utf-8"))
            data.seek(0)
            subprocess.Popen(
                [wl_copy],
                stdin=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=clean_env(),
            )
        return True
    except OSError:
        return False


def hypr_eval(code):
    """Run Hyprland 0.57 Lua code and return True when the compositor confirms ok."""
    result = ok(["hyprctl", "eval", code], timeout=4)
    return result.returncode == 0 and result.stdout.strip() == "ok"


def send_hud(payload):
    """Deliver a JSON HUD message to the resident Control Center without spawning it."""
    result = ok([
        "busctl", "--user", "--auto-start=no", "call",
        "dev.aurora.ControlCenter", "/dev/aurora/ControlCenter",
        "org.freedesktop.Application", "ActivateAction",
        "sava{sv}", "hud", "1", "s", json.dumps(payload, separators=(",", ":")), "0",
    ], timeout=1.5)
    return result.returncode == 0


def force_kill_app(windows):
    """Force-quit only windows that still belong to the process shown in the picker."""
    commands = []
    for w in windows:
        address, pid = w.get("address"), w.get("pid")
        if not re.fullmatch(r"0x[0-9a-fA-F]+", address or "") or type(pid) is not int or pid <= 1:
            continue
        if pid == os.getpid() or w.get("class") in ("dev.aurora.ControlCenter", "dev.aurora.Launchpad"):
            continue
        commands.append(
            f"do local w = hl.get_window('address:{address}'); "
            f"if w and w.mapped and w.pid == {pid} then "
            f"hl.dispatch(hl.dsp.window.kill({{ window = 'address:{address}' }})) end end"
        )
    return bool(commands) and hypr_eval("; ".join(commands))


def execute_power(action):
    """Run a confirmed restart, shutdown, or logout without bypassing inhibitors."""
    if action == "logout":
        if hypr_eval("hl.dispatch(hl.dsp.exit())"):
            return True
        sid = os.environ.get("XDG_SESSION_ID")
        result = ok(["loginctl", "terminate-session", sid]) if sid else None
    elif action in ("restart", "shutdown"):
        method, verb = {"restart": ("Reboot", "reboot"), "shutdown": ("PowerOff", "poweroff")}[action]
        result = ok([
            "busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager", method, "b", "true",
        ], timeout=35)
        if result.returncode != 0:
            result = ok(["systemctl", verb], timeout=35)
    else:
        return False
    if result and result.returncode == 0:
        return True
    detail = result.stderr.strip() if result else ""
    ok(["notify-send", "-u", "critical", "PoppyOS", detail or f"Could not complete {action}."])
    return False


def hyprctl_json(what):
    try:
        return json.loads(run(["hyprctl", *what.split(), "-j"]) or "null")
    except json.JSONDecodeError:
        return None


def session_locked():
    """Hyprland 0.57 reports the compositor lock, independent of locker PID."""
    result = ok(["hyprctl", "-j", "locked"], timeout=0.4)
    if result.returncode == 0:
        try:
            state = json.loads(result.stdout)
            if isinstance(state, dict) and type(state.get("locked")) is bool:
                return state["locked"]
        except (ValueError, TypeError):
            pass
    return None


def nm_fields(line):
    """Decode both nmcli escapes, including a backslash immediately before a delimiter."""
    fields, value, escaped = [], [], False
    for char in line:
        if escaped:
            value.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(value))
            value = []
        else:
            value.append(char)
    return fields + ["".join(value)]


def wifi_join(ssid, password=None, *, hidden=False):
    # nmcli --ask reads from stdin when there is no controlling terminal.
    command = ["nmcli", "--wait", "35"]
    if password:
        command.append("--ask")
    command += ["dev", "wifi", "connect", ssid]
    if hidden:
        command += ["hidden", "yes"]
    try:
        result = subprocess.run(command, input=(password + "\n") if password else "",
                                capture_output=True, text=True, timeout=45, start_new_session=True)
        return subprocess.CompletedProcess(command, result.returncode, "", "")
    except (OSError, subprocess.SubprocessError, ValueError):
        return subprocess.CompletedProcess(command, 1, "", "")


def wifi_networks(rescan=False):
    """Networks in range, the connected one first: [(ssid, {inuse, signal, security})]."""
    out = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list",
               "--rescan", "yes" if rescan else "auto"], timeout=20)
    nets = {}
    for line in out.splitlines():
        fields = nm_fields(line)
        if len(fields) != 4:
            continue
        inuse, ssid, signal, security = fields
        if not ssid or not signal.isdecimal():
            continue
        sig = min(int(signal), 100)
        prev = nets.get(ssid)
        if not prev or inuse == "*" or (sig > prev["signal"] and not prev["inuse"]):
            nets[ssid] = {"inuse": inuse == "*", "signal": sig, "security": security}
    return sorted(nets.items(), key=lambda kv: (not kv[1]["inuse"], -kv[1]["signal"]))


def wifi_saved():
    """Names of Wi-Fi networks this Mac has joined before."""
    return {fields[0] for line in run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"]).splitlines()
            if len(fields := nm_fields(line)) == 2 and fields[1] == "802-11-wireless"}


def _duration(text):
    """upower's "3.2 hours" or "45.0 minutes" in everyday words, or "" if unknown."""
    try:
        amount, unit = text.split()[:2]
        minutes = float(amount.replace(",", ".")) * {"hours": 60, "minutes": 1, "days": 1440}[unit]
    except (ValueError, KeyError):
        return ""
    hours, minutes = divmod(round(minutes), 60)
    if not hours and not minutes:
        return ""
    words = []
    if hours:
        words.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes:
        words.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    return " ".join(words)


def battery_facts(info):
    """What the Battery menu says, from `upower -i` of the battery.

    {"percent": 0 to 100 or None, "source": a line, "time": a line or "", "low": bool}"""
    field = lambda name: next((l.split(":", 1)[1].strip() for l in info.splitlines()
                               if l.strip().startswith(name + ":")), "")
    try:
        percent = round(float(field("percentage").rstrip("%").replace(",", ".")))
    except ValueError:
        percent = None
    state = field("state")
    charging = state in ("charging", "pending-charge")
    on_battery = state in ("discharging", "pending-discharge")
    if charging:
        source = "Charging"
    elif on_battery:
        source = "Power Source: Battery"
    elif state == "fully-charged":
        source = "Fully Charged"
    else:
        source = "Power Source: Power Adapter"
    time_left = _duration(field("time to full" if charging else "time to empty"))
    if time_left:
        time_left = f"Full in about {time_left}" if charging else f"About {time_left} left"
    low = percent is not None and percent < 20 and on_battery
    return {"percent": percent, "source": source, "time": time_left, "low": low}


def wifi_level(signal):
    """The signal-strength icon for a 0-100 signal."""
    level = "excellent" if signal > 75 else "good" if signal > 50 else "ok" if signal > 25 else "weak"
    return f"network-wireless-signal-{level}-symbolic"


def _is_internal_sink(nid, name):
    """True for PipeWire internal placeholder sinks (e.g. speakerguardd hold)."""
    if "speaker protection hold" in name.lower():
        return True
    info = run(["wpctl", "inspect", nid], timeout=2)
    return ('media.class = "Audio/Sink/Internal"' in info
            or 'node.name = "sgv2.hold.' in info)


def wpctl_nodes(kind):
    """Sinks or Sources from `wpctl status`: [(id, name, is_default)].

    Filters count too: the Mac's tuned microphone and the Focus Stereo
    output are filter chains, which wpctl lists under "Filters", by their
    internal name, so their readable name comes from `wpctl inspect`.
    """
    audio = run(["wpctl", "status"]).split("Video")[0]
    nodes = []
    m = re.search(rf"{kind}:\n(.*?)(?:\n\s*[│├└]─|\n\n)", audio, re.S)
    if m:
        for line in m.group(1).splitlines():
            n = re.search(r"(\*)?\s+(\d+)\.\s+(.+?)\s+\[vol", line)
            if n:
                nid, name, default = n.group(2), n.group(3).strip(), bool(n.group(1))
                if kind == "Sinks" and _is_internal_sink(nid, name):
                    continue
                nodes.append((nid, name, default))
    media_class = {"Sinks": "Audio/Sink", "Sources": "Audio/Source"}.get(kind)
    f = re.search(r"Filters:\n(.*?)(?:\n\s*[│├└]─|\n\n)", audio, re.S)
    if media_class and f:
        for line in f.group(1).splitlines():
            n = re.search(rf"(\*)?\s+(\d+)\.\s+(\S+)\s+\[{media_class}\]", line)
            if n:
                if kind == "Sinks" and _is_internal_sink(n.group(2), n.group(3)):
                    continue
                info = run(["wpctl", "inspect", n.group(2)])
                d = re.search(r'node\.description = "(.*)"', info)
                nodes.append((n.group(2), d.group(1) if d else n.group(3), bool(n.group(1))))
    return nodes


def enrolled_fingerprints(user=None):
    """Whether `user` has any enrolled Touch ID prints: True, False, or None if unknown."""
    user = user or os.environ.get("USER") or ""
    if not user:
        return None
    res = ok(["fprintd-list", user], timeout=3)
    out = res.stdout + "\n" + res.stderr
    if re.search(r"-\s*#\d+:", out):
        return True
    if res.returncode == 0 and "no fingers enrolled" in out.lower():
        return False
    return None


def fprint_enroll_stages(default=10):
    """Read the reader's `num-enroll-stages` from fprintd over D-Bus (37 on J616)."""
    res = ok([
        "busctl", "--system", "get-property",
        "net.reactivated.Fprint", "/net/reactivated/Fprint/Device/0",
        "net.reactivated.Fprint.Device", "num-enroll-stages",
    ], timeout=3)
    m = re.search(r"\bi\s+(\d+)\b", res.stdout)
    if m:
        stages = int(m.group(1))
        if stages > 0:
            return stages
    return default


def classify_fprint_error(output, returncode, cancelled=False):
    """Turn fprintd / Polkit failure output into a plain-language reason without
    ever recommending destructive resets."""
    if cancelled or (returncode is not None and returncode < 0):
        return ("cancelled", "Canceled")
    text = (output or "").lower()
    if "no agent is available" in text or "no authentication agent" in text:
        return ("no-agent", "Authentication prompt unavailable. Restart the authentication agent or log out and back in.")
    if "alreadyinuse" in text or "already claimed" in text:
        return ("busy", "Touch ID sensor is busy (another prompt or lock screen is using it). Try again in a moment.")
    if "nosuchdevice" in text or "no devices available" in text or "list_devices failed" in text:
        return ("unavailable", "Touch ID sensor is unavailable right now.")
    if "enroll-data-full" in text or "data_full" in text or "no space" in text or "storage is full" in text:
        return ("full", "Touch ID storage is full. No existing prints were removed.")
    if "enroll-duplicate" in text:
        return ("duplicate", "That finger is already saved.")
    if "notauthorized" in text or "permissiondenied" in text or "authorization denied" in text or "not authorized" in text:
        return ("denied", "Permission denied. Authentication is required to change fingerprints.")
    if "noenrolledprints" in text or "no fingerprints enrolled" in text:
        return ("no-prints", "No fingerprints are saved yet.")
    return ("failed", "Couldn't complete Touch ID operation.")


def display_report(monitors):
    """The built-in screen's mode and what Hyprland says about it, in one line each.

    The refresh rate is the mode's top rate. With adaptive refresh on, the
    panel goes slower when nothing moves, which Hyprland can't report.
    """
    panel = next((m for m in monitors or [] if hw.internal(m.get("name")) and not m.get("disabled")), None)
    if not panel:
        return "The built-in display is off."
    scale = panel.get("scale") or 1
    w, h = panel.get("width", 0), panel.get("height", 0)
    mode = (f"{w} × {h} at {panel.get('refreshRate', 0):g} Hz · {scale:g}× · "
            f"looks like {round(w / scale)} × {round(h / scale)}")
    vrr = {True: "on", False: "off"}.get(panel.get("vrr"), "unknown")
    hdr = "HDR capable" if (panel.get("hardwareDetails") or {}).get("hdr") else "SDR"
    preset = panel.get("colorManagementPreset") or "unknown"
    # Hyprland's preset names, as the Color profile row spells them.
    preset = {"srgb": "sRGB", "dp3": "Display P3", "wide": "wide gamut", "edid": "from the display",
              "hdr": "HDR", "hdredid": "HDR from the display", "auto": "automatic"}.get(preset, preset)
    return f"{mode}\nAdaptive refresh {vrr} · {hdr} · {preset} color"


def volume(target="@DEFAULT_AUDIO_SINK@"):
    """(volume 0-100, muted) of a sink, source or app."""
    out = run(["wpctl", "get-volume", target])
    m = re.search(r"Volume: ([\d.]+)", out)
    return (min(float(m.group(1)) * 100, 100.0) if m else 50.0), "MUTED" in out


def panel_command(*args):
    # A missing panel must never redirect a brightness write to a keyboard LED.
    panel = hw.backlight()
    return ["brightnessctl", "-c", "backlight"] + (["-d", panel.name] if panel else []) + list(args)


def brightness():
    """Current screen brightness percentage (0-100)."""
    parts = run(panel_command("-m")).strip().split(",")
    if len(parts) > 3:
        try:
            value = float(parts[3].rstrip("%"))
            return value if 0 <= value <= 100 else None
        except ValueError:
            pass
    return None


def osd_icon(kind, value=0.0, muted=False):
    """Symbolic icon name for a volume, brightness, mic, or dnd OSD pill."""
    if kind == "volume":
        if muted or value <= 0:
            return "audio-volume-muted-symbolic"
        if value < 34:
            return "audio-volume-low-symbolic"
        if value < 68:
            return "audio-volume-medium-symbolic"
        return "audio-volume-high-symbolic"
    if kind == "brightness":
        return "display-brightness-symbolic"
    if kind == "mic":
        return "microphone-sensitivity-muted-symbolic" if muted else "audio-input-microphone-symbolic"
    return "notifications-disabled-symbolic"


def switcher_slice(items, selected_address, limit=9):
    """Return (index, visible_slice) keeping the selected app centered in a window of `limit`."""
    index = next((i for i, item in enumerate(items) if item.get("address") == selected_address), None)
    if index is None:
        return None, []
    start = max(0, min(index - limit // 2, len(items) - limit))
    return index, items[start:start + limit]


# Do Not Disturb and how many notifications are waiting. The Control Center
# writes it; the menu bar's bell and Settings read it.
NOTIFICATIONS = STATE / "notifications.json"


def notification_state():
    try:
        return {"count": 0, "dnd": False, **json.loads(NOTIFICATIONS.read_text())}
    except (OSError, json.JSONDecodeError):
        return {"count": 0, "dnd": False}


# Which parts of the desktop each group of settings touches, so a change
# only restarts what it has to. "system" applies the authorized charge limit only.
PARTS_FOR = {
    "display": ["hyprland"],
    "input": ["hyprland"],
    "windows": ["hyprland"],
    "motion": ["hyprland"],
    "motion.enabled": ["hyprland", "bar", "dock", "wallpaper", "icons", "launchpad"],
    "motion.intensity": ["hyprland", "dock", "wallpaper"],
    "motion.speed": ["hyprland", "dock"],
    "motion.messageSpeed": [], "motion.messageStrength": [],
    "motion.switchSpeed": [], "motion.switchStrength": [],
    "appearance.switchStyle": [],
    "appearance.signs": ["notifications"],
    "appearance.density": ["launchpad", "notifications", "gtk"],
    "appearance.wording": [],
    "appearance.recolorApps": ["gtk"],
    "appearance.folderColor": ["icons", "gtk"], "appearance.folderShape": ["icons", "gtk"],
    "appearance.chartColors": [],
    "motion.sliderSpeed": [], "motion.sliderStrength": [],
    "motion.notchSpeed": [], "motion.notchStrength": [],
    "motion.launchSpeed": ["dock"], "motion.launchStrength": ["dock"],
    "motion.listSpeed": [], "motion.listStrength": [],
    "motion.waitSpeed": [], "motion.waitStrength": [], "appearance.waitStyle": [],
    "motion.progressSpeed": [], "motion.progressStrength": [],
    "motion.foldSpeed": [], "motion.foldStrength": [],
    "motion.dockSpeed": ["dock"], "motion.dockStrength": ["dock"],
    "motion.inkSpeed": [], "motion.inkStrength": [],
    "motion.washSpeed": [], "motion.washStrength": [],
    "appearance.wallpaper": ["wallpaper", "bar"],
    "appearance.daylight": ["wallpaper", "bar"],
    "appearance.theme": ["hyprland", "bar", "dock", "notifications", "icons", "wallpaper", "launchpad"],
    "appearance": ["hyprland", "bar", "dock", "notifications", "icons"],
    "topBar": ["bar"],
    "dock": ["dock"],
    "desktopIcons": ["icons"],
    "controlCenter": ["notifications", "bar"],
    "lock": ["idle"],
    "battery": ["system"],
    "launchpad": [],
    "updates": [],
    # Hyprland too: an add-on's key works only while it's on.
    "addons": ["hyprland", "addons"],
}


def parts_for(dotted):
    best = ""
    for prefix in PARTS_FOR:
        if (dotted == prefix or dotted.startswith(prefix + ".")) and len(prefix) > len(best):
            best = prefix
    return PARTS_FOR.get(best, ["hyprland", "bar", "dock", "notifications", "wallpaper", "idle", "icons"])


def own_bar(s):
    """Our own menu bar (topbar.py), or Waybar when the owner or a fix needs it."""
    return s["topBar"].get("engine", "poppy") != "waybar"


def daylight_blend(s):
    appearance, motion = s["appearance"], s["motion"]
    return (hasattr(os, "timerfd_create") and appearance["daylight"] and motion["enabled"]
            and motion["intensity"] != "quiet" and appearance["wallpaper"] in pairs("light"))


def wallpaper_mode(s):
    from datetime import datetime
    if not s["appearance"]["daylight"]:
        return s["appearance"]["theme"]
    now = datetime.now()
    (dawn_start, dawn_end), (dusk_start, dusk_end) = twilight(now.date())
    # Light from the middle of dawn to the middle of dusk, as the blend crosses over.
    return "light" if (dawn_start + dawn_end) // 2 <= now.hour * 60 + now.minute < (dusk_start + dusk_end) // 2 else "dark"


def pairs(mode):
    folder = DESIGN / "Wallpapers"
    return {p.stem.removesuffix("-light"): p.with_name(p.name.replace("-light", "-" + mode))
            for p in sorted(folder.glob("*-light.jpg")) if p.with_name(p.name.replace("-light", "-dark")).exists()}


def wallpapers():
    """Every wallpaper on the system and in ~/Pictures/Wallpapers, by name."""
    found = {}
    for d in WALLPAPER_DIRS:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.suffix.lower() in IMAGE_SUFFIXES and p.is_file():
                name = p.stem
                for prefix in ("nix-wallpaper-", "nixos-wallpaper-"):
                    if name.startswith(prefix):
                        name = name[len(prefix):]
                found.setdefault(name, p)
    return found


def wallpaper_path(settings):
    choice = settings["appearance"]["wallpaper"]
    p = Path(os.path.expanduser(choice))
    if p.is_absolute() and p.is_file():
        return p
    found = {**wallpapers(), **pairs(wallpaper_mode(settings))}
    if choice in found:
        return found[choice]
    return next(iter(found.values()), None)


# -- Choices from Setup --------------------------------------------------------------

# The five signs that may stand without their word (FlowerSigns spec). The list is fixed.
SOLO_SIGNS = {"sleep": "poppy-closed", "sound": "bluebell", "battery": "lupine",
              "nightlight": "evening-primrose", "messages": "shooting-star"}
SETUP_MARK = STATE / "setup.json"


def signs(settings):
    """words, both or flowers. An older `flowers: false` still means words."""
    appearance = settings["appearance"]
    if not appearance.get("flowers", True):
        return "words"
    return appearance.get("signs", "both")


def set_signs(value):
    """Keep the older on/off switch in step, for parts that only read it."""
    set_value("appearance.signs", value)
    set_value("appearance.flowers", value != "words")


def words(settings, plain, playful):
    """The plain sentence, or the playful one. Both must say the same fact."""
    return playful if settings["appearance"].get("wording", "playful") == "playful" else plain


def setup_done():
    return SETUP_MARK.exists()


def mark_setup(choices=None):
    """Remember that Setup was seen, and what was picked there, privately."""
    STATE.mkdir(parents=True, exist_ok=True)
    preferences.atomic_write(SETUP_MARK, json.dumps({"choices": choices or {}}, indent=1))


CHART_ORDER = ["poppy", "lupine", "goldfield", "baby-blue", "shooting-star", "bluebell", "paintbrush"]


def chart_color(t, settings, key):
    """A chart colour from the meadow, or shades of the accent when chosen."""
    c = {**t["colors"], **t["palette"]}
    if settings["appearance"].get("chartColors", "meadow") != "accent":
        return c.get(key, c["accent"])
    rank = CHART_ORDER.index(key) if key in CHART_ORDER else 0
    return _mix(c["accent"], c["base"], min(0.6, 0.22 * rank))


# The folder, drawn as the design draws it (components/bundle.js, "pocket"):
# a back with a tab, a sheet of paper, and a straight pocket whose blue fades
# to baby blue eyes' white centre low on the front.
FOLDER_BLUE = "5f95ee"
_POCKET = ("M9 47C9 42 12 39 17 38.6C28 37.7 38 38.1 45 39.6C47.5 40.2 49 40.7 50 41.8C51 40.7 52.5 40.2 55 39.6"
           "C62 38.1 72 37.7 83 38.6C88 39 91 42 91 47V78C91 84 88 87 82 87H18C12 87 9 84 9 78Z")
_LIP = ("M9 47C9 42 12 39 17 38.6C28 37.7 38 38.1 45 39.6C47.5 40.2 49 40.7 50 41.8C51 40.7 52.5 40.2 55 39.6"
        "C62 38.1 72 37.7 83 38.6C88 39 91 42 91 47V49.2C91 44.5 88 41.8 83 41.3C72 40.4 62 40.8 55.5 42.3"
        "C53 42.9 51.5 43.5 50 45C48.5 43.5 47 42.9 44.5 42.3C38 40.8 28 40.4 17 41.3C12 41.8 9 44.5 9 49.2Z")
_VEINS = ("M50 90C50 72 50 60 50 47M49 89C46 74 42 60 37 45M51 89C54 74 58 60 63 45M47 89C39 76 31 62 22 47"
          "M53 89C61 76 69 62 78 47M45 89C33 79 22 70 10 60M55 89C67 79 78 70 90 60M43 90C31 85 20 81 9 77"
          "M57 90C69 85 80 81 91 77")
_DOTS = ('<ellipse cx="43" cy="74" rx="1.1" ry="1.5" transform="rotate(-18 43 74)"/>'
         '<ellipse cx="57" cy="74" rx="1.1" ry="1.5" transform="rotate(18 57 74)"/>'
         '<ellipse cx="50" cy="70" rx="1.1" ry="1.6"/><circle cx="36.5" cy="79" r="1"/>'
         '<circle cx="63.5" cy="79" r="1"/><circle cx="46.5" cy="79.5" r=".8"/><circle cx="53.8" cy="80" r=".8"/>')


def _tint(shade, front):
    """One of the folder's blues, moved to the colour the owner chose. Pale
    shades stay pale, so the centre is white whatever the colour."""
    if front == FOLDER_BLUE:
        return shade
    def hls(v):
        return colorsys.rgb_to_hls(*(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    (h0, l0, s0), (h1, l1, s1), (h, l, s) = hls(FOLDER_BLUE), hls(front), hls(shade)
    light = l * l1 / l0 if l < l0 else 1 - (1 - l) * (1 - l1) / (1 - l0)
    rgb = colorsys.hls_to_rgb((h + h1 - h0) % 1, light, min(1, s * s1 / s0))
    return "".join(f"{round(v * 255):02x}" for v in rgb)


def folder_svg(front, size, plain=False):
    """A folder for showing at `size` px. Below 40 px the dots go, below 24 px
    the veins too (design: Folder). A plain pocket never has either."""
    def c(shade):
        return "#" + _tint(shade, front)
    petal = "".join(f'<stop offset="{at}" stop-color="{c(v)}"/>' for at, v in
                    ((0, "ffffff"), (.22, "f5faff"), (.42, "b6d3fb"), (.66, "6fa3f3"), (1, "447de0")))
    marks = ""
    if not plain and size >= 24:
        marks = (f'<g clip-path="url(#c)"><path class="veins" d="{_VEINS}" stroke="{c("2a5cc4")}" '
                 'stroke-opacity=".26" stroke-width=".9" fill="none" stroke-linecap="round"/>')
        if size >= 40:
            marks += f'<g class="dots" fill="{c("343c86")}" opacity=".62">{_DOTS}</g>'
        marks += "</g>"
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100"><defs>'
            f'<linearGradient id="b" gradientUnits="userSpaceOnUse" x1="20" y1="10" x2="80" y2="60">'
            f'<stop offset="0" stop-color="{c("5b8eea")}"/><stop offset="1" stop-color="{c("2f5fc4")}"/></linearGradient>'
            f'<radialGradient id="p" gradientUnits="userSpaceOnUse" cx="50" cy="92" r="76">{petal}</radialGradient>'
            f'<clipPath id="c"><path d="{_POCKET}"/></clipPath></defs>'
            '<path d="M9 25C9 20 13 17 18 17H36C39 17 41 18 43 20L48 25H82C88 25 91 28 91 34V60H9Z" fill="url(#b)"/>'
            '<path d="M22 29H79C80.5 29 82 30.5 82 32V66H19V32C19 30.5 20.5 29 22 29Z" fill="#fffdf6"/>'
            f'<path d="{_POCKET}" fill="url(#p)"/>{marks}<path d="{_LIP}" fill="{c("dceaff")}"/></svg>\n')


def folder_look(settings):
    """The owner's folder: its colour, and whether it's a plain pocket."""
    appearance = settings["appearance"]
    return _valid_hex(appearance.get("folderColor"), FOLDER_BLUE), appearance.get("folderShape", "flower") == "plain"


def folder_icon(settings, size):
    """The owner's folder at one size, as a file GTK can load."""
    front, plain = folder_look(settings)
    svg = folder_svg(front, size, plain)
    # Named after the drawing itself, so a new design replaces the old file.
    path = STATE / "icons" / f"folder-{hashlib.sha256(svg.encode()).hexdigest()[:12]}.svg"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        preferences.atomic_write(path, svg)
    return path


# -- Dawn and dusk ----------------------------------------------------------------------

# The reference hours from the design (minutes after midnight), used when the
# time zone gives no usable place: 05:40–07:20 and 17:10–19:20.
REFERENCE_TWILIGHT = ((340, 440), (1030, 1160))
DAWN_HALF, DUSK_HALF = 50, 65  # the same widths, centred on sunrise and sunset


def _zone_name():
    zone = os.environ.get("TZ", "").lstrip(":")
    if not zone:
        try:
            zone = os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
        except (IndexError, OSError):
            return None
    return zone


def zone_place(zone=None):
    """Latitude and longitude of the time zone's own city, from tzdata. No location lookup."""
    zone = zone or _zone_name()
    if not zone:
        return None
    # zone1970.tab leaves out zones that became links (Europe/Amsterdam,
    # Europe/Oslo, Asia/Kuwait...); zone.tab still lists them with their own city.
    for folder in (os.environ.get("TZDIR"), "/etc/zoneinfo", "/usr/share/zoneinfo"):
        for name in ("zone1970.tab", "zone.tab"):
            try:
                lines = (Path(folder or "/nonexistent") / name).read_text().splitlines()
            except OSError:
                continue
            for line in lines:
                fields = line.split("\t")
                if len(fields) >= 3 and not line.startswith("#") and fields[2] == zone:
                    m = re.fullmatch(r"([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?", fields[1])
                    if not m:
                        return None
                    lat = int(m[2]) + int(m[3]) / 60 + int(m[4] or 0) / 3600
                    lon = int(m[6]) + int(m[7]) / 60 + int(m[8] or 0) / 3600
                    return (lat if m[1] == "+" else -lat, lon if m[5] == "+" else -lon)
    return None


def sun_times(lat, lon, day, offset_minutes):
    """Local sunrise and sunset in minutes after midnight (NOAA's simple formula), or None."""
    import math
    gamma = 2 * math.pi / 365 * (day.timetuple().tm_yday - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                   - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    phi = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1 <= x <= 1:
        return None  # the sun doesn't rise or set today
    ha = math.degrees(math.acos(x))
    rise = 720 - 4 * (lon + ha) - eq + offset_minutes
    set_ = 720 - 4 * (lon - ha) - eq + offset_minutes
    return rise, set_


def twilight(day=None):
    """((dawn start, dawn end), (dusk start, dusk end)) in local minutes for `day`.

    Centred on the time zone city's sunrise and sunset. Anything unusual (no
    zone, polar day, a zone far from its city) falls back to the reference hours.
    """
    from datetime import date, datetime, time as dtime
    day = day or date.today()
    zone = _zone_name()
    place = zone_place(zone)
    if not place:
        return REFERENCE_TWILIGHT
    try:
        from zoneinfo import ZoneInfo
        noon = datetime.combine(day, dtime(12), tzinfo=ZoneInfo(zone))
    except (ImportError, ValueError, OSError, KeyError):
        noon = datetime.combine(day, dtime(12)).astimezone()
    times = sun_times(*place, day, noon.utcoffset().total_seconds() / 60)
    if not times:
        return REFERENCE_TWILIGHT
    rise, set_ = (round(t) for t in times)
    if not (240 <= rise <= 600 and 900 <= set_ <= 1320):
        return REFERENCE_TWILIGHT
    return (rise - DAWN_HALF, rise + DAWN_HALF), (set_ - DUSK_HALF, set_ + DUSK_HALF)
