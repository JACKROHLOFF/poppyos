"""aurora-menubar: the menu bar.

The poppy, the app in front and its menus on the left; Wi-Fi, sound, battery,
Control Center and the time on the right. Only the left menus follow the
pointer. Click a status item to open its panel.

The bar and every menu under it are one program and one drawing
(barmenu.py), so nothing on it can look or move differently from the rest.
It never restarts to change its look: `aurora-desktop refresh bar` asks the
running bar to read the settings again (the `reload` action), so it is always
there. The marks are paths drawn in the bar's own text colour, never tiled
pictures.
"""
import json
import math
import os
import re
import socket
import sys
import threading
from pathlib import Path

from . import ui  # noqa: F401  (must come before Gtk: it sets up layer-shell)

import gi  # noqa: E402

gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Gsk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as Layer  # noqa: E402

from . import barmenu, controlcenter, core, dbusmenu, exported, hw, menus, notifications, status, tray  # noqa: E402
from .barmenu import row  # noqa: E402
from .core import spawn  # noqa: E402

APP_ID = "dev.aurora.TopBar"
DWELL = 130       # ms on a title before its menu opens
WARM = 45         # ms once a menu is open, or was a moment ago
LINGER = 320      # ms a pointed-open menu stays after the pointer leaves it
NAMESPACE = "aurora-bar"

STROKE = "stroke"
# (width, height, [(path, "stroke" width or None to fill, opacity), …]): thin
# one-colour line art, drawn in the text colour (design: menu bar).
WIFI_ARCS = ("M1 4.2C5-.2 11-.2 15 4.2", "M3.5 7C6 4.3 10 4.3 12.5 7")
WIFI_DOT = "M6.9 9.8a1.1 1.1 0 1 0 2.2 0a1.1 1.1 0 1 0-2.2 0Z"
BLUETOOTH = "M2 4l6 5.5-3 2.8V1.7l3 2.8-6 5.5"
SPEAKER = "M1.5 4.5h3l4-3.3v10.6l-4-3.3h-3z"
WAVES = ("M11.5 4.2c1.2 1.3 1.2 3.3 0 4.6", "M14 2c2.4 2.5 2.4 6.5 0 9")


def _wifi(bars, dim=1.0):
    return 16, 12, [(WIFI_ARCS[0], 1.5, dim if bars > 2 else dim * .3), (WIFI_ARCS[1], 1.5, dim if bars > 1 else dim * .3),
                    (WIFI_DOT, None, dim)]


MARKS = {
    "wifi-1": _wifi(1), "wifi-2": _wifi(2), "wifi-3": _wifi(3), "wifi-0": _wifi(3, .38),
    "wired": (16, 12, [("M3 1.5h10v6H3zM5 7.5v3M8 7.5v3M11 7.5v3", 1.4, 1)]),
    "bt-on": (10, 14, [(BLUETOOTH, 1.4, 1)]),
    "bt-off": (10, 14, [(BLUETOOTH, 1.4, .38)]),
    "bt-linked": (16, 14, [("M5 4l6 5.5-3 2.8V1.7l3 2.8-6 5.5", 1.4, 1), ("M1 7h.1M14.9 7h.1", 2, 1)]),
    "sound-0": (18, 13, [(SPEAKER, None, 1)]),
    "sound-1": (18, 13, [(SPEAKER, None, 1), (WAVES[0], 1.4, 1), (WAVES[1], 1.4, .3)]),
    "sound-2": (18, 13, [(SPEAKER, None, 1), (WAVES[0], 1.4, 1), (WAVES[1], 1.4, 1)]),
    "muted": (18, 13, [(SPEAKER, None, .45), ("M12 4.5l4 4M16 4.5l-4 4", 1.4, 1)]),
    "controlCenter": (16, 13, [("M1 3.5h14M1 9.5h14", 1.4, .55),
                               ("M2.6 3.5a2.4 2.4 0 1 0 4.8 0a2.4 2.4 0 1 0-4.8 0Z", None, 1),
                               ("M8.6 9.5a2.4 2.4 0 1 0 4.8 0a2.4 2.4 0 1 0-4.8 0Z", None, 1)]),
    # A mariposa lily, a quiet bowl held upright: Do Not Disturb.
    "dnd": (15, 15, [("M7.5 13.5C3.7 13.5 1.3 10.2 1.3 6.2 3.7 7.2 5.6 9.2 7.5 13.5ZM7.5 13.5C11.3 13.5 13.7 10.2 "
                      "13.7 6.2 11.3 7.2 9.4 9.2 7.5 13.5ZM7.5 12.3C5.9 9.4 5.9 5.4 7.5 1.8 9.1 5.4 9.1 9.4 7.5 12.3Z",
                      None, 1)]),
}
# A shooting star with its petals swept back: notifications (design: Flowers.md).
STAR = ("M12.5 23.2 10.8 18.6 14.2 18.6ZM9.3 17.7C9 15.8 10.2 14.4 12.5 14.4S16 15.8 15.7 17.7ZM11.5 13.7C9.8 10.5 10.3 "
        "5.6 12.5.8 14.7 5.6 15.2 10.5 13.5 13.7ZM10.3 14.1C7.3 12.5 4.8 8.6 3.9 4.2 8 6 10.9 9.6 11.3 13.2ZM14.7 "
        "14.1C17.7 12.5 20.2 8.6 21.1 4.2 17 6 14.1 9.6 13.7 13.2ZM9.4 15.2C6.3 15.5 3 14 .6 11.3 4.3 10.6 7.7 11.6 9.9 "
        "13.9ZM15.6 15.2C18.7 15.5 22 14 24.4 11.3 20.7 10.6 17.3 11.6 15.1 13.9Z")
