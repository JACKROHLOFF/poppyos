"""Notifications, drawn by Aurora so they look like the rest of the desktop.

The Control Center app is the desktop's notification service (the standard
org.freedesktop.Notifications that every app talks to). A new notification
slides in as a banner under the right end of the menu bar, then waits in
Control Center, under the controls, until you clear it or click it. Do Not
Disturb keeps banners away; urgent ones (a dying battery) still show.

The menu bar's bell reads core.NOTIFICATIONS through `aurora-desktop status
notifications`; we nudge it with SIGRTMIN+9 when the count or Do Not
Disturb changes.
"""

import base64
import html
import json
import math
import re
import time

from . import ui  # noqa: F401  (must come before Gtk: it sets up layer-shell)

import gi  # noqa: E402

gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402
from gi.repository import Gtk4LayerShell as Layer  # noqa: E402

from . import core, popup  # noqa: E402

from gi.repository import Graphene
from .motion import Spring, Transition, clamp

PATH = "/org/freedesktop/Notifications"
IFACE = "org.freedesktop.Notifications"
BAR_SIGNAL = "-RTMIN+9"  # matches "signal": 9 on the bar's bell (generate.bar)
TIMEOUT_MS = {0: 4000, 1: 4000}  # by urgency (low, normal); urgent banners stay
EXPIRED, DISMISSED, CLOSED = 1, 2, 3  # why a notification went away, for the app

# The menu bar is a program of its own; it shows and clears the same list
# through this (Remote, below).
SHARED, SHARED_PATH = "dev.aurora.Notifications", "/dev/aurora/Notifications"
SHARED_XML = f"""<node><interface name="{SHARED}">
  <method name="List"><arg type="s" direction="out"/></method>
  <method name="Close"><arg type="u" direction="in"/></method>
  <method name="Invoke"><arg type="u" direction="in"/><arg type="s" direction="in"/></method>
  <method name="Clear"/>
  <method name="SetDnd"><arg type="b" direction="in"/></method>
  <signal name="Changed"/>
</interface></node>"""

XML = f"""<node><interface name="{IFACE}">
  <method name="Notify">
    <arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
    <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
    <arg type="a{{sv}}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/>
  </method>
  <method name="CloseNotification"><arg type="u" direction="in"/></method>
  <method name="GetCapabilities"><arg type="as" direction="out"/></method>
  <method name="GetServerInformation">
    <arg type="s" direction="out"/><arg type="s" direction="out"/>
    <arg type="s" direction="out"/><arg type="s" direction="out"/>
  </method>
  <signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
  <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""


def css(t):
    sp = t["space"]
    r = t["radius"]
    inner = r - sp["xs"]  # nested corners
    return f"""
