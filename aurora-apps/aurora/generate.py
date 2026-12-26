"""Turn settings.json into each desktop part's config, in ~/.local/state/aurora.

Every part gets the same colours, font, rounding and motion from the theme,
so they look like one system. Nothing here starts or stops anything; see
desktop.py for that.
"""

import colorsys
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import addons, controls, core, files, hw, preferences

# Nerd Font icons.
ICON = {
    "logo": "",
    "wifi": ["\U000f091f", "\U000f0922", "\U000f0925", "\U000f0928"],
    "wifiOff": "\U000f092d",
    "wired": "\U000f0200",
    "bt": "\U000f00af",
    "btOff": "\U000f00b2",
    "btConnected": "\U000f00b1",
    "volume": ["\U000f057f", "\U000f0580", "\U000f057e"],
    "muted": "\U000f075f",
    "battery": [
        "\U000f007a", "\U000f007b", "\U000f007c", "\U000f007d", "\U000f007e",
        "\U000f007f", "\U000f0080", "\U000f0081", "\U000f0082", "\U000f0079",
    ],
    "charging": "\U000f0084",
    "bell": "\U000f009a",
    "bellRing": "\U000f009e",
    "bellOff": "\U000f009b",
    "controlCenter": "\U000f1542",
}

MOTION_SCALE = {"slow": 1.5, "normal": 1.0, "fast": 0.65}

# Menu-bar marks, drawn as in the design's menu bar (components/bundle.js):
# thin one-colour line art, not font icons. `{c}` is the bar's text colour.
# Each is (width, height, inner SVG); the bar shows them at that size.
BAR_GLYPHS = {
    "wifi": (16, 12, '<path d="M1 4.2C5-.2 11-.2 15 4.2M3.5 7C6 4.3 10 4.3 12.5 7" fill="none" stroke="#{c}" '
             'stroke-width="1.5" stroke-linecap="round"/><circle cx="8" cy="9.8" r="1.1" fill="#{c}"/>'),
    # Signal strength: the arcs light up from the dot outwards, as on a Mac.
    **{f"wifi-{n}": (16, 12, f'<path d="M1 4.2C5-.2 11-.2 15 4.2" fill="none" stroke="#{{c}}" stroke-width="1.5" '
                     f'stroke-linecap="round" stroke-opacity="{1 if n > 2 else .3}"/><path d="M3.5 7C6 4.3 10 4.3 12.5 7" '
                     f'fill="none" stroke="#{{c}}" stroke-width="1.5" stroke-linecap="round" '
                     f'stroke-opacity="{1 if n > 1 else .3}"/><circle cx="8" cy="9.8" r="1.1" fill="#{{c}}"/>')
       for n in (1, 2, 3)},
    "wifiOff": (16, 12, '<g opacity=".4"><path d="M1 4.2C5-.2 11-.2 15 4.2M3.5 7C6 4.3 10 4.3 12.5 7" fill="none" '
                'stroke="#{c}" stroke-width="1.5" stroke-linecap="round"/><circle cx="8" cy="9.8" r="1.1" fill="#{c}"/></g>'),
    "wired": (16, 12, '<path d="M3 1.5h10v6H3zM5 7.5v3M8 7.5v3M11 7.5v3" fill="none" stroke="#{c}" stroke-width="1.4" '
              'stroke-linejoin="round" stroke-linecap="round"/>'),
    "bt": (10, 14, '<path d="M2 4l6 5.5-3 2.8V1.7l3 2.8-6 5.5" fill="none" stroke="#{c}" stroke-width="1.4" '
           'stroke-linecap="round" stroke-linejoin="round"/>'),
    "btOff": (10, 14, '<path d="M2 4l6 5.5-3 2.8V1.7l3 2.8-6 5.5" fill="none" stroke="#{c}" stroke-opacity=".4" '
              'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>'),
    "volume": (18, 13, '<path d="M1.5 4.5h3l4-3.3v10.6l-4-3.3h-3z" fill="#{c}"/><path d="M11.5 4.2c1.2 1.3 1.2 3.3 0 '
               '4.6M14 2c2.4 2.5 2.4 6.5 0 9" fill="none" stroke="#{c}" stroke-width="1.4" stroke-linecap="round"/>'),
    "muted": (18, 13, '<path d="M1.5 4.5h3l4-3.3v10.6l-4-3.3h-3z" fill="#{c}" fill-opacity=".45"/><path d="M12 4.5l4 4m0-4'
              'l-4 4" fill="none" stroke="#{c}" stroke-width="1.4" stroke-linecap="round"/>'),
    # A shooting star with its petals swept back: Messages (design: Flowers.md).
    "star": (15, 15, '<g transform="scale(.625)" fill="#{c}"><path d="M12.5 23.2 10.8 18.6 14.2 18.6ZM9.3 17.7C9 15.8 '
             '10.2 14.4 12.5 14.4S16 15.8 15.7 17.7ZM11.5 13.7C9.8 10.5 10.3 5.6 12.5.8 14.7 5.6 15.2 10.5 13.5 '
             '13.7ZM10.3 14.1C7.3 12.5 4.8 8.6 3.9 4.2 8 6 10.9 9.6 11.3 13.2ZM14.7 14.1C17.7 12.5 20.2 8.6 21.1 4.2 '
             '17 6 14.1 9.6 13.7 13.2ZM9.4 15.2C6.3 15.5 3 14 .6 11.3 4.3 10.6 7.7 11.6 9.9 13.9ZM15.6 15.2C18.7 '
             '15.5 22 14 24.4 11.3 20.7 10.6 17.3 11.6 15.1 13.9Z"/></g>'),
    # A mariposa lily, a quiet bowl held upright: Do Not Disturb.
    "dnd": (15, 15, '<path d="M7.5 13.5C3.7 13.5 1.3 10.2 1.3 6.2 3.7 7.2 5.6 9.2 7.5 13.5ZM7.5 13.5C11.3 13.5 13.7 10.2 '
            '13.7 6.2 11.3 7.2 9.4 9.2 7.5 13.5ZM7.5 12.3C5.9 9.4 5.9 5.4 7.5 1.8 9.1 5.4 9.1 9.4 7.5 12.3Z" '
            'fill="#{c}"/>'),
    "controlCenter": (16, 13, '<path d="M1 3.5h14M1 9.5h14" stroke="#{c}" stroke-opacity=".55" stroke-width="1.4" '
                      'stroke-linecap="round"/><circle cx="5" cy="3.5" r="2.4" fill="#{c}"/>'
                      '<circle cx="11" cy="9.5" r="2.4" fill="#{c}"/>'),
}


def _battery_glyph(level, c, low, charging=False, right=8):
    """The design's battery: an outline with the charge inside, 25 x 12,
    plus `right` px of empty space, since GTK can't inset a background."""
    w = max(1.5, 14.5 * level / 100)
    fill = low if low and not charging else c
    bolt = (f'<path d="M12.3 1.6 8.2 6.6h3l-1 3.8 4.2-5.2h-3.1z" fill="#{c}" stroke="#{c}" stroke-width=".4" '
            'stroke-linejoin="round"/>') if charging else ""
    inner = (f'<rect x="2.3" y="2.3" width="{w:.1f}" height="7.4" rx="1.8" fill="#{fill}" '
             f'fill-opacity="{".35" if charging else "1"}"/>')
    return (25 + right, 12, f'<rect x=".6" y=".6" width="21" height="10.8" rx="3.2" fill="none" stroke="#{c}" '
                    f'stroke-opacity=".6" stroke-width="1.1"/>{inner}<path d="M23 4V8C24.3 7.6 24.3 4.4 23 4Z" '
                    f'fill="#{c}" opacity=".6"/>{bolt}')


def _svg(path, glyph, color):
    """Write a bar mark, plus a twice-as-big copy (NAME@2x.svg) of the same
    drawing. GTK 3 turns a CSS picture into pixels at its own size, so on
    the Retina screen a 1x mark was stretched and soft; -gtk-scaled in
    the bar's style picks the copy that matches the screen."""
    w, h, body = glyph
    body = body.replace("{c}", color)
    for scale, out in ((1, path), (2, path.with_name(path.stem + "@2x.svg"))):
        _write(out, f'<svg xmlns="http://www.w3.org/2000/svg" width="{w * scale}" height="{h * scale}" '
                    f'viewBox="0 0 {w} {h}">' + body + "</svg>")


