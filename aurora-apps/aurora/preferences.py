"""Private, serialized desktop preference updates with a validated fallback."""
import fcntl
import json
import os
import re
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path

RANGES = {
    "motion.messageSpeed": (0.1, 2), "motion.messageStrength": (0, 2),
    "motion.switchSpeed": (0.1, 2), "motion.switchStrength": (0, 2),
    "motion.sliderSpeed": (0.1, 2), "motion.sliderStrength": (0, 2),
    "motion.notchSpeed": (0.1, 2), "motion.notchStrength": (0, 2),
    "motion.launchSpeed": (0.1, 2), "motion.launchStrength": (0, 2),
    "motion.listSpeed": (0.1, 2), "motion.listStrength": (0, 2),
    "motion.waitSpeed": (0.1, 2), "motion.waitStrength": (0, 2),
    "motion.progressSpeed": (0.1, 2), "motion.progressStrength": (0, 2),
    "motion.foldSpeed": (0.1, 2), "motion.foldStrength": (0, 2),
    "motion.ringSpeed": (0.1, 2), "motion.ringStrength": (0, 2),
    "motion.petalSpeed": (0.1, 2), "motion.petalStrength": (0, 2),
    "motion.dockSpeed": (0.1, 2), "motion.dockStrength": (0, 2),
    "motion.inkSpeed": (0.1, 2), "motion.inkStrength": (0, 2),
    "motion.washSpeed": (0.1, 2), "motion.washStrength": (0, 2),
    "display.scale": (0.5, 4), "display.panelVrr": (0, 2),
    "battery.chargeLimitPercent": (50, 100), "lock.afterMinutes": (1, 1440),
    "dock.iconSize": (16, 256), "desktopIcons.size": (16, 256),
    "input.pointerSpeed": (-1, 1), "input.scrollSpeed": (0.1, 5),
    "appearance.colors.outlineWidth": (1, 3),
}
CHOICES = {
    "display.colorProfile": ("srgb", "auto", "dp3"),
    "appearance.theme": ("dark", "light"),
    "windows.style": ("tiled", "overlapping"), "windows.gaps": ("none", "compact", "comfortable"),
    "dock.position": ("bottom", "left", "right"), "input.acceleration": ("flat", "adaptive"),
    "motion.intensity": ("quiet", "gentle", "lively"),
    "appearance.switchStyle": ("drop", "stem", "monkey"),
    "appearance.waitStyle": ("poppy", "seeds"),
    "appearance.signs": ("words", "both", "flowers"),
    "appearance.density": ("comfortable", "compact"),
    "appearance.wording": ("plain", "playful"),
    "appearance.folderShape": ("flower", "plain"),
    "appearance.chartColors": ("meadow", "accent"),
    "lock.style": ("classic", "poppy", "hillside"),
    "motion.speed": ("slow", "normal", "fast"),
}


def app_id(value):
    if (not isinstance(value, str) or not value.strip() or
            any(unicodedata.category(c) == "Cc" for c in value)):
        raise ValueError("Expected a desktop entry ID")
    return value.lower()


def validate(data, schema, key=""):
    if isinstance(schema, dict):
        if not isinstance(data, dict):
            raise ValueError(key or "settings")
        for name, value in data.items():
            child = f"{key}.{name}" if key else name
            if key == "windows.appControls":
                if app_id(name) != name or value not in ("auto", "app", "system"):
                    raise ValueError(key)
            elif key == "display.external":
                if not isinstance(value, dict):
                    raise ValueError(child)
                scale = value.get("scale", "auto")
                if scale != "auto" and (type(scale) not in (int, float) or not 0.5 <= scale <= 4):
                    raise ValueError(child)
                if type(value.get("mirror", False)) is not bool or not isinstance(value.get("mode", ""), str):
                    raise ValueError(child)
            elif name in schema:
                validate(value, schema[name], child)
        return
    if data is None and schema is None:
        return
    if key in RANGES:
        lo, hi = RANGES[key]
        types = (int, float) if isinstance(schema, float) or key in ("display.scale", "input.pointerSpeed", "input.scrollSpeed") else (int,)
        if type(data) not in types or not lo <= data <= hi:
            raise ValueError(key)
    elif key in ("appearance.accent", "appearance.folderColor") or key.startswith("appearance.colors.") and schema is None:
        if not isinstance(data, str) or not re.fullmatch("#?[0-9a-fA-F]{6}", data):
            raise ValueError(key)
    elif type(data) is not (str if schema is None else type(schema)):
        raise ValueError(key)
    if key in CHOICES and data not in CHOICES[key]:
        raise ValueError(key)
    if isinstance(data, str) and any(c in data for c in "\x00\r\n"):
        raise ValueError(key)
    if isinstance(data, list) and not all(isinstance(x, str) for x in data):
        raise ValueError(key)


def read(path, legacy, schema):
    """Read-only, including Doctor. Migrate on first successful write."""
    backup = path.with_suffix(".previous.json")
    invalid = False
    for candidate in (path, backup, legacy):
        if candidate is None:
            continue
        try:
            data = json.loads(candidate.read_text())
            validate(data, schema)
            return data, invalid
        except FileNotFoundError:
            continue
        except (ValueError, OSError):
            invalid = True
    return {}, invalid


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def update(path, legacy, schema, key, value, reset=False, *, application=None):
    with locked(path):
        data, invalid = read(path, legacy, schema)
        previous = json.dumps(data, indent=2) + "\n"
        if application is not None:
            controls = data.setdefault("windows", {}).setdefault("appControls", {})
            if value == "reset":
                controls.pop(app_id(application), None)
            else:
                controls[app_id(application)] = value
        elif reset:
            if key not in schema:
                raise ValueError(key)
            data.pop(key, None)
        else:
            node = data
            parts = key.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
        validate(data, schema)
        if invalid and path.is_file():
            atomic_write(path.with_suffix(".invalid.json"), path.read_text(errors="replace"))
        atomic_write(path.with_suffix(".previous.json"), previous)
        atomic_write(path, json.dumps(data, indent=2, allow_nan=False) + "\n")