window.aurora-banners {{ background: transparent; }}
.notice {{
  background: alpha(@panels, 0.94);
  border: 1px solid alpha(@surfaceHigh, 0.7);
  border-radius: {r}px;
  padding: {sp['md']}px;
  color: @text;
  box-shadow: {t['shadow']['shadow-menu']};
}}
.notice.urgent {{ border-color: @red; }}
.cc .notice {{ background: alpha(@surface, 0.7); border: none; border-radius: {inner}px; box-shadow: none; padding: {sp['sm']}px; }}
.cc .notice:hover {{ background: @surface; }}
.notice .app, .notice .when {{ color: @subtext; font-size: {t['fontSize'] - 2}px; }}
.notice .summary {{ font-weight: 600; }}
.notice .appicon {{ border-radius: {t['radiusSmall']}px; }}
.notice .thumb {{ border-radius: {t['radiusSmall']}px; }}
/* Clear: a small round button on the card's top-left corner, on hover. */
.notice .dismiss {{
  min-width: {t['control'] - sp['sm']}px; min-height: {t['control'] - sp['sm']}px; padding: 0;
  margin: -{sp['sm']}px 0 0 -{sp['sm']}px; -gtk-icon-size: {sp['md']}px;
  border-radius: 99px; background: @surfaceHigh; color: @text; opacity: 0; box-shadow: none;
  transition: opacity {t['motion']['fast']} {t['motion']['curve']};
}}
.notice:hover .dismiss {{ opacity: 1; }}
.notice .actions button {{
  min-height: {t['control']}px; border-radius: {t['radiusSmall']}px;
  background: alpha(@text, 0.08); box-shadow: none; color: @text;
}}
.notice .actions button:hover {{ background: @accent; color: @accentText; }}
.cc .clear {{
  min-height: {t['control'] - sp['xs']}px; padding: 0 {sp['md']}px; border-radius: {t['radiusSmall']}px;
  background: @surface; box-shadow: none; color: @text; font-weight: 400;
}}
.cc .clear:hover {{ background: @surfaceHigh; }}
.cc .empty {{ color: @overlay; margin: {sp['md']}px 0; }}
"""


# --- pictures --------------------------------------------------------------------

def _texture(data):
    """A notification's raw picture (the image-data hint) as something GTK can draw."""
    try:
        w, h, stride, alpha, _bits, _channels, raw = data
        fmt = Gdk.MemoryFormat.R8G8B8A8 if alpha else Gdk.MemoryFormat.R8G8B8
        return Gdk.MemoryTexture.new(w, h, fmt, GLib.Bytes.new(bytes(raw)), stride)
    except (TypeError, ValueError, GLib.Error):
        return None


def _picture(value):
    """(kind, value) for an icon name, a file, or nothing."""
    if not value:
        return None
    if value.startswith("file://"):
        value = GLib.filename_from_uri(value)[0]
    if value.startswith("/"):
        return ("file", value)
    return ("icon", value)


def _app_icon(n_app, app_icon, entry):
    """The sending app's icon: its desktop entry, else the icon it named."""
    for name in filter(None, (entry, n_app.lower().replace(" ", "-"))):
        try:
            info = Gio.DesktopAppInfo.new(name if name.endswith(".desktop") else name + ".desktop")
        except TypeError:
            info = None
        if info and info.get_icon():
            return ("gicon", info.get_icon()), info.get_name()
    return _picture(app_icon), None


def image(pic, size, css_class):
    kind, value = pic
    if kind == "texture":
        img = Gtk.Image.new_from_paintable(value)
    elif kind == "file":
        img = Gtk.Image.new_from_file(value)
    elif kind == "gicon":
        img = Gtk.Image.new_from_gicon(value)
    else:
        img = Gtk.Image.new_from_icon_name(value)
    img.set_pixel_size(size)
    img.add_css_class(css_class)
    img.set_valign(Gtk.Align.START)
    return img


def when(t0):
    """"now", "5m ago", "2h ago", or the time of day."""
    ago = time.time() - t0
    if ago < 60:
        return "now"
    if ago < 3600:
        return f"{int(ago // 60)}m ago"
    if ago < 12 * 3600:
        return f"{int(ago // 3600)}h ago"
    return time.strftime("%a %-I:%M %p", time.localtime(t0))


# --- one notification, as a card ------------------------------------------------------

