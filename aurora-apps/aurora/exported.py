"""DBusMenu bridge. Never guess which of several windows owns an action."""
import json
import os
import socket
import threading
from pathlib import Path

from gi.repository import Gio, GLib

NAME = "com.canonical.AppMenu.Registrar"
PATH = "/com/canonical/AppMenu/Registrar"
XML = f"""<node><interface name="{NAME}">
<method name="RegisterWindow"><arg type="u" direction="in"/><arg type="o" direction="in"/></method>
<method name="UnregisterWindow"><arg type="u" direction="in"/></method>
<method name="GetMenuForWindow"><arg type="u" direction="in"/><arg type="s" direction="out"/><arg type="o" direction="out"/></method>
<method name="GetMenus"><arg type="a(uso)" direction="out"/></method>
<signal name="WindowRegistered"><arg type="u"/><arg type="s"/><arg type="o"/></signal>
<signal name="WindowUnregistered"><arg type="u"/></signal>
</interface></node>"""


class Registrar:
    def __init__(self, bus):
        self.bus = bus
        self.windows = {}
        self.refresh = lambda: None
        # Menus for a window whose app shows none of its own: window -> (name, path).
        self.standard = None
        self.info = Gio.DBusNodeInfo.new_for_xml(XML)
        bus.register_object(PATH, self.info.interfaces[0], self.request, None, None)
        bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                             "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self.owner)
        # Wait in line rather than give up: an older owner (the Control Center
        # before an upgrade) hands it over when it restarts.
        self.name = Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE, None, None)

    def owner(self, bus, sender, path, iface, signal, params):
        name, _, new = params.unpack()
        if not new and name.startswith(":"):
            for key, entry in list(self.windows.items()):
                if entry[0] == name:
                    self.remove(key)

    def remove(self, key):
        self.windows.pop(key)
        self.refresh()
        self.bus.emit_signal(None, PATH, NAME, "WindowUnregistered", GLib.Variant("(u)", (key,)))

    def request(self, bus, sender, path, iface, method, params, reply):
        args = params.unpack()
        if method == "GetMenus":
            rows = [(k, s, p) for k, (s, p, _) in self.windows.items()]
            reply.return_value(GLib.Variant("(a(uso))", (rows,)))
            return
        key = args[0]
        old = self.windows.get(key)
        if method == "GetMenuForWindow":
            reply.return_value(GLib.Variant("(so)", old[:2] if old else ("", "/")))
            return
        if old and old[0] != sender:
            reply.return_dbus_error(NAME + ".InUse", "Window belongs to another sender")
            return
        if method == "RegisterWindow":
            try:
                pid, = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                     "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
                                     GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 100, None).unpack()
            except GLib.Error:
                reply.return_dbus_error(NAME + ".Gone", "Sender disconnected")
                return
            self.windows[key] = (sender, args[1], pid)
            self.refresh()
            bus.emit_signal(None, PATH, NAME, "WindowRegistered", GLib.Variant("(uso)", (key, sender, args[1])))
        elif old:
            self.remove(key)
        reply.return_value(None)

    def target(self, response):
        """Resolve the exact surface first. Never trust a foreign D-Bus name."""
        fields = response.split()
        if not fields or not fields[0].isdecimal():
            return "", ""
        pid = int(fields[0])
        if len(fields) == 1:
            matches = {(s, p) for s, p, owner in list(self.windows.values()) if owner == pid}
            return matches.pop() if len(matches) == 1 else ("", "")
        if len(fields) != 3:
            return "", ""
        _, service, path = fields
        if not Gio.dbus_is_name(service) or not GLib.Variant.is_object_path(path):
            return "", ""

        def query(method, name, result):
            return self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                      method, GLib.Variant("(s)", (name,)), GLib.VariantType.new(result),
                                      Gio.DBusCallFlags.NONE, 180, None).unpack()[0]

        try:
            owner = service if service.startswith(":") else query("GetNameOwner", service, "(s)")
            if query("GetConnectionUnixProcessID", owner, "(u)") == pid:
                return owner, path
        except GLib.Error:
            pass
        return "", ""

    def watch(self):
        """One event reader regardless of display count. No polling while idle."""
        self.active = ("", "")
        self.revision = 1
        self.panel = Gio.DBusNodeInfo.new_for_xml(PANEL_XML)
        self.bus.register_object(PANEL_PATH, self.panel.interfaces[0], self.current, None, None)
        signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
        if not signature:
            return
        folder = Path(GLib.get_user_runtime_dir()) / "hypr" / signature
        self.wake = threading.Event()
        self.refresh = self.wake.set
        threading.Thread(target=self.events, args=(folder,), daemon=True).start()
        threading.Thread(target=self.resolve, args=(folder,), daemon=True).start()

    def current(self, bus, sender, path, iface, method, params, reply):
        reply.return_value(GLib.Variant("(tss)", (self.revision, *self.active)))

    def publish(self, pair):
        if pair != self.active:
            self.revision += 1
            self.active = pair
            self.bus.emit_signal(None, PANEL_PATH, PANEL_NAME, "Changed",
                                 GLib.Variant("(tss)", (self.revision, *pair)))

    def events(self, folder):
        try:
            with socket.socket(socket.AF_UNIX) as stream:
                stream.connect(str(folder / ".socket2.sock"))
                self.refresh()
                with stream.makefile("rb") as lines:
                    for line in lines:
                        if line.startswith((b"activewindowv2>>", b"poppymenu>>", b"focusedmon>>", b"configreloaded>>")):
                            self.refresh()
        except OSError:
            pass
        GLib.idle_add(self.publish, ("", ""))

    @staticmethod
    def ask(folder, request):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(.35)
            sock.connect(str(folder / ".socket.sock"))
            sock.sendall(request)
            return sock.makefile("rb").read(65536).decode("utf-8", "replace")

    def find(self, folder):
        """The app's own menus; else, by its process, ones it registered; else ours."""
        try:
            pair = self.target(self.ask(folder, b"/poppy-menu"))
        except (OSError, ValueError):
            pair = ("", "")
        if pair[0]:
            return pair
        # The window plugin may be missing or out of date: ask Hyprland itself.
        try:
            window = json.loads(self.ask(folder, b"j/activewindow") or "{}")
        except (OSError, ValueError):
            return pair
        if not isinstance(window, dict) or not window.get("address"):
            return pair
        pid = window.get("pid")
        if isinstance(pid, int) and pid > 0:
            pair = self.target(str(pid))
        if not pair[0] and self.standard:
            pair = self.standard(window)
        return pair

    def resolve(self, folder):
        while self.wake.wait():
            self.wake.clear()
            pair = self.find(folder)
            if not self.wake.is_set():
                GLib.idle_add(self.publish, pair)

PANEL_NAME = "dev.aurora.MenuBar"
PANEL_PATH = "/dev/aurora/MenuBar"
PANEL_XML = f"""<node><interface name="{PANEL_NAME}">
<method name="Active"><arg type="t" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/></method>
<signal name="Changed"><arg type="t"/><arg type="s"/><arg type="s"/></signal>
</interface></node>"""
