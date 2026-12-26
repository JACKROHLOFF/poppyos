"""Try workspace and window motion without switching desktops or enabling a plugin."""
import math
from functools import lru_cache

import cairo
import gi

from . import core
from .motion import Spring, Transition, clamp
from .ui import Gdk, GLib, Gtk

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf


@lru_cache(maxsize=6)
def picture(name, mode):
    path = core.pairs(mode).get(name)
    if path:
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 960, 500, True)
        except GLib.Error:
            pass
    return None


def backdrop(cr, name, mode, w, h, opacity=1):
    cr.save()
    image = picture(name, mode)
    if image:
        iw, ih = image.get_width(), image.get_height()
        scale = max(w/iw, h/ih)
        cr.translate((w-iw*scale)/2, (h-ih*scale)/2)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_pixbuf(cr, image, 0, 0)
        cr.get_source().set_extend(cairo.EXTEND_PAD)
    else:
        cr.set_source_rgb(*((.64, .50, .82) if name == "lupine" else (.96, .61, .21)))
    cr.paint_with_alpha(opacity)
    cr.restore()


def ease(t):
    t = clamp(t)
    return t*t*(3-2*t)


class Preview(Transition):
    def __init__(self, settings, title):
        self.settings = settings
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_bottom=8)
        area = Gtk.DrawingArea(content_height=190, hexpand=True, cursor=Gdk.Cursor.new_from_name("pointer"))
        self.box.append(area)
        self.button = Gtk.Button(label=title, halign=Gtk.Align.CENTER)
        self.button.connect("clicked", self.try_it)
        self.box.append(self.button)
        area.set_draw_func(self.draw)
        super().__init__(area, self.settle)
        area.connect("unmap", lambda *_: self.settle())


class Ring(Preview):
    def __init__(self, settings):
        self.current = 0
        self.position = Spring()
        self.fade = False
        self.amount = 1
        self.cy = .5
        self.direction = 1
        super().__init__(settings, "Switch desktops")
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.begin)
        drag.connect("drag-update", self.move)
        drag.connect("drag-end", self.release)
        self.widget.add_controller(drag)
        self.widget.set_tooltip_text("Drag sideways or click to try the ring.")

    def prepare(self):
        self.stop()
        self.settle()
        motion = self.settings()["motion"]
        self.fade = (not motion["enabled"] or not motion["ringStrength"]
                     or not self.widget.get_settings().get_property("gtk-enable-animations"))
        self.amount = motion["ringStrength"]*{"quiet": .4, "gentle": .7, "lively": 1}[motion["intensity"]]

    def begin(self, _, x, y):
        self.prepare()
        self.cy = min(.72, max(.28, y/self.widget.get_height()))
        self.latest = GLib.get_monotonic_time()
        self.drag_x = self.velocity = 0

    def move(self, _, dx, dy):
        if abs(dx) < 3 and not self.drag_x:
            return
        now = GLib.get_monotonic_time()
        speed = (dx-self.drag_x)*1e6/max(4000, now-self.latest)
        self.velocity = (self.velocity+speed)*.5
        self.latest, self.drag_x = now, dx
        self.direction = 1 if dx < 0 else -1
        p = abs(dx)/(.62*self.widget.get_width())
        self.position.x = clamp(.9+(p-.9)*.3 if p > .9 else p)
        self.widget.queue_draw()

    def release(self, _, dx, dy):
        if not self.drag_x:
            self.try_it()
            return
        v = -self.velocity*self.direction/(.62*self.widget.get_width())
        if GLib.get_monotonic_time()-self.latest > 100000:
            v = 0
        self.response = .62*.6
        self.position.v = min(6, max(-6, v))
        self.travel(self.position.x+v*.16 > .34)

    def try_it(self, *_):
        self.prepare()
        self.direction = 1 if not self.current else -1
        self.response = .50
        self.travel(True)

    def travel(self, complete):
        if self.fade:
            self.target = int(complete)
            self.last = None
            self.speed = 1
            self.tick = self.widget.add_tick_callback(self._advance)
        else:
            self.play(complete, self.settings(), "ring")

    def step(self, dt):
        if self.fade:
            self.position.x = clamp(self.position.x+(1 if self.target else -1)*dt/.15)
            return self.position.x != self.target
        moving = self.position.step(dt, self.target, self.response)
        if (self.target and self.position.x >= 1) or (not self.target and self.position.x <= 0):
            return False
        return moving

    def settle(self):
        if self.target:
            self.current = 1-self.current
        self.target = 0
        self.position = Spring()
        self.widget.queue_draw()

    def draw(self, _, cr, w, h):
        mode = self.settings()["appearance"]["theme"]
        images = ("poppy", "lupine")
        backdrop(cr, images[self.current], mode, w, h)
        p = clamp(self.position.x)
        if not p:
            return
        if self.fade:
            backdrop(cr, images[1-self.current], mode, w, h, p)
            return
        power = 2+1.2*ease(p)
        ky = 1.04+.58*ease(p*1.2)
        ox = w*(1.09 if self.direction > 0 else -.09)
        r = .045*w+(1.085*w+46)*p
        for i in range(201):
            angle = math.tau*i/200
            x, y = math.cos(angle), math.sin(angle)
            cr.line_to(ox+r*math.copysign(abs(x)**(2/power), x),
                       self.cy*h+r/ky*math.copysign(abs(y)**(2/power), y))
        cr.close_path()
        cr.save()
        cr.clip_preserve()
        backdrop(cr, images[1-self.current], mode, w, h)
        cr.restore()
        fade = min(1, 7*p)*clamp((1.02-p)/.34)**.8
        for width, opacity in ((10, .09), (4, .18), (1.5, .55)):
            cr.set_source_rgba(1, .96, .82, clamp(opacity*self.amount*fade))
            cr.set_line_width(width)
            cr.stroke_preserve()


