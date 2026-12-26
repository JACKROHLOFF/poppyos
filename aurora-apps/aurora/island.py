"""The notch: one black shape around the camera that grows into live activity.

It lives inside Control Center as a layer surface on the built-in screen.
At rest it draws nothing (the camera housing is already black) but still
takes clicks on the notch. Volume, brightness, microphone and Do Not
Disturb changes show as short wings either side of the camera; a running
timer stays there until it ends. A click opens it into a panel with the
timer, what's playing and the volume and brightness sliders.

Design: PoppyOS design system, Notch (shape, springs and pour live in
notch.Flow so they can be tested without a screen).
"""

from . import ui  # noqa: F401  (loads gtk4-layer-shell before GTK)

import math
import time

import cairo
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk

try:
    from gi.repository import Gtk4LayerShell as Layer
except ImportError:  # checks run without a compositor
    Layer = None

from . import core, hw, notch, live_activity, updates
from .core import ok, run, spawn

OSD_SECONDS = 1.6
DONE_SECONDS = 6
LEAVE_MS = 650
HOVER_MS = 230
SHADOW = 24  # room around the open panel for its shadow
MAX_HEIGHT = 480


def css(t):
    p = t["palette"]
    return f"""
window.aurora-notch {{ background: transparent; }}
.notch-island {{ color: white; }}
.notch-island label {{ color: white; font-feature-settings: "tnum"; }}
.notch-island label.sub {{ color: alpha(white, 0.72); font-size: 12px; }}
.notch-island label.title {{ font-weight: 650; font-size: 14px; }}
.notch-island label.big {{ font-size: 26px; font-weight: 600; }}
.notch-island label.big.long {{ font-size: 21px; }}
.notch-island label.wing {{ font-weight: 650; font-size: 14px; }}
.notch-island label.timer {{ color: #ffa75c; font-size: 16px; }}
.notch-island label.value {{ font-weight: 600; font-size: 13px; }}
.notch-island button {{
  color: white; background: alpha(white, 0.12); border-radius: 18px;
  font-weight: 600; font-size: 13px; padding: 0 12px; min-height: 34px; min-width: 10px;
  box-shadow: none; border: none;
}}
.notch-island button.flat {{ background: transparent; padding: 0; min-width: 34px; }}
.notch-island button.primary {{ background: #{p['poppy']}; color: #{p['on-poppy']}; }}
.notch-island button.primary label {{ color: #{p['on-poppy']}; }}
.notch-island button.cancel {{ background: #41231f; }}
.notch-island button.cancel label {{ color: #ffad9c; }}
.notch-island button:hover {{ background: alpha(white, 0.23); }}
.notch-island button.primary:hover {{ background: #ffa75c; }}
.notch-island button:active {{ filter: brightness(0.82); }}
.notch-island button.small {{ min-width: 30px; min-height: 30px; padding: 0; }}
.notch-island scale {{ padding: 10px 6px; min-height: 12px; }}
.notch-island scale trough, .notch-island progressbar trough {{
  background: alpha(white, 0.24); min-height: 5px; border-radius: 4px;
}}
.notch-island scale highlight, .notch-island progressbar progress {{
  background: #{p['poppy']}; min-height: 5px; border-radius: 4px;
}}
.notch-island scale slider {{ background: white; min-width: 14px; min-height: 14px; margin: -5px; }}
.notch-island separator {{ background: alpha(white, 0.15); min-height: 1px; }}
"""


def built_in_monitor():
    monitors = Gdk.Display.get_default().get_monitors()
    for i in range(monitors.get_n_items()):
        m = monitors.get_item(i)
        if hw.internal(m.get_connector()):
            return m
    return None


def closed_size(monitor, profile=None):
    """(width, height) of the camera housing in this screen's logical pixels,
    or None when the screen has no notch."""
    profile = profile or hw.device()
    width = profile.get("notch", {}).get("width", 0)
    if not width or monitor is None:
        return None
    t = core.theme()
    scale = monitor.get_geometry().width / profile["panel"]["width"]
    return 2 * math.ceil(width * scale / 2), t["barHeight"]


