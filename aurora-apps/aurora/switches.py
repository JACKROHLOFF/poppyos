"""Settings switches. GTK handles activation and focus, Cairo draws the pose.

Each style is drawn in the design bundle's 104 × 60 box, with the same springs:

- Dewdrop: the leading edge arrives first and the rest catches up. The water
  keeps its volume, so a longer drop is a thinner one. It is lit from the
  upper left, and like a real drop it is a lens: the light it gathers lands
  low on the far side, never as a shiny line on top.
- On a stem: a five-petalled flower leans across and swings a little. The
  stem greens and the centre turns gold as it arrives, continuously.
- Monkeyflower: Diplacus aurantiacus, two lobes up and three down, with the
  dotted nectar guide in its throat. Its two pale stigma lobes shut the moment
  you touch it, as the real flower's do, and ease open again once it has
  crossed. It leans the way it is travelling, and is paler while off.
"""
import math

import cairo

from .motion import Spring, Transition, clamp
from .ui import Adw, Gtk

from gi.repository import GObject

STYLES = [("Dewdrop", "drop"), ("On a stem", "stem"), ("Monkeyflower", "monkey")]

# The drawing box is the track (104 × 60) plus room for the drop's shadow.
PAD = 2
W, H = 104, 60


def _rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i+2], 16)/255 for i in (0, 2, 4))


def _mix(a, b, t):
    return tuple(x + (y-x)*t for x, y in zip(a, b))


OFF = {"light": _rgb("d3c9ba"), "dark": _rgb("57503f")}
DROP_TRACK = (_rgb("8d71db"), _rgb("6647b8"))
STEM_TRACK = _rgb("5f95ee")
MONKEY_TRACK = (_rgb("3f8a63"), _rgb("256145"))


class ToggleMotion(Transition):
    def __init__(self, widget, active, settings, style):
        super().__init__(widget, lambda: None)
        self.settings = settings
        self.fixed_style = style
        self.target = int(active)
        self.left = Spring(self.target)
        self.right = Spring(self.target)
        self.open = Spring(1)
        self.wait = 0
        self.amount = 1
        widget.connect("unmap", self.snap)
        widget.set_draw_func(self.draw)

    @property
    def style(self):
        return self.fixed_style or self.settings()["appearance"]["switchStyle"]

    def snap(self, *_):
        self.left = Spring(self.target)
        self.right = Spring(self.target)
        self.open = Spring(1)
        self.wait = 0
        self.widget.queue_draw()

    def toggle(self, button):
        self.wait = 0.55 if self.style == "monkey" else 0
        if self.widget.get_mapped():
            self.play(button.get_active(), self.settings(), "switch")
        else:
            self.target = int(button.get_active())
            self.snap()

    def touch(self, *_):
        """A finger on the monkeyflower: the stigma shuts and stays shut."""
        if self.style != "monkey" or not self.widget.get_mapped():
            return
        self.wait = 9
        self.play(self.target, self.settings(), "switch")

    def let_go(self, *_):
        """Lifted without switching: open again after the usual pause."""
        if self.wait >= 9:
            self.wait = 0.55
            self.play(self.target, self.settings(), "switch")

    def step(self, dt):
        if self.style == "stem":
            pos = self.left.step(dt, self.target, .34, .95-.39*self.amount/1.5)
            color = self.right.step(dt, self.target, .30, .9)
            return pos or color
        if self.style == "monkey":
            pos = self.left.step(dt, self.target, .40, 1-.30*self.amount/1.8)
            color = self.right.step(dt, self.target, .40)
            held = self.wait >= 9
            if not held:
                self.wait = max(0, self.wait-dt)
            shut = held or self.wait > 0
            petals = self.open.step(dt, 0 if shut else 1, (.09 if held else .10) if shut else .90)
            return pos or color or petals or self.wait > 0
        # The edge in the direction of travel leads. At the default strength
        # the damping ratio is 0.66, with less overshoot at lower intensities.
        damping = 1 - .34*self.amount/1.8
        left = self.left.step(dt, self.target, .34 if self.target else .20, damping)
        right = self.right.step(dt, self.target, .20 if self.target else .34, damping)
        return left or right

    def draw(self, _, cr, width, height):
        scale = min(width/(W+2*PAD), height/(H+2*PAD))
        cr.translate((width-W*scale)/2, (height-H*scale)/2)
        cr.scale(scale, scale)
        dark = self.settings()["appearance"]["theme"] == "dark"
        style = self.style
        _track(cr)
        cr.set_source_rgb(*OFF["dark" if dark else "light"])
        cr.fill()
        if style == "drop":
            a = 4 + 47*clamp(self.left.x)
            b = 53 + 47*clamp(self.right.x)
            _paint_track(cr, DROP_TRACK, clamp((a+b-57)/94))
            dewdrop(cr, a, b)
        elif style == "stem":
            stem(cr, self.left.x, clamp(self.right.x))
        else:
            color = clamp(self.right.x)
            _paint_track(cr, MONKEY_TRACK, color)
            lean = (self.target - self.left.x)*16*(self.amount/1.8)
            cr.translate(30 + 44*self.left.x, 30)
            cr.rotate(math.radians(lean))
            o = clamp(self.open.x)
            cr.scale(.93+.05*o, .93+.05*o)
            monkeyflower(cr, color, o)


