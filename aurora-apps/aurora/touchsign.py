"""The Touch ID sign as a widget that answers you.

It draws itself in once when it appears, fills ridge by ridge while a finger
is being learned, turns into a tick when it knows you, and shakes when it
doesn't. Between those it is still.
"""
from . import ui  # noqa: F401  (sets up gi)

import math  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk  # noqa: E402

from . import core, touchid  # noqa: E402


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


class TouchSign(Gtk.Widget):
    def __init__(self, size=64):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, can_target=False,
                         accessible_role=Gtk.AccessibleRole.IMG)
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Touch ID"])
        self.size = size
        self.lines = []
        for d in touchid.ridges():
            path = Gsk.Path.parse(d)
            self.lines.append((path, Gsk.PathMeasure.new(path)))
        # Inner ridges first: a print fills from its middle.
        self.lines.reverse()
        self.tick = Gsk.PathMeasure.new(Gsk.Path.parse(touchid.TICK))
        self.drawn, self.done, self.lean = 1.0, 0.0, 0.0
        self.progress = None
        self.colours()
        self.anims = {}

    def colours(self):
        p = core.theme()["palette"]
        self.front, self.good = Gdk.RGBA(), Gdk.RGBA()
        self.front.parse("#" + p["poppy-text"])
        self.good.parse("#" + p["stem"])

    def _run(self, name, start, end, ms, set_value):
        s = core.load()
        old = self.anims.pop(name, None)
        if old:
            old.pause()
        if not s["motion"]["enabled"] or not self.get_mapped():
            set_value(end)
            self.queue_draw()
            return

        def step(value):
            set_value(value)
            self.queue_draw()
        anim = Adw.TimedAnimation.new(self, start, end, round(ms * ui.MOTION_SCALE.get(s["motion"]["speed"], 1)),
                                      Adw.CallbackAnimationTarget.new(step))
        anim.set_easing(Adw.Easing.LINEAR)
        self.anims[name] = anim
        anim.play()

    # -- what it can say ----------------------------------------------------------

    def rest(self, draw=True):
        self.colours()
        self.progress, self.done, self.lean = None, 0.0, 0.0
        if draw:
            self._run("draw", 0.0, 1.0, 620, lambda v: setattr(self, "drawn", v))
        self.queue_draw()

    def learn(self, share):
        """A finger is being learned: `share` of its ridges are known."""
        self._run("learn", self.progress or 0.0, share, 260, lambda v: setattr(self, "progress", v))

    def yes(self):
        self._run("done", 0.0, 1.0, 380, lambda v: setattr(self, "done", v))

    def no(self):
        self._run("lean", 0.0, 1.0, 420, lambda v: setattr(self, "lean", v))

    # -- drawing ------------------------------------------------------------------

    def do_measure(self, orientation, for_size):
        return self.size, self.size, -1, -1

    @staticmethod
    def _stroke(width, measure=None, share=1.0):
        """A round pen; with a share, one that only draws that much of the line."""
        stroke = Gsk.Stroke.new(width)
        stroke.set_line_cap(Gsk.LineCap.ROUND)
        stroke.set_line_join(Gsk.LineJoin.ROUND)
        if share < 1:
            length = measure.get_length()
            stroke.set_dash([length * share, length * 2])
        return stroke

    @staticmethod
    def _faded(colour, alpha):
        c = colour.copy()
        c.alpha = colour.alpha * alpha
        return c

    def do_snapshot(self, snapshot):
        k = self.size / touchid.SIZE
        shake = math.sin(self.lean * 3 * 2 * math.pi) * (1 - self.lean) ** 1.5 if self.lean else 0
        snapshot.translate(Graphene.Point().init(shake * self.size * 0.16, 0))
        snapshot.scale(k, k)
        ridges = 1 - ease(self.done * 2.2)
        count = len(self.lines)
        if ridges > 0:
            for i, (path, measure) in enumerate(self.lines):
                if self.progress is not None:
                    snapshot.append_stroke(path, self._stroke(touchid.STROKE), self._faded(self.front, 0.22 * ridges))
                    share = max(0.0, min(1.0, self.progress * count - i))
                else:
                    # Each ridge starts a little after the one inside it.
                    share = ease((self.drawn * 1.9 - i / count * 0.9))
                if share > 0.02:
                    snapshot.append_stroke(path, self._stroke(touchid.STROKE, measure, share), self._faded(self.front, ridges))
        if self.done > 0.25:
            share = max(0.03, ease((self.done - 0.25) / 0.75))
            snapshot.append_stroke(self.tick.get_path(), self._stroke(touchid.STROKE * 1.6, self.tick, share), self.good)