def wants_osd(settings=None):
    """Whether volume and brightness changes show in the notch (on this Mac,
    with the notch turned on in Settings) rather than in the bottom pill."""
    return bool((settings or core.load())["topBar"].get("mediaNotch", True))


class Shape(Gtk.Widget):
    """Draws the notch's shape and its words inside it."""

    def __init__(self, island, content):
        super().__init__()
        self.island = island
        self.content = content
        content.set_parent(self)

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        w = self.island.content_width()
        x = round((width - w) / 2)
        self.content.allocate(w, max(1, self.content.measure(Gtk.Orientation.VERTICAL, w)[1]), -1,
                              Gsk.Transform().translate(Graphene.Point().init(x, 0)))
        self.island._input_region()

    def do_snapshot(self, snapshot):
        flow = self.island.flow
        if flow.at_rest_closed():
            return
        cx = self.get_width() / 2
        builder = Gsk.PathBuilder.new()
        for cmd in flow.outline():
            if cmd[0] == "M":
                builder.move_to(cx + cmd[1], cmd[2])
            elif cmd[0] == "L":
                builder.line_to(cx + cmd[1], cmd[2])
            elif cmd[0] == "C":
                builder.cubic_to(cx + cmd[1], cmd[2], cx + cmd[3], cmd[4], cx + cmd[5], cmd[6])
            else:
                builder.close()
        path = builder.to_path()
        g = flow.depth()
        w, h = flow.w.x, flow.h.x
        if g > 0:  # a soft warm shadow once it hangs below the bar
            snapshot.save()
            snapshot.translate(Graphene.Point().init(0, 6))
            snapshot.push_blur(11)
            snapshot.append_fill(path, Gsk.FillRule.WINDING, rgba(30, 10, 0, 0.30 * min(1, g * 2)))
            snapshot.pop()
            snapshot.restore()
        snapshot.append_fill(path, Gsk.FillRule.WINDING, rgba(0, 0, 0, 1))
        if g > 0:  # warm light pooling along the lower edge
            snapshot.push_fill(path, Gsk.FillRule.WINDING)
            snapshot.append_linear_gradient(
                Graphene.Rect().init(cx - w / 2, h - 30, w, 38),
                Graphene.Point().init(cx, h - 30), Graphene.Point().init(cx, h + 8),
                [stop(0, rgba(150, 96, 60, 0)), stop(1, rgba(170, 108, 66, 0.24 * g))])
            snapshot.pop()
        if self.island.hint_visible():
            # A quiet affordance below the camera, no panel on a fly-by.
            alpha = notch.clamp((h - flow.closed[1] - 6) / 6)
            if alpha:
                snapshot.append_color(rgba(255, 255, 255, .65 * alpha),
                                      Graphene.Rect().init(cx - 12, h - 8, 24, 2))
            return
        words = flow.words()
        if words > 0.01:
            snapshot.push_clip(Graphene.Rect().init(cx - w / 2, 0, w, h))
            snapshot.push_opacity(words)
            self.snapshot_child(self.content, snapshot)
            snapshot.pop()
            snapshot.pop()


def rgba(r, g, b, a):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = r / 255, g / 255, b / 255, a
    return c


def stop(offset, color):
    s = Gsk.ColorStop()
    s.offset, s.color = offset, color
    return s


