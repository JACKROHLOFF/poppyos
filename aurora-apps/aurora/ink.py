"""Watercolor for the sidebar and button presses. GTK owns input and focus."""
import math
import random

import cairo

from .motion import clamp
from .ui import Gdk, GLib, Gtk, MOTION_SCALE


def _paper(cr, w, h):
    r = min(7, w/2, h/2)
    for i, (x, y) in enumerate(((w-r, r), (w-r, h-r), (r, h-r), (r, r))):
        cr.arc(x, y, r, (i-1)*math.pi/2, i*math.pi/2)
    cr.close_path()
    cr.clip()


class Paint(Gtk.DrawingArea):
    def __init__(self, settings):
        super().__init__(can_target=False, focusable=False)
        self.settings = settings
        self.tick = None
        self.set_draw_func(self.draw)
        self.connect("unmap", self.stop)

    def stop(self, *_):
        if self.tick is not None:
            self.remove_tick_callback(self.tick)
            self.tick = None

    def animate(self, part, duration):
        self.stop()
        motion = self.settings()["motion"]
        self.strength = motion[part+"Strength"] * {
            "quiet": .4, "gentle": .7, "lively": 1}[motion["intensity"]]
        self.speed = motion[part+"Speed"] / MOTION_SCALE[motion["speed"]]
        self.duration = duration
        self.age = 0
        if (self.get_mapped() and self.strength and motion["enabled"]
                and self.get_settings().get_property("gtk-enable-animations")):
            self.start = self.get_frame_clock().get_frame_time()
            self.tick = self.add_tick_callback(self.advance)
        self.queue_draw()

    def advance(self, _, clock):
        self.age = (clock.get_frame_time()-self.start)*self.speed/1e6
        self.queue_draw()
        if self.age >= self.duration or not self.get_settings().get_property("gtk-enable-animations"):
            self.tick = None
            return False
        return True


class Wash(Paint):
    """Paint below the label so pigment never reduces text opacity."""
    def __init__(self, settings):
        super().__init__(settings)
        self.active = False
        self.pressed = None

    def select(self, row, *_):
        selected = bool(row.get_state_flags() & Gtk.StateFlags.SELECTED)
        if self.active == selected:
            return
        if selected:
            self.mix = random.random()
            self.tilt = random.uniform(-.7, .7)
            self.pool = (random.uniform(.15, .85), random.choice((-.6, 1.4)), random.uniform(30, 80))
            self.origin = None
            if self.pressed and GLib.get_monotonic_time()-self.pressed[0] < 750000:
                self.origin = self.pressed[1]
            self.pressed = None
            self.animate("wash", .9)
        else:
            self.dried = self.age if self.tick else .9
            # The specified 250 ms fade is 0.2 motion seconds at speed 0.8.
            self.animate("wash", .2)
        self.active = selected

    def draw(self, _, cr, w, h):
        if not self.active and not self.tick:
            return
        t = (self.age if self.tick else .9) if self.active else self.dried
        alpha = 1 if self.active else clamp(1-self.age/.2)
        dark = self.settings()["appearance"]["theme"] == "dark"
        _paper(cr, w, h)
        if t < .5:
            x = self.origin if self.origin is not None else w/2
            radius = (1-(1-2*t)**3)*(w+18)
            for i in range(61):
                angle = math.tau*i/60
                wet = radius + 3*math.sin(angle*9+self.mix*8) + math.sin(angle*17)
                cr.line_to(x+wet*math.cos(angle), h/2+wet*math.sin(angle)/1.2)
            cr.close_path()
            cr.clip()
        gold, red = ((150, 84, 30), (128, 58, 34)) if dark else ((250, 178, 84), (243, 146, 82))
        tint = [(a+(b-a)*self.mix)/255 for a, b in zip(gold, red)]
        gradient = cairo.LinearGradient(0, 0, w, self.tilt*h)
        for pos, density in ((0, .40-.05*self.tilt), (.55, .35), (1, .40+.05*self.tilt)):
            gradient.add_color_stop_rgba(pos, *tint, alpha*density)
        cr.set_source(gradient)
        cr.paint()
        px, py, size = self.pool
        pool = cairo.RadialGradient(px*w, py*h, 0, px*w, py*h, size*1.6)
        pool.add_color_stop_rgba(0, *tint, .36*alpha*self.strength)
        pool.add_color_stop_rgba(1, *tint, 0)
        cr.set_source(pool)
        cr.paint()
        dry = .5+.5*clamp(t/.9)
        edge = cairo.LinearGradient(0, 0, 0, h)
        for pos, density in ((0, .55), (.11, .08), (.5, 0), (.89, .08), (1, .55)):
            edge.add_color_stop_rgba(pos, .7, .26, .05, density*alpha*dry*self.strength)
        cr.set_source(edge)
        cr.paint()