BOLT = "M7.4 .2 1.4 6.9h3.5L3.8 11.8 9.8 5.1H6.3Z"


def css(t, ink):
    sp = t["space"]
    # The bar is see-through over any wallpaper, so nothing is drawn behind the
    # words; a colour the owner picked fills it.
    own = core.load()["appearance"]["colors"].get("menuBar")
    p = t["palette"]
    curve = f"{t['motion']['fast']} {t['motion']['curve']}"
    return f"""
window.menu-bar {{ background: {'#' + t['colors']['menuBar'] if own else 'transparent'}; color: #{ink}; }}
window.menu-bar label {{ font-size: 13.5px; font-weight: 500; }}
.bar-item {{ transition: opacity {curve}; }}
.bar-item > .pill {{
  margin: {(t['barHeight'] - t['control']) // 2}px 0; padding: 0 {sp['sm'] + 1}px; border-radius: {t['radiusSmall']}px;
  transition: background-color {curve};
}}
.bar-item.mark > .pill {{ padding: 0 {sp['sm']}px; }}
.bar-item:hover > .pill {{ background-color: alpha(#{ink}, 0.10); }}
.bar-item.open > .pill {{ background-color: alpha(#{ink}, 0.18); }}
.bar-item.app label {{ font-weight: 700; }}
.dot {{ min-width: 6px; min-height: 6px; border-radius: 99px; background: alpha(#{ink}, 0.35); margin: 0 3px;
  transition: background-color {curve}, min-width {curve}; }}
.dot.here {{ background: #{ink}; min-width: 14px; }}
.bar-menu.cc {{ padding: {sp['xs']}px; }}
.bar-menu .menu .header {{ min-height: {t['control']}px; }}
.bar-menu .passline {{ padding: {sp['xs']}px {sp['sm']}px {sp['sm']}px; }}
.bar-menu .careful {{ color: #{p['careful-text']}; }}
""" + barmenu.css(t)


# --- drawing --------------------------------------------------------------------

class Mark(Gtk.Widget):
    """One of MARKS, drawn from its paths at any size and in the text colour."""
    cache = {}

    def __init__(self, name=None):
        super().__init__(valign=Gtk.Align.CENTER, can_target=False)
        self.name = name

    def show(self, name):
        if name != self.name:
            old, self.name = self.name, name
            if old is None or MARKS[old][:2] != MARKS[name][:2]:
                self.queue_resize()
            self.queue_draw()

    def do_measure(self, orientation, for_size):
        w, h = MARKS[self.name][:2] if self.name else (0, 0)
        size = w if orientation == Gtk.Orientation.HORIZONTAL else h
        return size, size, -1, -1

    @classmethod
    def path(cls, d):
        if d not in cls.cache:
            cls.cache[d] = Gsk.Path.parse(d)
        return cls.cache[d]

    @classmethod
    def draw(cls, snapshot, color, parts):
        for d, width, alpha in parts:
            tint = color.copy()
            tint.alpha *= alpha
            if width is None:
                snapshot.append_fill(cls.path(d), Gsk.FillRule.WINDING, tint)
            else:
                stroke = Gsk.Stroke.new(width)
                stroke.set_line_cap(Gsk.LineCap.ROUND)
                stroke.set_line_join(Gsk.LineJoin.ROUND)
                snapshot.append_stroke(cls.path(d), stroke, tint)

    def do_snapshot(self, snapshot):
        if self.name:
            w, h, parts = MARKS[self.name]
            snapshot.translate(Graphene.Point().init((self.get_width() - w) / 2, (self.get_height() - h) / 2))
            self.draw(snapshot, self.get_color(), parts)


class Glyph(Gtk.Widget):
    """A one-colour drawing from an SVG file's path (the poppy) or STAR, scaled to a height."""

    def __init__(self, d, box, height, lift=None):
        super().__init__(valign=Gtk.Align.CENTER, can_target=False)
        self.d, self.box, self.h, self.lift = d, box, height, lift

    def do_measure(self, orientation, for_size):
        size = round(self.box[2] / self.box[3] * self.h) if orientation == Gtk.Orientation.HORIZONTAL else self.h
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        k = self.h / self.box[3]
        snapshot.translate(Graphene.Point().init(0, (self.get_height() - self.h) / 2))
        snapshot.scale(k, k)
        snapshot.translate(Graphene.Point().init(-self.box[0], -self.box[1]))
        if self.lift:  # potrace drawings: upside down, ten times too big
            snapshot.translate(Graphene.Point().init(*self.lift[0]))
            snapshot.scale(*self.lift[1])
        snapshot.append_fill(Mark.path(self.d), Gsk.FillRule.WINDING, self.get_color())