def card(n, center, after_click=None):
    """A notification card: app icon, app name and time, title, text, buttons.

    Clicking it does what the app asked (usually opens the thing it's about)
    and clears it; the small round button clears it without opening.
    """
    t = core.theme()
    sp = t["space"]
    box = Gtk.Box(spacing=sp["sm"])
    if n["icon"] or n["image"]:
        box.append(image(n["icon"] or n["image"], t["control"] + sp["xs"], "appicon"))

    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=2)
    top = Gtk.Box(spacing=sp["xs"])
    top.append(Gtk.Label(label=n["appName"], xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                         css_classes=["app"]))
    stamp = Gtk.Label(label=when(n["time"]), css_classes=["when"])
    top.append(stamp)
    text.append(top)
    if n["summary"]:
        text.append(Gtk.Label(label=n["summary"], xalign=0, wrap=True, lines=2, max_width_chars=1,
                              wrap_mode=Pango.WrapMode.WORD_CHAR, ellipsize=Pango.EllipsizeMode.END,
                              css_classes=["summary"]))
    if n["body"]:
        text.append(Gtk.Label(label=n["body"], xalign=0, wrap=True, lines=3, max_width_chars=1,
                              wrap_mode=Pango.WrapMode.WORD_CHAR, ellipsize=Pango.EllipsizeMode.END,
                              css_classes=["body"]))
    buttons = [(k, label) for k, label in n["actions"] if k != "default" and label]
    if buttons:
        row = Gtk.Box(spacing=sp["xs"], homogeneous=True, css_classes=["actions"], margin_top=sp["xs"])
        for key, label in buttons[:3]:
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, k=key: (center.invoke(n["id"], k), after_click and after_click()))
            row.append(b)
        text.append(row)
    box.append(text)

    if n["icon"] and n["image"]:
        box.append(image(n["image"], t["control"] + sp["md"], "thumb"))

    # Clear: a small round button over the top-left corner, shown on hover.
    over = Gtk.Overlay(css_classes=["notice"] + (["urgent"] if n["urgency"] == 2 else []))
    over.set_child(box)
    dismiss = Gtk.Button(icon_name="window-close-symbolic", css_classes=["dismiss"],
                         halign=Gtk.Align.START, valign=Gtk.Align.START, tooltip_text="Clear")
    dismiss.connect("clicked", lambda *_: center.close(n["id"], DISMISSED))
    over.add_overlay(dismiss)

    click = Gtk.GestureClick()
    click.connect("released", lambda *_: (center.invoke(n["id"]), after_click and after_click()))
    box.add_controller(click)
    over.stamp = stamp
    return over


# --- the service -------------------------------------------------------------------

