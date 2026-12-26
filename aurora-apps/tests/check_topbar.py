"""The menu bar's own logic, without a desktop: what its marks read, how an
app's shared menu becomes rows, and which text colour suits a wallpaper."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from aurora import core, dbusmenu, status, topbar, tray  # noqa: E402
except (ImportError, ValueError) as error:
    if __name__ == "__main__":
        raise
    # tests/check_system.sh has no GTK; the package build runs this with it.
    raise unittest.SkipTest(str(error))


class Status(unittest.TestCase):
    def test_network(self):
        nm = {"PrimaryConnectionType": "802-11-wireless", "WirelessEnabled": True, "AllDevices": ["/lo", "/wl"]}
        objects = {("/org/freedesktop/NetworkManager", status.NM): nm, ("/lo", status.NM + ".Device"): {"DeviceType": 32},
                   ("/wl", status.NM + ".Device"): {"DeviceType": 2},
                   ("/wl", status.NM + ".Device.Wireless"): {"ActiveAccessPoint": "/ap"},
                   ("/ap", status.NM + ".AccessPoint"): {"Strength": 40}}
        read = lambda path, iface: objects[path, iface]
        self.assertEqual(status.network(read), {"kind": "wifi", "bars": 2})
        nm["WirelessEnabled"] = False
        self.assertEqual(status.network(read), {"kind": "off"})
        nm["PrimaryConnectionType"] = "802-3-ethernet"
        self.assertEqual(status.network(read), {"kind": "wired"})

    def test_bluetooth_and_battery(self):
        self.assertIsNone(status.bluetooth({}))
        on = {"/a": {"org.bluez.Adapter1": {"Powered": True}}, "/d": {"org.bluez.Device1": {"Connected": False}}}
        self.assertEqual(status.bluetooth(on), "on")
        on["/d"]["org.bluez.Device1"]["Connected"] = True
        self.assertEqual(status.bluetooth(on), "linked")
        self.assertIsNone(status.battery({"IsPresent": False}))
        self.assertEqual(status.battery({"IsPresent": True, "Type": 2, "State": 2, "Percentage": 41.6}),
                         {"percent": 42, "plugged": False, "charging": False})


class Menus(unittest.TestCase):
    def test_only_left_items_open_by_pointing(self):
        bar = Mock(settings={"topBar": {"openOnHover": True}}, closed_at=0)
        for bar.open_item in (None, Mock()):
            for key in ("wifi", "calendar", "tray:example", "sound", "cc", "battery", "notifications", "bluetooth"):
                with patch.object(topbar.GLib, "timeout_add") as timer:
                    topbar.TopBar.enter(bar, Mock(key=key))
                    timer.assert_not_called()
            for key in ("poppy", "app", "menu:File", "menu:more"):
                with patch.object(topbar.GLib, "timeout_add") as timer:
                    topbar.TopBar.enter(bar, Mock(key=key))
                    timer.assert_called_once()

    def test_rows(self):
        menu = dbusmenu.Menu.__new__(dbusmenu.Menu)
        asked = []
        menu.call = lambda method, args, reply, done=None: asked.append((method, args.unpack()))
        menu.tree = (0, {}, [
            (1, {"label": "_File", "children-display": "submenu"}, [
                (2, {"label": "Save _As…", "shortcut": [["Control", "Shift", "s"]]}, []),
                (3, {"type": "separator"}, []),
                (4, {"label": "Hidden", "visible": False}, []),
                (5, {"label": "snake__case", "enabled": False, "toggle-state": 1}, [])]),
            (6, {"label": "Quiet", "visible": False}, [])])
        self.assertEqual(menu.titles(), [("File", 1)])
        save, line, last = menu.rows(1)
        self.assertEqual((save["label"], save["keys"]), ("Save As…", "⇧ ⌘ S"))
        self.assertIsNone(line)
        self.assertEqual((last["label"], last["on"], last["tick"]), ("snake_case", False, True))
        save["act"]()
        self.assertEqual((asked[-1][0], asked[-1][1][:2]), ("Event", (2, "clicked")))
        self.assertEqual(menu.rows(99), [])

    def test_tray_picture_must_be_whole(self):
        self.assertIsNone(tray.picture([(16, 16, b"short")], 16))
        self.assertIsNone(tray.picture([], 16))


class Look(unittest.TestCase):
    def test_every_mark_parses(self):
        for name, (_w, _h, parts) in topbar.MARKS.items():
            for d, _width, _alpha in parts:
                self.assertIsNotNone(topbar.Mark.path(d), name)
        for d in (topbar.STAR, topbar.BOLT):
            self.assertIsNotNone(topbar.Mark.path(d))

    def test_ink_follows_the_owners_colour(self):
        s = core.defaults()["settings"]
        s["appearance"]["colors"]["menuBar"] = "101010"
        t = core.theme(s)
        self.assertEqual(topbar.bar_ink(s, t), t["colors"]["menuBarText"])

    def test_ink_without_a_picture_follows_the_time_of_day(self):
        s = core.defaults()["settings"]
        with patch.object(core, "wallpaper_path", return_value=None), patch.object(core, "pairs", return_value={}):
            for mode, ink in (("light", "2b2620"), ("dark", "ffffff")):
                with patch.object(core, "wallpaper_mode", return_value=mode):
                    self.assertEqual(topbar.bar_ink(s, core.theme(s)), ink)


if __name__ == "__main__":
    unittest.main()