def lerp(a, b, p):
    return a+(b-a)*p


def _pose(opening, t, amount):
    # Work in a 400 by 230 stage. The Files icon is centered at (155, 207).
    if opening:
        g = clamp(t/.80)**1.12
        up = ease((t-.20)/.62)
        length = lerp(27, 158.4, ease(g)*.62+.38*g)
        foot = (lerp(155, 200, up), lerp(210.6, 164, up))
        roll = 6.4*(1-ease((t-.10)/.66))*min(1.12, .62+.28*amount)
        return (length, *foot, math.sin(t*5.4)*.10*(1-clamp(t/.7)), .30*(1-clamp(t/.8)),
                roll, clamp((t-.44)/.56), 1-ease((t-.50)/.34), clamp(t*16))
    wrap = clamp(t*.528/.268)
    f = clamp((t*.528-.165)/.363)
    g = (1-wrap)**1.02
    phase = f*8.4
    length = lerp(58.5, 158.4, ease(g)*.6+g*.4)*(1-.44*ease((f-.66)/.34))
    cx = lerp(200, 155, ease(f))+math.sin(phase)*(1-f)*44*min(1.25, .6+.36*amount)
    cy = lerp(92, 205, f*f*.6+f*.4)-abs(math.sin(phase))*(1-f)*9
    lean = (math.cos(phase)*(1-f)*.62+.10)*ease(wrap)
    pitch = math.sin(phase+.6)*(1-f*.7)*.75*ease(wrap)
    roll = 1.75*ease(wrap*1.15)+math.sin(wrap*3.14)*1.5*min(1.2, .4+amount*.4)
    return (length, cx-math.sin(lean)*length*.5, lerp(164, cy+math.cos(lean)*length*.5, ease(wrap)),
            lean, pitch, roll, clamp((.66-wrap)/.66), ease((wrap-.10)/.46), clamp((1-t)*14))