def _sharp_marks(css, marks):
    """url(MARK.svg) -> -gtk-scaled(url(MARK.svg), url(MARK@2x.svg)), for
    every mark _svg wrote, so each draws from pixels made at the screen's
    own scale. GTK counts the 2x picture at half its size, so the marks'
    sizes and positions don't change."""
    folder = re.escape(f"file://{marks}/")
    return re.sub(r'url\("(' + folder + r')([^"/]+)\.svg"\)',
                  r'-gtk-scaled(url("\1\2.svg"), url("\1\2@2x.svg"))', css)

# libadwaita's own accent names, for apps like Files and Settings.
GNOME_ACCENTS = {
    "blue": (0x35, 0x84, 0xe4), "teal": (0x21, 0x90, 0xa4), "green": (0x3a, 0x94, 0x4a),
    "yellow": (0xc8, 0x88, 0x00), "orange": (0xed, 0x5b, 0x00), "red": (0xe6, 0x2d, 0x42),
    "pink": (0xd5, 0x61, 0x99), "purple": (0x91, 0x41, 0xac), "slate": (0x6f, 0x83, 0x96),
}

def _bar_names():
    """The menu bar's names for apps: ours first, then each app's own name."""
    rules = dict(core.APP_NAMES)
    for cls, name in core.app_names().items():
        for key in {cls, cls[:1].upper() + cls[1:]}:  # some apps capitalise their class
            rules.setdefault(f"^{re.escape(key)}$", name)
    return rules


def _write(path, text):
    preferences.atomic_write(path, text)


def _lua(value, indent=0):
    pad = "    " * indent
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "nil"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "{ " + ", ".join(_lua(v, indent) for v in value) + " }"
    items = [f'{pad}    [{_lua(k)}] = {_lua(v, indent + 1)},' for k, v in value.items()]
    return "{\n" + "\n".join(items) + f"\n{pad}}}"


# --- Hyprland ------------------------------------------------------------