def _track(cr):
    cr.new_path()
    cr.arc(30, 30, 30, math.pi/2, 1.5*math.pi)
    cr.arc(74, 30, 30, -math.pi/2, math.pi/2)
    cr.close_path()


def _paint_track(cr, colors, alpha):
    if alpha <= 0:
        return
    _track(cr)
    if isinstance(colors[0], tuple):
        fill = cairo.LinearGradient(0, 0, W, 0)
        fill.add_color_stop_rgba(0, *colors[0], alpha)
        fill.add_color_stop_rgba(1, *colors[1], alpha)
        cr.set_source(fill)
    else:
        cr.set_source_rgba(*colors, alpha)
    cr.fill()


def _soft_shadow(cr, path, rgb, alpha, blur):
    """A blurred copy of path. Cairo has no blur, so stack widening strokes."""
    cr.save()
    cr.new_path()
    cr.append_path(path)
    cr.set_source_rgba(*rgb, alpha*.5)
    cr.fill_preserve()
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    for i, share in ((1, .26), (2, .14), (3, .07)):
        cr.set_line_width(blur*i*1.3)
        cr.set_source_rgba(*rgb, alpha*share)
        cr.stroke_preserve()
    cr.new_path()
    cr.restore()


def dewdrop(cr, a, b):
    # Preserve the resting area while the leading edge stretches the drop.
    # The side touching an end takes that end's curve; the free side is a
    # flatter meniscus.
    r = 26
    width = max(1, b-a)
    left = r*(.62+.38*clamp(1-(a-4)/16))
    right = r*(.62+.38*clamp(1-(100-b)/16))
    factor = min(1, width/(left+right))
    left, right = left*factor, right*factor
    area = r*(math.pi/2*r*1.62 + 2*(49-r*1.62))
    h = max(r*.72, min(r, area/(math.pi/2*(left+right) + 2*(width-left-right))))
    k = .5523
    cr.save()
    cr.translate(0, 30)
    cr.new_path()
    cr.move_to(a+left, -h)
    cr.line_to(b-right, -h)
    cr.curve_to(b-right+right*k, -h, b, -h*k, b, 0)
    cr.curve_to(b, h*k, b-right+right*k, h, b-right, h)
    cr.line_to(a+left, h)
    cr.curve_to(a+left-left*k, h, a, h*k, a, 0)
    cr.curve_to(a, -h*k, a+left-left*k, -h, a+left, -h)
    cr.close_path()
    shape = cr.copy_path()
    cr.save()
    cr.translate(0, 3)
    _soft_shadow(cr, shape, _rgb("2a1850"), .3, 2.6)
    cr.restore()
    cr.append_path(shape)
    body = cairo.LinearGradient(0, -26, 0, 26)
    body.add_color_stop_rgba(0, *_rgb("fffefb"), .97)
    body.add_color_stop_rgba(.55, *_rgb("f7f4fb"), .96)
    body.add_color_stop_rgba(1, *_rgb("e6def5"), .95)
    cr.set_source(body)
    cr.fill_preserve()
    # The lens: light gathered from the upper left pools low on the far side.
    cr.clip()
    cr.translate(a + (b-a)*.64, h*.62)
    cr.scale(17/20, 10/20)
    glow = cairo.RadialGradient(0, 0, 0, 0, 0, 20)
    glow.add_color_stop_rgba(0, 1, 1, 1, .55)
    glow.add_color_stop_rgba(1, 1, 1, 1, 0)
    cr.set_source(glow)
    cr.paint()
    cr.restore()


