"""The first-time choices, without any windows, so they can be tested anywhere."""

import copy

from . import core

ALIVE = [("Quiet", "quiet"), ("Gentle", "gentle"), ("Lively", "lively")]
SIGNS = [("Words", "words"), ("Words with flowers", "both"), ("Flowers alone", "flowers")]
# (key, the setting it writes)
KEYS = {
    "theme": "appearance.theme", "density": "appearance.density", "wording": "appearance.wording",
    "recolorApps": "appearance.recolorApps", "intensity": "motion.intensity", "signs": "appearance.signs",
    "waitStyle": "appearance.waitStyle", "switchStyle": "appearance.switchStyle",
}


def initial(settings):
    a = settings["appearance"]
    return {"theme": a["theme"], "density": a.get("density", "comfortable"),
            "wording": a.get("wording", "playful"), "recolorApps": a.get("recolorApps", True),
            "intensity": settings["motion"]["intensity"], "signs": core.signs(settings),
            "waitStyle": a["waitStyle"], "switchStyle": a["switchStyle"]}


def preview(settings, picked):
    """The settings the samples draw with: saved ones plus today's picks."""
    s = copy.deepcopy(settings)
    for name, value in picked.items():
        section, key = KEYS[name].split(".")
        s[section][key] = value
    s["appearance"]["flowers"] = picked["signs"] != "words"
    return s


def save(picked):
    """Write every choice, then refresh only the parts they touch."""
    parts = set()
    for name, value in picked.items():
        key = KEYS[name]
        if name == "signs":
            core.set_signs(value)
        else:
            core.set_value(key, value)
        parts.update(p for p in core.parts_for(key) if p != "system")
    core.mark_setup(picked)
    return sorted(parts)
