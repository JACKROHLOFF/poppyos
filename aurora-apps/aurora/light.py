"""Read and update the existing Aurora ambient brightness service's settings."""
import configparser
from io import StringIO

from . import core, preferences

PATH = core.CONFIG.parent / "aurora-display-lightrc"
DEFAULTS = {"Enabled": "true", "Learn": "true", "Profile": "balanced", "Response": "balanced"}


def read():
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.optionxform = str
    if PATH.exists():
        cfg.read_string(PATH.read_text())
    if not cfg.has_section("General"):
        cfg.add_section("General")
    return cfg


def update(key, value):
    with preferences.locked(PATH):
        cfg = read()
        before = PATH.read_text() if PATH.exists() else None
        cfg["General"][key] = str(value).lower()
        out = StringIO()
        cfg.write(out, space_around_delimiters=False)
        preferences.atomic_write(PATH, out.getvalue())
        command = ["systemctl", "--user", "restart", "aurora-display-light.service"]
        if core.ok(command).returncode:
            if before is None:
                PATH.unlink(missing_ok=True)
            else:
                preferences.atomic_write(PATH, before)
            core.ok(command)
            raise OSError("Could not restart automatic brightness")