def _sheet(cr, pose, opening):
    """Project the ZIP's rolled edges, pitched cup and wavy lip into a clip."""
    cr.new_path()
    length, bx, by, lean, pitch, roll, rect = pose[:7]
    power = 1+(.8 if opening else .25)*clamp(1-roll/6.2)
    x = z = 0
    arc = [(x, z)]
    for i in range(20):
        phase = roll*.5*(1-(1-(i+.5)/20)**power)
        x += math.cos(phase)/20
        z += math.sin(phase)/20
        arc.append((x, z))

    def vertex(i, t):
        s = i/20
        half = length*(.055+.545*t**.82*(1-.10*clamp((t-.72)/.28)**2.2))
        lip = 1-.175*abs(s)**2.7+.014*math.sin(s*7.5+.6)+.008*math.sin(s*17)
        x, z = arc[abs(i)]
        taper = half*(1-.20*clamp(roll/6)*t)
        x = math.copysign(x*taper, s)
        z = (z+(.10*s*clamp(roll/4) if i > 0 else 0))*taper
        z -= length*(.16*(t*t-.35*t)+.12*t**5*(1-clamp(roll/5)))
        y = -t*lip*length*math.cos(pitch)-z*math.sin(pitch)
        q = ease(rect*1.44-.34*(1-abs(s)**1.5)*(1-.6*t)-.10*(1-t))
        cr.line_to(lerp(bx+x*math.cos(lean)-y*math.sin(lean), 200+128*s, q),
                   lerp(by+x*math.sin(lean)+y*math.cos(lean), 164-144*t, q))

    for i in range(-20, 21):
        vertex(i, 1)
    for j in range(19, 0, -1):
        vertex(20, j/20)
    for i in range(20, -21, -1):
        vertex(i, 0)
    for j in range(1, 20):
        vertex(-20, j/20)
    cr.close_path()


@lru_cache(maxsize=4)
def _icon(name):
    path = core.DESIGN / "Icons" / (name+".svg")
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 72, 72, True)
    except GLib.Error:
        return None


def _round(cr, x, y, width, height, radius=8):
    cr.new_path()
    for i, (cx, cy) in enumerate(((x+width-radius, y+radius), (x+width-radius, y+height-radius),
                                  (x+radius, y+height-radius), (x+radius, y+radius))):
        cr.arc(cx, cy, radius, (i-1)*math.pi/2, i*math.pi/2)
    cr.close_path()


def _files(cr, dark):
    cr.set_source_rgb(*((.16, .14, .12) if dark else (1, .99, .97)))
    cr.paint()
    cr.set_source_rgba(.65, .55, .45, .16)
    cr.rectangle(72, 20, 64, 144)
    cr.fill()
    for i, rgb in enumerate(((.96, .37, .1), (.99, .72, .13), (.55, .41, .85))):
        cr.set_source_rgb(*rgb)
        cr.arc(84+i*10, 31, 3, 0, math.tau)
        cr.fill()
    cr.set_source_rgb(*((1, .98, .94) if dark else (.21, .16, .12)))
    cr.set_font_size(11)
    cr.move_to(149, 37)
    cr.show_text("Files")
    cr.set_font_size(8)
    for i, label in enumerate(("Home", "Desktop", "Pictures", "Music")):
        cr.move_to(82, 61+i*19)
        cr.show_text(label)
    for i, name in enumerate(("Desktop", "Pictures", "Music", "Projects", "Notes", "Movies")):
        x, y = 154+i%3*61, 55+i//3*53
        cr.set_source_rgb(.41, .55, .81)
        _round(cr, x, y, 33, 24, 4)
        cr.fill()
        cr.set_source_rgb(.57, .70, .95)
        _round(cr, x, y+4, 33, 20, 4)
        cr.fill()
        cr.set_source_rgb(*((1, .98, .94) if dark else (.21, .16, .12)))
        cr.move_to(x, y+35)
        cr.show_text(name)