def sidebar_row(content, settings):
    wash = Wash(settings)
    overlay = Gtk.Overlay(child=wash)
    overlay.add_overlay(content)
    overlay.set_measure_overlay(content, True)
    row = Gtk.ListBoxRow(child=overlay)
    row.wash = wash
    row.connect("state-flags-changed", wash.select)
    return row


class Ink(Paint):
    def stop(self, *_):
        super().stop()
        self.target = None

    def advance(self, widget, clock):
        if self.target.get_mapped() and super().advance(widget, clock):
            return True
        self.tick = self.target = None
        self.queue_draw()
        return False

    def press(self, overlay, target, x=None, y=None):
        while target and not isinstance(target, (Gtk.Button, Gtk.ListBoxRow)):
            target = target.get_parent()
        if not target:
            return
        if hasattr(target, "wash"):
            ok, rect = target.wash.compute_bounds(overlay)
            if ok and x is not None:
                target.wash.pressed = GLib.get_monotonic_time(), x-rect.get_x()
            return
        if not isinstance(target, Gtk.Button):
            return
        ok, rect = target.compute_bounds(overlay)
        if not ok or rect.get_width() < 1 or rect.get_height() < 1:
            return
        self.point = ((rect.get_width()/2, rect.get_height()/2) if x is None
                      else (x-rect.get_x(), y-rect.get_y()))
        self.seed = random.random()*9
        dark = self.settings()["appearance"]["theme"] == "dark"
        self.color = (255, 214, 150) if dark else (134, 92, 38)
        for style, color in (("suggested-action", (92, 30, 0)), ("destructive-action", (70, 4, 0)),
                             ("type", (26, 12, 74))):
            if target.has_css_class(style):
                self.color = color
        self.animate("ink", .78)
        if self.tick:
            self.target = target

    def draw(self, _, cr, width, height):
        if not self.tick or not self.target.get_mapped():
            return
        ok, rect = self.target.compute_bounds(self)
        if not ok:
            return
        w, h = rect.get_width(), rect.get_height()
        x, y = self.point
        cr.translate(rect.get_x(), rect.get_y())
        _paper(cr, w, h)
        cr.translate(x, y)
        reach = math.hypot(max(x, w-x), max(y, h-y))
        radius = 3+reach*1.12*clamp(self.age/.5)**.62
        # Opacity is a scalar, so it fades critically damped (no linear ramp
        # that stops with a visible corner): full while the ink spreads, then
        # (1 + wt)e^-wt, which leaves the paper smoothly.
        settle = max(0.0, self.age-.18)*2*math.pi/.5
        fade = .36*self.strength*(1+settle)*math.exp(-settle)
        gradient = cairo.RadialGradient(0, 0, 0, 0, 0, radius*1.1)
        for at, alpha in ((0, 1), (.55, .62), (.86, .86), (1, 0)):
            gradient.add_color_stop_rgba(at, *(v/255 for v in self.color), alpha*fade)
        cr.set_source(gradient)
        for i in range(45):
            angle = math.tau*i/44
            edge = radius*(1+.07*math.sin(3*angle+self.seed)+.045*math.sin(5*angle+2.1*self.seed)
                           +.025*math.sin(11*angle+self.seed))
            cr.line_to(edge*math.cos(angle), edge*math.sin(angle))
        cr.fill()


def wrap(content, settings):
    overlay = Gtk.Overlay(child=content)
    ink = Ink(settings)
    overlay.add_overlay(ink)
    pointer = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    pointer.connect("pressed", lambda _, count, x, y: ink.press(
        overlay, overlay.pick(x, y, Gtk.PickFlags.DEFAULT), x, y))
    overlay.add_controller(pointer)
    keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)

    def keyboard(_, key, *args):
        if key in (Gdk.KEY_space, Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            ink.press(overlay, overlay.get_root().get_focus())
        return False
    keys.connect("key-pressed", keyboard)
    overlay.add_controller(keys)
    return overlay
