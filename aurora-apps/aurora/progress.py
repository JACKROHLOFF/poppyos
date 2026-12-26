"""Progress: a fiddleneck that unrolls along the line, for anything with an end.

What's still to do is wound up in the coil, so the coil shrinks as the work
goes. Open flowers sit only just behind the coil; further back there are only
small green cups. It moves only when the work moves: no shine, no pulse, and
when nothing has happened for a while the words say what it is waiting for.
"""
import math
import time

from . import core
from .motion import clamp
from .ui import GLib, Gio, Gtk, MOTION_SCALE

HEIGHT = 28
STALL_SECONDS = 12


def _rgb(hexv):
    return tuple(int(hexv[i:i + 2], 16) / 255 for i in (0, 2, 4))


def time_left(started, fraction, now=None):
    """Words for the time left, or "" until there's enough to go on."""
    elapsed = (now or time.monotonic()) - started
    if fraction <= 0.04 or elapsed < 3 or fraction >= 1:
        return ""
    left = elapsed * (1 - fraction) / fraction
    if left < 50:
        return "Less than a minute left"
    minutes = round(left / 60)
    return "About 1 minute left" if minutes <= 1 else f"About {minutes} minutes left"


def draw(cr, width, height, shown, palette, dark):
    """The plant for `shown` (0..1) of the work, in a width × height box."""
    stem = _rgb(palette.get("stem", "6a8a4a"))
    cup = _rgb(palette.get("stem", "5d7d42"))
    base = height * 0.62
    pad = height * 0.42
    reach = max(1.0, width - 2 * pad)
    head = pad + reach * clamp(shown)
    # Radius of what's still wound up: big at the start, a small curl at the end.
    coil = height * 0.36 * (0.3 + 0.7 * (1 - clamp(shown))) if shown < 1 else 0

    # The rest of the way, very faint, so the end is visible.
    edge = _rgb(palette.get("control-edge", "c8bfae"))
    cr.set_source_rgba(*edge, 0.55)
    cr.set_line_width(1)
    cr.move_to(head + coil, base + 0.5)
    cr.line_to(width - pad, base + 0.5)
    cr.stroke()

    # The stem that has unrolled.
    cr.set_source_rgb(*stem)
    cr.set_line_width(2.2)
    cr.set_line_cap(1)
    cr.move_to(pad, base)
    cr.line_to(head, base)
    cr.stroke()

    # Small hairy cups behind, flowers just behind the coil.
    step = height * 0.32
    n = int((head - pad) / step)
    for i in range(n + 1):
        x = head - i * step
        if x < pad:
            break
        if i < 4 and shown > 0.02:
            _flower(cr, x, base - height * 0.24, height * (0.17 - 0.025 * i))
        else:
            cr.set_source_rgb(*cup)
            cr.save()
            cr.translate(x, base - 1)
            cr.move_to(-1.6, 0)
            cr.curve_to(-2.2, -3.2, -0.8, -5.0, 0, -5.6)
            cr.curve_to(0.8, -5.0, 2.2, -3.2, 1.6, 0)
            cr.close_path()
            cr.fill()
            cr.restore()

    # The coil: a spiral that winds tighter as the work runs out.
    if coil > 0.6:
        cr.set_source_rgb(*stem)
        cr.set_line_width(2.2)
        turns = 1.0 + 1.4 * (1 - shown)
        cx, cy = head, base - coil
        cr.move_to(head, base)
        steps = 48
        for k in range(1, steps + 1):
            t = k / steps
            angle = -math.pi / 2 + t * turns * math.tau
            r = coil * (1 - 0.85 * t)
            cr.line_to(cx + math.cos(angle) * r, cy - math.sin(angle) * r)
        cr.stroke()
        # Buds along the coil, waiting their turn.
        cr.set_source_rgb(*_rgb("f2a01c"))
        for k in range(3):
            angle = -math.pi / 2 + (0.35 + 0.25 * k) * turns * math.tau
            r = coil * (1 - 0.85 * (0.35 + 0.25 * k))
            cr.arc(cx + math.cos(angle) * r, cy - math.sin(angle) * r, max(0.9, coil * 0.13), 0, math.tau)
            cr.fill()