def _five_petals(cr, radius):
    """The bundle's five-petal outline: narrow where petals meet, broad tips."""
    def point(angle, distance):
        return math.cos(angle)*distance, math.sin(angle)*distance
    cr.new_path()
    for i in range(5):
        tip = math.radians(i*72) - math.pi/2
        after, before = tip + math.radians(36), tip - math.radians(36)
        if not i:
            cr.move_to(*point(before, radius*.6))
        cr.curve_to(*point(before+.02, radius*.95), *point(tip-.36, radius*1.1), *point(tip, radius*1.05))
        cr.curve_to(*point(tip+.36, radius*1.1), *point(after-.02, radius*.95), *point(after, radius*.6))
    cr.close_path()


def stem(cr, x, on):
    _paint_track(cr, STEM_TRACK, on)
    angle = math.radians(-34 + 68*x)
    tip_x = 52 + math.sin(angle)*33*1.24
    tip_y = 58 - math.cos(angle)*33*1.02
    cr.new_path()
    cr.move_to(52, 58)
    # Quadratic stem from the foot, raised to a cubic for Cairo.
    cx, cy = 52 + math.sin(angle)*4, 38
    cr.curve_to(52 + (cx-52)*2/3, 58 + (cy-58)*2/3, tip_x + (cx-tip_x)*2/3, tip_y + (cy-tip_y)*2/3, tip_x, tip_y)
    cr.set_line_width(4.6)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgb(*_mix(_rgb("8f9a7c"), _rgb("1f6a48"), on))
    cr.stroke()
    cr.save()
    cr.translate(min(75, max(29, tip_x)), tip_y + (30-tip_y)*.85)
    cr.rotate(angle*.9)
    size = .74 + .26*on
    cr.scale(size, size)
    _five_petals(cr, 23)
    cr.set_source_rgb(1, 1, 1)
    cr.fill()
    cr.arc(0, 0, 5.5, 0, math.tau)
    cr.set_source_rgb(*_mix(_rgb("c9bda8"), _rgb("f9b61a"), on))
    cr.fill()
    cr.restore()


def _tone(rgb, on):
    """The off flower is paler: less saturated and a touch brighter."""
    luma = .2126*rgb[0] + .7152*rgb[1] + .0722*rgb[2]
    saturation = .42 + .58*on
    brightness = 1.06 - .06*on
    return tuple(clamp((luma + (c-luma)*saturation)*brightness) for c in rgb)


def _path(cr, *segments):
    """Absolute SVG-style segments: ("M", x, y) and ("C", x1, y1, x2, y2, x, y)."""
    for kind, *values in segments:
        if kind == "M":
            cr.move_to(*values)
        else:
            cr.curve_to(*values)
    cr.close_path()


