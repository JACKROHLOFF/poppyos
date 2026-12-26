"""PoppyOS hardware contract, runtime side (`poppyos-hw`).

The NixOS module hw-contract.nix decides at build time which part of the base
provides each capability and writes /etc/poppyos/hw/contract.json. This module
is the runtime half:

* it reads that table, so apps ask "who provides speaker protection here?"
  instead of assuming Aurora;
* it finds kernel devices by what they are (a power supply of type Battery, an
  IIO light sensor) instead of by Aurora's driver names, so the same code runs
  on any Asahi-derived kernel;
* `check()` turns the table into a conformance test: every provider has a
  probe (units that must be active, paths that must exist), so Doctor can say
  "this base promised X and X is working" or "X is missing on this base".

Everything reads below POPPYOS_SYSROOT when that is set, which is how the
tests run it against fake /sys and /etc trees.
"""

import json
import re
import os
import subprocess
import sys
from pathlib import Path

CONTRACT = "etc/poppyos/hw/contract.json"

# How to tell that a provider is really working. Units are checked with
# systemctl; paths are relative to the system root. A provider with no entry is
# reported as unverified until it can be checked at runtime.
PROBES = {
    "NetworkManager": {"units": ["NetworkManager.service"]},
    "bluez": {"units": ["bluetooth.service"]},
    "udisks2": {"units_loaded": ["udisks2.service"]},
    "bolt": {"units_loaded": ["bolt.service"]},
    "pipewire": {"user_units": ["pipewire.service", "wireplumber.service"]},
    "aurora-camera-denoise": {"user_units": ["aurora-camera-denoise.service"]},
    "aurora-userpages": {"paths": ["run/current-system/sw/bin/userpages"]},
    "speakerguardd-v2": {"units": ["speakerguardd-v2.service"]},
    "speakersafetyd": {"units": ["speakersafetyd.service"]},
    "aurora-speaker-upgrade": {"units_loaded": ["aurora-speaker-upgrade.service"]},
    "upower": {"units": ["upower.service"], "battery": True},
    "kernel-sysfs": {"battery": True},
    "power-profiles-daemon": {"units": ["power-profiles-daemon.service"]},
    "tuned": {"units": ["tuned.service"]},
    "aurora-power-budget": {"units": ["aurora-power-budget.service"]},
    "aurora-kbd-light": {"units": ["aurora-kbd-light.service"]},
    "aurora-panel-nits": {"units": ["aurora-panel-nits.service"]},
    "aurora-flatpak-gl": {"units_loaded": ["aurora-flatpak-gl.service"]},
    "aurora-sep": {"units": ["aurora-sep.service"]},
    "aurora-update": {"paths": ["run/current-system/sw/bin/aurora-update"]},
    "nixos-rebuild": {"paths": ["run/current-system/sw/bin/nixos-rebuild"]},
}

# Units each provider owns, so Doctor can leave out units that belong to a part
# this base does not have instead of reporting them as broken.
UNITS_BY_PROVIDER = {
    "speakerguardd-v2": ["speakerguardd-v2.service", "speakerguardd-v2-session.service"],
    "aurora-speaker-upgrade": ["aurora-speaker-upgrade.service"],
    "aurora-power-budget": ["aurora-power-budget.service", "aurora-power-modes.service"],
    "aurora-kbd-light": ["aurora-kbd-light.service"],
    "aurora-panel-nits": ["aurora-panel-nits.service", "aurora-display-light.service"],
    "aurora-sep": ["aurora-sep.service", "aurora-sep-ready.service", "aurora-touchid-boot.service"],
    "aurora-flatpak-gl": ["aurora-flatpak-gl.service", "aurora-flatpak-gl-user.service", "poppyos-flatpak-gl-user.service"],
    "aurora-camera-denoise": ["aurora-camera-denoise.service"],
}


def root():
    return Path(os.environ.get("POPPYOS_SYSROOT", "/"))


def _read(path):
    try:
        return Path(path).read_text().strip()
    except (OSError, UnicodeError):
        return None


