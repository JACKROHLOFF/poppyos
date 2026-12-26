"""The media panel grows from the top edge with a single settling sag."""
import math

import cairo
from gi.repository import Graphene

from .motion import Spring, Transition, clamp


class Pour(Transition):
    def __init__(self, stage, done):
        super().__init__(stage, done)
        self.width, self.depth, self.opacity = Spring(), Spring(), Spring()
        self.belly = [0.0] * 120
        self.amount = 0.0

    def show(self, opening, settings):
        if opening and self.depth.x == 0:
            self.belly = [20 * math.exp(-((i/119 - 0.5) / 0.26)**2) for i in range(120)]
        self.play(opening, settings, "notch")

    def step(self, dt):
        wide = self.width.step(dt, self.target, 0.36 if self.target else 0.40)
        deep = self.depth.step(dt, self.target, 0.50 if self.target else 0.30)
        fading = self.opacity.step(dt, self.target, 0.30 if self.target else 0.12)
        # Diffusion with reflecting ends. A long frame after suspend can skip
        # the entire tail once even the maximum possible bump is imperceptible.
        if dt >= 2 or not self.target and not deep or not self.amount:
            self.belly = [0.0] * 120
        elif max(self.belly):
            steps = max(1, math.ceil(dt / 0.004))
            q = dt / steps
            for _ in range(steps):
                b = self.belly
                self.belly = [v + q * (95*(left+right-2*v) - 3.4*v)
                              for left, v, right in zip(b[:1]+b, b, b[1:]+b[-1:])]
            if max(self.belly) * self.amount < 0.05:
                self.belly = [0.0] * 120
        return wide or deep or fading or any(self.belly)

    def snapshot(self, snapshot):
        x, _, full_width, full_height = self.widget.rect
        if not full_width or not full_height:
            return
        w = full_width - (full_width - min(full_width, 170)) * (1-self.width.x)
        h = 28 + (full_height-28) * self.depth.x
        left = x + (full_width-w)/2
        g = clamp((h-28)/60)
        r = min(9 + 21*clamp(g*3), h/2, w/2)
        bow = 7*clamp((full_height-h)/90) if self.target else 0
        cr = snapshot.append_cairo(Graphene.Rect().init(left, 0, w, h + 42))
        cr.translate(left, 0)
        cr.move_to(0, 0)
        cr.curve_to(0, h*.35, bow, h*.45, bow, h-r)
        cr.curve_to(bow, h-r*.36, bow+r*.36, h, bow+r, h)
        for i, bump in enumerate(self.belly):
            u = i / 119
            if r + bow < u*w < w-r-bow:
                cr.line_to(u*w, h + bump*self.amount*clamp((h-28)/30)*math.sin(math.pi*u)**1.4)
        cr.line_to(w-bow-r, h)
        cr.curve_to(w-bow-r*.36, h, w-bow, h-r*.36, w-bow, h-r)
        cr.curve_to(w-bow, h*.45, w, h*.35, w, 0)
        cr.close_path()
        cr.set_source_rgb(0, 0, 0)
        cr.fill_preserve()
        glow = cairo.LinearGradient(0, h-30, 0, h+8)
        glow.add_color_stop_rgba(0, .59, .38, .24, 0)
        glow.add_color_stop_rgba(1, .67, .42, .26, .24*g)
        cr.set_source(glow)
        cr.fill()
        del cr
        alpha = clamp((self.opacity.x-.25)/.75) * clamp((h-46)/min(46, max(1, full_height-46)))
        if alpha > 0:
            snapshot.push_clip(Graphene.Rect().init(left+3, 0, max(0, w-6), h))
            snapshot.push_opacity(alpha)
            self.widget.snapshot_child(self.widget.card, snapshot)
            snapshot.pop()
            snapshot.pop()


def transport_icon(action):
    """Small monochrome controls that also work without a desktop icon pack."""
    from gi.repository import Gtk

    def draw(_, cr, width, height):
        cr.translate(width/2, height/2)
        cr.set_source_rgb(1, 1, 1)
        if action == "pause":
            cr.rectangle(-5, -6, 3.5, 12)
            cr.rectangle(1.5, -6, 3.5, 12)
        else:
            if action == "previous":
                cr.scale(-1, 1)
            if action == "play":
                cr.move_to(-4, -6)
                cr.line_to(6, 0)
                cr.line_to(-4, 6)
            else:
                for x in (-8, -1):
                    cr.move_to(x, -6)
                    cr.line_to(x+8, 0)
                    cr.line_to(x, 6)
                    cr.close_path()
                cr.rectangle(6, -6, 2, 12)
        cr.fill()

    icon = Gtk.DrawingArea(content_width=18, content_height=16, can_target=False)
    icon.set_draw_func(draw)
    return icon