class Petal(Preview):
    def __init__(self, settings):
        self.t = 1
        self.amount = 1.8
        self.offset = None
        self.dip = Spring()
        super().__init__(settings, "Open window")
        click = Gtk.GestureClick()
        click.connect("released", self.try_it)
        self.widget.add_controller(click)

    def pose(self):
        pose = _pose(self.target, self.t, self.amount)
        if self.offset:
            k = math.exp(-self.elapsed*18)*clamp(1-self.elapsed/.22)
            pose = tuple(x+k*delta for x, delta in zip(pose, self.offset))
        return pose

    def try_it(self, *_):
        opening = not self.target
        motion = self.settings()["motion"]
        self.button.set_label("Put away" if opening else "Open window")
        if not motion["petalStrength"]:
            self.stop()
            self.target = int(opening)
            self.settle()
            return
        current = self.pose() if self.t < 1 else None
        self.elapsed, self.t = 0, 0
        self.offset = None
        if current:
            # Resume on the closest part of the opposite trajectory. Remove
            # the small mismatch continuously over 220 ms.
            def distance(t):
                pose = _pose(opening, t, self.amount)
                return (abs(pose[0]-current[0])/144 + .6*abs(pose[6]-current[6])
                        + math.hypot(pose[1]-current[1], pose[2]-current[2])/400)
            self.t = min((i/40 for i in range(41)), key=distance)
            nearest = _pose(opening, self.t, self.amount)
            self.offset = [a-b for a, b in zip(current, nearest)]
        if opening and self.t < .12:
            self.dip.v += 5
        self.play(opening, self.settings(), "petal")

    def step(self, dt):
        self.elapsed += dt
        before = self.t
        self.t = min(1, self.t+dt/(.51 if self.target else .528))
        if not self.target and before <= .97 < self.t:
            self.dip.v += 8
        if self.elapsed >= .22:
            self.offset = None
        bouncing = self.dip.step(dt, 0, .28, .42)
        return self.t < 1 or self.offset is not None or bouncing

    def settle(self):
        self.t = 1
        self.offset = None
        self.dip = Spring()
        self.widget.queue_draw()

    def draw(self, _, cr, w, h):
        theme = self.settings()["appearance"]["theme"]
        backdrop(cr, "poppy", theme, w, h)
        scale = min(w/400, h/230)
        cr.translate((w-400*scale)/2, (h-230*scale)/2)
        cr.scale(scale, scale)
        if self.t < 1 or self.target or self.offset:
            pose = self.pose()
            cr.save()
            if pose[6] >= .999:
                _round(cr, 72, 20, 256, 144)
            else:
                _sheet(cr, pose, self.target)
            cr.clip()
            cr.push_group()
            _files(cr, theme == "dark")
            grad = cairo.LinearGradient(pose[1]-pose[0]*.5, 0, pose[1]+pose[0]*.5, 0)
            for pos, rgb in ((0, (.91, .27, .08)), (.36, (1, .72, .20)), (.6, (.97, .36, .06)),
                             (.8, (1, .63, .15)), (1, (.86, .22, .04))):
                grad.add_color_stop_rgb(pos, *rgb)
            cr.set_source(grad)
            cr.paint_with_alpha(clamp(pose[7]))
            cr.pop_group_to_source()
            cr.paint_with_alpha(clamp(pose[8]))
            cr.restore()
        cr.set_source_rgba(1, .98, .94, .72)
        _round(cr, 117, 184, 166, 44, 13)
        cr.fill()
        for i, name in enumerate(("files", "notes", "photos", "music")):
            icon = _icon(name)
            if icon:
                cr.save()
                cr.translate(155+i*31, 206+(7*self.dip.x if not i else 0))
                cr.scale(29/icon.get_width(), 29/icon.get_height())
                Gdk.cairo_set_source_pixbuf(cr, icon, -icon.get_width()/2, -icon.get_height()/2)
                cr.paint()
                cr.restore()


