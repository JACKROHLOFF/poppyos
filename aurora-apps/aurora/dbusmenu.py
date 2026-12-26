"""Read a menu another program shares over D-Bus (com.canonical.dbusmenu).

Apps with their own File and Edit menus share them this way, and so do the
small icons at the right of the menu bar. `Menu` keeps a copy of the whole
menu, follows its changes and turns it into rows for barmenu.
"""
from gi.repository import Gio, GLib

from . import barmenu

IFACE = "com.canonical.dbusmenu"
KEYS = {"control": "⌘", "ctrl": "⌘", "shift": "⇧", "alt": "⌥", "super": "⌃"}
ORDER = "⌃⌥⇧⌘"
NAMES = {"return": "↩", "enter": "↩", "backspace": "⌫", "delete": "⌦", "escape": "Esc", "left": "←", "right": "→",
         "up": "↑", "down": "↓", "plus": "+", "minus": "−", "comma": ",", "period": ".", "space": "Space", "tab": "⇥"}


def shortcut(keys):
    """[["Control", "Shift", "z"]] as a Mac writes it: "⇧ ⌘ Z"."""
    if not keys or not keys[0]:
        return ""
    *mods, last = keys[0]
    marks = sorted({KEYS.get(m.lower(), "") for m in mods} - {""}, key=ORDER.index)
    return " ".join([*marks, NAMES.get(last.lower(), last.upper() if len(last) == 1 else last)])


def plain(label):
    """A label without its access-key underscore ("_File" is File, "a__b" is a_b)."""
    return label.replace("__", "\0").replace("_", "").replace("\0", "_")


class Menu:
    def __init__(self, bus, name, path, changed=lambda: None):
        self.bus, self.name, self.path, self.changed = bus, name, path, changed
        self.tree = None
        self.asking = self.again = False
        self.cancel = Gio.Cancellable()
        self.watches = [bus.signal_subscribe(name, IFACE, signal, path, None, Gio.DBusSignalFlags.NONE,
                                             lambda *_: self.fetch())
                        for signal in ("LayoutUpdated", "ItemsPropertiesUpdated")]
        self.fetch()

    def close(self):
        self.cancel.cancel()
        for w in self.watches:
            self.bus.signal_unsubscribe(w)
        self.watches = []

    def call(self, method, args, reply, done=None):
        def finish(bus, result):
            try:
                value = bus.call_finish(result)
            except GLib.Error as error:
                if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    return
                value = None
            if done:
                done(value)
        self.bus.call(self.name, self.path, IFACE, method, args, GLib.VariantType.new(reply) if reply else None,
                      Gio.DBusCallFlags.NONE, 2000, self.cancel, finish)

    def fetch(self):
        if self.asking:
            self.again = True
            return
        self.asking = True

        def got(value):
            self.asking = False
            if value is not None:
                self.tree = value.unpack()[1]
            if self.again:
                self.again = False
                self.fetch()
            self.changed()
        self.call("GetLayout", GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))", got)

    # -- as rows -----------------------------------------------------------------

    def titles(self):
        """The top level of an app's menu bar: [(name, id), …]."""
        return [(plain(p.get("label", "")), key) for key, p, _ in (self.tree[2] if self.tree else [])
                if p.get("visible", True) and p.get("label") and p.get("type") != "separator"]

    def rows(self, key=0):
        node = self._find(self.tree, key) if self.tree else None
        return self._rows(node) if node else []

    def _find(self, node, key):
        if node[0] == key:
            return node
        return next((found for child in node[2] if (found := self._find(child, key))), None)

    def _rows(self, node):
        rows = []
        for key, p, children in node[2]:
            if not p.get("visible", True):
                continue
            if p.get("type") == "separator":
                rows.append(None)
                continue
            sub = p.get("children-display") == "submenu" or bool(children)
            rows.append(barmenu.row(
                plain(p.get("label", "")), lambda k=key: self.click(k), shortcut(p.get("shortcut")),
                on=p.get("enabled", True), tick=p.get("toggle-state") == 1,
                children=(lambda k=key: self.rows(k)) if sub else None))
            if sub:
                self.about(key)
        return rows

    def about(self, key):
        """The app may fill a menu only once it's about to be seen."""
        self.call("AboutToShow", GLib.Variant("(i)", (key,)), "(b)",
                  lambda value: value is not None and value.unpack()[0] and self.fetch())

    def click(self, key):
        self.call("Event", GLib.Variant("(isvu)", (key, "clicked", GLib.Variant("i", 0),
                                                   GLib.get_real_time() // 1_000_000 & 0xffffffff)), None)