def monkeyflower(cr, on, opened):
    # Two upper lobes.
    cr.new_path()
    _path(cr, ("M", -2, -2), ("C", -6, -8, -5, -22, -13, -26), ("C", -21, -29, -30, -20, -27, -12),
          ("C", -25, -6, -12, -5, -2, 0))
    _path(cr, ("M", 2, -2), ("C", 6, -8, 5, -22, 13, -26), ("C", 21, -29, 30, -20, 27, -12),
          ("C", 25, -6, 12, -5, 2, 0))
    cr.set_source_rgb(*_tone(_rgb("ffd02a"), on))
    cr.fill()
    # Two side lobes of the lower lip.
    _path(cr, ("M", -2, 0), ("C", -12, -5, -28, -4, -29, 6), ("C", -30, 16, -20, 23, -12, 18),
          ("C", -7, 14, -4, 6, 0, 2))
    _path(cr, ("M", 2, 0), ("C", 12, -5, 28, -4, 29, 6), ("C", 30, 16, 20, 23, 12, 18),
          ("C", 7, 14, 4, 6, 0, 2))
    cr.set_source_rgb(*_tone(_rgb("ffda4d"), on))
    cr.fill()
    # The middle lobe, palest, catching the most light.
    _path(cr, ("M", 0, 0), ("C", -8, 4, -17, 14, -12, 22.5), ("C", -8, 28, -3, 24.5, 0, 25),
          ("C", 3, 24.5, 8, 28, 12, 22.5), ("C", 17, 14, 8, 4, 0, 0))
    cr.set_source_rgb(*_tone(_rgb("ffe373"), on))
    cr.fill()
    # The throat, deepening to amber.
    cr.save()
    cr.translate(0, 2)
    cr.scale(9.5/10, 1)
    cr.arc(0, 0, 10, 0, math.tau)
    cr.restore()
    throat = cairo.RadialGradient(0, 2, 0, 0, 2, 10)
    throat.add_color_stop_rgba(0, *_tone(_rgb("b65a00"), on), 1)
    throat.add_color_stop_rgba(.55, *_tone(_rgb("e08a08"), on), 1)
    throat.add_color_stop_rgba(1, *_tone(_rgb("ffc928"), on), 0)
    cr.set_source(throat)
    cr.fill()
    # Nectar guide: a few dark dots leading in.
    cr.set_source_rgb(*_tone(_rgb("b4360c"), on))
    for dx, dy, radius in ((-4.5, 16, 1.3), (4.5, 16, 1.3), (0, 19, 1.5), (-1.9, 13.6, .9), (2.2, 13.6, .9)):
        cr.new_sub_path()
        cr.arc(dx, dy, radius, 0, math.tau)
    cr.fill()
    # The stigma: two pale fans that part when open and meet when touched.
    gap = 4.4*opened
    lobe = 2.5 + .6*opened
    lip = -.2 + 1.1*opened
    cr.set_source_rgb(*_rgb("fff8dc"))
    for direction, y in ((-1, .6-gap), (1, .8+gap)):
        cr.save()
        cr.translate(0, y)
        cr.scale(1, direction)
        cr.move_to(-6.2, .2)
        cr.curve_to(-6.4, lobe*.7, -3.6, lobe*1.25, 0, lobe*1.25)
        cr.curve_to(3.6, lobe*1.25, 6.4, lobe*.7, 6.2, .2)
        cr.curve_to(3, -lip, -3, -lip, -6.2, .2)
        cr.close_path()
        cr.fill()
        cr.restore()


def toggle(label, active, settings, style=None):
    width = 78 if style else 40
    area = Gtk.DrawingArea(content_width=round(width*(W+2*PAD)/W), content_height=round(width*(H+2*PAD)/W),
                           can_target=False)
    button = Gtk.ToggleButton(child=area, active=active, valign=Gtk.Align.CENTER,
                              css_classes=["flat", "poppy-switch"], accessible_role=Gtk.AccessibleRole.SWITCH)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])
    button.motion = ToggleMotion(area, active, settings, style)
    button.connect("toggled", button.motion.toggle)
    press = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    press.connect("pressed", button.motion.touch)
    press.connect("stopped", button.motion.let_go)
    press.connect("cancel", button.motion.let_go)
    button.add_controller(press)
    return button


class SwitchRow(Adw.ActionRow):
    """A row with its name on the left and our switch on the right, with
    Adw.SwitchRow's interface (active, notify::active, get_active,
    set_active), so every switch in Settings is the one people chose."""
    __gtype_name__ = "PoppySwitchRow"

    def __init__(self, settings, title="", subtitle="", active=False, **props):
        super().__init__(title=title, subtitle=subtitle, **props)
        self._active = bool(active)
        self._quiet = False
        self.toggle = toggle(title, self._active, settings)
        self.add_suffix(self.toggle)
        self.set_activatable_widget(self.toggle)
        self.toggle.connect("notify::active", self._toggled)

    def _toggled(self, *_):
        if self._quiet or self.toggle.get_active() == self._active:
            return
        self._active = self.toggle.get_active()
        self.notify("active")

    def _get(self):
        return self._active

    def _set(self, value):
        value = bool(value)
        if value == self._active:
            return  # like Adw.SwitchRow: no change, no notify::active
        self._active = value
        self._quiet = True
        self.toggle.set_active(value)
        self._quiet = False
        self.notify("active")

    active = GObject.Property(_get, _set, type=bool, default=False,
                              flags=GObject.ParamFlags.READWRITE | GObject.ParamFlags.EXPLICIT_NOTIFY)

    def get_active(self):
        return self._active

    def set_active(self, value):
        self._set(value)

