"""A GTK scale with a finite visual response. GTK owns input and the actual value."""
import math

import cairo

from .motion import Spring, Transition, clamp
from .ui import Gdk, Gtk


class Drop(Transition):
    def __init__(self, area, scale, settings):
        super().__init__(area, lambda: None)
        self.scale = scale
        self.settings = settings
        self.position = Spring(self.fraction())
        self.stretch = Spring()
        self.dip = Spring()
        self.dragging = self.pressed = False
        self.velocity = self.last_change = 0
        self.amount = .55  # until the first play() reads Settings
        area.set_draw_func(self.draw)
        area.connect("unmap", self.reset)
        scale.connect("value-changed", self.changed)
        # Observe events before GtkRange updates the adjustment. Never claim
        # the sequence, including touch, keyboard and page increments.
        events = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        events.connect("event", self.event)
        scale.add_controller(events)

    def fraction(self):
        adj = self.scale.get_adjustment()
        return clamp((adj.get_value()-adj.get_lower()) / (adj.get_upper()-adj.get_lower()))

    def reset(self, *_):
        self.position = Spring(self.fraction())
        self.stretch, self.dip = Spring(), Spring()
        self.dragging = self.pressed = False
        self.velocity = self.last_change = 0
        self.widget.queue_draw()

    def event(self, _, event):
        kind = event.get_event_type()
        if kind in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.TOUCH_BEGIN):
            self.pressed = True
            self.dragging = False
            self.last_change = event.get_time()
            self.play(True, self.settings(), "slider")
        elif kind in (Gdk.EventType.MOTION_NOTIFY, Gdk.EventType.TOUCH_UPDATE) and self.pressed:
            self.dragging = True
            self.time = event.get_time()
        elif kind in (Gdk.EventType.BUTTON_RELEASE, Gdk.EventType.TOUCH_END, Gdk.EventType.TOUCH_CANCEL,
                      Gdk.EventType.GRAB_BROKEN) and self.pressed:
            self.pressed = self.dragging = False
            self.play(False, self.settings(), "slider")
        return False

    def changed(self, *_):
        if not self.widget.get_mapped():
            self.reset()
            return
        if self.dragging:
            dt = max(1, self.time-self.last_change)/1000
            self.velocity = (self.fraction()-self.position.x)*self.scale.get_width()/dt
            self.last_change = self.time
            self.position = Spring(self.fraction())
        self.play(self.pressed, self.settings(), "slider")

    def step(self, dt):
        if dt > 1:
            self.reset()
            return False
        travel = self.position.step(dt, self.fraction(), .16)
        speed = self.velocity if self.dragging else self.position.v*self.scale.get_width()
        self.velocity = 0
        stretch = self.stretch.step(dt, max(-1, min(1, speed/1500))*.22*self.amount, .20, .70)
        dip = self.dip.step(dt, .5 if self.pressed else 0, .30, .45)
        return travel or stretch or dip

    def draw(self, _, cr, width, height):
        # GtkScale's range rectangle accounts for theme padding. Keep the
        # visual thumb aligned with the actual GTK hit area at both ends.
        rect = self.scale.get_range_rect()
        start, end = self.scale.get_slider_range()
        radius = max(1, (end-start)/2)
        padding = (width-self.scale.get_width())/2
        left, right = padding+rect.x+radius, padding+rect.x+rect.width-radius
        if right <= left:
            return
        reverse = self.scale.get_direction() == Gtk.TextDirection.RTL
        p = clamp(self.position.x)
        x = left+(right-left)*(1-p if reverse else p)
        y = height/2
        # The line gives under the drop by less than 2 px, scaled by strength.
        dip = max(0, min(1.9, self.dip.x*3.2*self.amount))
        dark = self.settings()["appearance"]["theme"] == "dark"
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(5)

        def line(a, b):
            cr.new_path()
            for i in range(41):
                u = a+(b-a)*i/40
                cr.line_to(u, y+dip*math.exp(-((u-x)/95)**2))

        line(left, right)
        cr.set_source_rgb(*((.39, .37, .36) if dark else (.84, .82, .8)))
        cr.stroke()
        filled = right if reverse else left
        if abs(x-filled) > .5:
            line(filled, x)
            lupine = cairo.LinearGradient(left, 0, right, 0)
            lupine.add_color_stop_rgb(0, .553, .443, .859)   # 8d71db
            lupine.add_color_stop_rgb(1, .4, .278, .722)     # 6647b8
            cr.set_source(lupine)
            cr.stroke()
        self.draw_drop(cr, x, y+dip, 9)

    def draw_drop(self, cr, x, y, size):
        """A firm drop. Moving fast, its trailing side draws out a little; it
        keeps its height-to-width volume, and its light pools low inside."""
        e = self.stretch.x
        w, h = size*(1+abs(e)), size/(1+abs(e))
        back, front = w*(1+max(0, e)*1.3), w*(1+max(0, -e)*1.3)
        k = .5523
        unit = size/15  # the bundle draws this drop 15 px wide
        cr.save()
        cr.translate(x, y)
        cr.new_path()
        cr.move_to(0, -h)
        cr.curve_to(front*k, -h, front, -h*k, front, 0)
        cr.curve_to(front, h*k, front*k, h, 0, h)
        cr.curve_to(-back*k, h, -back, h*k, -back, 0)
        cr.curve_to(-back, -h*k, -back*k, -h, 0, -h)
        cr.close_path()
        shape = cr.copy_path()
        cr.save()
        cr.translate(0, 4*unit)
        cr.append_path(shape)
        cr.set_source_rgba(.227, .141, .408, .22)  # 3a2468
        cr.fill()
        cr.restore()
        cr.append_path(shape)
        body = cairo.LinearGradient(0, -h, 0, h)
        body.add_color_stop_rgb(0, 1, .996, .984)      # fffefb
        body.add_color_stop_rgb(.55, .969, .957, .984)  # f7f4fb
        body.add_color_stop_rgb(1, .886, .851, .961)   # e2d9f5
        cr.set_source(body)
        cr.fill_preserve()
        cr.set_source_rgb(.71, .639, .902)  # b5a3e6
        cr.set_line_width(1)
        cr.stroke_preserve()
        cr.clip()
        cr.translate(0, 7*unit)
        cr.scale(8/12, 5/12)
        glow = cairo.RadialGradient(0, 0, 0, 0, 0, 12*unit)
        glow.add_color_stop_rgba(0, 1, 1, 1, .95)
        glow.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(glow)
        cr.paint()
        cr.restore()


def dress(scale, title, settings):
    overlay = Gtk.Overlay(child=scale, hexpand=True)
    area = Gtk.DrawingArea(can_target=False, focusable=False)
    overlay.add_overlay(area)
    scale.add_css_class("poppy-slider")
    scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
    overlay.drop = Drop(area, scale, settings)
    return overlay
