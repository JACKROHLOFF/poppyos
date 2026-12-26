"""The pictures on the Hillside lock screen.

hyprlock can't put a flower beside words, so the corner status (Do Not
Disturb, how many notifications wait, the battery) and the song playing are
drawn here as small pictures. hyprlock watches them and shows each new one.
It can't fill a shape with a fade either, so the dark fades behind the time
and the password field are pictures too.

Nothing private is drawn: a count of notifications, never their words.

    aurora-desktop lock-info   redraw the pictures and print the greeting
"""

import html
import os
import subprocess
import time

import cairo

from . import core, hw



def picture(name):
    """Where a lock screen picture lives: status, song, shade-top, shade-bottom."""
    return core.STATE / "lock" / f"{name}.png"


def type_style(name):
    """A type style from the design tokens: (size in px, weight)."""
    import json
    with core.DEFAULTS_PATH.with_name("tokens.json").open() as source:
        groups = json.load(source)["type"]["groups"]
    for style in (s for g in groups for s in g["styles"]):
        if style["name"] == name:
            return float(style["fontSize"].removesuffix("px")), int(style["fontWeight"])
    raise KeyError(name)


def _rgb(hex_colour):
    hex_colour = hex_colour.lstrip("#")
    return tuple(int(hex_colour[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _night(s):
    """The lock screen is light words over a dark picture in either theme."""
    return core.theme({**s, "appearance": {**s["appearance"], "theme": "dark"}})


def _save(surface, path):
    """Write the picture, but leave the file alone when nothing changed, so
    hyprlock doesn't reload it every few seconds for nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.{os.getpid()}")
    surface.write_to_png(str(fresh))
    try:
        if path.read_bytes() == fresh.read_bytes():
            fresh.unlink()
            return
    except OSError:
        pass
    os.replace(fresh, path)


def blank(path):
    """An empty picture, for when there is nothing to show."""
    _save(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1), path)


def shade(path, colour, stops, wide):
    """A fade from top to bottom, `wide` times as wide as it is tall. hyprlock
    stretches it to the height it is given, so a small picture is enough."""
    rows = 128
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, rows * wide, rows)
    cr = cairo.Context(surface)
    fade = cairo.LinearGradient(0, 0, 0, rows)
    for offset, alpha in stops:
        fade.add_color_stop_rgba(offset, *_rgb(colour), alpha)
    cr.set_source(fade)
    cr.paint()
    _save(surface, path)


# The strips: flowers and words in one row ----------------------------------

def _pango():
    import gi
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
    return Pango, PangoCairo


def _flower(name, height):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(core.DESIGN / "Flowers" / f"{name}.svg"), -1, height, True)
    except Exception:  # GLib.Error: no flower, so no picture rather than no strip
        return None


def strip(path, parts, height, gap, font, limit=None):
    """Draw parts left to right in one row `height` pixels tall: ("flower",
    name), ("words", text, colour, size, weight) or ("gap",). Words cast a
    soft shadow so they read on a light picture. Writes an empty picture
    when there are no parts."""
    if not parts:
        blank(path)
        return
    Pango, PangoCairo = _pango()
    scratch = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    pieces, width = [], 0
    for part in parts:
        if part[0] == "flower":
            image = _flower(part[1], height)
            if image is None:
                continue
            pieces.append(("flower", image, image.get_width()))
            width += image.get_width()
        elif part[0] == "gap":
            pieces.append(("gap", None, gap))
            width += gap
        else:
            _kind, text, colour, size, weight = part
            layout = PangoCairo.create_layout(scratch)
            face = Pango.FontDescription()
            face.set_family(font)
            face.set_absolute_size(size * Pango.SCALE)
            face.set_weight(weight)
            layout.set_font_description(face)
            layout.set_text(text, -1)
            if limit:
                layout.set_width(limit * Pango.SCALE)
                layout.set_ellipsize(Pango.EllipsizeMode.END)
            w, h = layout.get_pixel_size()
            pieces.append(("words", (text, colour, face, h), w))
            width += w
    if not pieces:
        blank(path)
        return
    # hyprlock sizes a picture by its shorter side, so never narrower than tall.
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(width, height), height)
    cr = cairo.Context(surface)
    x = 0
    for kind, what, w in pieces:
        if kind == "flower":
            import gi
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk
            Gdk.cairo_set_source_pixbuf(cr, what, x, (height - what.get_height()) / 2)
            cr.paint()
        elif kind == "words":
            text, colour, face, h = what
            for dy, rgba in ((max(1, height // 26), (0, 0, 0, 0.45)), (0, (*_rgb(colour), 1))):
                layout = PangoCairo.create_layout(cr)
                layout.set_font_description(face)
                layout.set_text(text, -1)
                if limit:
                    layout.set_width(limit * Pango.SCALE)
                    layout.set_ellipsize(Pango.EllipsizeMode.END)
                cr.move_to(x, (height - h) / 2 + dy)
                cr.set_source_rgba(*rgba)
                PangoCairo.show_layout(cr, layout)
        x += w
    _save(surface, path)


def _battery():
    """(percent, charging) from the kernel, or None on a Mac with no battery."""
    folder = hw.battery_dir()
    try:
        percent = int((folder / "capacity").read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        charging = (folder / "status").read_text().strip() == "Charging"
    except OSError:
        charging = False
    return percent, charging


def _song():
    """(title, artist) of what's playing now, or None."""
    try:
        out = subprocess.run(["playerctl", "metadata", "--format", "{{status}}\t{{title}}\t{{artist}}"],
                             capture_output=True, text=True, timeout=1).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    status, _, rest = out.partition("\t")
    title, _, artist = rest.partition("\t")
    if status != "Playing" or not title.strip():
        return None
    return title.strip(), artist.strip()


def status_parts(s, t, k):
    """Do Not Disturb, then waiting notifications, then the battery."""
    ink, soft = t["palette"]["ink"], t["palette"]["ink-soft"]
    size = round(type_style("section")[0] * k)
    wait = core.notification_state()
    parts = []
    if wait.get("dnd"):
        parts.append(("flower", "mariposa-lily"))
    if wait.get("count"):
        parts += [("gap",)] if parts else []
        parts += [("flower", "shooting-star"), ("words", f" {wait['count']}", ink, size, 500)]
    battery = _battery()
    if battery:
        parts += [("gap",)] if parts else []
        parts += [("flower", "lupine"), ("words", f" {battery[0]}%", ink, size, 500)]
        if battery[1]:
            parts.append(("words", " charging", soft, size, 500))
    return parts


def song_parts(t, k):
    song = _song()
    if not song:
        return []
    ink, soft = t["palette"]["ink"], t["palette"]["ink-soft"]
    size = round(type_style("reading")[0] * k)
    title, artist = song
    parts = [("flower", "bluebell"), ("words", f"  {title}", ink, size, 600)]
    if artist:
        parts.append(("words", f"  {artist}", soft, size, 400))
    return parts


def refresh(s=None):
    """Redraw the corner status and the song."""
    s = s or core.load()
    t = _night(s)
    k = float(s["display"]["scale"] or 1)
    sp = t["space"]
    strip(picture("status"), status_parts(s, t, k), round((sp["xl"] + sp["xs"] / 2) * k), round(sp["xl"] * k), t["font"])
    strip(picture("song"), song_parts(t, k), round((sp["xl"] + sp["md"]) * k), round(sp["sm"] * k), t["font"],
          limit=round(t["panelWidth"] * 2 * k))


def greeting(s, hour=None):
    """Good morning, afternoon or evening, with the first name on the lock screen."""
    from . import generate
    hour = time.localtime().tm_hour if hour is None else hour
    part = "morning" if 5 <= hour < 12 else "afternoon" if hour < 18 else "evening"
    first = generate.lock_name(s).split(" ")[0]
    words = html.escape(f"Good {part}, {first}." if first else f"Good {part}.")
    return f'<span weight="{type_style("greeting")[1]}">{words}</span>'


def main():
    """Run by the lock screen every few seconds: redraw, then print the
    greeting, which is the words hyprlock shows for this command."""
    s = core.load()
    try:
        refresh(s)
    except Exception as error:  # never leave the greeting blank over a picture
        print(f"aurora-desktop lock-info: {error}", file=__import__("sys").stderr)
    print(greeting(s))
