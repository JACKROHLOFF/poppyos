"""The two hinged panels under a Settings summary."""
import math

from .listmotion import Graphene
from .motion import Spring, Transition, clamp
from .ui import Adw, Gtk


class Hinges(Transition):
    def __init__(self, fold):
        super().__init__(fold, self.settle)
        self.upper, self.lower = Spring(), Spring()
        fold.connect("unmap", self.settle)

    def step(self, dt):
        a = self.upper.step(dt, self.target, .42 if self.target else .40, .94)
        b = self.lower.step(dt, self.target, .56 if self.target else .30,
                            1-.26*self.amount if self.target else 1)
        return a or b

    def settle(self, *_):
        self.upper, self.lower = Spring(self.target), Spring(self.target)
        self.widget.set_visible(bool(self.target))
        self.widget.set_can_target(bool(self.target))


class Fold(Gtk.Box):
    def __init__(self, settings, title):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.settings = settings
        self.top, self.bottom = Adw.PreferencesGroup(), Adw.PreferencesGroup()
        self.append(self.top)
        self.append(self.bottom)
        self.hinges = Hinges(self)
        self.summary = Adw.ActionRow(title=title)
        self.button = Gtk.ToggleButton(label="Change", valign=Gtk.Align.CENTER)
        self.button.connect("toggled", self.toggle)
        self.summary.add_suffix(self.button)
        self.summary.set_activatable_widget(self.button)

    def toggle(self, button):
        opened = button.get_active()
        button.set_label("Done" if opened else "Change")
        button.update_state([Gtk.AccessibleState.EXPANDED], [opened])
        self.set_visible(True)
        # Moving panels ignore clicks, but keep their colour: greyed rows
        # would read as switched off and then flick back on.
        self.set_can_target(False)
        self.hinges.play(opened, self.settings(), "fold")
        if opened:
            self.add_tick_callback(self._show_panels, iter(range(5)))

    def _show_panels(self, _, clock, retries):
        if not self.hinges.target:
            return False
        if not self.get_height():
            return next(retries, None) is not None
        scroller = self.get_ancestor(Gtk.ScrolledWindow)
        if scroller:
            ok, bounds = self.compute_bounds(scroller)
            if ok:
                adj = scroller.get_vadjustment()
                bottom = adj.get_value()+bounds.get_y()+bounds.get_height()+12
                adj.clamp_page(bottom-self.get_height(), bottom)
        return False

    def do_snapshot(self, snapshot):
        if self.hinges.tick is None:
            Gtk.Box.do_snapshot(self, snapshot)
            return
        a, b = self.hinges.upper.x, self.hinges.lower.x
        if a < .01:
            return
        angle = -math.pi/2*(1-a)
        y = self.top.get_height()*math.cos(angle)
        # Project each face about its own top edge. The lower hinge follows
        # the projected bottom edge of the upper panel. A face turned away
        # from the light is darker, not thinner (design: brightness), and the
        # lower face hangs from the upper one, so it takes that shade too.
        upper = .82+.18*clamp(a)
        for panel, pos, theta, shade in (
                (self.bottom, y, angle+math.radians(166)*(1-b), upper*(.80+.20*clamp(b))),
                (self.top, 0, angle, upper)):
            snapshot.save()
            snapshot.translate(Graphene.Point().init(0, pos))
            snapshot.scale(1, max(.001, math.cos(theta)))
            snapshot.translate(Graphene.Point().init(0, -panel.get_allocation().y))
            snapshot.push_opacity(clamp(a*7))
            snapshot.push_color_matrix(_shade(shade), _NO_OFFSET)
            self.snapshot_child(panel, snapshot)
            snapshot.pop()
            snapshot.pop()
            snapshot.restore()


_NO_OFFSET = Graphene.Vec4().init(0, 0, 0, 0)


def _shade(k):
    return Graphene.Matrix().init_from_float([k, 0, 0, 0, 0, k, 0, 0, 0, 0, k, 0, 0, 0, 0, 1])