def poppy():
    """The PoppyOS poppy, where macOS has its apple."""
    try:
        text = (core.BRANDING / "poppy-glyph.svg").read_text()
        box = tuple(float(v) for v in re.search(r'viewBox="([^"]+)"', text)[1].split())
        d = " ".join(re.findall(r'\sd="([^"]+)"', text))
        move = re.search(r"translate\(([-\d.]+),([-\d.]+)\) scale\(([-\d.]+),([-\d.]+)\)", text)
        lift = ((float(move[1]), float(move[2])), (float(move[3]), float(move[4]))) if move else None
        return Glyph(d, box, 17, lift)
    except (OSError, TypeError, ValueError):
        return Mark("dnd")


class Battery(Gtk.Widget):
    """The outline with the charge in it, and a bolt while it charges."""

    def __init__(self, low):
        super().__init__(valign=Gtk.Align.CENTER, can_target=False)
        self.level, self.bolt, self.low = 100, False, low

    def show(self, level, plugged, low):
        self.level, self.bolt, self.low = level, plugged, low
        self.queue_draw()

    def do_measure(self, orientation, for_size):
        size = 26 if orientation == Gtk.Orientation.HORIZONTAL else 13
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        color = self.get_color()
        soft = color.copy()
        soft.alpha *= .45
        builder = Gsk.PathBuilder.new()
        rect = Gsk.RoundedRect()
        rect.init_from_rect(Graphene.Rect().init(.5, .5, 22, 12), 3.8)
        builder.add_rounded_rect(rect)
        snapshot.append_stroke(builder.to_path(), Gsk.Stroke.new(1), soft)
        snapshot.append_fill(Mark.path("M24 4.4c1 .3 1.6 1.1 1.6 2.1s-.6 1.8-1.6 2.1Z"), Gsk.FillRule.WINDING, soft)
        fill = color
        if self.level <= 20 and not self.bolt:
            fill = Gdk.RGBA()
            fill.parse("#" + self.low)
        width = max(2.0, 19 * self.level / 100)
        rect = Gsk.RoundedRect()
        rect.init_from_rect(Graphene.Rect().init(2, 2, width, 9), min(2.3, width / 2))
        snapshot.push_rounded_clip(rect)
        snapshot.append_color(fill, Graphene.Rect().init(2, 2, width, 9))
        snapshot.pop()
        if self.bolt:
            bolt = Mark.path(BOLT)
            snapshot.translate(Graphene.Point().init(5.9, .5))
            # A gap in the bar's own ink around the bolt, so it reads at any charge.
            dark = color.red + color.green + color.blue > 1.5
            halo = Gdk.RGBA()
            halo.parse("rgba(43,38,32,.9)" if dark else "rgba(253,251,246,.95)")
            edge = Gsk.Stroke.new(2.2)
            edge.set_line_join(Gsk.LineJoin.ROUND)
            snapshot.append_stroke(bolt, edge, halo)
            snapshot.append_fill(bolt, Gsk.FillRule.WINDING, color)


# --- one thing on the bar ----------------------------------------------------------

class Item(Gtk.Box):
    """A title or a mark. The whole height of the bar is its target, up to the
    screen's edge, so a pointer thrown at the top of the screen always lands."""

    def __init__(self, bar, key, child, menu=None, css_class=None, secondary=None, width=None):
        super().__init__(css_classes=["bar-item"] + ([css_class] if css_class else []),
                         accessible_role=Gtk.AccessibleRole.MENU_ITEM)
        self.bar, self.key, self.menu, self.secondary, self.card_width = bar, key, menu, secondary, width
        self.pill = Gtk.Box(css_classes=["pill"], vexpand=True)
        self.pill.append(child)
        self.append(self.pill)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: bar.app.enter(self))
        motion.connect("leave", lambda *_: bar.app.leave(self))
        self.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._pressed)
        self.add_controller(click)

    def _pressed(self, gesture, _n, _x, _y):
        if gesture.get_current_button() == Gdk.BUTTON_SECONDARY and self.secondary:
            self.bar.app.shut()
            self.secondary()
        else:
            self.bar.app.press(self)

    def name(self, text):
        self.update_property([Gtk.AccessibleProperty.LABEL], [text])
        return self


