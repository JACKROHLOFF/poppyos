"""Resist a pull past the end of a list without moving its hit targets."""
import math

from .motion import Spring, Transition
from .ui import Gdk, GLib, Gtk

import gi
gi.require_version("Graphene", "1.0")
from gi.repository import Graphene


class EndPull(Transition):
    def __init__(self, content, scroll, settings):
        super().__init__(content, lambda: None)
        self.settings = settings
        self.adjustment = scroll.get_vadjustment()
        self.raw = 0
        self.offset = Spring()
        self.timeout = 0
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL,
                                           propagation_phase=Gtk.PropagationPhase.CAPTURE)
        wheel.connect("scroll", self._scroll)
        wheel.connect("scroll-end", self.release)
        scroll.add_controller(wheel)
        content.connect("unmap", self.reset)

    def reset(self, *_):
        self.stop()
        self.raw = 0
        self.offset = Spring()
        if self.timeout:
            GLib.source_remove(self.timeout)
            self.timeout = 0
        self.widget.queue_draw()

    def _scroll(self, controller, _dx, dy):
        # Only fingers pull. A notched mouse wheel has no hand on the list to
        # follow, so a stretch there reads as a glitch: it just stops.
        if controller.get_unit() == Gdk.ScrollUnit.WHEEL:
            if self.raw:
                self.release()
            return False
        return self.pull(dy)

    def pull(self, dy):
        adj = self.adjustment
        height = adj.get_page_size()
        bottom = adj.get_upper()-height
        if height <= 0 or bottom <= adj.get_lower() or not dy:
            return False
        if not (dy < 0 and adj.get_value() <= adj.get_lower() or
                dy > 0 and adj.get_value() >= bottom-1):
            if self.raw:
                self.release()
            return False  # GTK handles all scrolling inside the list.
        motion = self.settings()["motion"]
        if not motion["enabled"] or not self.widget.get_settings().get_property("gtk-enable-animations"):
            self.reset()
            return True
        amount = motion["listStrength"] * {"quiet": .4, "gentle": .7, "lively": 1}[motion["intensity"]]
        if not amount:
            self.reset()
            return True
        if self.tick is not None:
            # Invert the resistance curve to resume a pull mid-return.
            self.stop()
            y = self.offset.x
            self.raw = y / (.24*amount*max(.01, .5-abs(y)/height))
        self.raw = max(-1400, min(1400, self.raw-dy))
        stretch = abs(self.raw)*.24*amount/height
        y = min(height/3, height*.5*stretch/(1+stretch))
        self.offset = Spring(math.copysign(y, self.raw))
        self.widget.queue_draw()
        if self.timeout:
            GLib.source_remove(self.timeout)
        self.timeout = GLib.timeout_add(80, self._idle)
        return True

    def _idle(self):
        self.timeout = 0
        self.release()
        return False

    def release(self, *_):
        if not self.raw:
            return
        if self.timeout:
            GLib.source_remove(self.timeout)
            self.timeout = 0
        self.raw = 0
        self.play(False, self.settings(), "list")

    def step(self, dt):
        # Design: at strength 1.4 the return settles at damping .86; a
        # gentler setting comes back without any swing.
        return self.offset.step(dt, 0, .29, max(.5, 1-.1*self.amount))

    def snapshot(self, snapshot):
        y = self.offset.x
        if not y:
            return False
        # Children sharing an allocation row (e.g. all five app tiles) move
        # together. The last rows lag a little behind the body of the list.
        widget = self.widget
        child = widget.get_first_child() if y > 0 else widget.get_last_child()
        previous = None
        row = 0
        while child:
            if child.get_visible() and child.get_child_visible():
                top = child.get_allocation().y
                if top != previous:
                    row += 1
                    previous = top
                snapshot.save()
                snapshot.translate(Graphene.Point().init(0, y*min(1, (row+1)/6)))
                widget.snapshot_child(child, snapshot)
                snapshot.restore()
            child = child.get_next_sibling() if y > 0 else child.get_prev_sibling()
        return True


class List(Gtk.ListBox):
    pull = None

    def do_snapshot(self, snapshot):
        if not self.pull or not self.pull.snapshot(snapshot):
            Gtk.ListBox.do_snapshot(self, snapshot)


class Grid(Gtk.FlowBox):
    pull = None

    def do_snapshot(self, snapshot):
        if not self.pull or not self.pull.snapshot(snapshot):
            Gtk.FlowBox.do_snapshot(self, snapshot)


def scrolled(child, settings, **kwargs):
    scroll = Gtk.ScrolledWindow(child=child, hscrollbar_policy=Gtk.PolicyType.NEVER, **kwargs)
    child.pull = EndPull(child, scroll, settings)
    return scroll