class Island(Gtk.ApplicationWindow):
    def __init__(self, app, timer):
        super().__init__(application=app, css_classes=["aurora-notch"], decorated=False)
        self.timer = timer
        self.t = core.theme()
        self.wing = 62
        self.meter = notch.Spring()
        self.meter_target = None
        self.motion_speed = 1.0
        self.heat = live_activity.HeatIndicator()
        self.monitor = None
        self.closed = (200, self.t["barHeight"])
        self.flow = notch.Flow(*self.closed)
        self.mode = "closed"
        self.hover = 0
        self.hovered = False
        self.osd = None  # (kind, value, muted, label, until)
        self.done_until = 0
        self.tick = self.second = self.leave = 0
        self.slides = {}
        self.last = None
        self.player = ("", "", "")
        self.system = self.flash = None
        self.flash_until = 0
        self.checking = self.reading_player = False
        self.count = 0
        self.dnd = False
        self.update = self.last_activity = None

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["notch-island"])
        self.content.append(self._compact_row())
        self.content.append(self._panel())
        self.shape = Shape(self, self.content)
        self.set_child(self.shape)
        # Measure the styled controls before hiding the inactive rows. Allow
        # for the wider font during a transition to a multi-hour countdown.
        self.open_width = max(440, self.panel.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        self.set_default_size(self.open_width + 2 * SHADOW, MAX_HEIGHT)

        click = Gtk.GestureClick()
        click.connect("released", self._clicked)
        self.shape.add_controller(click)
        self.shape.set_cursor_from_name("pointer")
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self._entered())
        motion.connect("leave", lambda *_: self._start_leave())
        self.shape.add_controller(motion)

        if Layer:
            Layer.init_for_window(self)
            Layer.set_namespace(self, "aurora-notch")
            Layer.set_layer(self, Layer.Layer.OVERLAY)
            Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
            Layer.set_exclusive_zone(self, -1)
            Layer.set_anchor(self, Layer.Edge.TOP, True)
        self.connect("realize", lambda *_: self._input_region())
        Gdk.Display.get_default().get_monitors().connect("items-changed", lambda *_: self.place())
        self.place()
        self._poll()
        GLib.timeout_add_seconds(3, self._poll)

    def notices_changed(self, count, dnd):
        # Use the existing notification signal so the badge follows dismissals
        # immediately. Never replay hidden alerts when DND ends.
        before, self.count = self.count, 0 if dnd else count
        if self.count > before and not self.dnd and self.on_screen():
            self.flash = ("preferences-system-notifications-symbolic", None, str(min(999, count)))
            self.flash_until = time.monotonic() + 2
        elif self.flash and self.flash[0] == "preferences-system-notifications-symbolic":
            self.flash_until = 0
        self.dnd = dnd
        self.p_badge.set_label(str(min(999, self.count)) if self.count else "")
        self.p_badge.set_visible(bool(self.count))
        self.p_notices.set_tooltip_text(f"{self.count} notifications" if self.count else "Notifications")
        self.refresh()

    def _poll(self):
        if not self.on_screen() or self.checking:
            return True
        self.checking = True

        def read():
            task = updates.read("software.json")
            value = task.get("fraction")
            progress = (max(0, min(1, value)) if task.get("phase") == "running"
                        and isinstance(value, (int, float)) else None)
            return live_activity.sample(), progress

        def show(result):
            self.checking = False
            state, progress = result
            flash = live_activity.event(self.system, state)
            if flash:
                self.flash, self.flash_until = flash, time.monotonic() + 3
            changed = state != self.system or progress != self.update
            self.update = progress
            self.system = state
            changed = self.heat.observe(state[3]) or changed
            if changed:
                self.p_system.set_label(live_activity.summary(state))
                self.p_update.set_visible(progress is not None)
                if progress is not None:
                    self.p_update.set_fraction(progress)
                    self.p_update.set_text(f"Updating  ·  {progress:.0%}")
                if self.mode == "open" or flash or self.activity() != self.last_activity:
                    self.refresh()
            self._player()
        ui.in_background(read, show)
        return True

    # -- where it lives ------------------------------------------------------------

    def place(self):
        """Show on the built-in screen if it has a notch and the notch is on."""
        self.monitor = built_in_monitor()
        size = closed_size(self.monitor) if wants_osd() else None
        if not size:
            self.set_visible(False)
            return False
        self.closed = size
        self.flow.closed = size
        if Layer:
            Layer.set_monitor(self, self.monitor)
        self.refresh(animate=False)
        self.set_visible(True)
        return True

    def on_screen(self, connector=None):
        """Whether the notch is showing on the screen named connector (or at all)."""
        if not self.get_visible() or self.monitor is None:
            return False
        return connector is None or connector == self.monitor.get_connector()

    # -- what it shows ---------------------------------------------------------------

    def _compact_row(self):
        # Independent, equal slots around the physical camera. The child is
        # centred *inside* its slot. No expanding track can reach an edge.
        self.compact = Gtk.Box()
        self.c_icon = Gtk.Image(pixel_size=17)
        self.c_number = Gtk.Label(css_classes=["value"])
        self.c_dial = self._dial(22)
        left = Gtk.Box(spacing=5, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        for item in (self.c_dial, self.c_icon, self.c_number):
            left.append(item)
        self.c_left = Gtk.CenterBox()
        self.c_left.set_center_widget(left)
        self.c_gap = Gtk.Box()
        self.c_meter = Gtk.DrawingArea(content_width=54, content_height=6, valign=Gtk.Align.CENTER)
        self.c_meter.set_draw_func(self._draw_meter)
        self.c_label = Gtk.Label(css_classes=["wing"])
        right = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        right.append(self.c_meter)
        right.append(self.c_label)
        self.c_right = Gtk.CenterBox()
        self.c_right.set_center_widget(right)
        for part in (self.c_left, self.c_gap, self.c_right):
            self.compact.append(part)
        return self.compact

    def _dial(self, size):
        dial = Gtk.DrawingArea(content_width=size, content_height=size, valign=Gtk.Align.CENTER)
        dial.set_draw_func(self._draw_dial)
        return dial

    def _draw_dial(self, _widget, cr, w, h):
        cr.translate(w / 2, h / 2)
        cr.scale(w / 24, h / 24)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(2.3)
        cr.arc(0, 0, 10, 0, math.tau)
        cr.set_source_rgba(1, .58, .22, .26)
        cr.stroke()
        cr.set_source_rgb(1, .61, .26)
        left = self.timer.fraction()
        if left:
            cr.arc(0, 0, 10, -math.pi / 2, math.tau * left - math.pi / 2)
            cr.stroke()
        cr.set_line_width(2)
        if self.timer.is_paused():
            for x in (-2, 2):
                cr.move_to(x, -3)
                cr.line_to(x, 3)
        elif not self.timer.active():
            cr.move_to(-4, 0)
            cr.line_to(-1, 3)
            cr.line_to(4, -3)
        else:
            cr.move_to(0, -5)
            cr.line_to(0, 0)
            cr.line_to(3, 2)
        cr.stroke()

    def _draw_meter(self, _widget, cr, w, h):
        # Draw the fill inside one round clip so zero is empty and tiny
        # values never acquire the width of the GTK theme's minimum block.
        r = h / 2
        cr.arc(r, r, r, math.pi / 2, 3 * math.pi / 2)
        cr.arc(w - r, r, r, -math.pi / 2, math.pi / 2)
        cr.close_path()
        cr.clip()
        cr.set_source_rgba(1, 1, 1, .28)
        cr.paint()
        cr.set_source_rgb(1, .61, .26)
        cr.rectangle(0, 0, w * self.meter.x, h)
        cr.fill()

    def _panel(self):
        sp = self.t["space"]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=sp["md"],
                      margin_bottom=sp["lg"], margin_start=22, margin_end=22)
        # Keep both actions accessible beside the camera, with a stable
        # position even when an update starts or a notification arrives.
        head = Gtk.Box(height_request=self.t["barHeight"])
        self.p_notices = Gtk.Button(css_classes=["flat"], valign=Gtk.Align.CENTER,
                                    tooltip_text="Notifications")
        bell = Gtk.Box(spacing=6)
        bell.append(Gtk.Image(icon_name="preferences-system-notifications-symbolic", pixel_size=16))
        self.p_badge = Gtk.Label(css_classes=["value"], visible=False)
        bell.append(self.p_badge)
        self.p_notices.set_child(bell)
        self.p_notices.connect("clicked", lambda *_: (self.close(), spawn(["aurora-controlcenter", "--notifications"])))
        head.append(self.p_notices)
        head.append(Gtk.Box(hexpand=True))
        close = Gtk.Button(icon_name="window-close-symbolic", css_classes=["small"],
                           valign=Gtk.Align.CENTER, tooltip_text="Close")
        close.connect("clicked", lambda *_: self.close())
        head.append(close)
        box.append(head)

        # Timer
        self.p_timer = Gtk.Box(spacing=sp["sm"])
        self.p_dial = self._dial(36)
        self.p_timer.append(self.p_dial)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        # Measure with the widest time before hiding the inactive row.
        self.p_count = Gtk.Label(label="00:00:00", xalign=0, css_classes=["big", "long"])
        self.p_count_sub = Gtk.Label(xalign=0, css_classes=["sub"])
        words.append(self.p_count)
        words.append(self.p_count_sub)
        self.p_timer.append(words)
        self.p_add = self._button("+1 min", lambda: self._timer("add"))
        self.p_pause = self._button("Resume", lambda: self._timer("pause"))
        self.p_stop = self._button("Stop", lambda: self._timer("cancel"))
        self.p_pause.add_css_class("primary")
        self.p_pause.set_size_request(86, -1)
        self.p_stop.add_css_class("cancel")
        for b in (self.p_add, self.p_pause, self.p_stop):
            b.set_valign(Gtk.Align.CENTER)
            self.p_timer.append(b)
        self.p_starts = Gtk.Box(spacing=sp["sm"])
        self.p_starts.append(Gtk.Label(label="Timer", xalign=0, hexpand=True, css_classes=["title"]))
        for minutes in notch.TIMER_MINUTES:
            self.p_starts.append(self._button(f"{minutes}m", lambda m=minutes: self._timer("start", m)))
        self.p_starts.append(self._button("More…", lambda: spawn(["poppy-timer"])))
        box.append(self.p_timer)

        # What's playing
        self.p_media = Gtk.Box(spacing=sp["md"])
        self.p_media.append(Gtk.Image(icon_name="audio-x-generic-symbolic", pixel_size=24))
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.p_title = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=18, css_classes=["title"])
        self.p_artist = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=18, css_classes=["sub"])
        labels.append(self.p_title)
        labels.append(self.p_artist)
        self.p_media.append(labels)
        for symbol, action in (("previous", "previous"), ("play", "play-pause"), ("next", "next")):
            b = Gtk.Button(child=notch.transport_icon(symbol), css_classes=["flat"], tooltip_text=symbol.title())
            b.connect("clicked", lambda _, a=action: self._player(a))
            self.p_media.append(b)
            if action == "play-pause":
                self.p_play = b
        box.append(self.p_media)
        box.append(self.p_starts)
        self.p_update = Gtk.ProgressBar(show_text=True, visible=False)
        box.append(self.p_update)
        box.append(Gtk.Separator())

        # Volume and brightness
        self.p_volume = self._slider("audio-volume-high-symbolic", self._set_volume)
        self.p_light = self._slider("display-brightness-symbolic", self._set_brightness)
        levels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        levels.append(self.p_volume[0])
        levels.append(self.p_light[0])
        box.append(levels)
        self.p_system = Gtk.Label(css_classes=["sub"], ellipsize=3, max_width_chars=48)
        box.append(self.p_system)
        self.panel = box
        return box

    def _button(self, label, action):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda *_: action())
        return b

    def _slider(self, icon, on_change):
        row = Gtk.Box(spacing=self.t["space"]["md"])
        image = Gtk.Image(icon_name=icon, pixel_size=16)
        scale = Gtk.Scale(adjustment=Gtk.Adjustment(upper=100, step_increment=5), hexpand=True, draw_value=False)
        scale.connect("value-changed", lambda s: None if getattr(s, "quiet", False) else self._debounce(on_change, s))
        name = "Volume" if icon.startswith("audio") else "Brightness"
        scale.set_tooltip_text(name)
        scale.update_property([Gtk.AccessibleProperty.LABEL], [name])
        value = Gtk.Label(label="—", css_classes=["value"], width_chars=5, xalign=1)
        scale.connect("value-changed", lambda s: value.set_label(f"{s.get_value():.0f}%"))
        row.append(image)
        row.append(scale)
        row.append(value)
        return row, scale, image, value

    def _debounce(self, on_change, scale):
        if scale in self.slides:
            GLib.source_remove(self.slides.pop(scale))

        def go():
            self.slides.pop(scale, None)
            on_change(round(scale.get_value()))
            return False
        self.slides[scale] = GLib.timeout_add(45, go)

    def _set_volume(self, value):
        ok(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], timeout=3)
        ok(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value}%"], timeout=3)
        self.p_volume[2].set_from_icon_name(core.osd_icon("volume", value))

    def _set_brightness(self, value):
        ok(core.panel_command("-n2", "set", f"{max(1, value)}%"), timeout=3)

    def _quiet(self, scale, value):
        scale.quiet = True
        scale.set_value(value)
        scale.quiet = False
        scale.get_next_sibling().set_label(f"{scale.get_value():.0f}%")

    # -- live activity -------------------------------------------------------------

    def show_osd(self, kind, value=0.0, muted=False, label=""):
        """A volume, brightness, mic or Do Not Disturb change, as wings."""
        self.osd = (kind, value, muted, label, time.monotonic() + OSD_SECONDS)
        if kind == "volume":
            self._quiet(self.p_volume[1], 0 if muted else value)
            self.p_volume[2].set_from_icon_name(core.osd_icon(kind, value, muted))
        elif kind == "brightness":
            self._quiet(self.p_light[1], value)
        self.refresh()

    def timer_done(self):
        self.done_until = time.monotonic() + DONE_SECONDS
        self.refresh()

    def open(self):
        self._cancel_leave()
        self._clear_hover()
        self.mode = "open"
        self._read_levels()
        self._player()
        self.refresh()

    def close(self):
        self._cancel_leave()
        self.mode = "closed"
        self.refresh()

    def toggle(self):
        self.close() if self.mode == "open" else self.open()

    def _clicked(self, gesture, n, x, y):
        if self.mode == "open" and y > self.closed[1]:
            if self.motion_enabled:
                left = (self.shape.get_width() - self.flow.w.x) / 2
                self.flow.pour(notch.clamp((x - left) / self.flow.w.x), 3, 0.10)
                self._animate()
            return
        self.toggle()

    def hint_visible(self):
        return self.hovered and self.mode == "closed" and self.last_activity is None

    def _entered(self):
        self._cancel_leave()
        if self.mode == "closed" and not self.last_activity and not self.hover:
            self.hover = GLib.timeout_add(HOVER_MS, self._hint)

    def _hint(self):
        self.hover = 0
        self.hovered = True
        self.refresh()
        return False

    def _clear_hover(self):
        if self.hover:
            GLib.source_remove(self.hover)
            self.hover = 0
        self.hovered = False

    def _start_leave(self):
        self._cancel_leave()
        was_visible = self.hint_visible()
        self._clear_hover()
        if was_visible:
            self.refresh()
        if self.mode == "open":
            self.leave = GLib.timeout_add(LEAVE_MS, self._left)

    def _left(self):
        self.leave = 0
        self.close()
        return False

    def _cancel_leave(self):
        if self.leave:
            GLib.source_remove(self.leave)
            self.leave = 0

    def activity(self):
        """What the wings should show now: (icon, fraction or None, text) or None."""
        now = time.monotonic()
        if self.osd and now < self.osd[4]:
            kind, value, muted, label, _ = self.osd
            icon = core.osd_icon(kind, value, muted)
            if kind in ("volume", "brightness"):
                return icon, 0.0 if muted else max(0.0, min(1.0, value / 100)), ""
            text = {"mic": "Muted" if muted else "On"}.get(kind) or ("On" if "On" in label or "on" in label else "Off")
            return icon, None, text
        self.osd = None
        if self.timer.active():
            return "alarm-symbolic", None, self.timer.label()
        if now < self.done_until:
            return "alarm-symbolic", None, "Done"
        if now < self.flash_until:
            return self.flash
        return live_activity.ongoing(self.system, self.player[0] == "Playing", self.update, self.heat.hot)

    def content_width(self):
        return self.open_width if self.mode == "open" else self.closed[0] + 2 * self.wing

    def _compact_activity(self, act):
        icon, fraction, text = act
        dial = icon == "alarm-symbolic"
        self.c_dial.set_visible(dial)
        self.c_icon.set_visible(not dial)
        if dial:
            self.c_dial.queue_draw()
        else:
            self.c_icon.set_from_icon_name(icon)
        self.c_number.set_visible(fraction is not None)
        self.c_meter.set_visible(fraction is not None)
        self.c_label.set_visible(fraction is None)
        if fraction is not None:
            self.c_number.set_label(f"{fraction:.0%}")
            if self.meter_target is None:
                self.meter = notch.Spring(fraction)
            self.meter_target = fraction
            self.c_meter.queue_draw()
        else:
            self.meter_target = None
            self.c_label.set_label(text)
            if dial:
                self.c_label.add_css_class("timer")
            else:
                self.c_label.remove_css_class("timer")
        # Measure before assigning widths. Leave at least 10 px between
        # contents and either edge, including on a multi-hour countdown.
        slots = self.c_left, self.c_right
        required = max(part.get_center_widget().measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                       for part in slots)
        self.wing = notch.wing_width(required, dial, fraction is not None)
        for part in slots:
            part.set_size_request(self.wing, self.closed[1])
        self.c_gap.set_size_request(self.closed[0], -1)

    def refresh(self, animate=True):
        """Bring the words up to date and send the shape where it belongs."""
        self.timer.reload()
        running = self.timer.active()
        self.p_timer.set_visible(running)
        self.p_starts.set_visible(not running)
        if running:
            self.p_dial.queue_draw()
            label = self.timer.label()
            self.p_count.set_css_classes(["big", "long"] if len(label) > 5 else ["big"])
            self.p_count.set_label(label)
            self.p_count_sub.set_label("Paused" if self.timer.is_paused() else "Timer")
            self.p_pause.set_label("Resume" if self.timer.is_paused() else "Pause")
        act = self.activity()
        self.last_activity = act
        if act:
            self._compact_activity(act)
        else:
            self.meter_target = None
        self.compact.set_visible(self.mode != "open" and bool(act))
        self.panel.set_visible(self.mode == "open")
        if self.mode == "open":
            w = self.open_width
            h = min(MAX_HEIGHT - SHADOW, self.content.measure(Gtk.Orientation.VERTICAL, w)[1])
        elif act:
            w, h = self.content_width(), self.closed[1]
        elif self.hint_visible():
            w, h = self.closed[0] + 16, self.closed[1] + 13
        else:
            w, h = self.closed
        motion = core.load()["motion"]
        self.motion_enabled = motion["enabled"] and self.get_settings().get_property("gtk-enable-animations")
        self.motion_speed = motion["notchSpeed"] / ui.MOTION_SCALE.get(motion["speed"], 1.0)
        amount = motion["notchStrength"] * {"quiet": 0.4, "gentle": 0.7, "lively": 1.0}[motion["intensity"]]
        self.flow.aim(w, h, shown=bool(act) or self.mode == "open", amount=amount)
        self.shape.queue_allocate()
        if animate and self.motion_enabled:
            self._animate()
        else:
            self.flow.snap()
            self.meter = notch.Spring(self.meter_target or 0)
            self._drawn()
        self._schedule()

    def _schedule(self):
        # Wake on an actual change, not twice a second forever while open.
        if self.second:
            GLib.source_remove(self.second)
            self.second = 0
        now = time.monotonic()
        waits = [t - now for t in (self.done_until, self.flash_until) if t > now]
        if self.osd:
            waits.append(self.osd[4] - now)
        if self.timer.end is not None:
            remaining = self.timer.end - self.timer.clock()
            waits.append(remaining - max(0, math.ceil(remaining) - 1))
        if waits:
            self.second = GLib.timeout_add(max(1, math.ceil(min(waits) * 1000)), self._each_second)

    def _each_second(self):
        self.second = 0
        self.refresh()
        return False

    # -- motion --------------------------------------------------------------------

    def _animate(self):
        if not self.tick:
            self.last = None
            self.tick = self.add_tick_callback(self._advance)

    def _advance(self, _widget, clock):
        now = clock.get_frame_time()
        dt = (now - self.last) / 1e6 if self.last is not None else 0
        self.last = now
        moving = self.flow.step(dt * self.motion_speed)
        if self.meter_target is not None:
            moving = self.meter.step(dt * self.motion_speed, self.meter_target, .14) or moving
            self.c_meter.queue_draw()
        self._drawn()
        if not moving:
            self.tick = 0
        return moving

    def _drawn(self):
        self.shape.queue_draw()
        self._input_region()

    def _input_region(self):
        """Clicks land only on the shape (at rest: on the camera housing)."""
        surface = self.get_surface()
        if surface is None:
            return
        w = max(self.flow.w.x, self.closed[0])
        h = max(self.flow.h.x, self.closed[1])
        x = (self.get_width() - w) / 2
        surface.set_input_region(cairo.Region(cairo.RectangleInt(int(x), 0, int(w + 1), int(h + 1))))

    # -- reading the machine -------------------------------------------------------

    def _read_levels(self):
        def read():
            return core.volume(), core.brightness()

        def show(levels):
            (vol, muted), light = levels
            self._quiet(self.p_volume[1], 0 if muted else vol)
            self.p_volume[2].set_from_icon_name(core.osd_icon("volume", vol, muted))
            self.p_light[0].set_visible(light is not None)
            if light is not None:
                self._quiet(self.p_light[1], light)
        ui.in_background(read, show)

    def _player(self, command=None):
        if self.reading_player and not command:
            return
        marker = self.reading_player = object()
        def read():
            if command:
                ok(["playerctl", command], timeout=3)
            fields = run(["playerctl", "metadata", "--format", "{{status}}\t{{title}}\t{{artist}}"],
                         timeout=3).rstrip("\r\n").split("\t", 2)
            return fields if len(fields) == 3 else ("", "", "")

        def show(fields):
            if self.reading_player is not marker:
                return
            self.reading_player = False
            status, title, artist = fields
            changed = self.player != fields
            self.player = fields
            had = self.p_media.get_visible()
            self.p_media.set_visible(bool(status))
            self.p_title.set_label(title or "Nothing playing")
            self.p_artist.set_label(artist)
            self.p_artist.set_visible(bool(artist))
            action = "pause" if status == "Playing" else "play"
            if self.p_play.get_tooltip_text() != action.title():
                self.p_play.set_tooltip_text(action.title())
                self.p_play.set_child(notch.transport_icon(action))
            if changed or had != bool(status):
                self.refresh()
        ui.in_background(read, show)

    def _timer(self, op, minutes=None):
        if op == "start":
            self.timer.start(minutes)
        elif op == "add":
            self.timer.add(60)
        elif op == "pause":
            self.timer.resume() if self.timer.is_paused() else self.timer.pause()
        elif op == "cancel":
            self.timer.cancel()
        self.get_application().timer_changed()