def _gaps(s, t):
    """Space between windows, and between windows and the screen's edge.

    "comfortable" uses the theme's edge, so windows line up with the Dock,
    the Control Center and the notification pop-ups.
    """
    sp = t["space"]
    return {
        "none": (0, 0),
        "compact": (sp["xs"] // 2, sp["xs"]),
        "comfortable": (sp["xs"], t["edge"]),
    }.get(s["windows"]["gaps"], (sp["xs"], t["edge"]))


def _external_monitors(s):
    """Settings → Displays choices as hl.monitor() specs."""
    places = {"right": "auto-right", "left": "auto-left", "above": "auto-up", "below": "auto-down"}
    out = []
    for name, m in (s["display"].get("external") or {}).items():
        spec = {
            "output": name,
            "mode": m.get("mode") or "preferred",
            "position": places.get(m.get("place"), "auto"),
            "scale": str(m.get("scale") or "auto"),
            "vrr": 0,  # adaptive refresh stays on the built-in screen
        }
        if m.get("mirror"):
            spec["mirror"] = core.hw.panel_name()
        out.append(spec)
    return out


def _quarantine():
    """Plugin files that crashed Hyprland; hyprland.lua skips them."""
    try:
        from . import crashguard
        return crashguard.update()
    except Exception:  # never let the guard stop the desktop from starting
        return []


def hyprland(s, t):
    from . import display_preview
    if preview := display_preview.current():
        s = dict(s, display=preview["display"])
    c = t["colors"]
    gaps_in, gaps_out = _gaps(s, t)
    data = {
        "settings": s,
        "theme": {
            **{k: f"rgb({v})" for k, v in c.items()},
            # Hairline around windows and the button symbol keep their alpha.
            "hairline": f"rgba({t['palette'].get('line-strong', c['outline'] + 'ff')})",
            "buttonGlyph": f"rgba({core.BUTTON_GLYPH})",
            "terminal": f"rgb({terminal_colours(s)['background']})",
            "font": t["font"],
            "radius": t["radius"],
            "control": t["control"],
            "titleHeight": controls.TITLE_HEIGHT,
            "space": t["space"],
            "edge": t["edge"],
            "cursor": t["cursor"]["theme"],
            "cursor_size": t["cursor"]["size"],
        },
        "derived": {
            "gaps_in": gaps_in,
            "gaps_out": gaps_out,
            "own_title_bar": controls.header_pattern(s),
            "motion_scale": MOTION_SCALE.get(s["motion"]["speed"], 1.0),
            "panel": core.hw.panel_name(),
            "external_monitors": _external_monitors(s),
            "outline_width": t["outline"]["width"],
            "outline_gradient": t["outline"]["gradient"],
            "outline_turning": t["outline"]["turning"],
            "quarantine": _quarantine(),
            "addon_keys": [{"keys": a["keys"], "command": a["command"]} for a in addons.shortcuts(s)],
        },
    }
    _write(core.STATE / "settings.lua",
           "-- Written by aurora-desktop from settings.json. Edit that instead.\nreturn " + _lua(data) + "\n")


# --- Top bar --------------------------------------------------------------
#
# Layout: the bar is `barHeight` tall with `edge` padding at both ends, so
# the first and last items line up with windows, the Dock and the popups
# below them. Every item is a pill `control` px tall.

def _context_css(t):
    """GTK 3 surfaces share menu geometry, type and state colours."""
    sp = t["space"]
    return f"""
/* Menus read like macOS's: small corners, compact rows 24 px tall, words
   lined up after a narrow check column (16 px, set in poppy-menubar.so) and
   each row's shortcut at its right, softer. The highlight fills the row. */
menu {{
  font-family: "{t['font']}", sans-serif;
  font-size: 13.5px;
  font-weight: 500;
  background: @panels;
  border: 1px solid @surface;
  border-radius: {t['radiusSmall']}px;
  padding: {sp['xs']}px;
}}
menu menuitem {{
  min-height: {t['control'] - sp['xs']}px; padding: 0 {sp['md']}px 0 {sp['xs']}px;
  border-radius: {max(0, t['radiusSmall'] - sp['xs'])}px; color: @panelsText;
}}
menu menuitem check, menu menuitem radio {{ min-width: {sp['md']}px; min-height: {sp['md']}px; margin: 0; }}
menu menuitem accelerator {{ color: alpha(currentColor, .55); margin-left: {sp['xl']}px; }}
menu menuitem:hover {{ background: #{t['palette']['poppy-wash']}; color: #{t['palette']['on-poppy-wash']}; }}
menu menuitem:disabled, menu menuitem:disabled label {{ color: alpha(@panelsText, .4); }}
menu separator {{ background: @surface; min-height: 1px; margin: {sp['xs']}px {sp['sm']}px; }}
/* The soft shadow under a menu, with corners that match it. */
window.popup decoration, .csd.popup decoration {{
  border-radius: {t['radiusSmall']}px;
  box-shadow: 0 {sp['xs']}px {sp['md']}px alpha(black, .22), 0 0 0 1px alpha(black, .06);
}}
tooltip {{ background: @panels; border: 1px solid @surface; border-radius: {t['radiusSmall']}px; }}
tooltip label {{ color: @panelsText; }}
"""


def bar(s, t):
    tb = s["topBar"]
    cc = s["controlCenter"]["enabled"]
    sp = t["space"]
    controlcenter = "aurora-controlcenter"
    settings_page = lambda page: f"aurora-settings --page {page}"
    # Each mark opens its own small menu under it: Wi-Fi, Bluetooth, Sound and
    # Battery theirs, the sliders Control Center, the shooting star your
    # messages and the clock the calendar. Nothing opens the same thing twice.
    menu = lambda name, page: f"{controlcenter} --{name}" if cc else settings_page(page)

    # The PoppyOS poppy in the accent colour, where macOS has its Apple logo.
    # Without the logo files (outside PoppyOS) the bar keeps a font icon.
    automatic = not s["appearance"]["colors"]["menuBar"]
    variant = core.wallpaper_mode(s)
    clear = automatic and s["appearance"]["wallpaper"] in core.pairs(variant)
    foreground = ("ffffff" if variant == "dark" else "2b2620") if clear else t["colors"]["menuBarText"]
    glyph = core.BRANDING / "poppy-glyph.svg"
    poppy = core.STATE / "waybar" / "poppy.svg"
    if glyph.exists():
        _write(poppy, glyph.read_text().replace('fill="#000000"', f'fill="#{foreground}"'))
    # Every other mark is a small drawing in the same colour (BAR_GLYPHS).
    marks = core.STATE / "waybar" / "marks"
    for name, g in BAR_GLYPHS.items():
        _svg(marks / f"{name}.svg", g, foreground)
    low = t["palette"].get("careful-text", t["colors"]["red"])
    for level in range(0, 101, 10):
        _svg(marks / f"battery-{level}.svg",
             _battery_glyph(level, foreground, low if level <= 20 else None, right=sp["sm"]), foreground)
    _svg(marks / "battery-charging.svg", _battery_glyph(100, foreground, None, True, sp["sm"]), foreground)

    left = ["custom/logo"]
    if tb["showAppName"]:
        left.append("hyprland/window")
    left.append("cffi/poppy-menu")
    # Desktop dots sit on the right, with the other marks, so the menus have
    # the left side to themselves and nothing ends up behind the camera notch.
    right = ["hyprland/workspaces"] if tb["showDesktopDots"] else []
    right += ["tray", "network", "bluetooth", "wireplumber", "battery"]
    if cc:
        right += ["custom/notifications", "custom/controlcenter"]
    right.append("clock")

    date = "%a %b %-d  " if tb["showDate"] else "%a "
    clock = ("%H:%M" if tb["clock24Hour"] else "%-I:%M") + (":%S" if tb["showSeconds"] else "") + \
        ("" if tb["clock24Hour"] else " %p")
    pct = "{capacity}%" if tb["showBatteryPercent"] else " "

    config = {
        "layer": "top",
        "position": "top",
        "height": t["barHeight"],  # fills the strip beside the notch at 2x
        "spacing": sp["xs"],
        "modules-left": left,
        "modules-center": [],
        "modules-right": right,
        "custom/logo": {
            "format": " " if glyph.exists() else ICON["logo"],
            "tooltip": False,
            "on-click": "aurora-controlcenter --menu",
        },
        # The app's name, bold, as on macOS. Clicking it opens the app's menu.
        "hyprland/window": {"format": "{class}", "rewrite": _bar_names(), "max-length": 24, "tooltip": False,
                            "on-click": "aurora-controlcenter --app-menu"},
        "hyprland/workspaces": {"format": "{icon}", "format-icons": {"default": "●", "active": "●"}},
        "tray": {"icon-size": 16, "spacing": sp["sm"]},
        "network": {
            "format-wifi": " ", "format-ethernet": " ", "format-linked": " ",
            "format-disconnected": " ", "format-disabled": " ", "tooltip": False,
            # One, two or three arcs lit (class s1, s2, s3), from the signal strength.
            "states": {"s1": 0, "s2": 40, "s3": 70},
            "on-click": menu("wifi", "wifi"),
            "on-click-right": settings_page("wifi"),
        },
        "bluetooth": {
            "format": " ", "format-off": " ", "format-disabled": " ", "format-connected": " ",
            "format-no-controller": "", "tooltip": False,
            "on-click": menu("bluetooth", "bluetooth"),
            "on-click-right": settings_page("bluetooth"),
        },
        "wireplumber": {
            "format": " ", "format-muted": " ", "tooltip": False,
            "on-click": menu("sound", "sound"),
            "on-click-right": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
            "scroll-step": 5,
        },
        "battery": {
            # The number, then the outline with the charge in it (design:
            # Battery). The state picks the drawing: the lowest level >= charge.
            "format": pct, "format-charging": pct, "format-plugged": pct, "format-full": pct,
            "states": {f"b{n}": n for n in range(0, 101, 10)}, "tooltip": False,
            "on-click": menu("battery", "battery"),
            "on-click-right": settings_page("battery"),
        },
        # The bell only shows when there's something to see, or Do Not Disturb is on.
        # The Control Center nudges it (SIGRTMIN+9) when the count or Do Not Disturb changes.
        "custom/notifications": {
            "exec": "aurora-desktop status notifications", "return-type": "json", "tooltip": False,
            "interval": "once", "signal": 9,
            "on-click": controlcenter + " --notifications",
            "on-click-right": "aurora-desktop switch dnd",
        },
        "custom/controlcenter": {
            "format": " ", "tooltip": False,
            "on-click": controlcenter,
        },
        "clock": {
            "format": "{:" + (date + clock).replace("%-d", "%e").replace("%-I", "%I") + "}",
            "interval": 1 if tb["showSeconds"] else 60,
            "tooltip": False,
            "on-click": controlcenter + " --calendar" if cc else "",
            "on-click-right": controlcenter + " --playing" if cc and tb["mediaNotch"] else "",
        },
    }

    # The menus stop before the camera notch on the built-in screen.
    scale = s["display"]["scale"] if isinstance(s["display"]["scale"], (int, float)) and s["display"]["scale"] > 0 else 2
    # The camera notch (with a little room either side) and the screen it sits
    # on, from this Mac's entry in devices.json, in the bar's own pixels.
    dev = hw.device()
    config["cffi/poppy-menu"] = {"module_path": "@poppyMenuBar@",
                                 "notch": round(dev.get("notch", {}).get("width", 0) / scale),
                                 "notch-screen": round(dev["panel"]["width"] / scale)}
    pill_margin = (t["barHeight"] - t["control"]) // 2
    # Menu titles, and the poppy before them, get 10 px each side, so the words
    # sit 20 px apart as on macOS (the clock's padding is made the same way).
    title_pad = sp["md"] - 2
    transition = ("background-color {fast} {curve}, color {fast} {curve}".format(**t["motion"])
                  if s["motion"]["enabled"] else "none")
    # Text, dots and hover greys follow the bar's colour, so a light menu bar
    # gets dark text. Tray menus sit on the panels' colour instead.
    on_bar = core.on(t, "menuBar")
    css = core.gtk_colors(on_bar) + f"""
* {{
  font-family: "{t['font']}", "{t['iconFont']}", sans-serif;
  /* Menu-bar words: design type style `menu`, 500 weight. */
  font-size: 13.5px;
  font-weight: 500;
  min-height: 0;
  border: none;
  border-radius: 0;
  box-shadow: none;
  transition: {transition};
}}

window#waybar {{ background: {"alpha(@menuBar, 0.06)" if clear else "@menuBar"}; color: #{foreground}; }}
window#waybar.fullscreen {{ background: @menuBar; color: @menuBarText; }}
/* Both ends sit `edge` from the screen, like everything else. */
.modules-left {{ margin-left: {t['edge']}px; }}
.modules-right {{ margin-right: {t['edge']}px; }}

/* Every item is a pill, `control` px tall, that lights up under the pointer. */
#poppy-menu, #poppy-menu > menuitem {{ background: transparent; color: inherit; padding: 0; }}
#poppy-menu > menuitem, #custom-logo, #window, #tray, #network, #bluetooth, #wireplumber, #battery,
#custom-notifications, #custom-controlcenter, #clock {{
  padding: 0 {sp['sm']}px;
  margin: {pill_margin}px 0;
  border-radius: {t['radiusSmall']}px;
}}
#poppy-menu > menuitem {{ padding: 0 {title_pad}px; }}
#clock {{ padding: 0 {sp['md'] - 2}px; }}

#poppy-menu > menuitem:hover, #poppy-menu > menuitem:selected,
#custom-logo:hover, #window:hover, #network:hover, #bluetooth:hover, #wireplumber:hover, #battery:hover,
#custom-notifications:hover, #custom-controlcenter:hover, #clock:hover {{
  /* Only the colour: `background` would also reset the marks' pictures to
     repeat, which drew a row of Wi-Fi and battery marks under the pointer. */
  background-color: #{t['palette']['poppy-wash']}; color: #{t['palette']['on-poppy-wash']};
}}

#custom-logo {{ font-size: 16px; padding: 0 {title_pad}px; color: @accent; }}
""" + (f"""#custom-logo, #custom-logo:hover {{
  background-image: url("file://{poppy}");
  background-size: auto {sp['lg']}px;
  background-repeat: no-repeat;
  background-position: center;
  min-width: {sp['lg']}px;
}}
""" if glyph.exists() else "") + f"""#window {{ padding: 0 {sp['sm']}px; }}
#window, #window * {{ font-weight: 700; }}
window#waybar.empty #window {{ padding: 0; margin: 0; }}

#workspaces button {{
  min-width: 12px; padding: 0 3px; margin: {pill_margin}px 0;
  font-size: 9px; color: alpha(#{foreground}, .54);
  background: transparent; border-radius: {t['radiusSmall']}px;
}}
#workspaces button.active {{ color: #{t['palette']['lupine']}; background: alpha(@panels, .86); }}
#workspaces button:hover {{ background-color: #{t['palette']['poppy-wash']}; }}
/* Marks are small line drawings (BAR_GLYPHS), centred in their pill. */
#network, #bluetooth, #wireplumber, #custom-controlcenter, #custom-notifications.dnd {{
  background-repeat: no-repeat; background-position: center; min-width: {sp['lg']}px;
}}
#network.wifi {{ background-image: url("file://{marks}/wifi.svg"); }}
#network.wifi.s1 {{ background-image: url("file://{marks}/wifi-1.svg"); }}
#network.wifi.s2 {{ background-image: url("file://{marks}/wifi-2.svg"); }}
#network.wifi.s3 {{ background-image: url("file://{marks}/wifi-3.svg"); }}
#network.ethernet, #network.linked {{ background-image: url("file://{marks}/wired.svg"); }}
#network.disconnected, #network.disabled {{ background-image: url("file://{marks}/wifiOff.svg"); }}
#bluetooth {{ background-image: url("file://{marks}/bt.svg"); min-width: {sp['md']}px; }}
#bluetooth.off, #bluetooth.disabled {{ background-image: url("file://{marks}/btOff.svg"); }}
#wireplumber {{ background-image: url("file://{marks}/volume.svg"); }}
#wireplumber.muted {{ background-image: url("file://{marks}/muted.svg"); }}
#custom-controlcenter {{ background-image: url("file://{marks}/controlCenter.svg"); }}
/* Messages: the shooting star and how many wait; Do Not Disturb: the lily. */
#custom-notifications.notification {{
  background-image: url("file://{marks}/star.svg"); background-repeat: no-repeat;
  background-position: {sp['sm']}px 50%; padding-left: {sp['sm'] + sp['lg'] + sp['xs']}px;
}}
#custom-notifications.dnd {{ background-image: url("file://{marks}/dnd.svg"); }}
/* Battery: the number, then the outline (25 px wide) after a small gap. */
#battery {{
  background-repeat: no-repeat; background-position: right center;
  padding-right: {sp['sm'] + 25 + sp['xs']}px;
}}
#battery.b0 {{ background-image: url("file://{marks}/battery-0.svg"); }}
#battery.b10 {{ background-image: url("file://{marks}/battery-10.svg"); }}
#battery.b20 {{ background-image: url("file://{marks}/battery-20.svg"); }}
#battery.b30 {{ background-image: url("file://{marks}/battery-30.svg"); }}
#battery.b40 {{ background-image: url("file://{marks}/battery-40.svg"); }}
#battery.b50 {{ background-image: url("file://{marks}/battery-50.svg"); }}
#battery.b60 {{ background-image: url("file://{marks}/battery-60.svg"); }}
#battery.b70 {{ background-image: url("file://{marks}/battery-70.svg"); }}
#battery.b80 {{ background-image: url("file://{marks}/battery-80.svg"); }}
#battery.b90 {{ background-image: url("file://{marks}/battery-90.svg"); }}
#battery.b100 {{ background-image: url("file://{marks}/battery-100.svg"); }}
#battery.charging, #battery.plugged {{ background-image: url("file://{marks}/battery-charging.svg"); }}

{_context_css(t)}
"""

    d = core.STATE / "waybar"
    _write(d / "config.json", json.dumps(config, indent=2, ensure_ascii=False))
    _write(d / "style.css", _sharp_marks(css, marks))
    (d / "menu.xml").unlink(missing_ok=True)  # the  menu is now an Aurora popup


# --- Dock -------------------------------------------------------------------
#
# Hovering highlights an icon without moving it or its neighbours. Open apps
# get a small accent dot underneath.

DOT = """<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">{dots}</svg>"""


def _dots(n, color, vertical=False):
    r, gap = 2, 4
    span = n * 2 * r + (n - 1) * gap
    w, h = (8, 48) if vertical else (48, 8)
    dots = ""
    for i in range(n):
        along = (48 - span) / 2 + r + i * (2 * r + gap)
        cx, cy = (4, along) if vertical else (along, 4)
        dots += f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#{color}"/>'
    return DOT.format(w=w, h=h, dots=dots)


def dock(s, t):
    c = t["colors"]
    sp = t["space"]
    d = s["dock"]
    outer = t["radius-dock"]  # nested corners: icon radius + padding
    css = core.gtk_colors(core.on(t, "dock")) + f"""
/* Floats and is frosted (design: Dock): see-through paper over Hyprland's
   blur, edged by a hairline rather than a border. */
window {{
  background: alpha(@dock, {0.62 if s["appearance"]["blur"] else 1});
  border: 1px solid alpha(@text, 0.08);
  border-radius: {outer}px;
}}
#box {{ padding: {sp['xs']}px {sp['sm'] - sp['xs']}px; }}
button, image {{ background: none; border: none; box-shadow: none; outline: none; }}
button {{
  padding: {sp['xs']}px;
  margin: 0 {sp['xs'] // 2}px;
  border-radius: {t['radius']}px;
}}
button:active {{ background: alpha(@text, 0.2); }}
button:focus {{ box-shadow: none; }}
{_context_css(t)}
"""
    cfg = core.HOME / ".config" / "nwg-dock-hyprland"
    _write(cfg / "aurora.css", css)
    # The Dock's own Pin / Unpin menu edits this file. Write it only when
    # dock.pinned itself changed, so pins made in the Dock survive refreshes.
    pinned = "\n".join(d["pinned"]) + "\n"
    pin_file = core.HOME / ".cache" / "nwg-dock-pinned"
    last = core.STATE / "dock-pinned.last"
    if not pin_file.exists() or (last.exists() and last.read_text() != pinned):
        _write(pin_file, pinned)
    _write(last, pinned)
    _tidy_pins(pin_file)

    # Running-app dots: the Dock looks for its pictures in ~/.local/share first.
    images = core.HOME / ".local" / "share" / "nwg-dock-hyprland" / "images"
    for name, n, vertical in (("task-single", 1, False), ("task-multiple", 2, False),
                              ("task-single-vertical", 1, True), ("task-multiple-vertical", 2, True)):
        _write(images / f"{name}.svg", _dots(n, c["subtext"], vertical))
    for name in ("task-empty", "task-empty-vertical"):
        _write(images / f"{name}.svg", DOT.format(w=8, h=8, dots=""))
    _write(core.STATE / "app-library.svg", _app_library_icon(t))
    for name in ("grid.svg", "icon-missing.svg"):
        src = _dock_data() / "images" / name
        if src.exists() and not (images / name).exists():
            shutil.copy(src, images / name)


def _app_library_icon(t):
    """App Library in the Dock: nine seeds in the meadow's colours, in the
    chart order (design: Color), instead of a black grid."""
    p = t["palette"]
    order = ["poppy", "lupine", "goldfield", "baby-blue", "shooting-star", "bluebell",
             "paintbrush", "poppy-gold", "stem"]
    dots = "".join(f'<circle cx="{10 + 14 * (i % 3)}" cy="{10 + 14 * (i // 3)}" r="5.5" fill="#{p.get(k, "888888")}"/>'
                   for i, k in enumerate(order))
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48">{dots}</svg>'


def _tidy_pins(pin_file):
    """The Dock matches pins to windows case by case, and its Pin menu can
    save a window's class as "Google-chrome". Then the pinned icon and the
    open window show twice. Spell each pin as its app's own desktop ID
    (google-chrome, org.gnome.Nautilus), which is what windows report."""
    try:
        pins = pin_file.read_text().splitlines()
        from gi.repository import Gio
        ids = {a.get_id().removesuffix(".desktop") for a in Gio.AppInfo.get_all()
               if isinstance(a, Gio.DesktopAppInfo) and a.get_id()}
    except (OSError, ImportError):
        return
    by_lower = {}
    for ident in sorted(ids):
        by_lower.setdefault(ident.lower(), ident)
    tidy = []
    for pin in pins:
        pin = pin if pin in ids else by_lower.get(pin.lower(), pin)
        if pin and pin not in tidy:
            tidy.append(pin)
    if tidy != pins:
        _write(pin_file, "\n".join(tidy) + "\n")


def _dock_data():
    exe = shutil.which("nwg-dock-hyprland")
    from pathlib import Path
    return Path(exe).resolve().parent.parent / "share" / "nwg-dock-hyprland" if exe else Path("/nonexistent")


def dock_args(s, t=None):
    t = t or core.theme(s)
    d = s["dock"]
    args = [
        "-p", d["position"],
        "-i", str(int(d["iconSize"])),
        "-s", "aurora.css",
        "-c", "aurora-launchpad",
        "-ico", str(core.STATE / "app-library.svg"),
        "-lp", "start",
        "-g", "dev.aurora.Launchpad",
    ]
    margin = {"bottom": "-mb", "left": "-ml", "right": "-mr"}.get(d["position"], "-mb")
    args += [margin, str(t["edge"])]
    if d["autoHide"]:
        args += ["-d", "-hd", "30"]
    else:
        args += ["-x"]  # keep windows from going underneath
    return args


# --- Notifications ---------------------------------------------------------------
#
# With the Control Center on, it shows notifications itself (notifications.py):
# banners under the menu bar, and the list under its controls. mako is the
# plain fallback for when the Control Center is turned off.

def notifications(s, t):
    c = core.on(t, "panels")["colors"]
    sp = t["space"]
    edge = t["edge"]
    width = t["panelWidth"]
    r = t["radius"]
    # Plain notifications for when the Control Center is turned off.
    mako = f"""font={t['font']} 10
background-color=#{c['panels']}f2
text-color=#{c['text']}
border-color=#{c['surface']}
border-size=1
border-radius={r}
padding={sp['md']}
margin={edge}
outer-margin={edge - sp['xs']}
width={width}
max-icon-size=40
default-timeout=6000
anchor=top-right
layer=overlay

[urgency=critical]
border-color=#{c['red']}
default-timeout=0

[mode=do-not-disturb]
invisible=1
"""
    _write(core.STATE / "mako.conf", mako)


# --- Wallpaper, app search -----------------------------------------------------

def _image_width(path):
    """A PNG's or JPEG's width in pixels, read from its header (0 if unknown)."""
    try:
        with open(path, "rb") as f:
            data = f.read(65536)
    except OSError:
        return 0
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big")
    i = 2
    while data[:2] == b"\xff\xd8" and i + 9 < len(data):
        if data[i] != 0xFF:
            return 0
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):  # start of frame: height, then width
            return int.from_bytes(data[i + 7:i + 9], "big")
        i += 2 + length
    return 0


