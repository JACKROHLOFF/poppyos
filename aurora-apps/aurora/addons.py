"""Add-ons: other projects plugged into PoppyOS (nixos/addons), as the desktop sees them.

The system writes what's installed to /etc/poppyos/addons.json. An add-on that
isn't in it doesn't exist here: no row, no key, nothing to start. The switches
are settings (`addons.<id>`), and `apply` makes the running services match them.

Nothing here may stop the desktop: a problem with an add-on is something to
show beside its switch, never an error to raise.
"""
import json
import os
from pathlib import Path

from . import core

MANIFEST = Path(os.environ.get("POPPYOS_ADDONS", "/etc/poppyos/addons.json"))


def _read(key):
    try:
        found = json.loads(MANIFEST.read_text())[key]
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def installed():
    """{id: details} of the add-ons in this system, in the order to show them."""
    addons = {i: a for i, a in _read("addons").items() if isinstance(a, dict) and a.get("label")}
    return dict(sorted(addons.items(), key=lambda item: (item[1].get("order", 50), item[0])))


def left_out():
    """Names of add-ons this system was built without because of a problem, not by choice."""
    return [a.get("label", i) for i, a in _read("missing").items()
            if isinstance(a, dict) and a.get("reason") in ("held", "package")]


def label(ident):
    return (_read("addons").get(ident) or _read("missing").get(ident) or {}).get("label", ident)


def is_on(ident, settings=None):
    choices = (settings or core.load()).get("addons")
    return isinstance(choices, dict) and choices.get(ident) is True


def service(ident):
    return f"poppyos-addon-{ident}.service"


def target(ident):
    return f"poppyos-addon-{ident}.target"


def shortcuts(settings):
    """[{keys, shown, command, label}] of the add-ons that are on."""
    return [{**a["shortcut"], "label": a["label"]} for i, a in installed().items()
            if a.get("shortcut") and is_on(i, settings)]


def apply(settings, restart=False):
    """Start what's switched on and stop the rest. {id: what went wrong}."""
    problems = {}
    for ident, addon in installed().items():
        on = is_on(ident, settings)
        steps = []
        if addon.get("system"):
            steps.append(["systemctl", "--no-ask-password", "start" if on else "stop", target(ident)])
        if addon.get("service"):
            if not on:
                steps.append(["systemctl", "--user", "stop", service(ident)])
            elif not addon.get("onDemand"):
                # Forget earlier crashes: this is a new try.
                core.ok(["systemctl", "--user", "reset-failed", service(ident)], timeout=5)
                steps.append(["systemctl", "--user", "restart" if restart else "start", "--no-block", service(ident)])
        # Off: the service first, then the ports and rights it was using.
        for step in steps if on else reversed(steps):
            done = core.ok(step, timeout=40)
            if done.returncode:
                problems[ident] = (done.stderr.strip().splitlines() or ["It didn’t answer."])[-1]
    return problems


def _states(units, user):
    if not units:
        return {}
    done = core.ok(["systemctl", *(["--user"] if user else []), "show", "-p", "Id,ActiveState", *units], timeout=8)
    found = {}
    for block in done.stdout.split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" in fields:
            found[fields["Id"]] = fields.get("ActiveState", "")
    return found


def states(settings):
    """{id: "off", "on", "starting" or "failed"}, from what is really running."""
    addons = installed()
    user = _states([service(i) for i, a in addons.items() if a.get("service")], True)
    system = _states([target(i) for i, a in addons.items() if a.get("system")], False)
    found = {}
    for ident, addon in addons.items():
        if not is_on(ident, settings):
            found[ident] = "off"
            continue
        parts = []
        if addon.get("system"):
            parts.append(system.get(target(ident), ""))
        if addon.get("service"):
            state = user.get(service(ident), "")
            # One that runs only when asked is fine at rest.
            parts.append("active" if addon.get("onDemand") and state == "inactive" else state)
        found[ident] = ("failed" if "failed" in parts or "inactive" in parts
                        else "starting" if "activating" in parts
                        else "on")
    return found


def open_window(ident):
    """Open the add-on's window, or its switch in Settings while it's off."""
    addon = installed().get(ident)
    if addon and addon.get("open") and is_on(ident):
        core.spawn(addon["open"])
    else:
        core.spawn(["aurora-settings", "--page", "addons"])


def command(args):
    """aurora-desktop addon open|apply|list …"""
    if len(args) == 2 and args[0] == "open":
        open_window(args[1])
    elif args == ["apply"]:
        for ident, problem in apply(core.load()).items():
            print(f"{label(ident)}: {problem}")
    elif args == ["list"]:
        now = states(core.load())
        for ident, addon in installed().items():
            print(f"{ident:12} {now[ident]:9} {addon.get('release', ''):10} {addon['label']}")
    else:
        raise SystemExit("Usage: aurora-desktop addon list | open ID | apply")