# -- Timer ------------------------------------------------------------------------------

TIMER_MINUTES = (1, 5, 10, 25)


class Timer:
    """One kitchen timer, kept in ~/.local/state/aurora/timer.json so the
    Timer app, the notch and Control Center restarting all see the same one.

    The file holds {"end": epoch seconds, "total": seconds} while it runs, or
    {"paused": seconds left, "total": seconds} while paused. No ticking unless
    someone is looking: the caller schedules one wake-up for the end, and a
    1 s tick only while a countdown is on screen."""

    def __init__(self, path, clock=None):
        import time
        self.path = path
        self.clock = clock or time.time
        self.reload()

    def reload(self, *, include_finished=False):
        """Read the file again (another process may have changed it)."""
        import json
        self.end = self.paused = None
        self.total = 0.0
        try:
            data = json.loads(self.path.read_text())
            if data.get("paused") is not None:
                self.paused = max(0.0, float(data["paused"]))
            elif data.get("end") is not None:
                end = float(data["end"])
                if end > self.clock() or include_finished:
                    self.end = end
            remaining = self.paused if self.paused is not None else (
                self.end - self.clock() if self.end is not None else 0.0)
            self.total = max(float(data.get("total") or 0), remaining)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.end = self.paused = None
            self.total = 0.0

    def _save(self):
        import json
        import os
        try:
            if not self.active():
                self.path.unlink(missing_ok=True)
                return
            data = {"total": round(self.total, 3)}
            if self.paused is not None:
                data["paused"] = round(self.paused, 3)
            else:
                data["end"] = self.end
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Write then rename, so a reader never sees half a file.
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(data) + "\n")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def start(self, minutes):
        self.start_seconds(minutes * 60)

    def start_seconds(self, seconds):
        self.end = self.clock() + seconds
        self.paused = None
        self.total = float(seconds)
        self._save()

    def pause(self):
        if self.end is not None:
            self.paused = max(0.0, self.end - self.clock())
            self.end = None
            self._save()

    def resume(self):
        if self.paused is not None:
            self.end = self.clock() + self.paused
            self.paused = None
            self._save()

    def add(self, seconds=60):
        """+1 min, as in the design. Starts a timer when none runs."""
        if self.end is not None:
            self.end += seconds
        elif self.paused is not None:
            self.paused += seconds
        else:
            self.start_seconds(seconds)
            return
        self.total += seconds
        self._save()

    def cancel(self):
        self.end = self.paused = None
        self.total = 0.0
        self._save()

    def active(self):
        return self.end is not None or self.paused is not None

    def is_paused(self):
        return self.paused is not None

    def left(self):
        """Whole seconds left, 0 when done, None when no timer runs."""
        if self.paused is not None:
            return math.ceil(self.paused)
        if self.end is None:
            return None
        return max(0, math.ceil(self.end - self.clock()))

    def fraction(self):
        """How much of the time is left, 1 at the start and 0 at the end."""
        if not self.active() or self.total <= 0:
            return 0.0
        left = self.paused if self.paused is not None else max(0.0, self.end - self.clock())
        return clamp(left / self.total)

    def label(self):
        return clock_label(self.left())