def wallpaper(s, t):
    path = core.wallpaper_path(s)
    text = "splash = false\nipc = true\n"
    if path:
        # A system wallpaper can come in a bigger @2x copy beside it. Screens
        # with more pixels than the picture get that copy, so they stay sharp;
        # the built-in screen gets the one made for it.
        sharp = path.parent / "@2x" / path.name
        if sharp.is_file():
            width = _image_width(path)
            for m in core.hyprctl_json("monitors") or []:
                if width and m.get("width", 0) > width:
                    text += f"\nwallpaper {{\n    monitor = {m['name']}\n    path = {sharp}\n    fit_mode = cover\n}}\n"
        text += f"\nwallpaper {{\n    monitor =\n    path = {path}\n    fit_mode = cover\n}}\n"
    _write(core.STATE / "hyprpaper.conf", text)


def lock_name(s):
    """The name on the lock screen: Settings → Lock Screen, else the account's
    full name, else the login name."""
    import pwd
    own = (s["lock"].get("name") or "").strip()
    if own:
        return own
    try:
        entry = pwd.getpwuid(os.getuid())
    except KeyError:
        return os.environ.get("USER", "")
    return entry.pw_gecos.split(",")[0].strip() or entry.pw_name


def lock_screen(s, t):
    """The lock screen (hyprlock): the wallpaper, your name and a password
    field, nothing else. hyprlock measures in screen pixels, so sizes are
    multiplied by the built-in screen's scale."""
    k = float(s["display"]["scale"] or 1)
    px = lambda n: round(n * k)
    sp = t["space"]
    path = core.wallpaper_path(s)
    # Text is markup, and "#" starts a comment in hyprlock's config.
    name = html.escape(lock_name(s)).replace("#", "##")
    motion = "true" if s["motion"]["enabled"] else "false"
    background = f"path = {path}" if path else f"color = rgb({t['colors']['base']})"
    # Skip fingerprint prompting when no print is enrolled so hyprlock doesn't
    # claim and hold the reader unnecessarily; keep password entry always on.
    fprint_on = "true" if core.hw.supported("touchid") and core.enrolled_fingerprints() is True else "false"
    style = s["lock"].get("style", "classic")
    # The lock screen is white words over a darkened picture in either theme,
    # so a wrong password uses careful-text as it reads on a dark ground.
    night = core.theme({**s, "appearance": {**s["appearance"], "theme": "dark"}})["palette"]
    t = {**t, "palette": {**t["palette"], "careful-text": night.get("careful-text", t["colors"]["red"])}}
    _write(core.STATE / "hyprlock.conf", f"""# Written by aurora-desktop. Edit settings.json instead.
general {{
    hide_cursor = false
    ignore_empty_input = true
}}

# Your password, or Touch ID once a finger is added in Settings.
auth {{
    pam {{
        enabled = true
    }}
    fingerprint {{
        enabled = {fprint_on}
        ready_message = Touch ID or enter password
        present_message = Hold still
    }}
}}

animations {{
    enabled = {motion}
    bezier = out, 0.22, 1, 0.36, 1
    animation = fadeIn, 1, 3, out
    animation = fadeOut, 1, 3, out
    animation = inputFieldDots, 1, 2, out
    animation = inputFieldColors, 1, 3, out
}}
""" + (_lock_poppy(s, t, background, px, fprint_on == "true") if style == "poppy"
       else _lock_hillside(s, t, background, px) if style == "hillside"
       else _lock_classic(name, t, background, px, sp)))


