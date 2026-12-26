"""Short waits from the PoppyOS bundle, drawn at the current device scale."""
import json
import math
import re
from functools import cache
from pathlib import Path

import cairo

from .motion import clamp
from .ui import GLib, Gtk, MOTION_SCALE

STYLES = [("Poppy", "poppy"), ("Seeds", "seeds")]


def _smooth(t):
    t = clamp(t)
    return t*t*(3-2*t)


@cache
def _petals():
    # The eleven paths and their gradients are data from poppyArt().
    petals = json.loads(Path(__file__).with_name("poppy.json").read_text())
    for petal in petals:
        petal["commands"] = [(op, [float(x) for x in values.split()])
                             for op, values in re.findall(r"([MCLZ])([^MCLZ]*)", petal["path"])]
        petal["colors"] = [(at, *(c/255 for c in bytes.fromhex(color[1:])))
                           for at, color in petal["stops"]]
    return petals


def _hinge(x, y, p, front):
    """Rotate about the base, wrapping the front petals into a cone at dawn."""
    dx, up = x-512, 668-y
    r, theta = math.hypot(dx, up), math.atan2(dx, up)
    closed = max(0, 1-p)
    spread = .34+.66*p**1.05 if p <= 1 else 1+(p-1)*.62
    edge = _smooth((r-40)/270)
    angle = theta*((1-.1*closed)*(1-edge) + spread*edge) + front*closed*.08*edge
    radius = r*(1+.06*closed)*(1-.05*max(0, p-1))
    x, y = math.sin(angle)*radius, math.cos(angle)*radius
    if p < .62:
        t = clamp(r / (270+275*(abs(theta)/.8)**1.5 if front else 566))
        u = min(1, max(-1, theta/.86))
        if front:
            u += (.42 if front == 1 else -.30)*t*(1-.5*abs(u))
            u = min(1, max(-1, u))
        w = (1 if front else .82)*128*math.sin(3.1416*(t*.80+.135))**.85
        mix = _smooth(p/.62)
        x = mix*x + (1-mix)*(u*w*_smooth(r/60) + t*t*10)
        y = mix*y + (1-mix)*t*(556 if front else 530)*(1-.07*u*u)
    return 512+x, 668-y


def _poppy(cr, time, amount):
    phase = time % 2.6
    opened = 1-(1-phase/1.15)**2.6 if phase < 1.15 else 1-_smooth((phase-1.5)/1.1)
    p = .30 + .94*opened
    cr.translate(498, 920)
    cr.rotate(math.sin(time*2.42)*.028*amount)
    cr.translate(-512, -960)
    for petal in _petals():
        front = {"fl": 1, "rl": 1, "fd": 1, "fr": -1, "rr": -1}.get(petal["id"], 0)
        coords = petal["gradient"]
        start = _hinge(*coords[:2], p, front)
        if len(coords) == 4:
            gradient = cairo.LinearGradient(*start, *_hinge(*coords[2:], p, front))
        else:
            gradient = cairo.RadialGradient(*start, 0, *start, coords[2]*(.72+.28*min(1, p)))
        for stop in petal["colors"]:
            gradient.add_color_stop_rgb(*stop)
        cr.set_source(gradient)
        for op, values in petal["commands"]:
            if op == "Z":
                cr.close_path()
            elif op == "C":
                cr.curve_to(*_hinge(*values[:2], p, front), *_hinge(*values[2:4], p, front),
                            *_hinge(*values[4:], p, front))
            elif op == "L":
                cr.line_to(*_hinge(*values, p, front))
            else:
                cr.move_to(*_hinge(*values, p, front))
        cr.fill()


def _seeds(cr, time):
    turns = time*9
    f, b = turns % 1, int(turns)
    for i in range(24, -1, -1):
        e = math.sqrt((i+f)/24)
        angle = (b-i)*2.399963
        color = (245, 138, 20) if e > .7 else (249, 181, 42) if e > .42 else (169, 164, 58)
        cr.set_source_rgba(*(v/255 for v in color), clamp((1-e)*5)*clamp((i+f)*.9))
        cr.arc(500+math.cos(angle)*400*e, 500+math.sin(angle)*400*e, 4.6*1000/64*(.55+e*.75), 0, math.tau)
        cr.fill()


class Mark(Gtk.DrawingArea):
    def __init__(self, settings, style=None):
        super().__init__(content_width=32, content_height=32, valign=Gtk.Align.CENTER)
        self.settings = settings
        self.style = style
        self.tick = None
        self.time = 1.2
        self.amount = 0
        self.set_draw_func(self.draw)
        self.connect("unmap", self.stop)

    def draw(self, _, cr, width, height):
        cr.translate((width-32)/2, (height-32)/2)
        cr.scale(.032, .032)
        if (self.style or self.settings()["appearance"]["waitStyle"]) == "seeds":
            _seeds(cr, self.time)
        else:
            _poppy(cr, self.time, self.amount)

    def stop(self, *_):
        if self.tick is not None:
            self.remove_tick_callback(self.tick)
            self.tick = None
        self.time = 1.2
        self.queue_draw()

    def play(self, *_):
        self.stop()
        motion = self.settings()["motion"]
        self.amount = motion["waitStrength"] * {"quiet": .4, "gentle": .7, "lively": 1}[motion["intensity"]]
        if (not motion["enabled"] or not self.amount or not self.get_mapped()
                or not self.get_settings().get_property("gtk-enable-animations")
                or (not self.style and motion["intensity"] == "quiet")):
            return False
        self.speed = motion["waitSpeed"]/MOTION_SCALE[motion["speed"]]
        self.time = 0
        self.start = self.get_frame_clock().get_frame_time()
        self.tick = self.add_tick_callback(self.advance)
        return False

    def advance(self, _, clock):
        self.time = (clock.get_frame_time()-self.start)/1e6*self.speed
        self.queue_draw()
        if self.style and self.time >= 2.6:  # The preview plays once per press.
            self.time = 2.6
            self.tick = None
            return False
        return True


class Indicator(Gtk.Box):
    """The caller shows this box only for the lifetime of the pending work."""
    def __init__(self, settings, label):
        super().__init__(visible=False, spacing=4)
        self.delay = 0
        self.mark = Mark(settings)
        self.append(Gtk.Label(label=label, css_classes=["dim-label"]))
        self.append(self.mark)
        self.connect("map", self.begin)
        self.connect("unmap", self.cancel)

    def begin(self, *_):
        self.set_opacity(0)
        self.delay = GLib.timeout_add(400, self.reveal)

    def reveal(self):
        self.delay = 0
        self.set_opacity(1)
        self.mark.play()
        return False

    def cancel(self, *_):
        if self.delay:
            GLib.source_remove(self.delay)
            self.delay = 0
        self.mark.stop()
