"""Small two-tone signs for Settings rows that have no flower of their own.

A flower has one job (design: Flowers). Network, Displays, Hardware and the
pages inside each section have none, so they get a drawn sign instead of a
black system icon: a soft wash of one meadow colour under an ink line, the
same weight as the flowers beside them. Colours come from the theme, so the
signs follow light and dark.
"""
import math
from functools import lru_cache

from gi.repository import Gdk, GdkPixbuf, Gtk

from . import core


def _gear():
    points = []
    for i in range(16):
        angle = math.pi * 2 * i / 16 - math.pi / 16
        r = 9.2 if i % 2 == 0 else 7.0
        for k in (-0.11, 0.11):
            points.append((12 + r * math.cos(angle + k), 12 + r * math.sin(angle + k)))
    return "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in points) + "Z"


# name: (wash colour, wash shape, ink lines). All drawn on a 24 x 24 grid.
SHAPES = {
    "wifi": ("baby-blue", "M3.4 9.6C8.3 4.9 15.7 4.9 20.6 9.6L12 19.6Z",
             "M3.4 9.6C8.3 4.9 15.7 4.9 20.6 9.6M6.4 12.7C9.6 9.8 14.4 9.8 17.6 12.7"
             "M9.3 15.7C10.9 14.4 13.1 14.4 14.7 15.7M12 19.2h.01"),
    "bluetooth": ("baby-blue", "M12 2.5l5 4.7-4 4.8 4 4.8-5 4.7Z",
                  "M7 7.5l10 9-5 4.7V2.8l5 4.7-10 9"),
    "display": ("lupine", "M3.5 4.8h17v11h-17Z",
                "M5.2 4.8h13.6a1.7 1.7 0 0 1 1.7 1.7v7.6a1.7 1.7 0 0 1-1.7 1.7H5.2a1.7 1.7 0 0 1-1.7-1.7V6.5"
                "a1.7 1.7 0 0 1 1.7-1.7ZM12 15.8v3.6M8.2 19.4h7.6"),
    "sun": ("goldfield", "M12 7.6a4.4 4.4 0 1 1 0 8.8a4.4 4.4 0 1 1 0-8.8Z",
            "M12 8a4 4 0 1 1 0 8a4 4 0 1 1 0-8ZM12 2.6v1.8M12 19.6v1.8M2.6 12h1.8M19.6 12h1.8"
            "M5.4 5.4l1.3 1.3M17.3 17.3l1.3 1.3M5.4 18.6l1.3-1.3M17.3 6.7l1.3-1.3"),
    "keyboard": ("goldfield", "M3 6.5h18v11H3Z",
                 "M4.8 6.5h14.4a1.8 1.8 0 0 1 1.8 1.8v7.4a1.8 1.8 0 0 1-1.8 1.8H4.8A1.8 1.8 0 0 1 3 15.7V8.3"
                 "a1.8 1.8 0 0 1 1.8-1.8ZM6.6 10h.01M9.6 10h.01M12 10h.01M14.4 10h.01M17.4 10h.01"
                 "M6.6 13h.01M17.4 13h.01M9 14.2h6"),
    "command": ("goldfield", "M8.6 8.6h6.8v6.8H8.6Z",
                "M9 15v3a3 3 0 1 1-3-3h12a3 3 0 1 1-3 3V6a3 3 0 1 1 3 3H6a3 3 0 1 1 3-3Z"),
    "windows": ("lupine", "M8.5 8.5h12v11h-12Z",
                "M5 4.5h10a1.5 1.5 0 0 1 1.5 1.5v1.8M3.5 14.5V6A1.5 1.5 0 0 1 5 4.5M3.5 14.5A1.5 1.5 0 0 0 5 16h2"
                "M10 8.5h9a1.5 1.5 0 0 1 1.5 1.5v8a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 8.5 18v-8"
                "A1.5 1.5 0 0 1 10 8.5ZM8.5 11.5h12"),
    "menubar": ("poppy", "M3.5 4.5h17v3.6h-17Z",
                "M5 4.5h14a1.5 1.5 0 0 1 1.5 1.5v12a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 18V6"
                "A1.5 1.5 0 0 1 5 4.5ZM3.5 8.2h17M6 6.4h3"),
    "lock": ("poppy", "M5 11h14v9.5H5Z",
             "M6.5 11h11a1.5 1.5 0 0 1 1.5 1.5v6.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 19v-6.5"
             "A1.5 1.5 0 0 1 6.5 11ZM8 11V8a4 4 0 0 1 8 0v3M12 14.5v2.2"),
    "fingerprint": ("poppy", "M12 3.5a7.5 7.5 0 0 1 7.5 7.5v3.5c0 3-1 5-2.4 6.6H7.6C5.9 19.6 4.5 17 4.5 14.5V11"
                    "A7.5 7.5 0 0 1 12 3.5Z",
                    "M5.2 15.6c-.5-1.4-.7-3-.7-4.6a7.5 7.5 0 0 1 12.6-5.5M19.4 9.4c.1.5.1 1 .1 1.6 0 3.5-.6 6.3-1.9 8.6"
                    "M8.4 19.8c1.3-2.3 1.8-5 1.8-8.3a1.8 1.8 0 0 1 3.6 0c0 2.4-.3 4.6-1 6.6"
                    "M7.2 8.4a5 5 0 0 1 9.6 1.9c0 4.2-.7 7.2-2.3 9.9"),
    "clock": ("shooting-star", "M12 3.5a8.5 8.5 0 1 1 0 17a8.5 8.5 0 1 1 0-17Z",
              "M12 3.5a8.5 8.5 0 1 1 0 17a8.5 8.5 0 1 1 0-17ZM12 7.4V12l3.2 2"),
    "update": ("baby-blue", "M12 4a8 8 0 1 1 0 16a8 8 0 1 1 0-16Z",
               "M19.4 12a7.4 7.4 0 0 1-13.1 4.7M4.6 12a7.4 7.4 0 0 1 13.1-4.7M17.9 3.6v3.9h-3.9M6.1 20.4v-3.9h3.9"),
    "doctor": ("paintbrush", "M12 20.2S3.4 15.4 3.4 9.4A4.6 4.6 0 0 1 12 7a4.6 4.6 0 0 1 8.6 2.4c0 6-8.6 10.8-8.6 10.8Z",
               "M12 20.2S3.4 15.4 3.4 9.4A4.6 4.6 0 0 1 12 7a4.6 4.6 0 0 1 8.6 2.4c0 6-8.6 10.8-8.6 10.8Z"
               "M6.4 12.6h2.8l1.4-2.4 2.2 4.4 1.4-2h3.4"),
    "info": ("baby-blue", "M12 3.5a8.5 8.5 0 1 1 0 17a8.5 8.5 0 1 1 0-17Z",
             "M12 3.5a8.5 8.5 0 1 1 0 17a8.5 8.5 0 1 1 0-17ZM12 11v5.4M12 7.8h.01"),
    "motion": ("lupine", "M3.6 15.5c3-6 5.4-6 8.4 0s5.4 6 8.4 0v4.5H3.6Z",
               "M3.6 12c2.8-5.6 5.6-5.6 8.4 0s5.6 5.6 8.4 0M3.6 17.5c2.8-3.8 5.6-3.8 8.4 0s5.6 3.8 8.4 0"),
    "palette": ("poppy-gold", "M12 3.6c4.9 0 8.6 3.4 8.6 7.4 0 2.6-2 3.9-4.1 3.9h-1.6a1.7 1.7 0 0 0-1.2 2.9"
                "c.7.8.3 2.6-1.7 2.6C7 20.4 3.4 16.6 3.4 12S7.1 3.6 12 3.6Z",
                "M12 3.6c4.9 0 8.6 3.4 8.6 7.4 0 2.6-2 3.9-4.1 3.9h-1.6a1.7 1.7 0 0 0-1.2 2.9"
                "c.7.8.3 2.6-1.7 2.6C7 20.4 3.4 16.6 3.4 12S7.1 3.6 12 3.6ZM7.6 11.6h.01M9.6 7.8h.01"
                "M14.2 7.6h.01M16.8 10.6h.01"),
    "gear": ("stem", _gear(), _gear() + "M12 9a3 3 0 1 1 0 6a3 3 0 1 1 0-6Z"),
    "speaker": ("bluebell", "M4 9.2h3.6L12.4 5v14l-4.8-4.2H4Z",
                "M4 9.2h3.6L12.4 5v14l-4.8-4.2H4ZM15.6 9.2a4 4 0 0 1 0 5.6M18.2 6.6a7.6 7.6 0 0 1 0 10.8"),
    "camera": ("lupine", "M3.5 7h17v12h-17Z",
               "M5 7h2.6l1.5-2.2h5.8L16.4 7H19a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5v-9"
               "A1.5 1.5 0 0 1 5 7ZM12 9.6a3.4 3.4 0 1 1 0 6.8a3.4 3.4 0 1 1 0-6.8Z"),
    # The PoppyOS Store's three pages (poppy-store/plugin).
    "apps": ("poppy", "M5.8 4.2h3.2a1.6 1.6 0 0 1 1.6 1.6v3.2a1.6 1.6 0 0 1-1.6 1.6h-3.2a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6ZM15 13.4h3.2a1.6 1.6 0 0 1 1.6 1.6v3.2a1.6 1.6 0 0 1-1.6 1.6h-3.2a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6Z",
             "M5.8 4.2h3.2a1.6 1.6 0 0 1 1.6 1.6v3.2a1.6 1.6 0 0 1-1.6 1.6h-3.2a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6ZM15 4.2h3.2a1.6 1.6 0 0 1 1.6 1.6v3.2a1.6 1.6 0 0 1-1.6 1.6h-3.2a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6ZM5.8 13.4h3.2a1.6 1.6 0 0 1 1.6 1.6v3.2a1.6 1.6 0 0 1-1.6 1.6h-3.2a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6ZM15 13.4h3.2a1.6 1.6 0 0 1 1.6 1.6v3.2a1.6 1.6 0 0 1-1.6 1.6h-3.2a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6Z"),
    "people": ("lupine", "M9 4.6a3.3 3.3 0 1 1 0 6.6a3.3 3.3 0 1 1 0-6.6ZM3.2 19.2c0-3.4 2.4-5.4 5.8-5.4s5.8 2 5.8 5.4Z",
               "M9 4.6a3.3 3.3 0 1 1 0 6.6a3.3 3.3 0 1 1 0-6.6ZM3.2 19.2c0-3.4 2.4-5.4 5.8-5.4s5.8 2 5.8 5.4Z"
               "M15.4 4.9a3.2 3.2 0 0 1 0 6M17.4 14.2c2.2.7 3.4 2.4 3.4 5h-2.6"),
    "download": ("stem", "M4 14.6h16v5H4Z",
                 "M12 3.8v10.4M7.8 10.2l4.2 4.2 4.2-4.2M4 14.8v3.2a1.8 1.8 0 0 0 1.8 1.8h12.4a1.8 1.8 0 0 0 1.8-1.8v-3.2"),
}