def _lock_classic(name, t, background, px, sp):
    """The wallpaper, your name and a password field. A wrong password turns
    the field's edge and words careful-text until you type (WrongPassword)."""
    careful = t["palette"].get("careful-text", t["colors"]["red"])
    return f"""
general {{
    fail_timeout = 8000
}}

# The wallpaper, softened a little so the name reads on any picture.
background {{
    monitor =
    {background}
    blur_passes = 2
    blur_size = {px(4)}
    brightness = 0.82
    vibrancy = 0.12
}}

label {{
    monitor =
    text = <span weight="600">{name}</span>
    color = rgba(ffffffff)
    font_family = {t['font']}
    font_size = {px(t['fontSize'] + 4)}
    shadow_passes = 2
    shadow_size = {px(3)}
    shadow_color = rgba(00000059)
    position = 0, {px(sp['xl'] * 4 + t['control'] + sp['md'])}
    halign = center
    valign = bottom
}}

input-field {{
    monitor =
    size = {px(t['panelWidth'] * 3 // 4)}, {px(t['control'] + sp['sm'])}
    rounding = -1
    outline_thickness = {px(2)}
    outer_color = rgba(ffffff00)
    inner_color = rgba(ffffff38)
    font_color = rgba(ffffffff)
    check_color = rgba(ffffff59)
    fail_color = rgba({careful}ff)
    capslock_color = rgba(ffffff59)
    font_family = {t['font']}
    placeholder_text = Enter Password
    fail_text = <span foreground="##{careful}">That’s not it. Try again.</span>
    fade_on_empty = false
    dots_size = 0.22
    dots_spacing = 0.4
    dots_center = true
    shadow_passes = 0
    position = 0, {px(sp['xl'] * 4)}
    halign = center
    valign = bottom
}}
"""