def load():
    """The build-time table, or an empty one on a system built before it existed."""
    raw = _read(root() / CONTRACT)
    if raw:
        try:
            data = json.loads(raw)
            if (isinstance(data, dict) and data.get("version") == 1
                    and isinstance(data.get("base"), str)
                    and isinstance(data.get("capabilities"), dict)
                    and all(v is None or isinstance(v, str) for v in data["capabilities"].values())
                    and isinstance(data.get("missing", []), list)
                    and all(isinstance(v, str) for v in data.get("missing", []))):
                return data
        except json.JSONDecodeError:
            pass
    return {"version": 0, "base": "unknown", "capabilities": {}, "missing": []}


def provider(capability, contract=None):
    return (contract or load())["capabilities"].get(capability)


def supported(capability):
    """Old generations have no contract. Preserve their discovery behavior."""
    contract = load()
    return not contract["version"] or bool(provider(capability, contract))


DEVICES = Path(__file__).with_name("devices.json")


def device():
    """What PoppyOS knows about this machine's built-in screen: its size in
    pixels, its sharpest scale and the camera notch. Every value that belongs
    to one model of Mac lives in devices.json, keyed by the device tree's
    "compatible" name, so another model needs only a new entry there.
    POPPYOS_DEVICE picks one by hand; an unknown machine gets the default,
    marked known: False, so nothing breaks while its entry is missing."""
    data = json.loads(DEVICES.read_text())
    names = [os.environ.get("POPPYOS_DEVICE", "")]
    names += (_read(root() / "proc/device-tree/compatible") or "").split("\0")
    known = next((n for n in names if n in data["devices"]), None)
    profile = dict(data["devices"][known or data["default"]])
    profile.update(id=known or data["default"], known=known is not None)
    return profile


def panel_size(profile=None):
    """The built-in screen in logical pixels at its own scale, e.g. (1728, 1117)."""
    p = (profile or device())["panel"]
    return round(p["width"] / p["scale"]), round(p["height"] / p["scale"])


def internal(name):
    return (name or "").startswith(("eDP-", "DSI-", "LVDS-"))


def panel_name():
    for connector in sorted((root() / "sys/class/drm").glob("card*-*")):
        name = connector.name.partition("-")[2]
        if internal(name) and _read(connector / "status") == "connected":
            return name
    return "eDP-1"


def foreign_units(contract=None):
    """Units that belong to providers this base lacks (empty without a table)."""
    contract = contract or load()
    if not contract["capabilities"]:
        return set()
    present = {p for p in contract["capabilities"].values() if p}
    return {u for p, units in UNITS_BY_PROVIDER.items() if p not in present for u in units}


# Kernel devices, found by what they are -------------------------------------

def _supplies(sys_root):
    base = (sys_root or root() / "sys") / "class/power_supply"
    try:
        return sorted(p for p in base.iterdir() if p.is_dir() or p.is_symlink())
    except OSError:
        return []


def battery_dir(sys_root=None):
    """The internal battery: type Battery, not a peripheral's (scope Device)."""
    hits = [p for p in _supplies(sys_root) if _read(p / "type") == "Battery" and _read(p / "scope") != "Device"]
    # Prefer Apple's SMC battery when several exist (a UPS or a dock can add one).
    hits.sort(key=lambda p: (not p.name.startswith("macsmc"), p.name))
    return hits[0] if hits else (sys_root or root() / "sys") / "class/power_supply/macsmc-battery"


def ac_dir(sys_root=None):
    hits = [p for p in _supplies(sys_root) if _read(p / "type") == "Mains"]
    hits.sort(key=lambda p: (not p.name.startswith("macsmc"), p.name))
    return hits[0] if hits else (sys_root or root() / "sys") / "class/power_supply/macsmc-ac"


def upower_path(bat=None):
    """UPower names a battery battery_<sysfs name> with every non-alnum as _."""
    name = (bat or battery_dir()).name
    return "/org/freedesktop/UPower/devices/battery_" + "".join(c if c.isalnum() else "_" for c in name)