def _flower(cr, x, y, r):
    """A five-lobed fiddleneck flower, warm yellow to orange, red centre."""
    if r <= 0.4:
        return
    cr.set_source_rgb(*_rgb("f7a51e"))
    for k in range(5):
        a = k * math.tau / 5 - math.pi / 2
        cr.arc(x + math.cos(a) * r * 0.55, y + math.sin(a) * r * 0.55, r * 0.55, 0, math.tau)
        cr.fill()
    cr.set_source_rgb(*_rgb("ffd24a"))
    cr.arc(x, y, r * 0.45, 0, math.tau)
    cr.fill()
    cr.set_source_rgb(*_rgb("d94300"))
    cr.arc(x, y, r * 0.18, 0, math.tau)
    cr.fill()


class Fiddleneck(Gtk.DrawingArea):
    """The drawing. It moves only when set_fraction gives it new work."""

    def __init__(self, settings):
        super().__init__(content_height=HEIGHT, hexpand=True, valign=Gtk.Align.CENTER)
        self.settings = settings
        self.target = 0.0
        self.shown = 0.0
        self.tick = None
        self.last = None
        self.set_draw_func(self._draw)
        self.connect("unmap", lambda *_: self._snap())

    def set_fraction(self, fraction):
        self.target = clamp(fraction)
        s = self.settings()
        motion = s["motion"]
        if (not motion["enabled"] or not motion["progressStrength"] or not self.get_mapped()
                or not self.get_settings().get_property("gtk-enable-animations")):
            self._snap()
            return
        if self.tick is None:
            self.last = None
            self.tick = self.add_tick_callback(self._step)

    def _snap(self):
        if self.tick is not None:
            self.remove_tick_callback(self.tick)
            self.tick = None
        self.shown = self.target
        self.queue_draw()

    def _step(self, _widget, clock):
        now = clock.get_frame_time() / 1e6
        dt = 0 if self.last is None else min(0.05, now - self.last)
        self.last = now
        motion = self.settings()["motion"]
        speed = motion["progressSpeed"] / MOTION_SCALE.get(motion["speed"], 1.0)
        # Strength is how far it trails the work: 0.2 is a short, fully damped catch-up.
        rate = speed * 4.0 / max(0.05, motion["progressStrength"] * 5)
        self.shown += (self.target - self.shown) * (1 - math.exp(-rate * dt))
        self.queue_draw()
        if abs(self.target - self.shown) < 0.002:
            self.shown = self.target
            self.tick = None
            self.queue_draw()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _draw(self, _area, cr, width, height):
        s = self.settings()
        t = core.theme(s)
        draw(cr, width, height, self.shown, t["palette"], s["appearance"]["theme"] == "dark")


class Progress(Gtk.Box):
    """The fiddleneck with its numbers in words beside it, and the step below."""

    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.settings = settings
        row = Gtk.Box(spacing=12)
        self.plant = Fiddleneck(settings)
        self.numbers = Gtk.Label(xalign=1, css_classes=["numeric"], width_chars=6)
        row.append(self.plant)
        row.append(self.numbers)
        self.append(row)
        self.step = Gtk.Label(xalign=0, ellipsize=3, css_classes=["dim-label"])
        self.append(self.step)
        self.started = time.monotonic()
        self.fraction = 0.0
        self.changed = self.started
        self.what = ""
        self.waiting = None
        self.stall = GLib.timeout_add_seconds(2, self._check_stall)
        self.connect("destroy", lambda *_: self.stop())
        self.update(0.0, "")

    def update(self, fraction, step=None, waiting=None):
        """waiting: what it's stuck on, if the caller knows ("the disk")."""
        fraction = clamp(fraction)
        if fraction != self.fraction or (step is not None and step != self.what):
            self.changed = time.monotonic()
        self.fraction = fraction
        if step is not None:
            self.what = step
        self.waiting = waiting
        self.plant.set_fraction(fraction)
        self.numbers.set_label(f"{round(fraction * 100)}%")
        if waiting:
            self.step.set_label(f"Waiting for {waiting}…")
        else:
            left = time_left(self.started, fraction)
            self.step.set_label(" · ".join(x for x in (self.what, left) if x))
        self.plant.update_property([Gtk.AccessibleProperty.LABEL],
                                   [f"{round(fraction * 100)}% done. {self.what}"])

    def _check_stall(self):
        if (0 < self.fraction < 1 and not self.waiting and self.what
                and time.monotonic() - self.changed > STALL_SECONDS):
            # The time left would be a guess now, so say only what's true.
            self.step.set_label(f"{self.what}. Nothing has moved for a while.")
        return GLib.SOURCE_CONTINUE

    def stop(self):
        if self.stall:
            GLib.source_remove(self.stall)
            self.stall = 0