def _lock_hillside(s, t, background, px):
    """Hillside: the wallpaper left sharp, the date and the time at the top,
    a few flowers in the corner (Do Not Disturb, waiting notifications, the
    battery), the song playing at the bottom left, and the poppy, a greeting
    and the password field at the bottom. Soft dark fades behind the top and
    the bottom keep the words readable. Only counts are shown, never what a
    notification says."""
    from . import lockinfo
    sp = t["space"]
    p = t["palette"]
    careful = p.get("careful-text", t["colors"]["red"])
    night = lockinfo._night(s)["palette"]
    ink, soft = night["ink"], night["ink-soft"]
    # The fades are pictures (hyprlock can't fill a shape with one). Each is
    # stretched to its height and is wide enough for the built-in screen.
    # A picture that can't be drawn is left out; the screen still locks.
    try:
        lockinfo.shade(lockinfo.picture("shade-top"), night["paper"], [(0, 0.55), (1, 0)], 8)
        lockinfo.shade(lockinfo.picture("shade-bottom"), night["paper"], [(0, 0), (0.58, 0.86), (1, 0.95)], 4)
    except Exception as error:
        print(f"lock screen: no fades: {error}", file=sys.stderr)
    try:
        lockinfo.refresh(s)
    except Exception:  # no Pango here: the corner and the song start empty
        for name in ("status", "song"):
            try:
                lockinfo.blank(lockinfo.picture(name))
            except Exception:
                pass
    time_size, time_weight = lockinfo.type_style("lock-time")
    hour = "%-H" if s["topBar"].get("clock24Hour") else "%-I"
    clock = f"""cmd[update:5000] date +'<span weight="{time_weight}">{hour}:%M</span>'"""
    date_size = lockinfo.type_style("page-title")[0]
    hello_size = lockinfo.type_style("greeting")[0]
    logo = core.DESIGN / "Logos" / "poppy-logo.png"
    field_bottom = sp["xl"] * 4
    field_height = t["control"] + sp["xl"]
    hello_bottom = field_bottom + field_height + sp["md"]
    return f"""
general {{
    fail_timeout = 8000
}}

background {{
    monitor =
    {background}
    blur_passes = 0
    brightness = 0.9
}}

image {{
    monitor =
    path = {lockinfo.picture("shade-top")}
    size = {px(sp['xl'] * 10)}
    rounding = 0
    border_size = 0
    position = 0, 0
    halign = center
    valign = top
}}

image {{
    monitor =
    path = {lockinfo.picture("shade-bottom")}
    size = {px(sp['xl'] * 24)}
    rounding = 0
    border_size = 0
    position = 0, 0
    halign = center
    valign = bottom
}}

# Do Not Disturb, waiting notifications and the battery, redrawn by the
# greeting's command below; hyprlock looks for a new picture every 2 seconds.
image {{
    monitor =
    path = {lockinfo.picture("status")}
    size = {px(sp['xl'] + sp['xs'] / 2)}
    rounding = 0
    border_size = 0
    reload_time = 2
    position = -{px(sp['xl'] + sp['md'])}, -{px(sp['xl'])}
    halign = right
    valign = top
    zindex = 1
}}

label {{
    monitor =
    text = cmd[update:60000] date +"%A, %B %-d"
    color = rgba({ink}ff)
    font_family = {t['font']}
    font_size = {px(date_size)}
    shadow_passes = 2
    shadow_size = {px(3)}
    shadow_color = rgba(00000059)
    position = 0, -{px(sp['xl'] * 4 + sp['md'])}
    halign = center
    valign = top
    zindex = 1
}}

label {{
    monitor =
    text = {clock}
    color = rgba({ink}ff)
    font_family = {t['font']}
    font_size = {px(time_size)}
    shadow_passes = 2
    shadow_size = {px(4)}
    shadow_color = rgba(00000040)
    position = 0, -{px(sp['xl'] * 6)}
    halign = center
    valign = top
    zindex = 1
}}

image {{
    monitor =
    path = {lockinfo.picture("song")}
    size = {px(sp['xl'] + sp['md'])}
    rounding = 0
    border_size = 0
    reload_time = 2
    position = {px(sp['xl'] + sp['lg'])}, {px(sp['xl'] + sp['md'])}
    halign = left
    valign = bottom
    zindex = 1
}}

image {{
    monitor =
    path = {logo}
    size = {px(sp['xl'] * 3)}
    rounding = 0
    border_size = 0
    position = 0, {px(hello_bottom + hello_size + sp['xl'])}
    halign = center
    valign = bottom
    zindex = 1
}}

# The greeting. Its command also redraws the corner and the song.
label {{
    monitor =
    text = cmd[update:10000] aurora-desktop lock-info
    color = rgba({ink}ff)
    font_family = {t['font']}
    font_size = {px(hello_size)}
    shadow_passes = 2
    shadow_size = {px(3)}
    shadow_color = rgba(00000059)
    position = 0, {px(hello_bottom)}
    halign = center
    valign = bottom
    zindex = 1
}}

input-field {{
    monitor =
    size = {px(t['panelWidth'] + sp['md'] + sp['sm'])}, {px(field_height)}
    rounding = -1
    outline_thickness = {px(2)}
    outer_color = rgba({p.get('focus-ring', 'ffffff')}cc)
    inner_color = rgba({night['paper']}b8)
    font_color = rgba({ink}ff)
    check_color = rgba({p.get('lupine', 'ffffff')}ff)
    fail_color = rgba({careful}ff)
    capslock_color = rgba({soft}ff)
    font_family = {t['font']}
    placeholder_text = <span foreground="##{soft}">Enter Password</span>
    fail_text = <span foreground="##{careful}">That’s not it. Try again.</span>
    fade_on_empty = false
    dots_size = 0.22
    dots_spacing = 0.4
    dots_center = true
    shadow_passes = 0
    position = 0, {px(field_bottom)}
    halign = center
    valign = bottom
    zindex = 1
}}
"""


def _lock_poppy(s, t, background, px, finger):
    """Only the time, over a lightly blurred wallpaper. The field appears when
    you type. A wrong password turns its edge careful-text, and the
    words stay until you type again (WrongPassword spec). Our hyprlock also
    shakes the field once (plugins/hyprlock-touchid.patch)."""
    careful = t["palette"].get("careful-text", t["colors"]["red"])
    # Hours without a leading zero, and no AM/PM: just the time.
    clock = 'cmd[update:5000] date +"%-H:%M"' if s["topBar"].get("clock24Hour") else 'cmd[update:5000] date +"%-I:%M"'
    return f"""
general {{
    fail_timeout = 8000
}}

background {{
    monitor =
    {background}
    blur_passes = 1
    blur_size = {px(3)}
    brightness = 0.9
}}

label {{
    monitor =
    text = {clock}
    color = rgba(ffffffff)
    font_family = {t['font']}
    font_size = {px(t['fontSize'] * 6)}
    shadow_passes = 2
    shadow_size = {px(4)}
    shadow_color = rgba(00000040)
    position = 0, -{px(t['space']['xl'] * 5)}
    halign = center
    valign = top
}}

input-field {{
    monitor =
    size = {px(t['panelWidth'] * 3 // 4)}, {px(t['control'] + t['space']['sm'])}
    rounding = {px(t['radiusSmall'])}
    outline_thickness = {px(2)}
    outer_color = rgba(ffffff30)
    inner_color = rgba(ffffff38)
    font_color = rgba(ffffffff)
    check_color = rgba({t['palette'].get('lupine', 'ffffff')}cc)
    fail_color = rgba({careful}ff)
    capslock_color = rgba(ffffff59)
    font_family = {t['font']}
    placeholder_text = Enter Password
    fail_text = That’s not it. Try again.
    fade_on_empty = true
    fade_timeout = 4000
    dots_size = 0.22
    dots_spacing = 0.4
    dots_center = true
    shadow_passes = 0
    position = 0, {px(t['space']['xl'] * 5)}
    halign = center
    valign = bottom
}}
{_lock_hint(t, px, finger)}"""