class Center:
    """Keeps the notifications and answers apps over D-Bus."""

    def __init__(self, app):
        self.items = []  # newest first
        self.next_id = 1
        self.dnd = core.notification_state()["dnd"]
        self.conn = None
        self.watchers = []  # called after every change (Control Center's list)
        self.banners = Banners(app, self)
        self.node = Gio.DBusNodeInfo.new_for_xml(XML)
        Gio.bus_own_name(Gio.BusType.SESSION, IFACE, Gio.BusNameOwnerFlags.REPLACE,
                         self._got_bus, None, self._lost)
        self._changed()

    def _got_bus(self, conn, _name):
        self.conn = conn
        conn.register_object(PATH, self.node.interfaces[0], self._call, None, None)
        shared = Gio.DBusNodeInfo.new_for_xml(SHARED_XML)
        conn.register_object(SHARED_PATH, shared.interfaces[0], self._shared, None, None)
        conn.emit_signal(None, SHARED_PATH, SHARED, "Changed", None)

    def _lost(self, _conn, _name):
        print("aurora-controlcenter: another program is showing notifications", flush=True)

    def _call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "Notify":
            nid = self.notify(*params.unpack())
            invocation.return_value(GLib.Variant("(u)", (nid,)))
        elif method == "CloseNotification":
            self.close(params.unpack()[0], CLOSED)
            invocation.return_value(None)
        elif method == "GetCapabilities":
            invocation.return_value(GLib.Variant("(as)", (["actions", "body", "icon-static", "persistence"],)))
        elif method == "GetServerInformation":
            invocation.return_value(GLib.Variant("(ssss)", ("PoppyOS", "PoppyOS", "1.0", "1.2")))

    def _shared(self, _conn, _sender, _path, _iface, method, params, invocation):
        args = params.unpack()
        if method == "List":
            items = [{**n, "icon": _packed(n["icon"]), "image": _packed(n["image"])} for n in self.items]
            invocation.return_value(GLib.Variant("(s)", (json.dumps({"dnd": self.dnd, "items": items}),)))
            return
        if method == "Close":
            self.close(args[0], DISMISSED)
        elif method == "Invoke":
            self.invoke(*args)
        elif method == "Clear":
            self.clear()
        elif method == "SetDnd":
            self.set_dnd(args[0])
        invocation.return_value(None)

    def _emit(self, signal, fmt, values):
        if self.conn:
            self.conn.emit_signal(None, PATH, IFACE, signal, GLib.Variant(fmt, values))

    # -- what apps ask for ---------------------------------------------------------

    def notify(self, app_name, replaces_id, app_icon, summary, body, actions, hints, timeout):
        old = next((n for n in self.items if n["id"] == replaces_id), None) if replaces_id else None
        nid = old["id"] if old else self._new_id()
        if old:
            self.items.remove(old)
        entry = hints.get("desktop-entry") or ""
        icon, name = _app_icon(app_name, app_icon, entry)
        data = hints.get("image-data") or hints.get("image_data") or hints.get("icon_data")
        tex = _texture(data) if data else None
        pic = ("texture", tex) if tex else _picture(hints.get("image-path") or hints.get("image_path") or "")
        if icon == pic:
            pic = None
        n = {
            "id": nid,
            "appName": name or app_name or "Notification",
            "summary": _plain(summary),
            "body": _plain(body),
            "actions": list(zip(actions[0::2], actions[1::2])),
            "urgency": int(hints.get("urgency", 1)),
            "transient": bool(hints.get("transient")),
            "time": time.time(),
            "icon": icon,
            "image": pic,
            "timeout": timeout,
        }
        self.items.insert(0, n)
        # Even urgent banners are private on the lock screen.
        if (not self.dnd or n["urgency"] == 2) and core.session_locked() is False:
            self.banners.show(n)
        self._changed()
        return nid

    def close(self, nid, reason):
        n = next((n for n in self.items if n["id"] == nid), None)
        self.banners.hide(nid)
        if n:
            self.items.remove(n)
            self._emit("NotificationClosed", "(uu)", (nid, reason))
            self._changed()

    def invoke(self, nid, key="default"):
        """Clicked: tell the app (it opens the chat, the email...) and clear it."""
        n = next((n for n in self.items if n["id"] == nid), None)
        if n and any(k == key for k, _ in n["actions"]):
            self._emit("ActionInvoked", "(us)", (nid, key))
        self.close(nid, DISMISSED)

    def clear(self):
        for n in list(self.items):
            self.close(n["id"], DISMISSED)

    def banner_done(self, nid):
        """A banner went away by itself; transient notifications aren't kept."""
        n = next((n for n in self.items if n["id"] == nid), None)
        if n and n["transient"]:
            self.close(nid, EXPIRED)

    def set_dnd(self, on):
        self.dnd = on
        if on:
            for n in self.items:
                if n["urgency"] != 2:
                    self.banners.hide(n["id"])
        self._changed()

    # -- bookkeeping ---------------------------------------------------------------

    def _new_id(self):
        nid = self.next_id
        self.next_id += 1
        return nid

    def _changed(self):
        state = {"count": len(self.items), "dnd": self.dnd}
        if state != core.notification_state() or not core.NOTIFICATIONS.exists():
            core.NOTIFICATIONS.parent.mkdir(parents=True, exist_ok=True)
            tmp = core.NOTIFICATIONS.with_suffix(".tmp")
            tmp.write_text(json.dumps(state))
            tmp.replace(core.NOTIFICATIONS)
            if not core.own_bar(core.load()):
                # Waybar re-reads its bell on a signal; it runs as .waybar-wrapped.
                core.spawn(["pkill", BAR_SIGNAL, "-x", r"(\.waybar-wrapped|waybar)"])
        if self.conn:
            self.conn.emit_signal(None, SHARED_PATH, SHARED, "Changed", None)
        for watch in self.watchers:
            watch()


def _packed(pic):
    """A picture as text, to cross to the menu bar's program."""
    if not pic:
        return None
    kind, value = pic
    if kind == "gicon":
        return ["gicon", value.to_string() or ""]
    if kind == "texture":
        return ["png", base64.b64encode(value.save_to_png_bytes().get_data()).decode()]
    return [kind, value]


def _unpacked(pic):
    if not pic:
        return None
    kind, value = pic
    try:
        if kind == "gicon":
            return ("gicon", Gio.icon_new_for_string(value)) if value else None
        if kind == "png":
            return "texture", Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(value)))
    except GLib.Error:
        return None
    return kind, value


