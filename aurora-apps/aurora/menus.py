"""aurora-menus: the menu bar's menus, in a service of their own.

The menu bar shows the focused app's own menus (File, Edit, View…) when the
app shares them. Many can't (Electron apps on Wayland, GTK 4 apps), so for
those it shows PoppyOS's standard File, Edit and Window menus, which press
the same keys ⌘N ⌘W ⌘Z ⌘C ⌘V… do. This runs apart from the Control Center,
so the menus keep working when it's turned off, busy or restarting.
"""
import subprocess
import sys

from gi.repository import Gio, GLib

from . import exported

NAME = "dev.aurora.Menus"
STANDARD = "/dev/aurora/Menus/Standard"
DBUSMENU = "com.canonical.dbusmenu"

# (label, aurora-desktop command, action); None draws a line.
MENUS = [
    ("File", [("New Window", "app", "new-window"), ("Close Window", "window", "close")]),
    ("Edit", [("Undo", "edit", "undo"), ("Redo", "edit", "redo"), None,
              ("Cut", "edit", "cut"), ("Copy", "edit", "copy"), ("Paste", "edit", "paste"),
              ("Select All", "edit", "select-all"), None, ("Find", "edit", "find")]),
    ("Window", [("Minimize", "window", "minimize"), ("Zoom", "window", "zoom")]),
]

# The keys each row presses, shown at its right as on macOS (⌘ reads as
# Control to the apps, so ⌘N is Control + n here and shows as ⌘N).
SHORTCUTS = {"New Window": ["Control", "n"], "Close Window": ["Control", "w"],
             "Undo": ["Control", "z"], "Redo": ["Control", "Shift", "z"],
             "Cut": ["Control", "x"], "Copy": ["Control", "c"], "Paste": ["Control", "v"],
             "Select All": ["Control", "a"], "Find": ["Control", "f"], "Minimize": ["Control", "m"]}

XML = f"""<node><interface name="{DBUSMENU}">
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{{sv}}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
<arg type="a(ia{{sv}})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
<arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/>
<arg type="ai" direction="out"/></method>
<signal name="ItemsPropertiesUpdated"><arg type="a(ia{{sv}})"/><arg type="a(ias)"/></signal>
<signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
<signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
<property name="Version" type="u" access="read"/>
<property name="TextDirection" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconThemePath" type="as" access="read"/>
</interface></node>"""


class Standard:
    """A fixed dbusmenu whose items act on the window it was last offered for."""

    def __init__(self, bus, run=None):
        self.bus = bus
        self.window = {}
        self.run = run or self.spawn
        self.items = {0: ({"children-display": GLib.Variant("s", "submenu")}, [], None)}
        for title, entries in MENUS:
            top = self.add(0, {"label": GLib.Variant("s", title),
                               "children-display": GLib.Variant("s", "submenu")})
            for entry in entries:
                if entry is None:
                    self.add(top, {"type": GLib.Variant("s", "separator")})
                else:
                    props = {"label": GLib.Variant("s", entry[0])}
                    if entry[0] in SHORTCUTS:
                        props["shortcut"] = GLib.Variant("aas", [SHORTCUTS[entry[0]]])
                    self.add(top, props, entry[1:])
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        bus.register_object(STANDARD, info.interfaces[0], self.request, self.prop, None)

    def add(self, parent, props, action=None):
        key = len(self.items)
        self.items[key] = (props, [], action)
        self.items[parent][1].append(key)
        return key

    def offer(self, window):
        self.window = window
        return self.bus.get_unique_name(), STANDARD

    @staticmethod
    def spawn(command, action, address):
        subprocess.Popen(["aurora-desktop", command, action, address], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def props(self, key, names=()):
        props = self.items[key][0]
        return {k: v for k, v in props.items() if not names or k in names}

    def layout(self, key, depth, names):
        children = [] if depth == 0 else [GLib.Variant("(ia{sv}av)", self.layout(c, depth - 1, names))
                                          for c in self.items[key][1]]
        return key, self.props(key, names), children

    def activate(self, key):
        action, address = self.items[key][2], self.window.get("address")
        if action and address:
            self.run(*action, address)

    def request(self, bus, sender, path, iface, method, params, reply):
        args = params.unpack()
        if method == "GetLayout":
            key, depth, names = args
            if key not in self.items:
                reply.return_dbus_error(DBUSMENU + ".Error", "No such item")
                return
            reply.return_value(GLib.Variant("(u(ia{sv}av))", (1, self.layout(key, depth, names))))
        elif method == "GetGroupProperties":
            ids, names = args
            rows = [(k, self.props(k, names)) for k in (ids or self.items) if k in self.items]
            reply.return_value(GLib.Variant("(a(ia{sv}))", (rows,)))
        elif method == "GetProperty":
            value = self.items.get(args[0], ({},))[0].get(args[1])
            if value is None:
                reply.return_dbus_error(DBUSMENU + ".Error", "No such property")
            else:
                reply.return_value(GLib.Variant("(v)", (value,)))
        elif method == "Event":
            if args[1] == "clicked" and args[0] in self.items:
                self.activate(args[0])
            reply.return_value(None)
        elif method == "EventGroup":
            for key, event, _, _ in args[0]:
                if event == "clicked" and key in self.items:
                    self.activate(key)
            reply.return_value(GLib.Variant("(ai)", ([k for k, *_ in args[0] if k not in self.items],)))
        elif method == "AboutToShow":
            reply.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            reply.return_value(GLib.Variant("(aiai)", ([], [k for k in args[0] if k not in self.items])))
        else:
            reply.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    @staticmethod
    def prop(bus, sender, path, iface, name):
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(name)


def main(argv=None):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    loop = GLib.MainLoop()
    registrar = exported.Registrar(bus)
    registrar.standard = Standard(bus).offer
    registrar.watch()

    def lost(*_):
        # Someone else has the name (or the bus went away): let systemd start us again.
        print("aurora-menus: lost the bus name", file=sys.stderr)
        loop.quit()
        sys.exit(1)

    # Claimed last, so the menu bar finds everything ready when it sees the name.
    Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE, None, lost)
    loop.run()


if __name__ == "__main__":
    main()