def light_sensor():
    """An IIO ambient light sensor (Apple's is aop-sensors-als)."""
    base = root() / "sys/bus/iio/devices"
    try:
        devices = sorted(base.glob("iio:device*"))
    except (OSError, UnicodeError):
        return None
    for dev in devices:
        if (dev / "in_illuminance_input").exists() or (dev / "in_illuminance_raw").exists():
            return dev
    return None


def backlight(kind="panel"):
    """The built-in panel or keyboard backlight directory, by kernel class."""
    if kind == "keyboard":
        base = root() / "sys/class/leds"
        try:
            hits = sorted(p for p in base.iterdir() if "kbd_backlight" in p.name)
        except OSError:
            hits = []
    else:
        base = root() / "sys/class/backlight"
        try:
            hits = sorted(base.iterdir())
        except OSError:
            hits = []
        hits.sort(key=lambda p: (_read(p / "type") != "raw", p.name))
    return hits[0] if hits else None


# Conformance ------------------------------------------------------------------

def _unit_state(unit, user=False):
    cmd = ["systemctl"] + (["--user"] if user else []) + ["show", unit, "-p", "LoadState", "-p", "ActiveState"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=4).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return props.get("LoadState"), props.get("ActiveState")


def probe(name, unit_state=_unit_state):
    """(ok, detail) for one provider."""
    spec = PROBES.get(name)
    if spec is None:
        return None, "no runtime probe"
    for unit in spec.get("units", []):
        load, active = unit_state(unit)
        if load != "loaded":
            return False, f"{unit} not installed"
        if active != "active":
            return False, f"{unit} {active or 'unknown'}"
    for unit in spec.get("user_units", []):
        load, active = unit_state(unit, user=True)
        if load is None:
            return None, "user session unavailable"
        if load != "loaded" or active != "active":
            return False, f"{unit} {active or 'unknown'}"
    for unit in spec.get("units_loaded", []):
        load, _ = unit_state(unit)
        if load != "loaded":
            return False, f"{unit} not installed"
    for rel in spec.get("paths", []):
        if not (root() / rel).exists():
            return False, f"/{rel} missing"
    if spec.get("battery") and not (battery_dir() / "capacity").exists():
        return False, "no battery in /sys/class/power_supply"
    return True, "ok"


def check(contract=None, unit_state=_unit_state):
    """One row per capability: provided, working, or missing on this base."""
    contract = contract or load()
    required = set(contract.get("missing", []))
    rows = []
    for cap in sorted(set(contract["capabilities"]) | required):
        prov = contract["capabilities"].get(cap)
        if prov is None:
            rows.append({"capability": cap, "provider": None, "state": "missing" if cap in required else "absent",
                         "detail": "this base has no provider"})
            continue
        ok, detail = probe(prov, unit_state)
        state = "unverified" if ok is None else ("ok" if ok else "broken")
        if cap == "battery.read":
            value = _read(battery_dir() / "capacity") or ""
            state, detail = ("ok", "capacity readable") if value.isdecimal() else ("broken", "no capacity reading")
        elif cap == "battery.chargeLimit" and ok:
            if not all((battery_dir() / f"charge_control_{key}_threshold").exists() for key in ("start", "end")):
                state, detail = "degraded", "charge thresholds unavailable"
        elif cap == "sleep":
            modes = _read(root() / "sys/power/mem_sleep")
            if modes:
                state, detail = ("ok" if "[deep]" in modes else "degraded"), modes
        elif cap == "display.external" and any(c["status"] == "connected" for c in connectors()):
            state, detail = "ok", "connected connector"
        elif cap == "speakers.protection" and ok and prov == "speakerguardd-v2":
            if root() == Path("/"):
                status = speaker_check()["verdict"]
                if status != "protected":
                    state, detail = ("unverified" if status in ("not-v2", "unverified") else "degraded"), status
        rows.append({"capability": cap, "provider": prov, "state": state, "detail": detail})
    return {"base": contract["base"], "version": contract["version"], "rows": rows}