def _lock_hint(t, px, finger):
    """What to do, at the bottom of the lock screen: the Touch ID sign with
    its words, or just the words when no finger is saved."""
    sp = t["space"]
    # Black words with a soft shadow would shout over a photograph; these are
    # quiet until you look for them.
    words = f"""
label {{
    monitor =
    text = {"$FPRINTPROMPT" if finger else "Type your password"}
    color = rgba(ffffffd9)
    font_family = {t['font']}
    font_size = {px(t['fontSize'])}
    shadow_passes = 2
    shadow_size = {px(3)}
    shadow_color = rgba(00000059)
    position = 0, {px(sp['xl'] + sp['sm'])}
    halign = center
    valign = bottom
}}
"""
    if not finger:
        return words
    from . import touchid
    size = px(sp["xl"] + sp["lg"])
    sign = core.STATE / "lock" / "touchid.png"
    touchid.png(sign, "ffffff", size)
    # Only our build of hyprlock knows how to shake a picture.
    shake = "    fprint_shake = 1\n" if (core.BRANDING / "hyprlock-touchid").exists() else ""
    return words + f"""
image {{
    monitor =
    path = {sign}
    size = {size}
    rounding = 0
    border_size = 0
{shake}    shadow_passes = 2
    shadow_size = {px(3)}
    shadow_color = rgba(00000040)
    position = 0, {px(sp['xl'] * 2 + sp['sm'])}
    halign = center
    valign = bottom
}}
"""


def fuzzel(s, t):
    """⌥⌘Space search and "are you sure?" prompts, in the popup style."""
    c = core.on(t, "panels")["colors"]
    sp = t["space"]
    _write(core.STATE / "fuzzel.ini", f"""[main]
font={t['font']}:size=10
icon-theme=Papirus-Dark
terminal=foot
prompt="  "
width=36
lines=8
horizontal-pad={sp['md']}
vertical-pad={sp['md']}
inner-pad={sp['sm']}
line-height={t['control']}
layer=overlay

[colors]
background={c['panels']}f2
text={c['text']}ff
prompt={c['subtext']}ff
input={c['text']}ff
match={c['accent']}ff
selection={c['surface']}ff
selection-text={c['text']}ff
selection-match={c['accent']}ff
border={c['surface']}ff

[border]
width=1
radius={t['radius']}
selection-radius={t['radius'] - sp['xs']}
""")