class Remote:
    """The Center as the menu bar sees it: the same items and the same calls."""

    def __init__(self, bus):
        self.bus = bus
        self.items, self.dnd, self.watchers = [], core.notification_state()["dnd"], []
        bus.signal_subscribe(None, SHARED, "Changed", SHARED_PATH, None, Gio.DBusSignalFlags.NONE, self.read)
        # Until the Control Center's program is up (or if it stops) the list is empty.
        Gio.bus_watch_name_on_connection(bus, IFACE, Gio.BusNameWatcherFlags.NONE, self.read,
                                         lambda *_: self._take({"dnd": self.dnd, "items": []}))

    def read(self, *_):
        def got(bus, result):
            try:
                self._take(json.loads(bus.call_finish(result).unpack()[0]))
            except (GLib.Error, ValueError):
                pass
        self.bus.call(IFACE, SHARED_PATH, SHARED, "List", None, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None, got)

    def _take(self, state):
        self.dnd = state["dnd"]
        self.items = [{**n, "icon": _unpacked(n["icon"]), "image": _unpacked(n["image"])} for n in state["items"]]
        for watch in self.watchers:
            watch()

    def _call(self, method, args=None):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error:
                pass
        self.bus.call(IFACE, SHARED_PATH, SHARED, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None, done)

    def close(self, nid, _reason=DISMISSED):
        self._call("Close", GLib.Variant("(u)", (nid,)))

    def invoke(self, nid, key="default"):
        self._call("Invoke", GLib.Variant("(us)", (nid, key)))

    def clear(self):
        self._call("Clear")

    def set_dnd(self, on):
        self.dnd = on
        self._call("SetDnd", GLib.Variant("(b)", (on,)))


def _plain(text):
    """Some apps send a little HTML even though we don't ask for it."""
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


# --- banners -------------------------------------------------------------------

class Arrival(Transition):
    def __init__(self, widget, done):
        super().__init__(widget, done)
        self.length, self.swing = Spring(), Spring()

    def step(self, dt):
        growing = self.length.step(dt, self.target, 0.40 if self.target else 0.30,
                                   0.86 if self.target else 1.0)
        swinging = self.swing.step(dt, 0, 0.80, 0.20)
        if not growing and not self.target:
            self.swing.x = self.swing.v = 0
            return False
        return growing or swinging


class Slip(Gtk.Box):
    """Keep the notification's buttons fixed while the drawing moves."""
    def __init__(self, done):
        super().__init__(spacing=4)
        self.arrival = Arrival(self, done)
        self.mark = Gtk.Image.new_from_file(str(core.DESIGN / "Flowers/shooting-star.svg"))
        self.mark.set_pixel_size(48)
        self.append(self.mark)
        self.paper = None

    def update(self, notice, center, settings):
        t = core.theme(settings)
        if self.paper:
            self.remove(self.paper)
        self.paper = card(notice, center)
        self.paper.set_hexpand(True)
        self.paper.set_margin_top(t["edge"])
        self.paper.set_margin_bottom(t["space"]["sm"])
        self.append(self.paper)
        self.mark.set_visible(settings["appearance"]["flowers"])
        self.set_size_request(t["panelWidth"], -1)
        self.set_margin_start(t["space"]["sm"])
        self.set_margin_end(t["space"]["sm"])

    def arrive(self, settings, restart=True):
        if restart:
            self.arrival.length = Spring()
            self.arrival.swing = Spring()
            if self.mark.get_visible():
                motion = settings["motion"]
                strength = {"quiet": .4, "gentle": .7, "lively": 1}[motion["intensity"]]
                self.arrival.swing.v = 9 * motion["messageStrength"] * strength
        self.arrival.play(True, settings, "message")

    def do_snapshot(self, snapshot):
        length = self.arrival.length.x
        alpha = clamp(length*1.7 - 0.35)
        if alpha and self.paper:
            snapshot.save()
            snapshot.translate(Graphene.Point().init(0, (length-1)*16))
            snapshot.push_opacity(alpha)
            self.snapshot_child(self.paper, snapshot)
            snapshot.pop()
            snapshot.restore()
        if not self.mark.get_visible() or length <= 0.02:
            return

        angle = self.arrival.swing.x
        y = 50*length
        offset = math.sin(angle*0.22)*y
        rect = self.mark.get_allocation()
        x = rect.x + rect.width/2
        cr = snapshot.append_cairo(Graphene.Rect().init(0, 0, self.get_width(), y+1))
        cr.set_source_rgba(0.32, 0.35, 0.16, 0.9)
        cr.set_line_width(1)
        cr.move_to(x, 0)
        cr.curve_to(x, y*0.3, x-offset*0.3, y*0.6, x+offset, y)
        cr.stroke()
        del cr

        snapshot.save()
        snapshot.translate(Graphene.Point().init(x+offset, y))
        snapshot.rotate(-angle*9)
        zoom = clamp(length*1.2)
        snapshot.scale(zoom, zoom)
        snapshot.translate(Graphene.Point().init(-x, -rect.y-rect.height/2))
        snapshot.push_opacity(clamp(length*4 - 0.3))
        self.snapshot_child(self.mark, snapshot)
        snapshot.pop()
        snapshot.restore()


