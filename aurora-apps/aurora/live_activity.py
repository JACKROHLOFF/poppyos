"""Compact status without notification bodies, track titles or network names."""
from pathlib import Path


def number(path):
    try:
        return int(path.read_text())
    except (OSError, ValueError):
        return None


def sample(root=Path("/sys/class")):
    battery = root / "power_supply/macsmc-battery"
    try:
        power = (battery / "status").read_text().strip()
    except OSError:
        power = ""
    wifi = next((p for p in (root / "net").glob("*/wireless") if p.parent.name != "awdl0"), None)
    temp = None
    for zone in (root / "thermal").glob("thermal_zone*"):
        try:
            if (zone / "type").read_text().strip() == "cpu-die-thermal":
                temp = number(zone / "temp")
                break
        except OSError:
            continue
    fans = []
    for hw in (root / "hwmon").glob("hwmon*"):
        if (hw / "fan1_input").exists():
            fans = [number(p) for p in sorted(hw.glob("fan*_input"))]
            break
    return (power, number(battery / "capacity"), number(wifi.parent / "carrier") if wifi else None,
            round(temp / 1000) if temp else None, max((f for f in fans if f is not None), default=None))


def summary(state):
    power, percent, wifi, temp, rpm = state
    parts = []
    if percent is not None:
        parts.append(f"{percent}%" + (" charging" if power == "Charging" else " battery"))
    if wifi is not None:
        parts.append("Wi-Fi" if wifi else "Wi-Fi off")
    if temp is not None:
        parts.append(f"{temp}°C")
    if rpm is not None:
        parts.append(f"{rpm} rpm" if rpm else "Fans idle")
    return "  ·  ".join(parts)


def event(old, new):
    if not old:
        return None
    power, percent, wifi, temp, rpm = new
    if power and power != old[0] and percent is not None:
        return ("battery-good-charging-symbolic" if power == "Charging" else "battery-good-symbolic",
                None, f"{percent}%")
    if wifi is not None and wifi != old[2]:
        return "network-wireless-symbolic", None, "Wi-Fi" if wifi else "Wi-Fi off"
    return None


class HeatIndicator:
    """Filter the display only. Keep live temperature in the expanded view."""

    def __init__(self):
        self.hot = False
        self.previous = None

    def observe(self, temp):
        before = self.hot
        if temp is None or temp < 85:
            self.hot = False
        elif temp >= 100 or (temp >= 90 and (self.previous or 0) >= 90):
            self.hot = True
        self.previous = temp
        return before != self.hot


def ongoing(state, playing, progress=None, hot=None):
    if state:
        power, percent, _, temp, _ = state
        if temp is not None and (temp >= 90 if hot is None else hot):
            return "temperature-symbolic", None, f"{temp}°C"
        if power == "Discharging" and percent is not None and percent <= 15:
            return "battery-caution-symbolic", None, f"{percent}%"
    if progress is not None:
        return "software-update-available-symbolic", progress, ""
    if playing:
        return "audio-x-generic-symbolic", None, "Playing"
    return None
