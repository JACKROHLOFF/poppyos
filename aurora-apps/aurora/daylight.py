"""One read-only background surface per output during daylight mode."""
from datetime import datetime, timedelta
import errno
import os
import sys
import time

import cairo
import gi

from . import core
from .ui import Gdk, Gio, GLib, Gtk

gi.require_version("Graphene", "1.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Graphene, Gtk4LayerShell as Layer


def schedule(now):
    """Return an 8-bit light weight and the next *different* blend time.

    Calculate in local wall time. An absolute timer also expires across sleep.
    Between the two twilight intervals there are no intermediate callbacks.
    """
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    dawn, dusk = core.twilight(now.date())
    for (start, end), morning in ((dawn, True), (dusk, False)):
        begin = midnight + timedelta(minutes=start)
        span = (end-start)*60
        elapsed = (now-begin).total_seconds()
        if elapsed < span:
            level = max(0, int(255*elapsed/span))
            next_change = begin + timedelta(seconds=(level+1)*span/255)
            return (level if morning else 255-level), next_change
    (start, end), _dusk = core.twilight((now + timedelta(days=1)).date())
    return 0, midnight + timedelta(days=1, minutes=start, seconds=(end-start)*60/255)


class Sky(Gtk.Widget):
    def __init__(self, app):
        super().__init__(can_target=False)
        self.app = app

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        for texture in (self.app.dark, self.app.light):
            if texture is None:
                continue
            w, h = texture.get_width(), texture.get_height()
            scale = max(width/w, height/h)
            w, h = w*scale, h*scale
            rect = Graphene.Rect().init((width-w)/2, (height-h)/2, w, h)
            blend = self.app.dark is not None and texture == self.app.light
            if blend:
                snapshot.push_opacity(self.app.level/255)
            snapshot.append_texture(texture, rect)
            if blend:
                snapshot.pop()


class Daylight(Gtk.Application):
    def __init__(self, choice):
        super().__init__(application_id="dev.poppyos.Daylight", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.paths = {mode: str(core.pairs(mode)[choice]) for mode in ("light", "dark")}
        self.light = self.dark = self.level = None
        self.surfaces = {}
        self.watch = self.fd = None
        self.failed = False

    def do_activate(self):
        if self.watch is not None:
            return
        self.hold()
        self.outputs = Gdk.Display.get_default().get_monitors()
        self.connected = self.outputs.connect("items-changed", self.sync_outputs)
        self.fd = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)
        self.watch = GLib.io_add_watch(self.fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN, self.wake)
        self.update(datetime.now())
        if not self.failed:
            self.sync_outputs()

    def sync_outputs(self, *_):
        monitors = set(self.outputs)
        for monitor in self.surfaces.keys() - monitors:
            self.surfaces.pop(monitor).destroy()
        for monitor in monitors - self.surfaces.keys():
            win = Gtk.ApplicationWindow(application=self, decorated=False, focusable=False)
            Layer.init_for_window(win)
            Layer.set_namespace(win, "poppy-daylight")
            Layer.set_layer(win, Layer.Layer.BACKGROUND)
            Layer.set_monitor(win, monitor)
            Layer.set_keyboard_mode(win, Layer.KeyboardMode.NONE)
            Layer.set_exclusive_zone(win, -1)
            for edge in (Layer.Edge.LEFT, Layer.Edge.TOP, Layer.Edge.RIGHT, Layer.Edge.BOTTOM):
                Layer.set_anchor(win, edge, True)
            win.set_child(Sky(self))
            win.connect("map", lambda w: w.get_surface().set_input_region(cairo.Region()))
            self.surfaces[monitor] = win
            win.present()

    def wake(self, *_):
        try:
            os.read(self.fd, 8)
        except OSError as exc:
            if exc.errno not in (errno.ECANCELED, errno.EAGAIN):
                raise
        self.update(datetime.now())
        return True

    def update(self, now):
        level, deadline = schedule(now)
        os.timerfd_settime(self.fd, flags=os.TFD_TIMER_ABSTIME | os.TFD_TIMER_CANCEL_ON_SET,
                            initial=deadline.timestamp())
        if self.level == level:
            return
        try:
            for mode, needed in (("light", level > 0), ("dark", level < 255)):
                if not needed:
                    setattr(self, mode, None)
                elif getattr(self, mode) is None:
                    setattr(self, mode, Gdk.Texture.new_from_filename(self.paths[mode]))
        except GLib.Error as error:
            print(f"Cannot load paired wallpaper: {error}", file=sys.stderr)
            self.failed = True
            self.quit()
            return
        self.level = level
        for window in self.surfaces.values():
            window.get_child().queue_draw()

    def do_shutdown(self):
        if self.watch is not None:
            self.outputs.disconnect(self.connected)
            GLib.source_remove(self.watch)
            os.close(self.fd)
        Gtk.Application.do_shutdown(self)


def main():
    settings = core.load()
    if core.daylight_blend(settings) and Layer.is_supported():
        app = Daylight(settings["appearance"]["wallpaper"])
        result = app.run(sys.argv)
        if not app.failed:
            return result
    os.execvp("hyprpaper", ["hyprpaper", "--config", str(core.STATE / "hyprpaper.conf")])