class Banners(Gtk.ApplicationWindow):
    """A single, replaceable banner. History belongs to Center."""
    def __init__(self, app, center):
        super().__init__(application=app, decorated=False, css_classes=["aurora-banners"])
        self.center = center
        Layer.init_for_window(self)
        Layer.set_namespace(self, "aurora-notification")
        Layer.set_layer(self, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        Layer.set_anchor(self, Layer.Edge.TOP, True)
        Layer.set_anchor(self, Layer.Edge.RIGHT, True)
        self.slip = Slip(self._settled)
        self.set_child(self.slip)
        self.nid = self.remaining = None
        self.timer = 0
        self.hover = False
        pointer = Gtk.EventControllerMotion()
        pointer.connect("enter", self._pause)
        pointer.connect("leave", self._resume)
        self.add_controller(pointer)

    def show(self, n):
        settings = core.load()
        old = self.nid
        self._stop_timer()
        self.nid = n["id"]
        if old is not None and old != self.nid:
            self.center.banner_done(old)
        self.slip.update(n, self.center, settings)
        if not self.get_visible():
            t = core.theme(settings)
            Layer.set_monitor(self, popup.focused_monitor()[0])
            Layer.set_margin(self, Layer.Edge.RIGHT, t["edge"] - t["space"]["sm"])
            self.present()

        self.remaining = None
        if n["urgency"] != 2 and n["timeout"] != 0:
            self.remaining = n["timeout"] if n["timeout"] > 0 else TIMEOUT_MS.get(n["urgency"], 4000)
        self.slip.arrive(settings, restart=old != self.nid)
        self._start_timer()

    def _pause(self, *_):
        self.hover = True
        if self.timer:
            self.remaining = max(1, math.ceil((self.deadline - GLib.get_monotonic_time())/1000))
            self._stop_timer()

    def _resume(self, *_):
        self.hover = False
        self._start_timer()

    def _start_timer(self):
        if self.timer or self.hover or self.remaining is None or not self.slip.arrival.target:
            return
        self.deadline = GLib.get_monotonic_time() + self.remaining*1000
        self.timer = GLib.timeout_add(self.remaining, self._expire)

    def _stop_timer(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _expire(self):
        nid = self.nid
        self.timer = 0
        self.hide(nid)
        self.center.banner_done(nid)
        return False

    def hide(self, nid):
        if nid != self.nid or not self.slip.arrival.target:
            return
        self._stop_timer()
        self.remaining = None
        self.slip.arrival.play(False, core.load(), "message")

    def _settled(self):
        if not self.slip.arrival.target:
            self.nid = None
            self.hover = False
            self.set_visible(False)
            self.slip.remove(self.slip.paper)
            self.slip.paper = None
