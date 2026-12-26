"""What the menu bar's marks show: Wi-Fi, Bluetooth, battery and sound.

Each is read from the service that owns it and read again only when that
service says something changed, so the bar costs nothing while nothing
happens and is never behind.
"""
import subprocess
import threading
import time

from gi.repository import Gio, GLib

from . import core

NM, BLUEZ, UPOWER = "org.freedesktop.NetworkManager", "org.bluez", "org.freedesktop.UPower"
DISPLAY = "/org/freedesktop/UPower/devices/DisplayDevice"


def network(prop):
    """prop(path, interface) -> that object's properties, from NetworkManager."""
    nm = prop("/org/freedesktop/NetworkManager", NM)
    kind = nm.get("PrimaryConnectionType", "")
    if kind == "802-3-ethernet":
        return {"kind": "wired"}
    if not nm.get("WirelessEnabled", False):
        return {"kind": "off"}
    for device in nm.get("AllDevices", nm.get("Devices", [])):
        if prop(device, NM + ".Device").get("DeviceType") != 2:
            continue
        point = prop(device, NM + ".Device.Wireless").get("ActiveAccessPoint", "/")
        if point != "/":
            strength = prop(point, NM + ".AccessPoint").get("Strength", 0)
            return {"kind": "wifi", "bars": 3 if strength >= 65 else 2 if strength >= 35 else 1}
    return {"kind": "none"}


def bluetooth(objects):
    adapter = next((o["org.bluez.Adapter1"] for o in objects.values() if "org.bluez.Adapter1" in o), None)
    if adapter is None:
        return None
    if not adapter.get("Powered"):
        return "off"
    linked = any(o.get("org.bluez.Device1", {}).get("Connected") for o in objects.values())
    return "linked" if linked else "on"


def battery(p):
    if not p.get("IsPresent") or p.get("Type") != 2:
        return None
    state = p.get("State")  # 1 charging, 4 full, 5 and 6 waiting on the charger
    return {"percent": round(p.get("Percentage", 0)), "plugged": state in (1, 4, 5, 6), "charging": state == 1}


class Status:
    """changed(name) is called on the GTK thread after `name` was read again."""

    def __init__(self, changed):
        self.changed = changed
        self.network, self.bluetooth, self.battery, self.sound = {"kind": "none"}, None, None, None
        self.pending = {}
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.bus = None
        if self.bus:
            for name, service, wait in (("network", NM, 250), ("bluetooth", BLUEZ, 200), ("battery", UPOWER, 100)):
                self.bus.signal_subscribe(service, None, None, None, None, Gio.DBusSignalFlags.NONE,
                                          lambda *_a, n=name, w=wait: self.soon(n, w))
                Gio.bus_watch_name_on_connection(self.bus, service, Gio.BusNameWatcherFlags.NONE,
                                                 lambda *_a, n=name: self.soon(n, 50),
                                                 lambda *_a, n=name: self.soon(n, 50))
        self.soon("sound", 0)
        threading.Thread(target=self._listen, daemon=True).start()

    def soon(self, name, wait=100):
        """Read `name` once, a moment from now, however many changes arrive."""
        if name not in self.pending:
            self.pending[name] = GLib.timeout_add(wait, self._read, name)

    def _read(self, name):
        self.pending.pop(name, None)  # a change from here on is read again
        def work():
            try:
                value = getattr(self, "_" + name)()
            except GLib.Error:
                value = {"kind": "none"} if name == "network" else None

            def done():

                if value != getattr(self, name):
                    setattr(self, name, value)
                    self.changed(name)
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()
        return False

    def _props(self, service, path, iface):
        return self.bus.call_sync(service, path, "org.freedesktop.DBus.Properties", "GetAll",
                                  GLib.Variant("(s)", (iface,)), None, Gio.DBusCallFlags.NO_AUTO_START, 2000,
                                  None).unpack()[0]

    def _network(self):
        return network(lambda path, iface: self._props(NM, path, iface))

    def _bluetooth(self):
        return bluetooth(self.bus.call_sync(BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None,
                                            None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0])

    def _battery(self):
        return battery(self._props(UPOWER, DISPLAY, UPOWER + ".Device"))

    def _sound(self):
        if not core.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=2):
            return None
        level, muted = core.volume()
        return {"level": level, "muted": muted}

    def _listen(self):
        """PipeWire's own change feed, only as a nudge: what it says isn't read."""
        while True:
            try:
                with subprocess.Popen(["pw-dump", "--monitor", "--no-colors"], stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL) as feed:
                    while feed.stdout.read1(1 << 16):
                        GLib.idle_add(self.soon, "sound", 120)
            except OSError:
                return
            time.sleep(3)