def suspended_seconds():
    """Total time this boot spent suspended: CLOCK_BOOTTIME counts it, CLOCK_MONOTONIC doesn't."""
    import time
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)


def tunnel_controllers():
    """Platform names of the PCIe controllers behind USB4/Thunderbolt ports (e.g. 1c50000000.pcie)."""
    aliases = root() / "proc/device-tree/aliases"
    names = []
    if aliases.is_dir():
        for a in sorted(aliases.glob("usb4-*-pcie")):
            path = (_read(a) or "").strip("\x00")
            leaf = path.rsplit("/", 1)[-1]
            if "@" in leaf:
                node, addr = leaf.split("@", 1)
                names.append(f"{addr}.{node}")
    return names


def sleep_blockers():
    """What behind a Thunderbolt/USB4 port will keep the next deep sleep from happening.

    The Apple USB4 driver refuses a deep sleep, and the kernel falls back to
    suspend-to-idle with the port up, when a PCIe device tunnelled through a port can't be
    removed cleanly: a disk with a filesystem mounted from it, or a device such as a GPU
    whose driver it doesn't remove. Unmounting the disk first lets the Mac sleep deeply.
    """
    ctrls = tunnel_controllers()
    if not ctrls:
        return []
    mounts = {}
    for line in (_read(root() / "proc/mounts") or "").splitlines():
        parts = line.split()
        if len(parts) > 1 and parts[0].startswith("/dev/"):
            mounts.setdefault(parts[0][5:], []).append(parts[1].replace("\\040", " "))
    out = []
    block = root() / "sys/class/block"
    for dev in sorted(block.iterdir()) if block.is_dir() else []:
        try:
            real = str(dev.resolve())
        except OSError:
            continue
        port = next((c for c in ctrls if f"/{c}/" in real), None)
        if port is None:
            continue
        holders = [h.name for h in (dev / "holders").iterdir()] if (dev / "holders").is_dir() else []
        where = mounts.get(dev.name, []) + [m for h in holders for m in mounts.get(h, [])]
        if where:
            out.append({"device": dev.name, "port": port, "mounted": where,
                        "fix": f"unmount {', '.join(where)} (or eject the disk) before sleeping"})
    return out


def sleep_check(suspend=None, wait=None, journal=None, unit_state=_unit_state):
    """Suspend once, then say whether the Mac really slept and what didn't come back.

    Compares the contract before and after the wake (a provider that worked before and
    not after did not survive the sleep), measures the time actually suspended from the
    kernel clocks, and classifies the sleep from the sleep driver's own lines.
    """
    import time
    from . import doctor

    if suspend is None:
        from . import desktop
        suspend = lambda: desktop.power("sleep")
    wait = wait or time.sleep
    before = {r["capability"]: r for r in check(unit_state=unit_state)["rows"]}
    blockers = sleep_blockers()
    started = time.time()
    asleep_before = suspended_seconds()
    suspend()
    for _ in range(120):  # the wake is the person's: lid or power button
        wait(1)
        if suspended_seconds() - asleep_before > 0.5:
            break
    wait(5)  # let the units the wake restarts settle
    slept_for = round(suspended_seconds() - asleep_before, 1)
    if journal is None:
        res = subprocess.run(["journalctl", "-b", "0", "_TRANSPORT=kernel", "+", "SYSLOG_IDENTIFIER=systemd-sleep",
                              "--since", f"@{started:.6f}", "-g", doctor.SLEEP_JOURNAL_PATTERN, "-o", "short-unix", "--no-pager"],
                             capture_output=True, text=True, timeout=10)
        journal = res.stdout.splitlines()
    events = doctor.parse_sleep_journal(journal)
    last = events[-1] if events else {}
    after = {r["capability"]: r for r in check(unit_state=unit_state)["rows"]}
    lost = sorted(c for c, r in after.items() if r["state"] == "broken" and before.get(c, {}).get("state") == "ok")
    return {"suspended_seconds": slept_for, "outcome": last.get("outcome", "unknown"),
            "wake_record": last.get("wake_record"), "problems": last.get("problems", []),
            "lost_after_wake": lost, "blockers": blockers}


