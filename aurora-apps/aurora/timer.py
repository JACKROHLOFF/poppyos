"""Timer: a small app for setting a countdown that then lives in the notch.

The app and the notch share one timer (~/.local/state/aurora/timer.json), so
you can close the window and watch it in the notch, or change it from either
place. Control Center rings the end; if Control Center isn't running, this
window rings it while it's open.
"""

import sys

from . import ui
from .ui import Adw, Gio, GLib, Gtk
from . import core, notch

APP_ID = "dev.aurora.Timer"
PRESETS = (1, 3, 5, 10, 15, 25)


def css(t):
    sp = t["space"]
    p = t["palette"]
    return f"""
.timer-count {{ font-size: 56px; font-weight: 600; font-feature-settings: "tnum"; }}
.timer-sub {{ color: alpha(@window_fg_color, 0.6); }}
.timer-bar trough {{ min-height: 6px; border-radius: 3px; }}
.timer-bar progress {{ min-height: 6px; border-radius: 3px; background: #{p.get('poppy', 'f98219')}; }}
.timer-presets button {{ min-width: {t['control'] * 2}px; padding: {sp['xs']}px {sp['sm']}px; }}
"""


class TimerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Timer", default_width=360, default_height=320)
        self.timer = notch.Timer(core.STATE / "timer.json")
        t = core.theme()
        sp = t["space"]
        view = Adw.ToolbarView()
        view.add_top_bar(ui.header_bar())
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=sp["md"],
                       margin_top=sp["md"], margin_bottom=sp["xl"], margin_start=sp["xl"], margin_end=sp["xl"],
                       valign=Gtk.Align.CENTER, vexpand=True)
        self.count = Gtk.Label(css_classes=["timer-count"])
        self.sub = Gtk.Label(css_classes=["timer-sub"])
        self.bar = Gtk.ProgressBar(css_classes=["timer-bar"])
        body.append(self.count)
        body.append(self.sub)
        body.append(self.bar)

        # Not running: pick a length.
        self.setup = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=sp["md"])
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                           homogeneous=True, column_spacing=sp["sm"], row_spacing=sp["sm"],
                           css_classes=["timer-presets"])
        for minutes in PRESETS:
            b = Gtk.Button(label=f"{minutes} min")
            b.connect("clicked", lambda _, m=minutes: self._do(self.timer.start, m))
            grid.append(b)
        self.setup.append(grid)
        custom = Gtk.Box(spacing=sp["sm"], halign=Gtk.Align.CENTER)
        self.minutes = Gtk.SpinButton.new_with_range(1, 24 * 60, 1)
        self.minutes.set_value(20)
        start = Gtk.Button(label="Start", css_classes=["suggested-action"])
        start.connect("clicked", lambda *_: self._do(self.timer.start, int(self.minutes.get_value())))
        custom.append(self.minutes)
        custom.append(Gtk.Label(label="minutes"))
        custom.append(start)
        self.setup.append(custom)
        body.append(self.setup)

        # Running: change it.
        self.running = Gtk.Box(spacing=sp["sm"], halign=Gtk.Align.CENTER)
        add = Gtk.Button(label="+1 min")
        add.connect("clicked", lambda *_: self._do(self.timer.add, 60))
        self.pause = Gtk.Button(label="Pause", css_classes=["suggested-action"])
        self.pause.connect("clicked", lambda *_: self._do(
            self.timer.resume if self.timer.is_paused() else self.timer.pause))
        cancel = Gtk.Button(label="Cancel", css_classes=["destructive-action"])
        cancel.connect("clicked", lambda *_: self._do(self.timer.cancel))
        for b in (add, self.pause, cancel):
            self.running.append(b)
        body.append(self.running)

        view.set_content(body)
        self.set_content(view)
        self.tick = 0
        self.watch = Gio.File.new_for_path(str(self.timer.path)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.watch.connect("changed", lambda *_: self.show())
        self.connect("close-request", lambda *_: self._stop_tick() or False)
        self.show()

    def _do(self, change, *args):
        change(*args)
        self.show()

    def show(self):
        self.timer.reload()
        active = self.timer.active()
        self.setup.set_visible(not active)
        self.running.set_visible(active)
        self.bar.set_visible(active)
        if active:
            paused = self.timer.is_paused()
            self.count.set_label(self.timer.label())
            self.sub.set_label("Paused" if paused else "Showing in the notch")
            self.bar.set_fraction(1 - self.timer.fraction())
            self.pause.set_label("Resume" if paused else "Pause")
            if not self.tick and not paused:
                self.tick = GLib.timeout_add(500, self._each)
        else:
            self.count.set_label("0:00")
            self.sub.set_label("Pick a length")
            self._stop_tick()

    def _each(self):
        self.tick = 0
        self.timer.reload(include_finished=True)
        if self.timer.active() and not self.timer.is_paused() and not self.timer.left():
            self._ring()
        self.show()
        return False

    def _ring(self):
        bus = self.get_application().get_dbus_connection()
        cc = bus and bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                   "NameHasOwner", GLib.Variant("(s)", ("dev.aurora.ControlCenter",)),
                                   GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
        if not cc:  # Leave the record for Control Center to consume.
            self.timer.cancel()
            core.spawn(["notify-send", "--app-name=Timer", "--icon=alarm-symbolic", "Timer", "Time’s up."])

    def _stop_tick(self):
        if self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0


class TimerApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.win = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        ui.start_app()
        ui.install_css(css(core.theme()))

    def do_activate(self):
        if self.win is None:
            self.win = TimerWindow(self)
        self.win.present()


def main():
    sys.exit(TimerApp().run(sys.argv))