def nearest_gnome_accent(hexv):
    """Map an RGB hex accent to the nearest libadwaita accent.

    Built-in palette presets map directly to their matching GNOME accent name;
    arbitrary custom colours match by hue (low-saturation -> slate) so warm
    pastels like #fab387 map to orange rather than pink.
    """
    hexv = core._valid_hex(hexv, "7aa2f7")
    preset_map = {v.lstrip("#").lower(): ("slate" if k == "Graphite" else k.lower())
                  for k, v in core.defaults().get("accents", {}).items()}
    # Existing settings store the hex value, including presets retired when
    # the flower palette arrived. Keep their original GTK accent associations.
    preset_map.update({
        "7aa2f7": "blue", "cba6f7": "purple", "f5c2e7": "pink", "f38ba8": "red",
        "fab387": "orange", "f9e2af": "yellow", "a6e3a1": "green", "94e2d5": "teal",
        "9399b2": "slate",
    })
    if hexv in preset_map and preset_map[hexv] in GNOME_ACCENTS:
        return preset_map[hexv]
    r, g, b = (int(hexv[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.18:
        return "slate"

    def score(name):
        nr, ng, nb = (x / 255.0 for x in GNOME_ACCENTS[name])
        nh, ns, nv = colorsys.rgb_to_hsv(nr, ng, nb)
        if name == "slate":
            return 10.0  # only chosen when saturation is low above
        dh = min(abs(h - nh), 1.0 - abs(h - nh))
        return (dh * 6.0) ** 2 + (s - ns) ** 2 * 0.25 + (v - nv) ** 2 * 0.1

    return min(GNOME_ACCENTS, key=score)


def files_look(s, t):
    """The Files app's stylesheet and window buttons. Files loads both itself
    (nixos/nautilus/poppy-look.py) and again whenever they change."""
    _write(core.STATE / "files.css", files.css(s, t) if s["appearance"].get("recolorApps", True) else "")
    _write(core.STATE / "files.json", json.dumps({"buttons": controls.uses_header(s, "org.gnome.nautilus")}) + "\n")


def new_documents(s, t):
    """Files offers New Document only when there's a folder of blank ones to
    copy. Ours is out of sight, and an owner's own list of folders stays."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    blank = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "templates/Text Document.txt"
    folders = {"DESKTOP": "Desktop", "DOWNLOAD": "Downloads", "DOCUMENTS": "Documents", "MUSIC": "Music",
               "PICTURES": "Pictures", "VIDEOS": "Videos", "PUBLICSHARE": "Public"}
    listing = config / "user-dirs.dirs"
    if not listing.exists():
        lines = [f'XDG_{key}_DIR="$HOME/{name}"' for key, name in folders.items() if (Path.home() / name).is_dir()]
        _write(listing, "\n".join([*lines, f'XDG_TEMPLATES_DIR="{blank.parent}"']) + "\n")
        blank.parent.mkdir(parents=True, exist_ok=True)
        blank.touch()


def gtk_accent(s, t):
    """Give GTK 4 apps (Files, Settings) the nearest built-in accent colour."""
    if not shutil.which("dconf"):
        return
    scheme = "prefer-" + s["appearance"]["theme"]
    recolor = s["appearance"].get("recolorApps", True)
    # Only switch our own theme families. Leave unrelated user themes intact.
    # With recoloring off, other apps keep their own look and only follow light or dark.
    if recolor:
        path = "/org/gnome/desktop/interface/gtk-theme"
        current = core.run(["dconf", "read", path]).strip().strip("'")
        wanted = "adw-gtk3-dark" if scheme == "prefer-dark" else "adw-gtk3"
        if current in ("", "adw-gtk3", "adw-gtk3-dark") and current != wanted:
            core.ok(["dconf", "write", path, f"'{wanted}'"])
    # Our folders and file icons, or plain Papirus with recoloring off. An icon
    # theme the owner picked elsewhere stays.
    path = "/org/gnome/desktop/interface/icon-theme"
    current = core.run(["dconf", "read", path]).strip().strip("'")
    if current in ("", *files.PAPIRUS.values()) or files.OURS.fullmatch(current):
        icons = files.PAPIRUS[s["appearance"]["theme"]]
        if recolor:
            try:
                icons = files.icon_theme(s)
            except OSError as e:
                print(f"aurora-desktop: folder icons: {e}", file=sys.stderr)
        if current != icons:
            core.ok(["dconf", "write", path, f"'{icons}'"])
        files.clear_icon_themes(keep=icons)
    core.ok(["dconf", "write", "/org/gnome/desktop/interface/color-scheme", f"'{scheme}'"])
    core.ok(["dconf", "write", "/org/gnome/desktop/interface/enable-animations", str(s["motion"]["enabled"]).lower()])
    name = nearest_gnome_accent(t["colors"]["accent"]) if recolor else "blue"
    subprocess.run(["dconf", "write", "/org/gnome/desktop/interface/accent-color", f"'{name}'"],
                   check=False, stderr=subprocess.DEVNULL)
    # Written here too because a value saved earlier in the user's own dconf
    # would hide the system default.
    # Keep app toolbars usable without a second set of window controls.
    layout = ":" if s["windows"]["titleBars"] else "close,minimize,maximize:"
    subprocess.run(["dconf", "write", "/org/gnome/desktop/wm/preferences/button-layout", f"'{layout}'"],
                   check=False, stderr=subprocess.DEVNULL)


def clock_format(s, t):
    """Files and other GTK apps show times the way the menu bar does."""
    if not shutil.which("dconf"):
        return
    wanted = "'24h'" if s["topBar"].get("clock24Hour") else "'12h'"
    path = "/org/gnome/desktop/interface/clock-format"
    if core.run(["dconf", "read", path]).strip() != wanted:
        core.ok(["dconf", "write", path, wanted])


CHROME_PREFS = core.HOME / ".config" / "google-chrome" / "Default" / "Preferences"


def chrome_title_bar(s, t):
    """Chrome draws its own title bar unless told to use the system's.

    With our title bars on, Chrome uses ours, so its minimize button works.
    Chrome rewrites this file when it quits, so it's only changed while
    Chrome isn't running (at login, before Chrome starts).
    """
    if not shutil.which("google-chrome-stable") or subprocess.run(
            ["pgrep", "-f", "[/]chrome/chrome( |$)"], stdout=subprocess.DEVNULL).returncode == 0:
        return
    try:
        prefs = json.loads(CHROME_PREFS.read_text())
    except FileNotFoundError:
        # On first launch Chrome would otherwise also put a close button
        # on its tab strip. Never overwrite a profile created concurrently.
        if not controls.uses_header(s, "google-chrome"):
            try:
                CHROME_PREFS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(CHROME_PREFS, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w") as seed:
                    json.dump({"browser": {"custom_chrome_frame": False}}, seed)
            except OSError:
                pass
        return
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(prefs, dict) or not isinstance(prefs.get("browser", {}), dict):
        return
    browser = prefs.setdefault("browser", {})
    want = controls.uses_header(s, "google-chrome")
    if browser.get("custom_chrome_frame") == want:
        return
    browser["custom_chrome_frame"] = want
    try:
        preferences.atomic_write(CHROME_PREFS, json.dumps(prefs, separators=(",", ":")))
    except OSError:
        pass  # A read-only browser profile must not interrupt desktop startup.


def terminal_colours(s):
    """The Terminal's colours: warm paper after dark, in either theme, with the
    meadow's colours for programs that use the sixteen named ones."""
    p = core.theme({**s, "appearance": {**s["appearance"], "theme": "dark"}})["palette"]
    normal = [p["paper-raised"], p["paintbrush"], p["stem"], p["poppy-gold"], p["baby-blue"], p["shooting-star"],
              "5fb8ae", p["crepe"]]
    bright = [p["control-edge"], p["careful-text"], "8cc9a4", p["goldfield"], "8fb7f7", p["lupine-text"], "8fd6cd", p["ink"]]
    return {"background": p["paper"], "foreground": p["ink"], "selection-foreground": p["on-poppy"],
            "selection-background": p["poppy"], "urls": p["poppy-text"],
            **{f"regular{i}": c for i, c in enumerate(normal)}, **{f"bright{i}": c for i, c in enumerate(bright)}}


APP_LOOK_MARK = "/* Written by aurora-desktop so every app matches PoppyOS. Delete this line to keep your own file. */"


def _app_look(s, t, version):
    """The stylesheet for other people's GTK apps: our window buttons and our
    paper, ink and lines. Sizes and layouts stay the app's own."""
    c, p, sp = t["colors"], t["palette"], t["space"]
    paper = {
        "window_bg_color": p["paper"], "window_fg_color": p["ink"],
        "view_bg_color": p["paper-raised"], "view_fg_color": p["ink"],
        "headerbar_bg_color": p["paper"], "headerbar_fg_color": p["ink"], "headerbar_backdrop_color": p["paper"],
        "sidebar_bg_color": p["paper-side"], "sidebar_fg_color": p["ink"], "sidebar_backdrop_color": p["paper-side"],
        "secondary_sidebar_bg_color": p["paper-side"], "secondary_sidebar_fg_color": p["ink"],
        "card_bg_color": p["paper-raised"], "card_fg_color": p["ink"],
        "dialog_bg_color": p["paper"], "dialog_fg_color": p["ink"],
        "popover_bg_color": p["paper-raised"], "popover_fg_color": p["ink"],
        "accent_bg_color": c["accent"], "accent_fg_color": c["accentText"], "accent_color": p["poppy-text"],
        "destructive_bg_color": p["careful"], "destructive_fg_color": p["on-careful"],
    }
    if version == 4:
        colours = ":root {\n" + "".join(f"  --{k.replace('_', '-')}: #{v};\n" for k, v in paper.items()) + "}\n"
        button, face, each = "windowcontrols > button", "windowcontrols > button > image", "windowcontrols > button.{} > image"
        behind = "window:backdrop windowcontrols > button > image"
        row = f"windowcontrols {{ margin: 0 {sp['xs']}px; }}\n"
    else:
        colours = "".join(f"@define-color {k} #{v};\n" for k, v in paper.items())
        button = face = "headerbar button.titlebutton, .titlebar button.titlebutton"
        each = "headerbar button.titlebutton.{0}, .titlebar button.titlebutton.{0}"
        behind = "headerbar button.titlebutton:backdrop, .titlebar button.titlebutton:backdrop"
        row = ""
    # GTK 3 has no eight-digit colours.
    glyph = "rgba(0, 0, 0, 0.5)"
    round_ = (f"min-width: {sp['md']}px; min-height: {sp['md']}px; padding: 0; border-radius: 99px; border: none; "
              f"box-shadow: none; color: {glyph}; -gtk-icon-size: {sp['sm']}px;")
    if version == 3:
        round_ = round_.replace("-gtk-icon-size: 8px;", "") + f" margin: 0 {sp['xs']}px;"
    css = colours + row
    if version == 4:
        css += (f"{button} {{ min-width: {sp['md']}px; min-height: {sp['md']}px; padding: 0; "
                f"margin: 0 {sp['xs']}px; background: none; box-shadow: none; }}\n")
    css += f"{face} {{ {round_} }}\n"
    for name, colour in (("close", "close"), ("minimize", "minimize"), ("maximize", "zoom")):
        css += f"{each.format(name)} {{ background: #{c[colour]}; }}\n"
    return css + f"{behind} {{ background: #{c['buttonIdle']}; color: transparent; }}\n"


def app_look(s, t):
    """~/.config/gtk-3.0 and gtk-4.0: read by an app when it starts. A file the
    owner made is left alone, and so is everything with recoloring off."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    for version in (3, 4):
        path = config / f"gtk-{version}.0/gtk.css"
        try:
            ours = path.read_text().startswith(APP_LOOK_MARK)
        except FileNotFoundError:
            ours = None
        except OSError:
            continue
        if ours is False:
            continue
        if s["appearance"].get("recolorApps", True):
            _write(path, f"{APP_LOOK_MARK}\n{_app_look(s, t, version)}")
        elif ours:
            path.unlink()


FOOT_MARK = "# Generated by aurora-desktop from settings.json"


def terminal(s, t):
    """The Terminal's look. A file the owner wrote themself stays as it is."""
    path = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "foot/foot.ini"
    try:
        if not path.read_text().startswith(FOOT_MARK):
            return
    except FileNotFoundError:
        pass
    except OSError:
        return
    sp = t["space"]
    c = terminal_colours(s)
    colours = "\n".join(f"{k}={v}" for k, v in c.items())
    _write(path, f"""{FOOT_MARK}
[main]
font=JetBrains Mono:size=11.5
dpi-aware=no
pad={sp['lg']}x{sp['md']}
initial-color-theme=dark
selection-target=clipboard

[scrollback]
lines=10000

[cursor]
style=beam
blink=yes
beam-thickness=1.6

[mouse]
hide-when-typing=yes

[colors-dark]
cursor={c['background']} {t['palette']['poppy']}
{colours}
""")


GENERATORS = {
    "hyprland": [hyprland, chrome_title_bar, terminal],
    "bar": [bar, fuzzel, clock_format],
    "dock": [dock],
    "notifications": [notifications],
    "wallpaper": [wallpaper],
    "idle": [lock_screen],
    "gtk": [files_look, gtk_accent, app_look, new_documents],
}


def generate(parts=None):
    s = core.load()
    t = core.theme(s)
    todo = [fn for part in parts or GENERATORS for fn in GENERATORS.get(part, [])]
    if parts and "hyprland" in parts and "gtk" not in parts:
        todo += GENERATORS["gtk"]
    # One part that can't write its settings must not leave the rest of the
    # desktop without theirs.
    failed = None
    for fn in todo:
        try:
            fn(s, t)
        except Exception as error:
            failed = failed or error
            print(f"aurora-desktop: {fn.__name__}: {error}", file=sys.stderr)
    if failed and len(todo) == 1:
        raise failed
    return s
