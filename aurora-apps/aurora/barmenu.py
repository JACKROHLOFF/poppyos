"""Everything that drops down from the menu bar, on one surface.

The Poppy menu, an app's File and Edit, Wi-Fi, the calendar and Control
Center are all a card on this one layer, so they open, move and close the same
way. Moving the pointer from one title to the next doesn't close one menu and
open another: the card slides over and its words change.

    layer = MenuLayer(app)
    layer.open(content, x, y)          # a card whose top-left corner is at x, y
    layer.open(other, x2, y)           # the same card glides there
    layer.close()

A menu made of rows is a `Rows`, filled from plain dictionaries (`row()`), and
a row with `children` opens a second card beside it.

Pointing opens a menu without taking the keyboard, and the desktop stays
usable around it. A click pins it: then it has the keyboard, and a click
anywhere else puts it away.
"""

from . import ui  # noqa: F401  (sets up gi and drops LD_PRELOAD first)

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as Layer  # noqa: E402

from . import core  # noqa: E402
from .motion import Spring, clamp  # noqa: E402

NAMESPACE = "aurora-menu"
SUBMENU_DELAY = 110   # ms on a row before its submenu opens
SUBMENU_LINGER = 260  # ms a submenu stays while the pointer cuts the corner to it


def css(t):
    sp, p = t["space"], t["palette"]
    return f"""
window.bar-menus {{ background: transparent; color: @text; }}
.bar-card {{ padding: 0; }}
.bar-menu {{ padding: {sp['xs']}px; }}
.bar-menu .menu {{ min-width: {sp['xl'] * 9}px; }}
.bar-menu .mrow {{
  min-height: {t['row'] - sp['xs']}px; padding: 0 {sp['sm']}px 0 {sp['xs']}px; border-radius: {t['radius-menu'] - sp['xs']}px;
  color: @text;
}}
.bar-menu .mrow label {{ font-size: 13.5px; font-weight: 500; }}
.bar-menu .mrow .tick {{ min-width: {sp['lg']}px; font-size: 12px; }}
.bar-menu .mrow .keys {{ color: @overlay; margin-left: {sp['xl']}px; }}
.bar-menu .mrow .more {{ color: @overlay; margin-left: {sp['xl']}px; -gtk-icon-size: 12px; }}
.bar-menu .mrow.lit {{ background: #{p['poppy-wash']}; color: #{p['on-poppy-wash']}; }}
.bar-menu .mrow.lit .keys, .bar-menu .mrow.lit .more {{ color: alpha(#{p['on-poppy-wash']}, 0.75); }}
.bar-menu .mrow.off {{ color: alpha(@text, 0.38); }}
.bar-menu .mrow.off .keys {{ color: alpha(@text, 0.28); }}
.bar-menu .mhead {{ font-weight: 700; padding: 0 {sp['sm']}px 0 {sp['lg'] + sp['xs']}px; min-height: {t['row']}px; }}
"""


def row(label, act=None, keys="", *, on=True, tick=False, children=None, icon=None):
    """One line of a menu. `children` is a list of rows, or a function giving one."""
    return dict(label=label, act=act, keys=keys, on=on, tick=tick, children=children, icon=icon)


HEAD = "head"  # {"label": …, "kind": HEAD}: the bold name at the top of an app's menu


def head(label):
    return dict(label=label, kind=HEAD)