# Which sign each Settings destination wears when it has no flower.
FOR = {
    "network": "wifi", "wifi": "wifi", "bluetooth": "bluetooth",
    "displays": "display", "light": "sun",
    "hardware": "keyboard", "shortcuts": "command",
    "general": "gear", "datetime": "clock", "updates": "update", "doctor": "doctor", "about": "info",
    "windows": "windows", "menubar": "menubar",
    "lock": "lock", "touchid": "fingerprint",
    "motion": "motion", "colors": "palette",
    "applications": "apps", "app-instances": "people", "app-updates": "download",
}

# Destinations that do have a flower of their own (design: Flowers).
FLOWERS = {"home": "poppy-above", "battery": "lupine", "appearance": "owls-clover",
           "desktop": "chinese-houses", "security": "monkeyflower",
           "notifications": "shooting-star"}


def svg(name, t):
    wash, fill, line = SHAPES[name]
    p = t["palette"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">'
            f'<path d="{fill}" fill="#{p[wash]}" fill-opacity="0.32"/>'
            f'<path d="{line}" fill="none" stroke="#{p["ink-soft"]}" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>')


@lru_cache(maxsize=128)
def _texture(name, mode, size, source):
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.set_size(size, size)
    loader.write(source.encode())
    loader.close()
    return Gdk.Texture.new_for_pixbuf(loader.get_pixbuf())


def texture(name, settings, size=48):
    t = core.theme(settings)
    return _texture(name, settings["appearance"]["theme"], size, svg(name, t))


def image(name, settings, pixels=18):
    """A Gtk.Image of the sign, drawn at twice its size for sharp Retina edges."""
    img = Gtk.Image.new_from_paintable(texture(name, settings, pixels * 2))
    img.set_pixel_size(pixels)
    img.add_css_class("glyph")
    return img


def flower_image(flower, pixels=18):
    path = core.DESIGN / "Flowers" / f"{flower}.svg"
    if not path.is_file():
        return None
    img = Gtk.Image.new_from_file(str(path))
    img.set_pixel_size(pixels)
    return img


def mark(pid, settings, pixels=18):
    """The flower or sign for one Settings destination, or None for words only."""
    if core.signs(settings) == "words":
        return None
    if pid in FLOWERS:
        return flower_image(FLOWERS[pid], pixels)
    if pid in FOR:
        return image(FOR[pid], settings, pixels)
    return None