# The external display path, in the order it comes up on an Apple silicon Mac: the boot
# loader hands the display over, fills each external display processor's firmware
# memory, the display gate enables the chains, the power processor (PMP) binds, the
# display driver starts the processors, and a connector sees a monitor. Each rule is
# (stage, regex, outcome, what it means); the first stage that failed is the answer.
DISPLAY_RULES = [
    ("handoff", r"display handoff accepted", "ok", ""),
    ("handoff", r"display handoff refused: (-?\d+)", "failed",
     "the boot loader did not hand the display over, so every display stays on the boot framebuffer"),
    ("firmware", r"(\S+): no firmware memory \(loader record <(\d+) (\d+)>\)", "failed",
     "the boot loader did not fill this port's display firmware memory"),
    ("firmware", r"(\S+): no firmware memory, nothing enabled", "failed",
     "the boot loader did not fill this port's display firmware memory, and left no record of trying"),
    ("firmware", r"(\S+) left disabled: (.*)", "failed", "the display gate kept this port off"),
    ("chain", r"(\S+): (?:no such node|already enabled, nothing changed|no routes)", "failed",
     "the device tree does not describe this port the way the kernel expects"),
    ("chain", r"unapproved firmware 27", "failed", "the macOS display firmware on this Mac is a version the kernel does not trust yet"),
    ("chain", r"(HDMI|Type-C) chain not handed over", "partial", "only one of the two external display chains came up"),
    ("pmp", r"routes enabled, waiting for the PMP", "pending", ""),
    ("pmp", r"no PMP within (\d+) ms", "late", "the power processor was late, so external displays wait for it"),
    ("pmp", r"(?:the PMP did not bind|could not enable the external displays|no bus notifier|no display subsystem or PMP)",
     "failed", "the power processor never came up, so the kernel fell back to the built-in screen only"),
    ("pmp", r"processors and display subsystem enabled", "ok", ""),
    ("pmp", r"(\S+) enabled$", "ok", ""),
    ("driver", r"external display processor unusable \((\w+) failed: (-?\d+)\)", "failed",
     "the display driver could not start this port's display processor"),
    ("driver", r"external display activation failed: (-?\d+)", "failed", "the display processor would not light the monitor"),
    ("driver", r"external display processor stopped; no retry until reboot", "failed",
     "the display processor stopped and stays off until a reboot"),
    ("driver", r"external display processor has crashed|display processor has crashed", "failed",
     "the display processor crashed and stays off until a reboot"),
    ("driver", r"warm restart after the sleep failed", "failed", "external displays did not come back after a sleep"),
]
DISPLAY_STAGES = ["handoff", "firmware", "chain", "pmp", "driver", "monitor"]
DISPLAY_JOURNAL_PATTERN = (r"-display: |dcpext|external display|display processor|display handoff")


def connectors():
    """External DRM connectors and whether a monitor is on them."""
    out = []
    drm = root() / "sys/class/drm"
    if not drm.is_dir():
        return out
    for d in sorted(drm.iterdir()):
        name = d.name.split("-", 1)[1] if "-" in d.name else ""
        if not re.match(r"(DP|HDMI|USB-C|DVI)", name):
            continue
        out.append({"connector": name, "status": _read(d / "status") or "unknown",
                    "enabled": _read(d / "enabled") or "unknown"})
    return out