class Log(Gtk.Expander):
    """What the work said, folded away until someone wants it."""

    def __init__(self):
        super().__init__(label="Show Log")
        self.view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6,
                                 left_margin=8, right_margin=8)
        self.scroller = Gtk.ScrolledWindow(child=self.view, min_content_height=140, max_content_height=240,
                                           propagate_natural_height=True)
        self.set_child(self.scroller)
        self.connect("notify::expanded", lambda e, _p: e.set_label("Hide Log" if e.get_expanded() else "Show Log"))
        self.at = (None, 0)

    def add(self, text):
        # Stay at the end while the reader is there; leave them be once they scroll up.
        bar = self.scroller.get_vadjustment()
        at_end = bar.get_value() + bar.get_page_size() >= bar.get_upper() - 24
        buffer = self.view.get_buffer()
        buffer.insert(buffer.get_end_iter(), text)
        if at_end:
            GLib.idle_add(lambda: (bar.set_value(bar.get_upper()), False)[1])

    def follow(self, path):
        """Show what a log file has gained since last time."""
        try:
            info = path.stat()
            known, size = self.at
            if known != info.st_ino or info.st_size < size:
                self.view.get_buffer().set_text("")
                size = 0
            if info.st_size > size:
                with open(path, "rb") as file:
                    file.seek(max(size, info.st_size - 400_000))
                    data = file.read()
                self.add(data.decode("utf-8", "replace"))
                size = info.st_size
            self.at = (info.st_ino, size)
        except OSError:
            pass


class Watched(Gtk.Box):
    """The plant with a log under it, for work that runs somewhere else."""

    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.progress = Progress(settings)
        self.log = Log()
        self.append(self.progress)
        self.append(self.log)
        self.update = self.progress.update
        self.line = lambda text: self.log.add(text + "\n")
        self.follow = self.log.follow
        self.stop = self.progress.stop

    def since(self, stamp):
        """The work began at this time of day, maybe before this window opened."""
        if stamp:
            self.progress.started = time.monotonic() - max(0, time.time() - stamp)


class Task(Gtk.Box):
    """Runs one command, shows its progress, and keeps its log folded away.

    Lines like `PROGRESS 2 5 Updating Firefox` move the plant; every line
    goes into the log. on_done(ok, stdout) runs once it finishes.
    """

    def __init__(self, settings, argv, on_done, env=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.progress = Progress(settings)
        self.append(self.progress)
        self.log = Log()
        self.append(self.log)
        self.on_done = on_done
        self.out = []
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        for key, value in (env or {}).items():
            launcher.setenv(key, value, True)
        try:
            self.proc = launcher.spawnv(argv)
        except GLib.Error as error:
            self._line(str(error.message))
            GLib.idle_add(lambda: (self.on_done(False, ""), False)[1])
            return
        self.pending = 2
        self._read(Gio.DataInputStream.new(self.proc.get_stdout_pipe()), True)
        self._read(Gio.DataInputStream.new(self.proc.get_stderr_pipe()), False)

    def _read(self, stream, is_stdout):
        def got(source, result):
            try:
                line, _length = source.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if line is None:
                self.pending -= 1
                if not self.pending:
                    self.proc.wait_async(None, self._finished)
                return
            if is_stdout:
                self.out.append(line)
            if not self._progress(line):
                self._line(line)
            source.read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, got)

    def _progress(self, line):
        parts = line.split(" ", 3)
        if len(parts) >= 3 and parts[0] == "PROGRESS" and parts[1].isdigit() and parts[2].isdigit():
            done, total = int(parts[1]), max(1, int(parts[2]))
            step = parts[3] if len(parts) > 3 else ""
            self.progress.update(done / total, step)
            self._line(step) if step else None
            return True
        return False

    def _line(self, text):
        self.log.add(text + "\n")

    def _finished(self, proc, result):
        try:
            proc.wait_finish(result)
        except GLib.Error:
            pass
        ok = proc.get_successful()
        if ok:
            self.progress.update(1.0, "Finished.")
        self.progress.stop()
        self.on_done(ok, "\n".join(self.out))


def run_dialog(parent, settings, title, argv, env, on_done):
    """A small sheet over `parent` running one Task. Hosts give plugins this as run_task."""
    from .ui import Adw
    dialog = Adw.Dialog(title=title, content_width=460)
    view = Adw.ToolbarView()
    view.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=8, margin_bottom=20,
                  margin_start=20, margin_end=20)
    view.set_content(box)
    dialog.set_child(view)
    box.append(Task(settings, argv, on_done, env=env))
    dialog.present(parent)
    return dialog
