"""Popups that grow out of the thing you clicked.

The App Library, Control Center and  menu are all a `Popup`: a transparent
layer over the whole screen holding one card. The card springs out of an
anchor point (the Dock icon, the menu bar corner) along a gentle curve, and
shrinks back into it when it closes. A click outside the card, or Esc,
closes it.

    popup = Popup(app, card_child)
    popup.show_at((x, y), "top-right")   # anchor in screen pixels; which card corner sits there

Origins: "top-left", "top-right", "bottom-left", "bottom-right",
"bottom-center", "top-center", "left-center", "right-center".
"""

from . import ui  # noqa: F401  (sets up gi and drops LD_PRELOAD first)

import math  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as Layer  # noqa: E402

from . import core, notch  # noqa: E402

# How small the card starts, as a share of its size. A card that starts much
# smaller reads as a sticker zooming in, not a panel opening.
START_SCALE = 0.85


def focused_monitor(name=None):
    """The (Gdk.Monitor, x, y) the pointer and keyboard are on."""
    name = name or next((m["name"] for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
    monitors = Gdk.Display.get_default().get_monitors()
    for i in range(monitors.get_n_items()):
        m = monitors.get_item(i)
        if m.get_connector() == name:
            g = m.get_geometry()
            return m, g.x, g.y
    m = monitors.get_item(0)
    return m, 0, 0


class Stage(Gtk.Widget):
    """Places the card against the anchor and draws it mid-animation."""

    def __init__(self, card):
        super().__init__()
        self.card = card
        card.set_parent(self)
        self.anchor = (0, 0)
        self.origin = "top-left"
        self.notch = None
        self.menu = False
        self.edge = 8
        self.progress = 1.0
        self.rect = (0, 0, 0, 0)
        # When an open card gets taller (a list fills in, a section opens),
        # its new height is uncovered with a critically damped spring rather
        # than appearing in one jump. `reveal` is the height shown so far.
        self.reveal = None
        self.reveal_v = 0.0
        self.reveal_tick = 0
        self.reveal_last = None

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        _, cw, _, _ = self.card.measure(Gtk.Orientation.HORIZONTAL, -1)
        cw = min(cw, width - 2 * self.edge)
        _, ch, _, _ = self.card.measure(Gtk.Orientation.VERTICAL, cw)
        ch = min(ch, height - 2 * self.edge)
        ax, ay = self.anchor
        if self.origin == "center":
            x, y = (width - cw) / 2, (height - ch) * 0.44
        else:
            vert, _, horiz = self.origin.partition("-")
            x = {"left": ax, "right": ax - cw, "center": ax - cw / 2}.get(horiz, ax - cw / 2)
            if vert == "left":
                x, y = ax, ay - ch / 2
            elif vert == "right":
                x, y = ax - cw, ay - ch / 2
            else:
                y = ay if vert == "top" else ay - ch
        # Keep the whole card on screen, `edge` from every side.
        x = max(self.edge, min(x, width - self.edge - cw))
        y = max(self.edge, min(y, height - self.edge - ch))
        if self.notch:
            x, y = (width - cw) / 2, 0
        old = self.rect
        self.rect = (x, y, cw, ch)
        self._grow_from(old)
        self.card.allocate(int(cw), int(ch), -1, Gsk.Transform.new().translate(Graphene.Point().init(x, y)))

    def _grow_from(self, old):
        x, y, cw, ch = self.rect
        if ch <= old[3] + 1 or self.reveal is not None and ch <= self.reveal:
            if self.reveal is not None and ch <= self.reveal + 0.5:
                self._stop_reveal()
            return
        settings = core.load()
        if (self.progress != 1.0 or not self.get_mapped() or not old[3] or abs(old[1] - y) > 0.5
                or not settings["motion"]["enabled"]
                or not self.get_settings().get_property("gtk-enable-animations")):
            return
        if self.reveal is None:
            self.reveal, self.reveal_v = float(old[3]), 0.0
        self.reveal_speed = 1 / ui.MOTION_SCALE.get(settings["motion"]["speed"], 1.0)
        if not self.reveal_tick:
            self.reveal_last = None
            self.reveal_tick = self.add_tick_callback(self._reveal_step)

    def _reveal_step(self, _widget, clock):
        now = clock.get_frame_time()
        dt = (now - self.reveal_last) / 1e6 * self.reveal_speed if self.reveal_last else 0.0
        self.reveal_last = now
        # Critically damped (zeta = 1): no overshoot, so no gap opens below.
        w = 2 * math.pi / 0.26
        u, v = self.reveal - self.rect[3], self.reveal_v
        e = math.exp(-w * dt)
        u, v = e * ((1 + w * dt) * u + dt * v), e * (-w * w * dt * u + (1 - w * dt) * v)
        self.reveal, self.reveal_v = self.rect[3] + u, v
        self.queue_draw()
        if abs(u) < 0.5 and abs(v) < 5:
            self._stop_reveal()
            return False
        return True

    def _stop_reveal(self):
        if self.reveal_tick:
            self.remove_tick_callback(self.reveal_tick)
        self.reveal_tick = 0
        self.reveal = None
        self.queue_draw()

    def do_snapshot(self, snapshot):
        if self.notch:
            self.notch.snapshot(snapshot)
            return
        p = self.progress
        if self.origin == "center":
            # The desktop steps back while a question waits.
            shade = Gdk.RGBA()
            shade.alpha = 0.16 * max(0.0, min(1.0, p))
            snapshot.append_color(shade, Graphene.Rect().init(0, 0, self.get_width(), self.get_height()))
        if p == 1.0 and self.reveal is not None:
            x, y, cw, _ = self.rect
            snapshot.push_clip(Graphene.Rect().init(x - self.edge, y - self.edge, cw + 2 * self.edge,
                                                    self.reveal + self.edge))
            self.snapshot_child(self.card, snapshot)
            snapshot.pop()
            return
        if p == 1.0:
            self.snapshot_child(self.card, snapshot)
            return
        x, y, w, h = self.rect
        cx, cy = x + w / 2, y + h / 2
        if self.menu:
            # Keep text at reading size. Unfold from the bar within one inset.
            px, py = cx, cy - self.edge * (1 - p)
            scale = .97 + .03 * p
        elif self.origin == "center":
            q = max(0.0, min(1.0, p))
            px, py = cx, cy + self.edge * (1 - q)
            scale = 0.92 + 0.08 * p
        else:
            ax, ay = self.anchor
            # The card's centre travels from the anchor to its place along a
            # curve (a quadratic Bézier bending through the anchor's column),
            # so it swings out of the corner instead of sliding in a straight line.
            kx, ky = ax, cy
            q = max(0.0, p)
            px = (1 - q) ** 2 * ax + 2 * (1 - q) * q * kx + q * q * cx
            py = (1 - q) ** 2 * ay + 2 * (1 - q) * q * ky + q * q * cy
            if p > 1:  # spring overshoot: settle in place
                px, py = cx, cy
            # Never draw the card past full size: scaled-up text goes soft.
            scale = START_SCALE + (1 - START_SCALE) * min(1.0, p)
        snapshot.save()
        # Opacity is a scalar: it rises without overshoot and reaches the
        # blur threshold (ignore_alpha 0.5) early, so the frosted backing
        # doesn't switch on halfway through the opening as a separate step.
        snapshot.push_opacity(min(1.0, max(0.0, p * 2.5)))
        snapshot.translate(Graphene.Point().init(px, py))
        snapshot.scale(scale, scale)
        snapshot.translate(Graphene.Point().init(-cx, -cy))
        self.snapshot_child(self.card, snapshot)
        snapshot.pop()
        snapshot.restore()

    def inside_card(self, x, y):
        cx, cy, w, h = self.rect
        return cx <= x <= cx + w and cy <= y <= cy + h


class Popup(Gtk.ApplicationWindow):
    def __init__(self, app, child, width=None, on_key=None, on_dismiss=None, menu_keys=False):
        super().__init__(application=app, decorated=False)
        self.add_css_class("aurora-popup")
        self.on_closed = None
        self._after_close = None
        self.on_key = on_key
        self.on_dismiss = on_dismiss
        self.menu = child if menu_keys else None
        self.context_menu = False
        self.fade = Adw.TimedAnimation.new(self, 1.0, 0.0, 80,
                                           Adw.CallbackAnimationTarget.new(self.set_opacity))
        self.fade.connect("done", self._done)
        self.closing = False

        Layer.init_for_window(self)
        Layer.set_namespace(self, "aurora-popup")
        Layer.set_layer(self, Layer.Layer.OVERLAY)
        Layer.set_exclusive_zone(self, -1)  # cover the menu bar and Dock too
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.EXCLUSIVE)
        for edge in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
            Layer.set_anchor(self, edge, True)

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["popup-card"])
        if width:
            self.card.set_size_request(width, -1)
        self.card.append(child)
        self.stage = Stage(self.card)
        self.stage.menu = menu_keys
        self.set_child(self.stage)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        click = Gtk.GestureClick()
        click.connect("pressed", self._pressed)
        self.stage.add_controller(click)

        target = Adw.CallbackAnimationTarget.new(self._step)
        self.anim = Adw.SpringAnimation.new(self.stage, 0.0, 1.0, Adw.SpringParams.new(0.8, 1.0, 320.0), target)
        self.anim.connect("done", self._done)
        self.connect("unmap", self._unmapped)

    def use_notch(self):
        self.stage.notch = notch.Pour(self.stage, lambda: self._done(None))

    @property
    def instant(self):
        # Menus are simply there and fade in 0.08 s when they close: people
        # open them hundreds of times a day (design: Right-click menu).
        # Panels such as Control Center still grow out of what you clicked.
        return self.context_menu or self.menu is not None

    def _unmapped(self, *_):
        if self.on_dismiss:
            self.on_dismiss()

    # -- opening and closing -------------------------------------------------

    def show_at(self, anchor, origin, output=None):
        """Grow the card out of `anchor` (x, y on the focused screen)."""
        s = core.load()
        t = core.theme(s)
        monitor, mx, my = focused_monitor(output)
        Layer.set_monitor(self, monitor)
        # Widget coordinates are output-local, even with fractional scaling.
        self.stage.anchor = anchor if output else (anchor[0] - mx, anchor[1] - my)
        self.stage.origin = origin
        self.stage.edge = t["edge"]
        self.card.set_css_classes(["popup-card"] + (["question"] if origin == "center" else []) + ([] if s["appearance"]["blur"] else ["solid"]))
        self.closing = False
        self._after_close = None
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.EXCLUSIVE)
        self.stage.queue_allocate()
        if self.stage.notch:
            self.card.add_css_class("notch")
        if self.instant:
            self.fade.reset()
            self.set_opacity(1)
        # present() makes the first show indistinguishable from a reversal.
        if not self.get_visible() and not self.stage.notch and not self.instant:
            self._step(0.0)
        self.present()
        if self.menu and not self.context_menu and origin.startswith("top"):
            # Leave the bar interactive so an adjacent menu can replace this
            # one in a single click. Only use this on anchored bar popups.
            import cairo
            geometry = monitor.get_geometry()
            self.get_surface().set_input_region(cairo.Region(cairo.RectangleInt(
                0, t["barHeight"], geometry.width, geometry.height)))
        if self.stage.notch:
            self.stage.notch.show(True, s)
        elif self.instant:
            self.anim.reset()
            self._step(1.0)
        elif s["motion"]["enabled"] and self.stage.progress != 1.0:
            self._spring(s, 1.0)
        else:
            self.anim.reset()
            self._step(1.0)

    def _spring(self, settings, target):
        # Keep the position and tangent through quick toggles. Reset the
        # animation clock so the new curve starts at that position.
        position = self.stage.progress
        velocity = self.anim.get_velocity() if self.anim.get_state() == Adw.AnimationState.PLAYING else 0.0
        self.anim.reset()
        params = ui.spring(settings, damping=0.78, stiffness=340.0) if target else ui.spring(
            settings, damping=1.0, stiffness=520.0)
        if self.menu:
            params = ui.spring(settings, damping=.94 if target else 1., stiffness=740. if target else 980.)
        self.anim.set_spring_params(params)
        self.anim.set_value_from(position)
        self.anim.set_value_to(target)
        self.anim.set_initial_velocity(velocity)
        self.anim.set_clamp(not target)
        self._step(position)
        self.anim.play()

    def dismiss(self, after=None):
        if self.closing or not self.get_visible():
            return
        self.closing = True
        self._after_close = after
        if self.on_dismiss:
            self.on_dismiss()
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        s = core.load()
        if self.stage.notch:
            self.stage.notch.show(False, s)
        elif self.instant and s["motion"]["enabled"]:
            self.fade.play()
        elif s["motion"]["enabled"]:
            self._spring(s, 0.0)
        else:
            self.anim.reset()
            self._finish_close()

    def toggle_at(self, anchor, origin, output=None):
        if self.get_visible() and not self.closing:
            self.dismiss()
        else:
            self.show_at(anchor, origin, output)

    def _step(self, value):
        self.stage.progress = value
        self.stage.queue_draw()

    def _done(self, _anim):
        if self.closing:
            self._finish_close()

    def _finish_close(self):
        self.closing = False
        self.set_visible(False)
        self.stage.progress = 0.0
        after, self._after_close = self._after_close, None
        if self.on_closed:
            self.on_closed()
        if after:
            after()

    # -- input -------------------------------------------------------------------

    def _key(self, _ctrl, keyval, _code, state):
        if self.closing:
            return True
        if self.on_key and self.on_key(keyval, state):
            return True
        if self.menu and keyval in (Gdk.KEY_Down, Gdk.KEY_Up, Gdk.KEY_Home, Gdk.KEY_End):
            rows = []
            row = self.menu.get_first_child()
            while row:
                if isinstance(row, Gtk.Button) and row.get_sensitive() and row.get_visible():
                    rows.append(row)
                row = row.get_next_sibling()
            if rows:
                focus = self.get_focus()
                if keyval == Gdk.KEY_Home or (focus not in rows and keyval == Gdk.KEY_Down):
                    index = 0
                elif keyval == Gdk.KEY_End or focus not in rows:
                    index = -1
                else:
                    index = (rows.index(focus) + (1 if keyval == Gdk.KEY_Down else -1)) % len(rows)
                rows[index].grab_focus()
                return True
        if keyval == Gdk.KEY_Escape:
            self.dismiss()
            return True
        return False

    def _pressed(self, gesture, _n, x, y):
        if not self.stage.inside_card(x, y):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.dismiss()


