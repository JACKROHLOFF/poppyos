"""The small icons apps put at the right of the menu bar (StatusNotifierItem).

`Tray` is both halves of the arrangement: the watcher apps register with, and
the host that reads each app's icon, name and menu. Two copies of one app
(App Instances) share one icon, as they would on a Mac.
"""
import os

from . import ui  # noqa: F401

from gi.repository import Gdk, Gio, GLib, Gtk

from . import dbusmenu

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
XML = f"""<node><interface name="{WATCHER}">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
<method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method>
<property name="RegisteredStatusNotifierItems" type="as" access="read"/>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
<property name="ProtocolVersion" type="i" access="read"/>
<signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
<signal name="StatusNotifierItemUnregistered"><arg type="s"/></signal>
<signal name="StatusNotifierHostRegistered"/>
</interface></node>"""


def picture(pixmaps, want):
    """The app's own picture nearest above `want` pixels, as a texture."""
    usable = [(w, h, data) for w, h, data in pixmaps or [] if w > 0 and h > 0 and len(data) == w * h * 4]
    if not usable:
        return None
    big = [p for p in usable if p[0] >= want]
    w, h, data = min(big) if big else max(usable)
    return Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.A8R8G8B8, GLib.Bytes.new(bytes(data)), w * 4)


class Item:
    def __init__(self, tray, name, path):
        self.tray, self.name, self.path = tray, name, path
        self.props, self.menu, self.program = {}, None, ""
        self.watch = tray.bus.signal_subscribe(name, ITEM, None, path, None, Gio.DBusSignalFlags.NONE,
                                               lambda *_: self.read())
        tray.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                      "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), None, Gio.DBusCallFlags.NONE,
                      1000, None, self._pid)
        self.read()

    def _pid(self, bus, result):
        try:
            self.program = os.readlink(f"/proc/{bus.call_finish(result).unpack()[0]}/exe")
        except (GLib.Error, OSError):
            return
        self.tray.changed()

    def read(self):
        def got(bus, result):
            try:
                self.props = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                return
            path = self.props.get("Menu")
            if path and path != "/" and (self.menu is None or self.menu.path != path):
                if self.menu:
                    self.menu.close()
                self.menu = dbusmenu.Menu(self.tray.bus, self.name, path, self.tray.menu_changed)
            self.tray.changed()
        self.tray.bus.call(self.name, self.path, "org.freedesktop.DBus.Properties", "GetAll",
                           GLib.Variant("(s)", (ITEM,)), None, Gio.DBusCallFlags.NONE, 2000, None, got)

    def close(self):
        self.tray.bus.signal_unsubscribe(self.watch)
        if self.menu:
            self.menu.close()

    @property
    def title(self):
        tip = self.props.get("ToolTip")
        return self.props.get("Title") or (tip[2] if tip and len(tip) > 2 else "") or self.props.get("Id", "")

    def paintable(self, scale):
        p = self.props
        urgent = p.get("Status") == "NeedsAttention"
        name = (p.get("AttentionIconName") if urgent else None) or p.get("IconName") or ""
        if name.startswith("/") and os.path.isfile(name):
            return Gio.FileIcon.new(Gio.File.new_for_path(name))
        if name:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            folder = p.get("IconThemePath")
            if folder and folder not in (theme.get_search_path() or []):
                theme.add_search_path(folder)
            for candidate in (name + "-symbolic", name):
                if theme.has_icon(candidate):
                    return Gio.ThemedIcon.new(candidate)
        return picture((p.get("AttentionIconPixmap") if urgent else None) or p.get("IconPixmap"), 16 * scale)

    def activate(self, method="Activate"):
        self.tray.bus.call(self.name, self.path, ITEM, method, GLib.Variant("(ii)", (0, 0)), None,
                           Gio.DBusCallFlags.NONE, 1000, None, lambda b, r: self._ignore(b, r))

    @staticmethod
    def _ignore(bus, result):
        try:
            bus.call_finish(result)
        except GLib.Error:
            pass


class Tray:
    def __init__(self, bus, changed, menu_changed):
        self.bus, self.changed, self.menu_changed = bus, changed, menu_changed
        self.items = {}
        self.owner = False
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        bus.register_object("/StatusNotifierWatcher", info.interfaces[0], self._call, self._prop, None)
        bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                             "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self._owner)
        Gio.bus_own_name_on_connection(bus, WATCHER, Gio.BusNameOwnerFlags.REPLACE, self._ready, None)

    def _ready(self, *_):
        self.bus.emit_signal(None, "/StatusNotifierWatcher", WATCHER, "StatusNotifierHostRegistered", None)

    def _prop(self, _bus, _sender, _path, _iface, name):
        return {"RegisteredStatusNotifierItems": GLib.Variant("as", [n + p for n, p in self.items]),
                "IsStatusNotifierHostRegistered": GLib.Variant("b", True),
                "ProtocolVersion": GLib.Variant("i", 0)}.get(name)

    def _call(self, bus, sender, _path, _iface, method, params, reply):
        if method == "RegisterStatusNotifierItem":
            what, = params.unpack()
            # Apps send either their object's path or a bus name of their own.
            path = what if what.startswith("/") else "/StatusNotifierItem"
            self.add(sender, path)
        reply.return_value(None)

    def add(self, name, path):
        if (name, path) in self.items:
            return
        self.items[name, path] = Item(self, name, path)
        self.bus.emit_signal(None, "/StatusNotifierWatcher", WATCHER, "StatusNotifierItemRegistered",
                             GLib.Variant("(s)", (name + path,)))

    def _owner(self, _bus, _sender, _path, _iface, _signal, params):
        name, _old, new = params.unpack()
        if new:
            return
        for key in [k for k in self.items if k[0] == name]:
            self.items.pop(key).close()
            self.bus.emit_signal(None, "/StatusNotifierWatcher", WATCHER, "StatusNotifierItemUnregistered",
                                 GLib.Variant("(s)", ("".join(key),)))
            self.changed()

    def shown(self):
        """The icons to draw: the newest of each app's, leaving out ones that ask to hide."""
        newest = {}
        for item in self.items.values():
            if item.props and item.props.get("Status") != "Passive":
                newest[item.program or item.name, item.props.get("Id"), item.title] = item
        return list(newest.values())