def panel(settings, part):
    """Use the real panel animators without publishing a notification or playing audio."""
    from . import notch, notifications, popup

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_bottom=8)
    button = Gtk.Button(halign=Gtk.Align.CENTER)
    if part == "notch":
        card = Gtk.Box(spacing=14, width_request=300, height_request=84, halign=Gtk.Align.CENTER)
        title = Gtk.Label(hexpand=True)
        title.set_markup('<span foreground="white" weight="bold">Morning light</span>')
        card.append(title)
        for name in ("previous", "play", "next"):
            card.append(notch.transport_icon(name))
        stage = popup.Stage(card)
        stage.set_size_request(-1, 118)
        stage.notch = notch.Pour(stage, lambda: None)
        box.append(stage)

        def toggle(_):
            stage.notch.show(not stage.notch.target, settings())
            button.set_label("Close notch" if stage.notch.target else "Open notch")

        button.set_label("Open notch")
    else:
        slip = notifications.Slip(lambda: None)
        slip.set_halign(Gtk.Align.CENTER)
        slip.set_size_request(-1, 118)
        slip.paper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=3,
                             css_classes=["card"], margin_start=6, margin_end=12)
        slip.paper.append(Gtk.Label(label="Calendar", xalign=0, css_classes=["dim-label"],
                                    margin_top=12, margin_start=14))
        slip.paper.append(Gtk.Label(label="Garden walk in 10 minutes", xalign=0,
                                    margin_start=14, margin_end=14, margin_bottom=12))
        slip.append(slip.paper)
        slip.arrival.length = Spring(1)
        slip.mark.set_visible(settings()["appearance"]["flowers"])
        box.append(slip)

        def toggle(_):
            slip.mark.set_visible(settings()["appearance"]["flowers"])
            slip.arrive(settings())

        button.set_label("Try a banner")
    button.connect("clicked", toggle)
    box.append(button)
    return box


def showcase(app):
    """An isolated motion viewer. Its controls only edit an in-memory copy."""
    from . import ink, shortwait, slider, ui
    from .ui import Adw

    state = core.load()
    ui.install_css("stackswitcher button:checked { background: @accent; color: @accentText; }")
    motion = state["motion"]
    window = Adw.ApplicationWindow(application=app, title="Motion Preview", default_width=680)
    toolbar = Adw.ToolbarView()
    window.set_content(ink.wrap(toolbar, lambda: state))
    header = Adw.HeaderBar()
    toolbar.add_top_bar(header)
    tabs = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150)
    header.set_title_widget(Gtk.StackSwitcher(stack=tabs))
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=16, margin_start=24, margin_end=24, margin_bottom=22)
    toolbar.set_content(content)

    def settings():
        return state

    tabs.add_titled(Petal(settings).box, "petal", "Windows")
    tabs.add_titled(Ring(settings).box, "ring", "Desktops")
    tabs.add_titled(panel(settings, "notch"), "notch", "Notch")
    tabs.add_titled(panel(settings, "message"), "message", "Banners")
    waits = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    for label, name in shortwait.STYLES:
        mark = shortwait.Mark(settings, name)
        button = Gtk.Button()
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=8, margin_bottom=8)
        column.append(mark)
        column.append(Gtk.Label(label=label, width_chars=10))
        button.set_child(column)
        button.connect("clicked", mark.play)
        waits.append(button)
    tabs.add_titled(waits, "wait", "Short waits")
    content.append(tabs)
    dials = {}

    def edit(scale, field, label):
        value = round(scale.get_value(), 2)
        motion[tabs.get_visible_child_name()+field] = value
        label.set_label(f"{value:.2f}")

    for field in ("Speed", "Strength"):
        row = Gtk.Box(spacing=10)
        row.append(Gtk.Label(label=field, xalign=0, width_chars=10))
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, .1 if field == "Speed" else 0, 2, .05)
        scale.set_draw_value(False)
        label = Gtk.Label(width_chars=5, xalign=1, css_classes=["numeric"])
        row.append(slider.dress(scale, field, settings))
        row.append(label)
        dials[field] = scale, label
        scale.connect("value-changed", edit, field, label)
        content.append(row)

    def sync(*_):
        for field, (scale, label) in dials.items():
            value = motion[tabs.get_visible_child_name()+field]
            scale.set_value(value)
            label.set_label(f"{value:.2f}")

    tabs.connect("notify::visible-child-name", sync)
    sync()
    content.append(Gtk.Label(label="Changes here last only until you close this preview.", css_classes=["dim-label"]))
    window.present()