class Row(Gtk.Box):
    def __init__(self, menu, item):
        super().__init__(css_classes=["mrow"] + ([] if item["on"] else ["off"]),
                         accessible_role=Gtk.AccessibleRole.MENU_ITEM)
        self.menu, self.item = menu, item
        self.append(Gtk.Label(label="✓" if item["tick"] else "", css_classes=["tick"]))
        if item["icon"] is not None:
            image = Gtk.Image.new_from_gicon(item["icon"])
            image.set_pixel_size(16)
            image.set_margin_end(core.defaults()["theme"]["space"]["sm"])
            self.append(image)
        self.append(Gtk.Label(label=item["label"], xalign=0, hexpand=True, ellipsize=3, max_width_chars=44))
        if item["children"] is not None:
            self.append(Gtk.Image(icon_name="go-next-symbolic", css_classes=["more"]))
        elif item["keys"]:
            self.append(Gtk.Label(label=item["keys"], css_classes=["keys"]))
        self.update_property([Gtk.AccessibleProperty.LABEL], [item["label"]])
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: menu.light(self, pointed=True))
        motion.connect("motion", lambda *_: menu.lit is self or menu.light(self, pointed=True))
        self.add_controller(motion)
        click = Gtk.GestureClick()
        # On release, as on a Mac: press on a title, drag down, let go on a row.
        click.connect("released", lambda _g, _n, x, y: self.contains(x, y) and self.press())
        self.add_controller(click)

    def press(self):
        if not self.item["on"]:
            return
        if self.item["children"] is not None:
            self.menu.layer.open_child(self.menu, self)
        else:
            self.menu.layer.choose(self.item["act"])


class Rows(Gtk.ScrolledWindow):
    """A menu of rows. One row at a time is lit, by the pointer or the keys."""

    def __init__(self, layer, items):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                         propagate_natural_width=True, css_classes=["bar-rows"])
        self.layer = layer
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu"])
        self.set_child(self.box)
        self.rows = []
        self.lit = None
        self.typed, self.typed_at = "", 0
        self.fill(items)

    def fill(self, items):
        lit = self.lit.item["label"] if self.lit else None
        while child := self.box.get_first_child():
            self.box.remove(child)
        self.rows, self.lit = [], None
        line = False  # draw a line only between two groups that both have rows
        for item in items:
            if item is None:
                line = bool(self.box.get_first_child())
                continue
            if line:
                self.box.append(Gtk.Separator())
                line = False
            if item.get("kind") == HEAD:
                self.box.append(Gtk.Label(label=item["label"], xalign=0, css_classes=["mhead"], ellipsize=3,
                                          max_width_chars=32))
                continue
            r = Row(self, item)
            self.rows.append(r)
            self.box.append(r)
            if lit == item["label"]:
                self.light(r)

    def light(self, r, pointed=False):
        if self.lit is r:
            return
        if self.lit:
            self.lit.remove_css_class("lit")
        self.lit = r if r and r.item["on"] else None
        if self.lit:
            self.lit.add_css_class("lit")
        if pointed:
            self.layer.pointed(self, r)

    def move(self, step):
        usable = [r for r in self.rows if r.item["on"]]
        if usable:
            at = usable.index(self.lit) + step if self.lit in usable else (0 if step > 0 else -1)
            self.light(usable[at % len(usable)])

    def key(self, keyval, now):
        """Keys while this menu is the front one. True if it used the key."""
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            self.move(1 if keyval == Gdk.KEY_Down else -1)
        elif keyval in (Gdk.KEY_Home, Gdk.KEY_End):
            self.light(None)
            self.move(1 if keyval == Gdk.KEY_Home else -1)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            if self.lit:
                self.lit.press()
        elif keyval == Gdk.KEY_Right and self.lit and self.lit.item["children"] is not None:
            self.lit.press()
        else:
            char = chr(Gdk.keyval_to_unicode(keyval) or 0)
            if not char.isalnum():
                return False
            self.typed = (self.typed if now - self.typed_at < 900 else "") + char.lower()
            self.typed_at = now
            for r in self.rows:
                if r.item["on"] and r.item["label"].lower().startswith(self.typed):
                    self.light(r)
                    break
        return True