def clock_label(left):
    if left is None:
        return ""
    minutes, seconds = divmod(int(left), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


# -- Flow: the notch's shape, from closed to a live activity to open ----------------------

def wing_width(required, timer=False, meter=False):
    """Symmetric space outside the camera, in logical pixels."""
    baseline = 84 if meter else 62 if timer else 66
    return max(baseline, math.ceil(required / 2) * 2 + 20)


class Flow:
    """The notch as something thick that pours (design: Notch).

    One shape moves between three sizes: closed (the camera housing), a
    live activity (the housing with a short wing either side, at the bar's
    height) and open (a panel the size of what it shows). Width leads and
    depth follows; both are fully damped, so it never bounces. When it opens
    downwards its lower edge sags once in the middle and levels out, and a
    press inside it sends a smaller sag out from that spot.

    Sizes are in the bar's logical pixels. `outline()` gives the path with x
    measured from the shape's centre, so the caller places it.
    """
    NX = 120

    def __init__(self, closed_w, closed_h):
        self.closed = (closed_w, closed_h)
        self.w, self.h, self.opacity = Spring(closed_w), Spring(closed_h), Spring()
        self.target = (closed_w, closed_h, 0.0)
        self.responses = (0.22, 0.28, 0.15)
        self.belly = [0.0] * self.NX
        self.amount = 1.0

    def aim(self, w, h, shown=None, amount=None):
        """Head for a new size. shown: whether its words should appear."""
        if amount is not None:
            self.amount = amount
        _, nh = self.closed
        _, th, _ = self.target
        if h > nh + 20 and th <= nh + 20:
            self.pour(0.5, 11, 0.26)  # opening downwards: one sag in the middle
        shown = (w, h) != self.closed if shown is None else shown
        growing = w * h >= self.w.x * self.h.x
        # Retarget the existing springs, keeping their velocities. A key
        # repeat or second tick should not restart the entrance.
        if (w, h, float(shown)) == self.target:
            return
        self.responses = (0.22, 0.28, 0.15) if growing else (0.16, 0.19, 0.10)
        self.target = (w, h, 1.0 if shown else 0.0)

    def pour(self, u, force, width):
        for i in range(self.NX):
            self.belly[i] += force * math.exp(-((i / (self.NX - 1) - u) / width) ** 2)

    def snap(self):
        w, h, o = self.target
        self.w, self.h, self.opacity = Spring(w), Spring(h), Spring(o)
        self.belly = [0.0] * self.NX

    def step(self, dt):
        """Advance dt seconds. Returns whether anything still moves."""
        w, h, o = self.target
        rw, rh, ro = self.responses
        moving = self.w.step(dt, w, rw)
        moving = self.h.step(dt, h, rh) or moving
        moving = self.opacity.step(dt, o, ro) or moving
        # Levelling: a bump spreads sideways and sinks away, never past flat.
        if dt >= 2 or (self.h.x <= self.closed[1] + .1 and h == self.closed[1]):
            self.belly = [0.0] * self.NX
        elif max(self.belly, default=0) > 0:
            steps = max(1, math.ceil(dt / 0.004))
            q = dt / steps
            for _ in range(steps):
                b = self.belly
                self.belly = [v + q * (95 * (left + right - 2 * v) - 13.0 * v)
                              for left, v, right in zip(b[:1] + b, b, b[1:] + b[-1:])]
            if max(self.belly) * self.amount < 0.05:
                self.belly = [0.0] * self.NX
            else:
                moving = True
        return moving

    def at_rest_closed(self):
        return (self.target[:2] == self.closed and not self.belly_moving()
                and abs(self.w.x - self.closed[0]) < 0.5 and abs(self.h.x - self.closed[1]) < 0.5)

    def belly_moving(self):
        return max(self.belly, default=0) * self.amount >= 0.05

    def depth(self):
        """0 at the bar's height, 1 once it has poured 60 px further down."""
        return clamp((self.h.x - self.closed[1]) / 60)

    def corner(self):
        g = self.depth()
        return min(13 + 17 * clamp(g * 3), self.h.x / 2, self.w.x / 2)

    def words(self):
        """How visible the words are: only once there's room, and first to go."""
        h = self.h.x
        _, th, _ = self.target
        _, nh = self.closed
        # The children are laid out at their final width. Fade them in only
        # when the outer margins fit, including when reversing mid-flight.
        room = clamp(1 - max(0, self.target[0] - self.w.x) / 26)
        if th > nh + 1:
            room *= clamp((h - nh - 18) / 46)
        elif h > nh:
            room *= clamp(1 - (h - nh) / 28)
        return clamp((self.opacity.x - 0.25) / 0.75) * room

    def outline(self):
        """Path commands, x from the centre: ("M", x, y), ("L", x, y),
        ("C", x1, y1, x2, y2, x, y), ("Z",). The top edge runs 2 px above
        the screen so no hairline shows there."""
        w, h = self.w.x, self.h.x
        _, nh = self.closed
        _, th, _ = self.target
        r = self.corner()
        bow = 7 * clamp((th - h) / 90) if th > h else 0.0
        left, right = -w / 2, w / 2
        sag = clamp((h - nh) / 30) * self.amount

        def y(i):
            u = i / (self.NX - 1)
            return h + self.belly[i] * sag * math.sin(math.pi * u) ** 1.4

        a = min(self.NX // 2 - 1, round((r + bow) / max(w, 1) * self.NX) + 1)
        path = [("M", left, -2),
                ("C", left, h * .35, left + bow, h * .45, left + bow, h - r),
                ("C", left + bow, h - r * .36, left + bow + r * .36, h, left + bow + r, h)]
        for i in range(a, self.NX - a):
            path.append(("L", left + i / (self.NX - 1) * w, y(i)))
        path += [("L", right - bow - r, h),
                 ("C", right - bow - r * .36, h, right - bow, h - r * .36, right - bow, h - r),
                 ("C", right - bow, h * .45, right, h * .35, right, -2),
                 ("Z",)]
        return path
