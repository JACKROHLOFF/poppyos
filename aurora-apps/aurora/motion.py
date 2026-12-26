"""Frame-rate independent springs from the PoppyOS component bundle."""
import math

from . import ui


def clamp(x):
    return min(1.0, max(0.0, x))


class Spring:
    def __init__(self, value=0.0):
        self.x = value
        self.v = 0.0

    def step(self, dt, target, response, damping=1.0):
        """Advance exactly, including through reversals. Return whether motion remains."""
        w = math.tau / response
        decay = damping * w
        envelope = math.exp(-decay * dt)
        if damping < 1:
            freq = w * math.sqrt(1 - damping**2)
            cosine = math.cos(freq * dt)
            sine = math.sin(freq * dt) / freq
        else:
            cosine, sine = 1, dt
        delta = self.x - target
        self.x = target + envelope * ((cosine + decay*sine)*delta + sine*self.v)
        self.v = envelope * (-w*w*sine*delta + (cosine - decay*sine)*self.v)
        if abs(self.x - target) < 0.0005 and abs(self.v) < 0.005:
            self.x, self.v = target, 0.0
            return False
        return True


class Transition:
    """A single tick source per widget, removed at rest and on unmap."""
    def __init__(self, widget, done):
        self.widget = widget
        self.done = done
        self.tick = None
        self.target = 0
        widget.connect("unmap", self.stop)

    def stop(self, *_):
        if self.tick is not None:
            self.widget.remove_tick_callback(self.tick)
            self.tick = None

    def play(self, opening, settings, part):
        motion = settings["motion"]
        self.target = int(opening)
        self.speed = motion[part + "Speed"] / ui.MOTION_SCALE[motion["speed"]]
        self.amount = motion[part + "Strength"] * {
            "quiet": 0.4, "gentle": 0.7, "lively": 1.0}[motion["intensity"]]
        if not motion["enabled"] or not self.widget.get_settings().get_property("gtk-enable-animations"):
            self.stop()
            self.step(100.0)
            self.widget.queue_draw()
            self.done()
        elif self.tick is None:
            self.last = None
            self.tick = self.widget.add_tick_callback(self._advance)

    def _advance(self, widget, clock):
        now = clock.get_frame_time()
        dt = (now - self.last) / 1e6 if self.last is not None else 0
        self.last = now
        moving = self.step(dt * self.speed)
        widget.queue_draw()
        if not moving:
            self.tick = None
            self.done()
        return moving