class Bar(Gtk.ApplicationWindow):
    def __init__(self, app, monitor):
        super().__init__(application=app, decorated=False, css_classes=["menu-bar"])
        self.app, self.monitor = app, monitor
        Layer.init_for_window(self)
        Layer.set_namespace(self, NAMESPACE)
        Layer.set_layer(self, Layer.Layer.TOP)
        Layer.set_monitor(self, monitor)
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        for e in (Layer.Edge.TOP, Layer.Edge.LEFT, Layer.Edge.RIGHT):
            Layer.set_anchor(self, e, True)
        self.left = Gtk.Box(halign=Gtk.Align.START)
        self.right = Gtk.Box(halign=Gtk.Align.END, hexpand=True)
        line = Gtk.Box()
        line.append(self.left)
        line.append(self.right)
        self.set_child(line)
        self.build()
        self.present()

    def build(self):
        app, t = self.app, self.app.t
        for box in (self.left, self.right):
            while child := box.get_first_child():
                box.remove(child)
        self.set_size_request(-1, t["barHeight"])
        Layer.set_exclusive_zone(self, t["barHeight"])
        tb, panel = app.settings["topBar"], t["panelWidth"]
        cc = app.settings["controlCenter"]["enabled"]

        logo = Item(self, "poppy", poppy(), app.poppy_rows).name("PoppyOS")
        logo.pill.set_margin_start(t["edge"])
        self.left.append(logo)
        self.name = Gtk.Label(ellipsize=3, max_width_chars=26)
        self.app_item = Item(self, "app", self.name, app.app_rows, "app")
        if tb["showAppName"]:
            self.left.append(self.app_item)
        self.titles = Gtk.Box()
        self.left.append(self.titles)

        self.dots = Gtk.Box(valign=Gtk.Align.CENTER, margin_end=t["space"]["sm"], visible=tb["showDesktopDots"])
        self.right.append(self.dots)
        self.tray = Gtk.Box()
        self.right.append(self.tray)
        page = lambda name: lambda: spawn(["aurora-settings", "--page", name])

        def mark(key, mark, title, menu, secondary=None):
            item = Item(self, key, mark, lambda: app.panel(menu), "mark", secondary, panel).name(title)
            self.right.append(item)
            return item
        self.wifi, self.bluetooth, self.sound = Mark("wifi-0"), Mark("bt-off"), Mark("sound-2")
        self.wifi_item = mark("wifi", self.wifi, "Wi-Fi", "wifi", page("wifi"))
        self.bluetooth_item = mark("bluetooth", self.bluetooth, "Bluetooth", "bluetooth", page("bluetooth"))
        self.sound_item = mark("sound", self.sound, "Sound", "sound",
                               lambda: spawn(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]))
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", app.scroll_volume)
        self.sound_item.add_controller(wheel)
        charge = Gtk.Box(spacing=t["space"]["xs"] + 1)
        self.percent = Gtk.Label(css_classes=["numeric"], visible=tb["showBatteryPercent"])
        self.battery = Battery(t["palette"]["careful"])
        charge.append(self.percent)
        charge.append(self.battery)
        self.battery_item = mark("battery", charge, "Battery", "battery", page("battery"))
        notes = Gtk.Box(spacing=t["space"]["xs"])
        self.star = Glyph(STAR, (0, 0, 25, 24), 15)
        self.lily = Mark("dnd")
        self.count = Gtk.Label(css_classes=["numeric"])
        for w in (self.star, self.lily, self.count):
            notes.append(w)
        self.notes_item = mark("notifications", notes, "Notifications", "notifications",
                               lambda: app.center.set_dnd(not app.center.dnd))
        if cc:
            mark("cc", Mark("controlCenter"), "Control Center", "cc")
        self.clock = Gtk.Label(css_classes=["numeric"])
        self.clock_item = Item(self, "calendar", self.clock, lambda: app.panel("calendar"), None,
                               (lambda: spawn(["aurora-controlcenter", "--playing"])) if cc and tb["mediaNotch"] else None,
                               panel).name("Date and time")
        self.clock_item.pill.set_margin_end(t["edge"])
        self.right.append(self.clock_item)
        for part in ("window", "network", "bluetooth", "battery", "sound", "notifications", "tray", "clock", "dots"):
            self.show_part(part)

    def items(self):
        out = []
        for box in (self.left, self.titles, self.tray, self.right):
            child = box.get_first_child()
            while child:
                if isinstance(child, Item) and child.get_visible():
                    out.append(child)
                child = child.get_next_sibling()
        rank = {id(i): i.compute_bounds(self)[1].get_x() for i in out}
        return sorted(out, key=lambda i: rank[id(i)])

    def find(self, key):
        return next((i for i in self.items() if i.key == key), None)

    # -- what each part shows --------------------------------------------------------

    def show_part(self, part):
        getattr(self, "_" + part)()

    def _window(self):
        self.name.set_label(self.app.app_title)
        self.app_item.name(self.app.app_title)
        while child := self.titles.get_first_child():
            self.titles.remove(child)
        titles = self.app.titles()
        # The menus stop before the camera; the rest wait behind a »
        limit = self._camera()
        used = 0
        for box in (self.left,):
            child = box.get_first_child()
            while child:
                if child is not self.titles and child.get_visible():
                    used += child.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                child = child.get_next_sibling()
        for i, (label, rows) in enumerate(titles):
            item = Item(self, "menu:" + label, Gtk.Label(label=label), rows).name(label)
            used += item.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            room = limit - (34 if i < len(titles) - 1 else 0)
            if used > room and i:
                rest = [row(name, children=fill) for name, fill in titles[i:]]
                self.titles.append(Item(self, "menu:more", Gtk.Label(label="»"), lambda: rest).name("More menus"))
                break
            self.titles.append(item)

    def _camera(self):
        """Where the camera's notch starts on this screen, or its middle without one."""
        width = self.monitor.get_geometry().width
        dev = hw.device()
        notch = dev.get("notch", {}).get("width", 0) / max(1, self.monitor.get_scale())
        built_in = (self.monitor.get_connector() or "").startswith(("eDP", "DSI"))
        return (width - notch) / 2 - 8 if notch and built_in else width * .6

    def _network(self):
        n = self.app.status.network
        self.wifi.show({"wired": "wired", "wifi": f"wifi-{n.get('bars', 3)}"}.get(n["kind"], "wifi-0"))

    def _bluetooth(self):
        state = self.app.status.bluetooth
        self.bluetooth_item.set_visible(state is not None)
        self.bluetooth.show("bt-" + (state or "off"))

    def _battery(self):
        b = self.app.status.battery
        self.battery_item.set_visible(b is not None)
        if b:
            self.percent.set_label(f"{b['percent']}%")
            self.battery.show(b["percent"], b["plugged"], self.app.t["palette"]["careful"])

    def _sound(self):
        v = self.app.status.sound
        self.sound_item.set_visible(v is not None)
        if v:
            self.sound.show("muted" if v["muted"] or not v["level"] else "sound-1" if v["level"] < 50 else "sound-2")

    def _notifications(self):
        c = self.app.center
        count = len(c.items)
        self.notes_item.set_visible(self.app.settings["controlCenter"]["enabled"] and (c.dnd or count > 0))
        self.star.set_visible(not c.dnd)
        self.lily.set_visible(c.dnd)
        self.count.set_visible(not c.dnd)
        self.count.set_label(str(count))

    def _clock(self):
        self.clock.set_label(self.app.time)

    def _dots(self):
        while child := self.dots.get_first_child():
            self.dots.remove(child)
        for ident, here in self.app.desktops:
            dot = Gtk.Box(css_classes=["dot"] + (["here"] if here else []), valign=Gtk.Align.CENTER)
            click = Gtk.GestureClick()
            click.connect("released", lambda *_a, i=ident: core.hypr_eval(f"hl.dispatch(hl.dsp.focus({{ workspace = {i} }}))"))
            dot.add_controller(click)
            self.dots.append(dot)

    def _tray(self):
        while child := self.tray.get_first_child():
            self.tray.remove(child)
        for thing in self.app.tray.shown():
            art = thing.paintable(max(1, round(self.monitor.get_scale())))
            image = Gtk.Image(pixel_size=16, valign=Gtk.Align.CENTER)
            if isinstance(art, Gdk.Paintable):
                image.set_from_paintable(art)
            elif art is not None:
                image.set_from_gicon(art)
            else:
                image.set_from_icon_name("application-x-executable-symbolic")
            self.tray.append(Item(self, "tray:" + thing.name + thing.path, image, lambda th=thing: self.app.tray_rows(th),
                                  "mark", thing.activate).name(thing.title))