def widget_anchor(args, getenv):
    """GApplication forwards the invoking Waybar's environment to the resident app."""
    output = getenv("WAYBAR_OUTPUT")
    try:
        if "--anchor-rect" in args:
            raw = args[args.index("--anchor-rect") + 1].split(",")
        else:
            raw = [getenv("WAYBAR_WIDGET_" + part) for part in "XYWH"]
        x, y, width, height = map(int, raw)
        if width <= 0 or height <= 0:
            return None
        if not output:
            output = next((m["name"] for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
        if output:
            t = core.theme()
            return ((x + width / 2, max(y + height, t["barHeight"]) + t["space"]["xs"]),
                    "top-center", output)
    except (ValueError, TypeError, IndexError):
        pass
    return None


def bar_corner():
    """Top-right corner just under the menu bar, `edge` in from the screen's side."""
    t = core.theme()
    m = next((m for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
    if not m:
        return (1000, t["barHeight"] + t["edge"])
    width = round(m["width"] / m["scale"]) if m["transform"] % 2 == 0 else round(m["height"] / m["scale"])
    return (m["x"] + width - t["edge"], m["y"] + t["barHeight"] + t["edge"])


def bar_logo():
    """Top-left, under the  logo."""
    t = core.theme()
    m = next((m for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
    x, y = (m["x"], m["y"]) if m else (0, 0)
    return (x + t["edge"], y + t["barHeight"] + t["space"]["xs"])


def bar_pointer():
    """Just under the menu bar, below the pointer (for the Wi-Fi, Bluetooth and Sound menus)."""
    t = core.theme()
    m = next((m for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
    y = m["y"] if m else 0
    pos = core.run(["hyprctl", "cursorpos"]).replace(",", " ").split()
    x = float(pos[0]) if len(pos) == 2 else (m["x"] if m else 0)
    return (x, y + t["barHeight"] + t["space"]["xs"])


def screen_center():
    """Center of the focused monitor, for modal confirmation, Force Quit, and Screenshot sheets."""
    m = next((m for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
    if not m:
        return (864, 520)
    w_px, h_px = (m["height"], m["width"]) if m.get("transform", 0) % 2 else (m["width"], m["height"])
    return (m["x"] + round(w_px / m["scale"]) / 2, m["y"] + round(h_px / m["scale"]) / 2)


def dock_launcher():
    """Where the Dock's App Library button is, and which way to grow from it.

    The launcher is the Dock's first button (`-lp start`), so its centre is
    the Dock's inner padding plus half an icon in from the Dock's start.
    """
    s = core.load()
    t = core.theme(s)
    d = s["dock"]
    m = next((m for m in core.hyprctl_json("monitors") or [] if m.get("focused")), None)
    if not m:
        return (800, 900), "bottom-center"
    w_px, h_px = (m["height"], m["width"]) if m.get("transform", 0) % 2 else (m["width"], m["height"])
    sw, sh = round(w_px / m["scale"]), round(h_px / m["scale"])
    gap = t["space"]["xs"]
    dock = None
    layers = core.hyprctl_json("layers") or {}
    for level in (layers.get(m["name"], {}).get("levels") or {}).values():
        for surface in level:
            if surface.get("namespace") == "nwg-dock":
                dock = surface
    if not d["enabled"] or not dock or dock["w"] == 0:
        return (m["x"] + sw / 2, m["y"] + sh - t["edge"]), "bottom-center"
    x, y, w, h = dock["x"], dock["y"], dock["w"], dock["h"]
    offset = t["space"]["sm"] + d["iconSize"] / 2 + t["space"]["xs"]
    if d["position"] == "left":
        return (x + w + gap, y + offset), "left-center"
    if d["position"] == "right":
        return (x - gap, y + offset), "right-center"
    return (x + offset, y - gap), "bottom-center"