def display_check(journal=None, conns=None):
    """Find the first stage of the external display path that failed on this boot."""
    if journal is None:
        try:
            res = subprocess.run(["journalctl", "-b", "0", "-k", "-g", DISPLAY_JOURNAL_PATTERN, "-o", "cat",
                                  "--no-pager"], capture_output=True, text=True, timeout=10)
            journal = res.stdout.splitlines()
        except (OSError, subprocess.SubprocessError):
            journal = []
    conns = connectors() if conns is None else conns
    seen = {}
    failures = []
    for line in journal:
        issue = re.search(r"([0-9a-f]+\.dcp): external display processor unusable \((\w+) failed: (-?\d+)\)", line)
        if issue:
            failures.append({"processor": issue[1], "operation": issue[2], "errno": int(issue[3])})
        phy = re.search(r"(/phy@[0-9a-f]+) has no driver after (\d+) ms", line)
        if phy:
            failures.append({"phy": phy[1], "wait_ms": int(phy[2])})
        for stage, rx, outcome, meaning in DISPLAY_RULES:
            m = re.search(rx, line)
            if not m:
                continue
            # a later line for the same stage wins (waiting, then enabled), but nothing undoes a failure
            if seen.get(stage, {}).get("outcome") != "failed":
                seen[stage] = {"stage": stage, "outcome": outcome, "meaning": meaning, "line": line.strip()}
            break
    monitors = [c for c in conns if c["status"] == "connected"]
    seen["monitor"] = {"stage": "monitor", "outcome": "ok" if monitors else ("none" if conns else "no-connectors"),
                       "meaning": "" if monitors else (
                           "no monitor is detected on any external port" if conns
                           else "the display driver registered no external ports"), "line": ""}
    stages = [seen.get(s, {"stage": s, "outcome": "silent", "meaning": "", "line": ""}) for s in DISPLAY_STAGES]
    failed = next((s for s in stages if s["outcome"] in ("failed", "partial", "late", "pending")), None)
    if failed is None and not any(s["outcome"] != "silent" for s in stages[:5]):
        verdict = {"stage": "kernel", "outcome": "silent",
                   "meaning": "the kernel logged nothing about external displays on this boot (another base, nomodeset, or a rotated log)"}
    elif failed is None and stages[-1]["outcome"] != "ok":
        verdict = stages[-1]
    else:
        verdict = failed or {"stage": "all", "outcome": "ok", "meaning": "external displays came up and a monitor is connected"}
    if failures and verdict["stage"] == "driver":
        details = [f"{f['phy']} unbound after {f['wait_ms']} ms" if "phy" in f else
                   f"{f['processor']} {f['operation']} {f['errno']}" for f in failures]
        verdict = dict(verdict, meaning=", ".join(details))
    return {"verdict": verdict, "stages": stages, "connectors": conns, "failures": failures}


# speakerguardd-provision keeps provision.json root-only on purpose: it binds
# this Mac's unit ID (a hash of its serial). A root service copies only these
# fields to a world-readable summary so the check works without sudo; never
# the unit ID, the bundle digest or the tuning parameters.
SPEAKER_SUMMARY = "run/poppyos-speakers/provision.json"
SPEAKER_SUMMARY_FIELDS = ("version", "result", "time", "board", "aid", "kernel", "macos_build")
_HASH = re.compile(r"\b[0-9a-fA-F]{32,}\b")


def _summary_text(v, limit=300):
    return _HASH.sub("[hash]", str(v))[:limit]


def speaker_summary(write=True):
    """The redacted summary of speakerguardd's provisioning record, written
    to /run/poppyos-speakers/provision.json (root only). Removes the summary
    when there is no record, so it never outlives one."""
    src = root() / "var/lib/speakerguardd/provision.json"
    dest = root() / SPEAKER_SUMMARY
    try:
        st = src.stat()
        data = json.loads(src.read_text())
    except FileNotFoundError:
        if write:
            dest.unlink(missing_ok=True)
        return None
    except (OSError, ValueError) as e:
        data, st = {"result": "unreadable", "reasons": [f"provision.json does not read: {type(e).__name__}"]}, src.stat()
    record = data.get("record", data) if isinstance(data, dict) else {}
    record = record if isinstance(record, dict) else {}
    out = {k: _summary_text(record[k], 80) for k in SPEAKER_SUMMARY_FIELDS
           if isinstance(record.get(k), (str, int))}
    reasons = record.get("reasons")
    if isinstance(reasons, list):
        out["reasons"] = [_summary_text(r) for r in reasons[:20]]
    steps = record.get("steps")
    if isinstance(steps, list):
        out["steps"] = [{"name": _summary_text(st_.get("name"), 80), "result": _summary_text(st_.get("result"), 40)}
                        for st_ in steps[:40] if isinstance(st_, dict)]
    out["source"] = {"mtime_ns": st.st_mtime_ns, "size": st.st_size}
    if write:
        dest.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.{os.getpid()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "w") as f:
            json.dump(out, f, indent=1)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    return out