class Card:
    """One card on the stage: its paper, what's written on it, and where it is."""

    def __init__(self, stage, content, x, y, width=None):
        self.stage = stage
        self.paper = Gtk.Box(css_classes=["popup-card", "bar-card"], can_target=False)
        self.paper.set_parent(stage)
        self.goal = None
        self.rect = [Spring() for _ in range(4)]
        self.shown = Spring()
        self.ink = Spring(1.0)    # how far the new words have come in
        self.old = None           # the words leaving, while the card slides
        self.content = None
        self.write(content, x, y, width)

    def write(self, content, x, y, width):
        self._off(self.old)
        self.old = None
        if self.content is not None and self.content is not content:
            self.old, self.old_size = self.content, self.goal[2:] if self.goal else (1, 1)
            self.old.set_can_target(False)
            self.ink = Spring()
        if self.content is not content:
            self.content = content
            content.set_can_target(True)
            content.set_parent(self.stage)
        self.at, self.width = (x, y), width

    def _off(self, widget):
        if widget is not None and widget.get_parent() is self.stage:
            widget.unparent()

    def drop(self):
        for w in (self.paper, self.content, self.old):
            self._off(w)
        self.content = self.old = None


class Stage(Gtk.Widget):
    def __init__(self, edge):
        super().__init__()
        self.edge = edge
        self.floor = edge     # the Dock's strip, kept clear
        self.cards = []
        self.target = 0
        self.tick = self.last = None
        self.closed = lambda: None
        self.moved = lambda: None

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        for i, c in enumerate(self.cards):
            _, w, _, _ = c.content.measure(Gtk.Orientation.HORIZONTAL, -1)
            w = min(max(w, c.width or 0), width - 2 * self.edge)
            low, h, _, _ = c.content.measure(Gtk.Orientation.VERTICAL, w)
            x, y = c.at
            if i:  # a submenu: beside its row, on whichever side has room
                px, _, pw, _ = self.cards[i - 1].goal
                x = px + pw - 5 if px + pw - 5 + w <= width - self.edge else px - w + 5
                y = min(y, height - self.floor - h)
            x = max(self.edge, min(x, width - self.edge - w))
            y = max(0, y)
            h = max(min(low, height - y), min(h, height - self.floor - y))
            goal = (round(x), round(y), w, h)
            if goal != c.goal:
                first = c.goal is None
                c.goal = goal
                if first:
                    for s, v in zip(c.rect, goal):
                        s.x, s.v = float(v), 0.0
                    if not i:  # unrolls from the bar
                        c.rect[3].x = goal[3] * 0.72
                self.start()
                self.moved()
            place = Gsk.Transform.new().translate(Graphene.Point().init(goal[0], goal[1]))
            c.content.allocate(w, h, -1, place)
            if c.old:
                c.old.measure(Gtk.Orientation.HORIZONTAL, -1)
                c.old.allocate(*c.old_size, -1,
                               Gsk.Transform.new().translate(Graphene.Point().init(goal[0], goal[1])))
            self.lay(c)

    def lay(self, c):
        x, y, w, h = (s.x for s in c.rect)
        c.paper.measure(Gtk.Orientation.HORIZONTAL, -1)
        c.paper.allocate(max(1, round(w)), max(1, round(h)), -1,
                         Gsk.Transform.new().translate(Graphene.Point().init(x, y)))

    def do_snapshot(self, snapshot):
        radius = self.radius
        for c in self.cards:
            if c.goal is None or c.shown.x <= 0:
                continue
            x, y, w, h = (s.x for s in c.rect)
            snapshot.save()
            snapshot.translate(Graphene.Point().init(0, -6 * (1 - clamp(c.shown.x))))
            snapshot.push_opacity(clamp(c.shown.x))
            self.snapshot_child(c.paper, snapshot)
            clip = Gsk.RoundedRect()
            clip.init_from_rect(Graphene.Rect().init(x, y, round(w), round(h)), radius)
            snapshot.push_rounded_clip(clip)
            for words, seen in ((c.old, 1 - clamp(c.ink.x * 2.2)), (c.content, clamp(c.ink.x * 1.6 - 0.25))):
                if words is None or seen <= 0:
                    continue
                snapshot.save()
                snapshot.translate(Graphene.Point().init(x - c.goal[0], y - c.goal[1]))
                snapshot.push_opacity(seen)
                self.snapshot_child(words, snapshot)
                snapshot.pop()
                snapshot.restore()
            snapshot.pop()
            snapshot.pop()
            snapshot.restore()

    # -- motion ------------------------------------------------------------------

    def start(self):
        if self.tick is None:
            self.last = None
            self.tick = self.add_tick_callback(self.step)

    def step(self, _widget, clock):
        now = clock.get_frame_time()
        dt = min(0.05, (now - self.last) / 1e6) if self.last else 0.0
        self.last = now
        if self.still:
            dt = 100.0
        dt *= self.speed
        moving = False
        for c in self.cards:
            if c.goal is None:
                moving = True
                continue
            for s, goal in zip(c.rect, c.goal):
                moving |= s.step(dt, goal, 0.24)
            moving |= c.shown.step(dt, self.target, 0.16 if self.target else 0.12)
            moving |= c.ink.step(dt, 1.0, 0.2)
            if c.old and c.ink.x > 0.5:
                c._off(c.old)
                c.old = None
            self.lay(c)
        self.queue_draw()
        if not self.target and all(c.shown.x < 0.02 for c in self.cards):
            moving = False
            self.empty()
            self.closed()
        if not moving:
            self.tick = None
        return moving

    def empty(self, keep=0):
        for c in self.cards[keep:]:
            c.drop()
        del self.cards[keep:]

    def under(self, x, y):
        """The index of the card at a point, front one first, or None."""
        for i in range(len(self.cards) - 1, -1, -1):
            g = self.cards[i].goal
            if g and g[0] <= x <= g[0] + g[2] and g[1] <= y <= g[1] + g[3]:
                return i
        return None