# --- the program --------------------------------------------------------------------

def bar_ink(settings, t):
    """Dark or light words, whichever reads better on the strip of wallpaper
    they sit on (or on the owner's own bar colour)."""
    dark, light = "2b2620", "ffffff"
    if settings["appearance"]["colors"].get("menuBar"):
        return t["colors"]["menuBarText"]
    mode = core.wallpaper_mode(settings)
    path = core.wallpaper_path(settings)
    paired = core.pairs(mode).get(settings["appearance"]["wallpaper"])
    try:
        picture = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(paired or path), 160, -1, True)
        strip = picture.new_subpixbuf(0, 0, picture.get_width(), max(2, picture.get_height() // 28))
        small = strip.scale_simple(12, 1, GdkPixbuf.InterpType.BILINEAR)
        px, n = small.get_pixels(), small.get_n_channels()
        shades = [px[i * n:i * n + 3].hex() for i in range(12)]
    except (GLib.Error, TypeError, OSError):
        return dark if mode == "light" else light
    # The worst spot decides: words must be readable all along the bar.
    worst = {c: sorted(core.contrast(s, c) for s in shades)[2] for c in (dark, light)}
    return max(worst, key=worst.get)


class TopBar(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.bars = []
        self.window = {}
        self.app_title = "Files"
        self.source = None          # the front app's own menus, when it shares them
        self.desktops = []
        self.time = ""
        self.open_item = None
        self.timer = self.leaving = 0
        self.closed_at = 0
        self.provider = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        ui.start_app("panels")
        self.hold()
        self.read_settings()
        self.session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.center = notifications.Remote(self.session)
        self.center.watchers.append(lambda: self.each("notifications"))
        self.status = status.Status(self.each)
        self.tray = tray.Tray(self.session, lambda: self.each("tray"), self.refill)
        self.layer = barmenu.MenuLayer(self)
        self.layer.on_inside = self.over_card
        self.layer.on_closed = self.menu_closed
        self.layer.on_step = self.step
        self.panels = {}
        self.names = None
        for name, fn in (("reload", lambda *_: self.reload()), ("open", None)):
            action = Gio.SimpleAction.new(name, GLib.VariantType("s") if name == "open" else None)
            action.connect("activate", fn or (lambda _a, key: self.toggle(key.get_string())))
            self.add_action(action)
        monitors = Gdk.Display.get_default().get_monitors()
        monitors.connect("items-changed", lambda *_: GLib.timeout_add(150, self.place))
        self.place()
        self.tick()
        self.session.signal_subscribe(None, exported.PANEL_NAME, "Changed", exported.PANEL_PATH, None,
                                      Gio.DBusSignalFlags.NONE, lambda *a: self.menus_changed(*a[5].unpack()[1:]))
        Gio.bus_watch_name_on_connection(self.session, menus.NAME, Gio.BusNameWatcherFlags.NONE,
                                         self.ask_menus, lambda *_: self.menus_changed("", ""))
        threading.Thread(target=self.follow, daemon=True).start()
        # Build the panels while nothing else is happening, so the first one opens at once.
        GLib.timeout_add(900, self.warm)

    def do_activate(self):
        pass

    def read_settings(self):
        self.settings = core.load()
        self.t = core.on(core.theme(self.settings), "panels")
        display = Gdk.Display.get_default()
        if self.provider:
            Gtk.StyleContext.remove_provider_for_display(display, self.provider)
        self.provider = Gtk.CssProvider()
        self.provider.load_from_string(ui.base_css(self.t) + controlcenter.css(self.t) +
                                       css(self.t, bar_ink(self.settings, core.theme(self.settings))))
        # Above the sheet start_app installed, which a new theme replaces.
        Gtk.StyleContext.add_provider_for_display(display, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)

    def reload(self):
        """New settings, theme or time of day: change in place."""
        self.shut()
        light = core.load()["appearance"]["theme"] == "light"
        Adw.StyleManager.get_default().set_color_scheme(
            Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)
        self.read_settings()
        self.layer.tune()
        self.panels.clear()
        self.tick(once=True)
        for bar in self.bars:
            bar.build()
        GLib.timeout_add(900, self.warm)

    def place(self):
        """One bar on every screen."""
        monitors = Gdk.Display.get_default().get_monitors()
        now = [m for m in (monitors.get_item(i) for i in range(monitors.get_n_items())) if m and m.is_valid()]
        for bar in [b for b in self.bars if b.monitor not in now]:
            self.bars.remove(bar)
            bar.destroy()
        for m in now:
            if all(b.monitor is not m for b in self.bars):
                self.bars.append(Bar(self, m))
        return False

    def each(self, part):
        for bar in self.bars:
            bar.show_part(part)

    # -- the time ------------------------------------------------------------------

    def tick(self, once=False):
        tb = self.settings["topBar"]
        now = GLib.DateTime.new_now_local()
        date = "%a %b %-d  " if tb["showDate"] else "%a "
        hours = ("%H:%M" if tb["clock24Hour"] else "%-I:%M") + (":%S" if tb["showSeconds"] else "")
        text = now.format(date + hours + ("" if tb["clock24Hour"] else " %p"))
        if text != self.time:
            self.time = text
            self.each("clock")
        if not once:
            # Woken on the second, never drifting behind it.
            left = 1 - now.get_microsecond() / 1e6 + (0 if tb["showSeconds"] else 59 - now.get_second())
            GLib.timeout_add(max(20, int(left * 1000) + 15), self.tick)
        return False

    # -- the app in front ------------------------------------------------------------

    def follow(self):
        """Hyprland's own events, on a thread; the front window is read after each."""
        signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
        if not signature:
            return
        folder = Path(GLib.get_user_runtime_dir()) / "hypr" / signature
        self.read_window(folder)
        try:
            with socket.socket(socket.AF_UNIX) as stream:
                stream.connect(str(folder / ".socket2.sock"))
                with stream.makefile("rb") as lines:
                    for line in lines:
                        if line.startswith((b"activewindowv2>>", b"workspacev2>>", b"createworkspacev2>>",
                                            b"destroyworkspacev2>>", b"focusedmonv2>>", b"closewindow>>")):
                            self.read_window(folder)
        except OSError:
            pass

    def read_window(self, folder):
        def ask(what, empty):
            try:
                return json.loads(exported.Registrar.ask(folder, b"j/" + what) or "null") or empty
            except (OSError, ValueError):
                return empty
        window = ask(b"activewindow", {})
        desktops = []
        if self.settings["topBar"]["showDesktopDots"]:
            here = ask(b"activeworkspace", {}).get("id")
            desktops = [(w["id"], w["id"] == here) for w in sorted(ask(b"workspaces", []), key=lambda w: w["id"])
                        if w.get("id", 0) > 0]
        GLib.idle_add(self.window_changed, window, desktops)

    def window_changed(self, window, desktops):
        if desktops != self.desktops:
            self.desktops = desktops
            self.each("dots")
        self.next_window = window
        if not self.layer.pinned:   # a menu with the keyboard isn't a new app
            self.take_window()
        return False

    def take_window(self):
        window = self.next_window
        cls = window.get("class") or ""
        changed = window.get("address") != self.window.get("address") or cls != self.window.get("class")
        self.window = window
        if not changed:
            return
        if cls and (self.names is None or cls not in self.names):
            self.names = core.app_names()
        self.app_title = core.app_name(cls, self.names) if cls else "Files"
        self.each("window")

    def ask_menus(self, *_):
        def got(bus, result):
            try:
                self.menus_changed(*bus.call_finish(result).unpack()[1:])
            except GLib.Error:
                pass
        self.session.call(menus.NAME, exported.PANEL_PATH, exported.PANEL_NAME, "Active", None, None,
                          Gio.DBusCallFlags.NO_AUTO_START, 1000, None, got)

    def menus_changed(self, name, path):
        old = self.source
        if old and (old.name, old.path) == (name, path):
            return
        if old:
            old.close()
        self.source = None
        if name and path != menus.STANDARD:
            self.source = dbusmenu.Menu(self.session, name, path, self.source_changed)
        elif old:
            self.each("window")

    def source_changed(self):
        self.each("window")
        self.refill()

    def titles(self):
        if self.source and (own := self.source.titles()):
            return [(name, lambda k=key: (self.source.about(k), self.source.rows(k))[1]) for name, key in own]
        if self.window.get("address"):
            return [("File", self.file_rows), ("Edit", self.edit_rows), ("View", self.view_rows),
                    ("Window", self.window_rows)]
        return [("File", self.desk_file_rows), ("Go", self.go_rows)]

    # -- the menus -------------------------------------------------------------------

    def poppy_rows(self):
        return [None if e is None else row(e[0], lambda c=e[1]: spawn(c), e[2].replace("  ", " "))
                for e in controlcenter.MENU]

    def _do(self, *args):
        address = self.window.get("address", "")
        return lambda: spawn(["aurora-desktop", *args, address])

    def app_rows(self):
        if not self.window.get("address"):
            return [barmenu.head("Files"), row("About PoppyOS", lambda: spawn(["aurora-settings", "--page", "about"])), None,
                    row("System Settings…", lambda: spawn(["aurora-settings"]), "⌘ ,"),
                    row("Show All Windows", lambda: spawn(["aurora-desktop", "restore-all"]))]
        name = self.app_title
        return [barmenu.head(name),
                row("Settings…", self._do("app", "settings"), "⌘ ,"), None,
                row(f"Hide {name}", self._do("app", "hide"), "⌘ H"),
                row("Hide Others", self._do("app", "hide-others"), "⌥ ⌘ H"),
                row("Show All", self._do("app", "show-all")), None,
                row(f"Quit {name}", self._do("app", "quit"), "Hold ⌘ Q" if self.window.get("class") == "chatgpt" else "⌘ Q"),
                row(f"Force Quit {name}", self._do("app", "force-quit"), "⌥ ⌘ Esc" if self.window.get("class") == "chatgpt" else "Hold ⌘ Q")]

    def file_rows(self):
        return [row("New Window", self._do("app", "new-window"), "⌘ N"), None,
                row("Open…", self._do("edit", "open"), "⌘ O"),
                row("Save", self._do("edit", "save"), "⌘ S"), None,
                row("Close Window", self._do("window", "close"), "⌘ W"), None,
                row("Print…", self._do("edit", "print"), "⌘ P")]

    def edit_rows(self):
        e = lambda label, action, keys: row(label, self._do("edit", action), keys)
        return [e("Undo", "undo", "⌘ Z"), e("Redo", "redo", "⇧ ⌘ Z"), None,
                e("Cut", "cut", "⌘ X"), e("Copy", "copy", "⌘ C"), e("Paste", "paste", "⌘ V"),
                e("Select All", "select-all", "⌘ A"), None, e("Find…", "find", "⌘ F")]

    def view_rows(self):
        return [row("Actual Size", self._do("edit", "zoom-reset"), "⌘ 0"),
                row("Zoom In", self._do("edit", "zoom-in"), "⌘ +"),
                row("Zoom Out", self._do("edit", "zoom-out"), "⌘ −"), None,
                row("Enter Full Screen", self._do("window", "fullscreen"))]

    def window_rows(self):
        address, cls = self.window["address"], self.window.get("class")
        rows = [row("Minimize", self._do("window", "minimize"), "⌘ M"), row("Zoom", self._do("window", "zoom"), "⌃ ⌘ F")]
        if self.settings["windows"]["style"] != "tiled":
            rows += [row("Move & Resize", children=[
                row("Left Half", self._do("window", "left"), "⌃ ⌥ ←"), row("Right Half", self._do("window", "right"), "⌃ ⌥ →"),
                row("Top Half", self._do("window", "top"), "⌃ ⌥ ↑"), row("Bottom Half", self._do("window", "bottom"), "⌃ ⌥ ↓"),
                None, row("Center", self._do("window", "center"), "⌃ ⌥ C")])]
        rows += [row("Tile Windows…", lambda: spawn(["aurora-settings", "--page", "tile"])), None,
                 row("Bring All to Front", self._do("app", "show-all"))]
        windows = [c for c in core.hyprctl_json("clients") or [] if c.get("class") == cls and c.get("mapped", True)]
        if windows:
            rows.append(None)
        for c in sorted(windows, key=lambda c: c.get("focusHistoryID", 0))[:12]:
            rows.append(row(c.get("title") or self.app_title,
                            lambda a=c["address"]: spawn(["aurora-desktop", "window", "focus", a]), tick=c["address"] == address))
        return rows

    def desk_file_rows(self):
        return [row("New Files Window", lambda: spawn(["nautilus", "--new-window"]), "⌘ E"),
                row("New Terminal Window", lambda: spawn(["foot"])), None,
                row("App Library", lambda: spawn(["aurora-launchpad"]), "⌘ Space")]

    def go_rows(self):
        kinds = (("Desktop", GLib.UserDirectory.DIRECTORY_DESKTOP), ("Documents", GLib.UserDirectory.DIRECTORY_DOCUMENTS),
                 ("Downloads", GLib.UserDirectory.DIRECTORY_DOWNLOAD), ("Pictures", GLib.UserDirectory.DIRECTORY_PICTURES),
                 ("Music", GLib.UserDirectory.DIRECTORY_MUSIC), ("Videos", GLib.UserDirectory.DIRECTORY_VIDEOS))
        go = lambda path: lambda: spawn(["nautilus", "--new-window", path])
        rows = [row("Home", go(str(core.HOME)))]
        rows += [row(label, go(path)) for label, kind in kinds
                 if (path := GLib.get_user_special_dir(kind)) and os.path.isdir(path)]
        return rows + [None, row("Trash", go("trash:///"))]

    def tray_rows(self, thing):
        if thing.menu and (rows := thing.menu.rows()):
            thing.menu.about(0)
            return rows
        return [row(f"Open {thing.title}", thing.activate)]

    def panel(self, key):
        """Wi-Fi, Bluetooth, Sound, Battery, the calendar, notifications, Control Center."""
        if key not in self.panels:
            close = lambda after=None: (self.shut(), after and after())
            kinds = {f[2:]: k for f, k in controlcenter.MENUS.items()}
            if key == "cc":
                self.panels[key] = controlcenter.ControlCenter(close, self.center)
            elif key == "notifications":
                self.panels[key] = controlcenter.NotificationsMenu(self.center, close)
            else:
                self.panels[key] = kinds[key](close)
            self.panels[key].wants_keys = lambda: self.open_item and self.layer.pin()
        else:
            self.panels[key].refresh()
        return self.panels[key]

    def warm(self):
        for key in ("wifi", "bluetooth", "sound", "battery", "calendar", *(
                ("notifications", "cc") if self.settings["controlCenter"]["enabled"] else ())):
            self.panel(key)
        return False

    # -- pointing and clicking -----------------------------------------------------------

    def enter(self, item):
        self._cancel("timer")
        # Crossing a status item must neither switch a pinned menu nor
        # cancel the pending close of a left-hand menu.
        if item.key not in ("poppy", "app") and not item.key.startswith("menu:"):
            return
        self._cancel("leaving")
        if self.open_item is item or not (self.settings["topBar"]["openOnHover"] or self.open_item):
            return
        warm = self.open_item or GLib.get_monotonic_time() - self.closed_at < 400_000
        self.timer = GLib.timeout_add(WARM if warm else DWELL, self._pointed, item)

    def _pointed(self, item):
        self.timer = 0
        # Holding something (a file, a window) is not asking for a menu.
        if item.get_root() and not self._button_down():
            self.show(item, pinned=self.layer.pinned)
        return False

    def leave(self, _item):
        self._cancel("timer")
        self._later()

    def over_card(self, inside):
        if inside:
            self._cancel("timer")
            self._cancel("leaving")
        else:
            self._later()

    def _later(self):
        self._cancel("leaving")
        if self.open_item and not self.layer.pinned:
            self.leaving = GLib.timeout_add(LINGER, self._left)

    def _left(self):
        if self._button_down():     # still dragging a slider
            return True
        self.leaving = 0
        self.layer.close()
        return False

    def _button_down(self):
        pointer = Gdk.Display.get_default().get_default_seat().get_pointer()
        return bool(pointer and pointer.get_modifier_state() & Gdk.ModifierType.BUTTON1_MASK)

    def _cancel(self, name):
        if getattr(self, name):
            GLib.source_remove(getattr(self, name))
            setattr(self, name, 0)

    def press(self, item):
        self._cancel("timer")
        self._cancel("leaving")
        if self.open_item is item and self.layer.pinned:
            self.shut()
        elif self.open_item is item:
            self.layer.pin()
        else:
            self.show(item, pinned=True)

    def toggle(self, key):
        """A shortcut or a command asked for one of the bar's menus."""
        name = next((m["name"] for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
        bar = next((b for b in self.bars if b.monitor.get_connector() == name), self.bars[0] if self.bars else None)
        item = bar and bar.find(key)
        if item:
            self.press(item)

    def show(self, item, pinned=False):
        what = item.menu()
        if isinstance(what, list):
            if not what:
                return
            what = barmenu.Rows(self.layer, what)
        what.opener = None
        ok, box = item.pill.compute_bounds(item.bar)
        self._mark(item)
        self.layer.open(what, box.get_x(), self.t["barHeight"] + self.t["space"]["xs"], item.card_width, item.bar.monitor)
        if pinned != self.layer.pinned:
            self.layer.pin(pinned)

    def _mark(self, item):
        if self.open_item:
            self.open_item.remove_css_class("open")
        self.open_item = item
        if item:
            item.add_css_class("open")

    def refill(self):
        """An app changed the menu that is open: change its rows where they are."""
        item = self.open_item
        front = self.layer.stage.cards[0].content if self.layer.stage.cards else None
        if item and isinstance(front, barmenu.Rows) and len(self.layer.stage.cards) == 1:
            if item.get_root() is None:      # its title was rebuilt under it
                item = item.bar.find(item.key)
                if item is None:
                    return
                self._mark(item)
            rows = item.menu()
            if isinstance(rows, list) and rows:
                front.fill(rows)

    def step(self, by):
        if not self.open_item:
            return
        items = self.open_item.bar.items()
        if self.open_item in items:
            self.show(items[(items.index(self.open_item) + by) % len(items)], pinned=True)

    def shut(self):
        self._cancel("timer")
        self._cancel("leaving")
        self.layer.close()

    def menu_closed(self):
        self._mark(None)
        self.closed_at = GLib.get_monotonic_time()
        if getattr(self, "next_window", None) is not None:
            GLib.idle_add(lambda: (self.take_window(), False)[1])

    def scroll_volume(self, _ctrl, _dx, dy):
        spawn(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{abs(dy) * 4:.0f}%{'-' if dy > 0 else '+'}"])
        return True


def main():
    sys.exit(TopBar().run(sys.argv[:1]))