def _speaker_summary_for(path):
    """The summary when it describes this very record (same mtime and size), else None."""
    try:
        st = path.stat()
        summary = json.loads((root() / SPEAKER_SUMMARY).read_text())
    except (OSError, ValueError):
        return None
    src = summary.get("source") if isinstance(summary, dict) else None
    if isinstance(src, dict) and src.get("mtime_ns") == st.st_mtime_ns and src.get("size") == st.st_size:
        return summary
    return None


def speaker_check():
    """Whether the speakers run at full volume under protection, or why they are held back.

    speakerguardd v2 can be active and still leave the speakers at the kernel's quiet
    safe floor: that happens when provisioning or the silent self-check refuses this
    Mac (a missing or stale tuning, a speaker without playback evidence, a new kernel).
    Its own records say which; this reads them instead of the unit state.
    """
    state = root() / "var/lib/speakerguardd"

    unreadable, root_only = [], []

    def rec(name):
        try:
            data = json.loads((state / name).read_text())
        except FileNotFoundError:
            return {}
        except PermissionError:
            data = _speaker_summary_for(state / name) if name == "provision.json" else None
            if data is None:
                root_only.append(name)
                return {}
        except (OSError, ValueError):
            unreadable.append(name)
            return {}
        if isinstance(data, dict):
            record = data.get("record", data)
            if isinstance(record, dict) and isinstance(record.get("result"), str):
                return record
        unreadable.append(name)
        return {}

    prov, selfcheck = rec("provision.json"), rec("selfcheck.json")
    chosen = root() / "proc/device-tree/chosen"
    spid = (_read(chosen / "aurora,speaker-id") or "").strip(chr(0)) or None
    if not spid:
        try:
            raw = (chosen / "asahi,speaker-id").read_bytes()
            if len(raw) == 4:
                spid = str(int.from_bytes(raw, "big"))
        except OSError:
            pass
    out = {"speaker_id": spid, "aid": prov.get("aid"), "board": prov.get("board") or selfcheck.get("board"),
           "provision": prov.get("result"), "selfcheck": selfcheck.get("result"), "reasons": []}
    failed = next((record for record in (prov, selfcheck) if record and record["result"] != "pass"), None)
    if failed:
        out["verdict"] = "safe-floor"
        steps = [f"{st.get('name')}: {st.get('result')}" for st in failed.get("steps", [])
                 if isinstance(st, dict) and st.get("result") not in ("pass", "ok")]
        reasons = failed.get("reasons")
        out["reasons"] = ([str(r) for r in reasons] if isinstance(reasons, list) else []) or steps or [
            "speaker qualification did not pass"]
    elif not prov and not selfcheck and not unreadable and not root_only:
        out["verdict"] = "not-v2"
        out["reasons"].append("No v2 qualification records found")
    elif not prov or not selfcheck:
        out["verdict"] = "unverified"
        if root_only:
            out["reasons"].append(", ".join(root_only) + " is readable only by root and has no current "
                                  "summary; run: sudo poppyos-hw speaker-check")
        missing = [n for n, r in (("provision.json", prov), ("selfcheck.json", selfcheck))
                   if not r and n not in root_only and n not in unreadable]
        if unreadable or missing:
            out["reasons"].append("Missing or unreadable " + ", ".join(unreadable + missing))
    elif any(r.get("kernel") and r["kernel"] != os.uname().release for r in (prov, selfcheck)) and root() == Path("/"):
        out["verdict"] = "stale"
        out["reasons"].append("Speaker records do not match the running kernel")
    else:
        out["verdict"] = "protected"
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    cmd = argv[0] if argv else "check"
    if cmd == "speaker-summary":
        try:
            speaker_summary()
        except OSError as e:
            print(f"poppyos-hw: {e}", file=sys.stderr)
            return 1
        return 0
    contract = load()
    if cmd == "base":
        print(contract["base"])
        return 0
    if cmd == "get":
        if len(argv) < 2:
            print("usage: poppyos-hw get CAPABILITY", file=sys.stderr)
            return 2
        prov = provider(argv[1], contract)
        print(prov or "")
        return 0 if prov else 1
    if cmd == "devices":
        info = {"battery": str(battery_dir()), "ac": str(ac_dir()), "upower": upower_path(),
                "light_sensor": str(light_sensor() or ""), "panel": str(backlight() or ""),
                "keyboard": str(backlight("keyboard") or "")}
        print(json.dumps(info, indent=2) if as_json else "\n".join(f"{k:13} {v}" for k, v in info.items()))
        return 0
    if cmd == "sleep-blockers":
        result = sleep_blockers()
        if as_json:
            print(json.dumps(result, indent=2))
        else:
            print("Nothing behind a Thunderbolt port will stop a deep sleep." if not result else
                  "These keep the next deep sleep from happening (the Mac falls back to a light sleep):")
            for b in result:
                print(f"  {b['device']} behind {b['port']}: {b['fix']}")
        return 1 if result else 0
    if cmd == "sleep-check":
        print("Suspending now. Wake the Mac with the lid or the power button.", file=sys.stderr)
        result = sleep_check()
        if as_json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Suspended for {result['suspended_seconds']} s, outcome: {result['outcome']}")
            print(f"Wake record: {result['wake_record'] or 'none logged'}")
            for line in result["problems"]:
                print(f"  driver: {line}")
            print("Did not come back: " + (", ".join(result["lost_after_wake"]) or "nothing"))
            for b in result["blockers"]:
                print(f"  blocked deep sleep: {b['device']} behind {b['port']}: {b['fix']}")
        ok = result["outcome"] == "slept" and result["suspended_seconds"] > 0.5 and not result["lost_after_wake"]
        return 0 if ok else 1
    if cmd == "display-check":
        result = display_check()
        if as_json:
            print(json.dumps(result, indent=2))
        else:
            v = result["verdict"]
            print(f"External displays: {v['outcome']} at {v['stage']}" + (f": {v['meaning']}" if v["meaning"] else ""))
            for st in result["stages"]:
                print(f"  {st['stage']:9} {st['outcome']:13} {st['line']}".rstrip())
            for c in result["connectors"]:
                print(f"  port {c['connector']:12} {c['status']}")
        return 0 if result["verdict"]["outcome"] == "ok" else 1
    if cmd == "speaker-check":
        result = speaker_check()
        if as_json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Speakers: {result['verdict']} (speaker {result['aid'] or result['speaker_id'] or 'unknown'}, "
                  f"provision {result['provision'] or '-'}, self-check {result['selfcheck'] or '-'})")
            for r in result["reasons"]:
                print(f"  {r}")
        return 0 if result["verdict"] == "protected" else 1
    if cmd not in ("check", "list"):
        print("usage: poppyos-hw [check|list|base|get CAP|devices|sleep-check|sleep-blockers|display-check|speaker-check] [--json]",
              file=sys.stderr)
        return 2
    result = check(contract) if cmd == "check" else {
        "base": contract["base"], "version": contract["version"],
        "rows": [{"capability": c, "provider": p} for c, p in sorted(contract["capabilities"].items())]}
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Base: {result['base']} (contract v{result['version']})")
        for row in result["rows"]:
            state = row.get("state", "")
            print(f"  {row['capability']:24} {row['provider'] or '-':26} {state} {row.get('detail', '') if state not in ('ok', '') else ''}".rstrip())
    bad = [r for r in result["rows"] if r.get("state") in ("missing", "broken")]
    return 1 if bad or (cmd == "check" and not result["version"]) else 0


if __name__ == "__main__":
    sys.exit(main())