class MenuLayer(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, decorated=False, css_classes=["aurora-popup", "bar-menus"])
        self.t = core.theme()
        self.stage = Stage(self.t["edge"])
        self.set_child(self.stage)
        self.pinned = False
        self.inside = False
        self.on_inside = lambda inside: None   # the pointer came onto a card, or left
        self.on_closed = lambda: None
        self.on_step = lambda step: None       # ← and → between titles
        self.wait = self.linger = 0
        self.stage.closed = self._gone
        self.stage.moved = lambda: GLib.idle_add(self._region)
        self.tune()

        Layer.init_for_window(self)
        Layer.set_namespace(self, NAMESPACE)
        Layer.set_layer(self, Layer.Layer.OVERLAY)
        Layer.set_exclusive_zone(self, -1)
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        for e in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
            Layer.set_anchor(self, e, True)

        motion = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        motion.connect("enter", lambda _c, x, y: self._over(x, y))
        motion.connect("motion", lambda _c, x, y: self._over(x, y))
        motion.connect("leave", lambda *_: self._over(None, None))
        self.stage.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._pressed)
        self.stage.add_controller(click)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

    def tune(self):
        """Take the owner's motion, blur and sizes again."""
        s = core.load()
        self.t = core.theme(s)
        self.solid = not s["appearance"]["blur"]
        self.stage.radius = self.t["radius-menu"] if s["appearance"]["roundedCorners"] else 0
        self.stage.still = not s["motion"]["enabled"]
        self.stage.speed = 1 / ui.MOTION_SCALE.get(s["motion"]["speed"], 1.0)
        self.stage.floor = self.t["edge"]

    @property
    def is_open(self):
        return bool(self.stage.cards) and self.stage.target == 1

    # -- opening and closing -----------------------------------------------------

    def open(self, content, x, y, width=None, monitor=None):
        self._forget()
        self._wrap(content)
        stage = self.stage
        moving = bool(stage.cards) and self.get_visible() and monitor is getattr(self, "monitor", None)
        if monitor is not None and monitor is not getattr(self, "monitor", None):
            stage.empty()
            self.monitor = monitor
            Layer.set_monitor(self, monitor)
        if moving:
            stage.empty(keep=1)
            stage.cards[0].write(content, x, y, width)
        else:
            stage.empty()
            stage.cards.append(Card(stage, content, x, y, width))
        self._paper()
        stage.target = 1
        self.set_focus(None)
        self.present()
        self.set_focus(None)
        stage.queue_allocate()
        stage.start()
        GLib.idle_add(self._region)

    @staticmethod
    def _wrap(content):
        content.add_css_class("bar-menu")
        if content.get_parent():
            content.unparent()

    def _paper(self):
        for c in self.stage.cards:
            (c.paper.add_css_class if self.solid else c.paper.remove_css_class)("solid")

    def pin(self, on=True):
        self.pinned = on
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.EXCLUSIVE if on else Layer.KeyboardMode.NONE)
        self._region()

    def close(self):
        if not self.stage.cards or not self.stage.target:
            return
        self._forget()
        self.pinned = False
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        self.stage.target = 0
        self._region()
        self.stage.start()
        self.on_closed()

    def _gone(self):
        self.inside = False
        self.set_visible(False)

    def choose(self, act):
        self.close()
        if act:
            act()

    # -- submenus ----------------------------------------------------------------

    def _forget(self):
        for name in ("wait", "linger"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)

    def _depth(self, menu):
        return next((i for i, c in enumerate(self.stage.cards) if c.content is menu), None)

    def pointed(self, menu, r):
        """The pointer reached a row: open what's under it, put away what isn't."""
        self._forget()
        depth = self._depth(menu)
        if depth is None:
            return
        deeper = self.stage.cards[depth + 1:]
        if deeper and deeper[0].content.opener is r:
            return
        if r and r.item["on"] and r.item["children"] is not None:
            self.wait = GLib.timeout_add(SUBMENU_LINGER if deeper else SUBMENU_DELAY,
                                         lambda: (setattr(self, "wait", 0), self.open_child(menu, r), False)[2])
        elif deeper:
            self.linger = GLib.timeout_add(SUBMENU_LINGER, self._fold, depth)

    def _fold(self, depth):
        self.linger = 0
        self.stage.empty(keep=depth + 1)
        self.stage.queue_draw()
        self._region()
        return False

    def open_child(self, menu, r, light=False):
        self._forget()
        depth = self._depth(menu)
        if depth is None:
            return
        self.stage.empty(keep=depth + 1)
        items = r.item["children"]
        child = Rows(self, items() if callable(items) else items)
        child.opener = r
        self._wrap(child)
        ok, box = r.compute_bounds(self.stage)
        self.stage.cards.append(Card(self.stage, child, 0, box.get_y() - self.t["space"]["xs"] if ok else 0))
        self._paper()
        if self.pinned:
            child.move(1)
        self.stage.queue_allocate()
        self.stage.start()
        GLib.idle_add(self._region)

    # -- the pointer and the keys --------------------------------------------------

    def _region(self):
        """Pointed open: only the cards catch the pointer. Pinned: everything
        but the bar does, so the next click anywhere puts the menu away."""
        surface = self.get_surface()
        if surface is None:
            return False
        region = cairo.Region()
        bar = self.t["barHeight"]
        if self.stage.target:
            if self.pinned:
                region.union(cairo.RectangleInt(0, bar, 32767, 32767))
            for i, c in enumerate(self.stage.cards):
                if c.goal:
                    x, y, w, h = c.goal
                    top = bar if i == 0 else y   # bridge the gap under the bar
                    region.union(cairo.RectangleInt(int(x), int(top), int(w), int(y + h - top)))
        surface.set_input_region(region)
        surface.queue_render()
        return False

    def _over(self, x, y):
        inside = x is not None and (self.stage.under(x, y) is not None or y <= self.t["barHeight"] + 6)
        if inside != self.inside:
            self.inside = inside
            self.on_inside(inside)

    def _pressed(self, gesture, _n, x, y):
        if self.stage.under(x, y) is None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.close()

    def _key(self, _ctrl, keyval, _code, _state):
        if not self.is_open:
            return True
        front = self.stage.cards[-1].content
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if isinstance(front, Rows):
            if keyval == Gdk.KEY_Left and len(self.stage.cards) > 1:
                self._fold(len(self.stage.cards) - 2)
                return True
            if front.key(keyval, GLib.get_monotonic_time() // 1000):
                return True
            if keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
                self.on_step(1 if keyval == Gdk.KEY_Right else -1)
                return True
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and self.get_focus() is None:
            self.on_step(1 if keyval == Gdk.KEY_Right else -1)
            return True
        return False
