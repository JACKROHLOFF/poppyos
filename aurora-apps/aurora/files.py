"""The Files app's look: folder and file icons, and its stylesheet.

Files is GNOME's (Nautilus), so it can't import our theme. generate.py writes
what it needs instead: an icon theme in ~/.local/share/icons that every app
uses, and a stylesheet in our state folder that only Files loads, through
nixos/nautilus/poppy-look.py.
"""

import hashlib
import math
import os
import re
import shutil
from pathlib import Path

from . import core, preferences

ICONS = Path(os.environ.get("XDG_DATA_HOME", core.HOME / ".local" / "share")) / "icons"
OURS = re.compile(r"PoppyOS-(Light|Dark)-[0-9a-f]{8}")
PAPIRUS = {"light": "Papirus-Light", "dark": "Papirus-Dark"}


# -- Folders ----------------------------------------------------------------------------

# Every folder is the same pocket; its name says what's in it (design: Folder).
FOLDER_NAMES = """folder folder-open folder-drag-accept folder-visiting folder-documents folder-documents-open
folder-download folder-downloads folder-download-open folder-music folder-music-open folder-pictures
folder-pictures-open folder-videos folder-videos-open folder-publicshare folder-publicshare-open folder-public
folder-templates folder-templates-open folder-desktop folder-home folder-remote folder-remote-open folder-recent
folder-saved-search folder-projects folder-code folder-development folder-git folder-games folder-mail
folder-photo folder-sound folder-text folder-video folder-image folder-images folder-private
inode-directory user-home user-home-open user-desktop user-bookmarks""".split()


# -- Files ------------------------------------------------------------------------------

# A sheet of the paper that shows in a folder's pocket, with one small drawing
# in the meadow's colours saying what kind of file it is.
_SHEET = ('<path d="M29 8H61L80 27V85Q80 92 73 92H29Q22 92 22 85V15Q22 8 29 8Z" fill="url(#s)" '
          'stroke="#8a7d6b" stroke-opacity=".45" stroke-width="{w}"/>'
          '<path d="M61 8L80 27H67Q61 27 61 21Z" fill="url(#f)"/>')
_PARCEL = ('<rect x="14" y="22" width="72" height="64" rx="7" fill="url(#f)" stroke="#8a7d6b" stroke-opacity=".45" '
           'stroke-width="{w}"/><path d="M14 42H86V29Q86 22 79 22H21Q14 22 14 29Z" fill="url(#s)"/>')
_PAPER = ('<defs><linearGradient id="s" gradientUnits="userSpaceOnUse" x1="22" y1="4" x2="76" y2="98">'
          '<stop offset="0" stop-color="#fffefa"/><stop offset=".5" stop-color="#fbf5e8"/>'
          '<stop offset="1" stop-color="#eee3cf"/></linearGradient>'
          '<linearGradient id="f" gradientUnits="userSpaceOnUse" x1="22" y1="4" x2="76" y2="98">'
          '<stop offset="0" stop-color="#f6eedd"/><stop offset=".5" stop-color="#ecdfc8"/>'
          '<stop offset="1" stop-color="#dccbad"/></linearGradient></defs>')


def _line(d, color, width=4.5):
    return (f'<path d="{d}" fill="none" stroke="#{color}" stroke-width="{width}" stroke-linecap="round" '
            'stroke-linejoin="round"/>')


def _marks(p, small):
    """What's drawn on each kind of file. Small ones use fewer, thicker lines."""
    w = 8 if small else 4.5
    lilac = "a993e4"
    lines = "M36 50H66M36 68H58" if small else "M35 42H67M35 53H67M35 64H67M35 75H55"
    rest = "M36 68H62" if small else "M35 56H67M35 66H67M35 76H55"
    return {
        "blank": "",
        "text": _line(lines, lilac, w),
        "document": _line("M36 48H56" if small else "M35 42H54", p["poppy"], w + 1.5) + _line(rest, lilac, w),
        "pdf": _line("M37 72V44H46Q53 44 53 52Q53 60 46 60H37", p["paintbrush"], 9) if small else
               _line("M32 73V53H36Q42 53 42 59Q42 65 36 65H32M47.500 53V73H49.500Q57 73 57 63Q57 53 49.500 53ZM63 73V53H70M63 63H68.500",
                     p["paintbrush"], 4),
        "code": _line("M43 46L31 59L43 72M59 46L71 59L59 72", p["bluebell"], w + 1),
        "table": (f'<rect x="33" y="42" width="36" height="34" rx="3" fill="#{p["baby-blue"]}" fill-opacity=".22"/>'
                  + _line("M36 42H66Q69 42 69 45V73Q69 76 66 76H36Q33 76 33 73V45Q33 42 36 42ZM33 53H69M47 42V76"
                          + ("" if small else "M33 64.5H69"), p["baby-blue"], 6 if small else 3.2)),
        "slides": "".join(f'<rect x="{x}" y="{y}" width="9" height="{76 - y}" rx="2" fill="#{p[c]}"/>'
                          for x, y, c in ((34, 60, "poppy"), (47, 44, "lupine"), (60, 52, "goldfield"))),
        "image": (f'<circle cx="60" cy="46" r="{7 if small else 5.5}" fill="#{p["goldfield"]}"/>'
                  f'<path d="M31 76L44 54Q46 51 48.500 54L58 68L61 64.500Q63 62 65 64.500L72 76Z" fill="#{p["poppy"]}"/>'),
        "sound": (_line("M45 70V45L66 40V65", p["lupine"], w + .5)
                  + f'<ellipse cx="40" cy="70" rx="7" ry="5.5" fill="#{p["lupine"]}"/>'
                    f'<ellipse cx="61" cy="65" rx="7" ry="5.5" fill="#{p["lupine"]}"/>'),
        "video": (f'<path d="M41 45Q41 41 44.500 43L67 56.500Q70 58.500 67 60.500L44.500 74Q41 76 41 72Z" '
                  f'fill="#{p["shooting-star"]}"/>'),
        "font": _line("M36 74L51 42L66 74M41.500 63H60.500", "2b2620", w + .5),
        "program": _line("M36 48L46 58L36 68M52 70H66", "6d6457", w + .5),
        # A parcel tied with string.
        "archive": (f'<path d="M50 22V86M14 54H86" stroke="#{p["poppy"]}" stroke-width="{7 if small else 4}"/>'
                    + ("" if small else _line("M50 54Q38 38 34 46Q32 53 50 54Q62 38 66 46Q68 53 50 54", p["poppy"], 3.5))),
    }


FILE_NAMES = {
    "blank": "unknown application-x-generic application-octet-stream application-x-zerosize",
    "text": "text-x-generic text-plain text-x-log text-x-readme text-x-copying",
    "document": "x-office-document application-msword application-rtf text-markdown application-epub+zip "
                "application-vnd.oasis.opendocument.text "
                "application-vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application-pdf",
    "code": "text-x-script text-html text-css application-json application-xml text-xml application-javascript "
            "text-javascript text-x-python text-x-csrc text-x-chdr text-x-c++src text-rust text-x-go text-x-nix "
            "application-toml application-yaml",
    "table": "x-office-spreadsheet text-csv application-vnd.ms-excel application-vnd.oasis.opendocument.spreadsheet "
             "application-vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "slides": "x-office-presentation application-vnd.ms-powerpoint application-vnd.oasis.opendocument.presentation "
              "application-vnd.openxmlformats-officedocument.presentationml.presentation",
    "image": "image-x-generic image-svg+xml x-office-drawing",
    "sound": "audio-x-generic",
    "video": "video-x-generic",
    "font": "font-x-generic",
    "program": "application-x-executable application-x-shellscript",
    "archive": "package-x-generic application-zip application-x-tar application-x-compressed-tar application-gzip "
               "application-x-7z-compressed application-x-cd-image application-x-archive",
}


def file_svg(kind, p, small=False):
    """One kind of file, drawn with the light palette: paper is paper in the dark too."""
    base = (_PARCEL if kind == "archive" else _SHEET).format(w=3 if small else 1.4)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
            f"{_PAPER}{base}{_marks(p, small)[kind]}</svg>\n")


def star_svg(filled):
    """The star beside a file: an outline until it's starred. Papirus's is a
    solid one at a third of the strength, which GTK draws at full strength."""
    def points(scale):
        return [(8 + r * scale * math.sin(i * math.pi / 5), 8.4 - r * scale * math.cos(i * math.pi / 5))
                for i, r in enumerate((7.4, 3.3) * 5)]
    def path(dots):
        return "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in dots) + "Z"
    hole = "" if filled else path(points(0.74)[::-1])
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><path d="{path(points(1))}{hole}"/></svg>\n'


PLUS_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
            '<path d="M6.75 2.5h2.5v4.25h4.25v2.5H9.25v4.25h-2.5V9.25H2.5v-2.5h4.25Z"/></svg>\n')


# -- The icon theme ---------------------------------------------------------------------

# App icons drawn for PoppyOS (design/Icons), under the names apps ask the
# icon theme for. Apps PoppyOS draws in its own windows (ui.APP_ART) match.
APP_NAMES = {
    "files": "org.gnome.Nautilus system-file-manager",
    "web": "google-chrome",
    "terminal": "foot utilities-terminal",
    "settings": "dev.aurora.Settings preferences-system",
    "store": "gnome-software",
    "notes": "org.gnome.TextEditor",
    "photos": "org.gnome.Loupe",
    "music": "io.github.celluloid_player.Celluloid",
    "documents": "org.gnome.Papers",
    "timer": "alarm-timer",
    "monitor": "utilities-system-monitor",
    "calendar": "org.gnome.Calendar",
    "mail": "org.gnome.Geary",
    "calculator": "org.gnome.Calculator accessories-calculator",
    "camera": "org.gnome.Snapshot",
    "characters": "org.gnome.Characters",
    "printing": "cups",
    "installer": "system-software-install",
}

# Sizes are what you see, not pixels: on this Mac's screen GTK asks for 16 px
# "at 2x", so each size is listed for both scales.
SIZES = {"small": (16, 8, 23), "medium": (32, 24, 39), "large": (64, 40, 1024)}


def _index(mode):
    dirs = [(f"{size}{at}/{kind}", scale, context, *SIZES[size])
            for size in SIZES for at, scale in (("", 1), ("@2", 2))
            for kind, context in (("places", "Places"), ("mimetypes", "MimeTypes"))]
    dirs += [(f"symbolic{at}", scale, "Status", 16, 8, 512) for at, scale in (("", 1), ("@2", 2))]
    dirs += [(f"apps{at}", scale, "Applications", 64, 16, 1024) for at, scale in (("", 1), ("@2", 2))]
    return ("[Icon Theme]\nName=PoppyOS\nComment=Folders and files for PoppyOS\n"
            f"Inherits={PAPIRUS[mode]},Adwaita,hicolor\nExample=folder\n"
            f"Directories={','.join(d[0] for d in dirs)}\n\n"
            + "\n".join(f"[{name}]\nSize={size}\nScale={scale}\nMinSize={low}\nMaxSize={high}\n"
                        f"Type=Scalable\nContext={context}\n"
                        for name, scale, context, size, low, high in dirs))


def icon_theme(s):
    """Write the icon theme for the owner's folder colour and shape, and
    return its name. The name comes from what's drawn, so a change is a new
    theme: that is what makes open apps load the new icons."""
    mode = s["appearance"]["theme"]
    front, plain = core.folder_look(s)
    light = core.theme({**s, "appearance": {**s["appearance"], "theme": "light"}})["palette"]
    drawn = {}
    for size, (shown, _low, _high) in SIZES.items():
        drawn[f"{size}/places/folder.svg"] = core.folder_svg(front, shown, plain)
        for kind, names in FILE_NAMES.items():
            drawn[f"{size}/mimetypes/{names.split()[0]}.svg"] = file_svg(kind, light, size == "small")
        try:
            drawn[f"{size}/places/user-trash.svg"] = (core.DESIGN / "Icons" / "trash.svg").read_text()
        except OSError:
            pass  # the design files aren't installed: Papirus's bin shows instead
    for art, names in APP_NAMES.items():
        try:
            drawn[f"apps/{names.split()[0]}.svg"] = (core.DESIGN / "Icons" / f"{art}.svg").read_text()
        except OSError:
            pass  # the design files aren't installed: Papirus's icon shows instead
    drawn["symbolic/starred-symbolic.svg"] = star_svg(True)
    drawn["symbolic/non-starred-symbolic.svg"] = star_svg(False)
    # The green window button zooms, and says so with a plus, as the system
    # title bar does: not a square that means maximize.
    for name in ("window-maximize", "window-restore"):
        drawn[f"symbolic/{name}-symbolic.svg"] = PLUS_SVG
    drawn["index.theme"] = _index(mode)
    digest = hashlib.sha256("".join(k + v for k, v in sorted(drawn.items())).encode()
                            + repr((FOLDER_NAMES, FILE_NAMES, APP_NAMES)).encode()).hexdigest()[:8]
    name = f"PoppyOS-{mode.title()}-{digest}"
    target = ICONS / name
    if not (target / "index.theme").exists():
        # Built aside and moved in whole, so no app ever sees half a theme.
        ICONS.mkdir(parents=True, exist_ok=True)
        draft = ICONS / f".{name}.{os.getpid()}"
        shutil.rmtree(draft, ignore_errors=True)
        for path, text in drawn.items():
            (draft / path).parent.mkdir(parents=True, exist_ok=True)
            (draft / path).write_text(text)
        (draft / "symbolic@2").symlink_to("symbolic")
        (draft / "apps").mkdir(exist_ok=True)
        (draft / "apps@2").symlink_to("apps")
        for names in APP_NAMES.values():
            first, *others = names.split()
            if (draft / "apps" / f"{first}.svg").exists():
                for other in others:
                    (draft / "apps" / f"{other}.svg").symlink_to(f"{first}.svg")
        for size in SIZES:
            (draft / f"{size}@2").symlink_to(size)
            for other in FOLDER_NAMES[1:]:
                (draft / size / "places" / f"{other}.svg").symlink_to("folder.svg")
            if f"{size}/places/user-trash.svg" in drawn:
                (draft / size / "places" / "user-trash-full.svg").symlink_to("user-trash.svg")
            for names in FILE_NAMES.values():
                first, *others = names.split()
                for other in others:
                    (draft / size / "mimetypes" / f"{other}.svg").symlink_to(f"{first}.svg")
        shutil.rmtree(target, ignore_errors=True)
        try:
            draft.rename(target)
        except OSError:  # another refresh got there first
            shutil.rmtree(draft, ignore_errors=True)
    return name


def clear_icon_themes(keep=None):
    """Remove the icon themes we wrote earlier, and nothing else."""
    if ICONS.is_dir():
        for path in ICONS.iterdir():
            if OURS.fullmatch(path.name) and path.name != keep and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)


# -- The stylesheet ---------------------------------------------------------------------

def css(s, t):
    """Files in the design's paper, ink and type (docs/design)."""
    c, p, sp = t["colors"], t["palette"], t["space"]
    row = t["row"] + 2                       # 30 px: a sidebar row in an app window
    item = t["space-7"] - (2 * sp["xs"] if s["appearance"].get("density") == "compact" else 0)
    side, r, menu = t["space-6"], t["radius-row"], t["radius-menu"]
    poppy_edge, lupine_edge, careful_edge = (core.BUTTON_EDGES[k] for k in ("poppy", "lupine", "careful"))
    return core.gtk_colors(t) + f"""
:root {{
  --accent-bg-color: #{c['accent']};
  --accent-fg-color: #{c['accentText']};
  --accent-color: #{p['poppy-text']};
  --window-bg-color: #{p['paper']};
  --window-fg-color: #{p['ink']};
  --view-bg-color: #{p['paper']};
  --view-fg-color: #{p['ink']};
  --headerbar-bg-color: #{p['paper']};
  --headerbar-fg-color: #{p['ink']};
  --headerbar-backdrop-color: #{p['paper']};
  --headerbar-shade-color: #{p['line']};
  --sidebar-bg-color: #{p['paper-side']};
  --sidebar-fg-color: #{p['ink']};
  --sidebar-backdrop-color: #{p['paper-side']};
  --sidebar-border-color: #{p['line']};
  --sidebar-shade-color: #{p['line']};
  --card-bg-color: #{p['paper-raised']};
  --card-fg-color: #{p['ink']};
  --card-shade-color: #{p['line']};
  --popover-bg-color: #{p['paper-raised']};
  --popover-fg-color: #{p['ink']};
  --dialog-bg-color: #{p['paper']};
  --dialog-fg-color: #{p['ink']};
  --destructive-bg-color: #{p['careful']};
  --destructive-fg-color: #{p['on-careful']};
  --destructive-color: #{p['careful-text']};
  --error-color: #{p['careful-text']};
  --border-color: #{p['line-strong']};
}}

/* Type: body for words, tabular numbers. */
window, popover, tooltip {{ font-family: "{t['font']}", sans-serif; font-size: 13px; font-feature-settings: "tnum" 1; }}
.dim-label, .dimmed {{ opacity: 1; color: #{p['ink-soft']}; }}
.poppy-title {{ font-size: 25px; font-weight: 720; letter-spacing: -0.6px; margin: {sp['sm']}px {side}px {sp['md']}px; }}

/* Window buttons, on the sidebar. Gray on a window behind (design: Window). */
windowcontrols {{ margin: 0 {sp['xs']}px; }}
windowcontrols > button {{ min-width: {sp['md']}px; min-height: {sp['md']}px; padding: 0; margin: 0 {sp['xs']}px; background: none; box-shadow: none; }}
windowcontrols > button > image {{
  min-width: {sp['md']}px; min-height: {sp['md']}px; padding: 0; border-radius: 99px;
  color: #{core.BUTTON_GLYPH}; -gtk-icon-size: 8px;
}}
windowcontrols > button.close > image {{ background: #{c['close']}; }}
windowcontrols > button.minimize > image {{ background: #{c['minimize']}; }}
windowcontrols > button.maximize > image {{ background: #{c['zoom']}; }}
window:backdrop windowcontrols > button > image {{ background: #{c['buttonIdle']}; color: transparent; }}

/* No toolbar background: the bar is the window's own paper. */
headerbar {{ background: none; box-shadow: none; }}
headerbar .image-button:not(.close):not(.minimize):not(.maximize), headerbar menubutton > button, headerbar splitbutton > button {{
  border-radius: {r}px; min-width: {t['control']}px; min-height: {t['control']}px; padding: 0; color: #{p['ink-soft']};
}}
headerbar splitbutton > menubutton > button {{ min-width: 20px; }}
headerbar splitbutton > separator {{ opacity: 0; }}
headerbar splitbutton:not(.raised):not(.suggested-action):not(.destructive-action):not(.opaque), headerbar splitbutton:hover:not(.raised):not(.suggested-action):not(.destructive-action):not(.opaque),
headerbar splitbutton:checked:not(.raised):not(.suggested-action):not(.destructive-action):not(.opaque), headerbar splitbutton:active:not(.raised):not(.suggested-action):not(.destructive-action):not(.opaque),
headerbar splitbutton:focus-within:not(.raised):not(.suggested-action):not(.destructive-action):not(.opaque), headerbar splitbutton:not(:hover) > button {{ background: none; box-shadow: none; }}
headerbar .image-button:not(.close):not(.minimize):not(.maximize):hover, headerbar menubutton > button:hover, headerbar splitbutton > button:hover {{
  background: #{p['line']}; color: #{p['ink']};
}}
headerbar button:checked, headerbar menubutton > button:checked {{ background: #{p['poppy-wash']}; color: #{p['on-poppy-wash']}; }}
toolbarview > .top-bar .collapse-spacing {{ padding-top: 0; padding-bottom: 0; }}
headerbar, toolbarview > .top-bar .collapse-spacing headerbar {{ min-height: {t['control'] + sp['xl']}px; padding: 0; }}
dialog headerbar > windowhandle > box {{ padding: 0 {sp['md']}px; }}
dialog headerbar button.text-button {{ margin: {sp['md']}px 0; }}

/* The address: a path, so it's in the code face, and no box around it. */
.nautilus-pathbar {{ background: none; box-shadow: none; }}
.nautilus-path-button {{ font-family: "{t['fontMono']}", monospace; font-size: 12px; font-weight: 400; border-radius: {r}px; margin: 3px 0; }}
.nautilus-path-button label, .nautilus-path-button image {{ opacity: 1; color: #{p['ink-soft']}; }}
.nautilus-path-button.current-dir label, .nautilus-path-button.current-dir image {{ color: #{p['ink']}; font-weight: 400; }}
.nautilus-path-button:not(.current-dir):hover {{ background: #{p['line']}; }}
.nautilus-path-button:not(.current-dir):hover label {{ color: #{p['ink']}; }}
.nautilus-path-button:drop(active) {{ background: #{p['poppy-wash']}; box-shadow: none; }}

/* The sidebar: 30 px rows and no dividers. The current one is washed, with
   pigment drying darker at its edges, and bold, so it reads without colour. */
.navigation-sidebar {{ background: none; padding: {sp['sm']}px 10px; }}
.navigation-sidebar > row {{ min-height: {row}px; margin: 0 0 1px; padding: 0 9px; border-radius: {r}px; font-weight: 500; color: #{p['ink']}; }}
.navigation-sidebar .sidebar-revealer {{ padding: 0; }}
.navigation-sidebar > row image {{ color: #{p['ink-soft']}; }}
.navigation-sidebar > row:hover {{ background: #{p['line']}; }}
.navigation-sidebar > row:selected, .navigation-sidebar > row:selected:hover {{
  background-color: #{p['poppy-wash']};
  background-image: radial-gradient(ellipse at 78% 130%, alpha(#{p['poppy']}, 0.20), alpha(#{p['poppy']}, 0) 60%),
                    linear-gradient(100deg, alpha(#{p['poppy-gold']}, 0.16), alpha(#{p['poppy-gold']}, 0) 70%);
  box-shadow: inset 0 0 4px alpha(#{p['poppy']}, 0.42), inset 0 0 0 1px alpha(#{p['poppy']}, 0.14);
  color: #{p['on-poppy-wash']}; font-weight: 600;
}}
.navigation-sidebar > row:selected image {{ color: #{p['on-poppy-wash']}; }}
.navigation-sidebar > separator {{ background: none; min-height: {sp['sm']}px; margin: 0; }}
.navigation-sidebar > row .sidebar-button {{ min-width: 22px; min-height: 22px; padding: 0; border-radius: {sp['xs']}px; }}

/* Files and folders. */
.nautilus-list-view listview, .nautilus-grid-view gridview, .nautilus-network-view listview {{
  --accent-bg-color: #{c['accent']}; --accent-color: #{p['poppy-text']};
}}
.nautilus-grid-view gridview {{ padding: {sp['xs']}px {side - sp['sm']}px {side}px; border-spacing: {sp['xs']}px; }}
.nautilus-grid-view gridview > child, .nautilus-grid-view .nautilus-view-cell {{ border-radius: {t['radius-group']}px; }}
.nautilus-grid-view .nautilus-view-cell {{ font-weight: 500; }}
.nautilus-grid-view gridview > child:hover, .nautilus-list-view columnview > listview > row:hover,
.nautilus-network-view listview > row:hover {{ background: #{p['line']}; }}
.nautilus-grid-view gridview > child:selected, .nautilus-list-view columnview > listview > row:selected,
.nautilus-network-view listview > row:selected,
.nautilus-grid-view gridview > child:selected:hover, .nautilus-list-view columnview > listview > row:selected:hover {{
  background: #{p['poppy-wash']}; color: #{p['on-poppy-wash']};
}}
.nautilus-grid-view gridview > child:selected .nautilus-view-cell {{ font-weight: 600; }}
.nautilus-list-view row:selected .column-name-labels-box label {{ font-weight: 600; }}
row:selected .dim-label, gridview > child:selected .dim-label, row:selected button.star {{ color: #{p['on-poppy-wash']}; }}

.nautilus-list-view columnview {{ padding-left: {side - sp['sm']}px; padding-right: {side - sp['sm']}px; }}
.nautilus-list-view columnview > listview {{
  margin-left: -{side - sp['sm']}px; margin-right: -{side - sp['sm']}px; padding-top: {sp['xs']}px; border-spacing: 1px;
}}
.nautilus-list-view columnview > listview > row {{
  margin-left: {side - sp['sm']}px; margin-right: {side - sp['sm']}px; border-radius: {r}px; min-height: {item}px; padding: 0;
}}
.nautilus-list-view .nautilus-view-cell {{ padding: 0 {sp['sm']}px; }}
.nautilus-list-view .column-name-labels-box label:first-child {{ font-weight: 500; }}
.nautilus-list-view.compact columnview > listview {{ border-spacing: 1px; }}
.nautilus-list-view.compact columnview > listview > row {{ min-height: {t['row']}px; }}
.nautilus-list-view columnview > header {{ background: none; box-shadow: none; }}
.nautilus-list-view columnview > header > button {{
  background: none; padding: {sp['xs']}px {sp['sm']}px; font-size: 13px; font-weight: 600; color: #{p['ink-soft']};
}}
.nautilus-list-view columnview > header > button > box {{ font-size: 13px; font-weight: 600; color: inherit; }}
.nautilus-list-view columnview > header > button:hover {{ color: #{p['ink']}; }}
/* An empty star waits for the pointer; a filled one stays. */
button.star {{ color: #{p['ink-soft']}; opacity: 0; }}
row:hover button.star, button.star:focus-visible, button.star.starred {{ opacity: 1; }}
button.star.starred {{ color: #{p['poppy-text']}; }}

/* Pictures lie flat on the paper; folders and files carry their own light. */
.view .nautilus-image {{ filter: none; }}
.view .thumbnail, .nautilus-properties .thumbnail {{ border-radius: {sp['xs']}px; box-shadow: 0 0 0 1px #{p['line-strong']}; }}

/* Where something will land. */
gridview > child:drop(active), listview > row:drop(active), .navigation-sidebar > row:drop(active) {{
  background: #{p['poppy-wash']}; box-shadow: inset 0 0 0 2px #{p['poppy']};
}}
rubberband {{ background: alpha(#{p['poppy']}, 0.14); border: 1px solid alpha(#{p['poppy']}, 0.7); border-radius: {sp['xs']}px; }}

/* Menus: 27 px rows, washed under the pointer, in the menu's own type. */
popover > contents {{
  border-radius: {menu}px; border: 1px solid #{p['line-strong']}; background: #{p['paper-raised']};
  box-shadow: 0 10px 34px alpha(black, {0.26 if s['appearance']['theme'] == 'light' else 0.4}); color: #{p['ink']};
}}
popover.menu > contents {{ padding: 0; min-width: 216px; }}
popover.menu > contents > stack > box, popover.menu > contents > scrolledwindow > viewport > stack > box {{ padding: 5px; }}
popover.menu modelbutton {{
  min-height: 27px; padding: 0 10px; border-radius: 6px; font-size: 13.5px; font-weight: 500; color: #{p['ink']};
}}
popover.menu modelbutton:hover, popover.menu modelbutton:selected, popover.menu modelbutton:focus {{
  background: #{p['poppy-wash']}; color: #{p['on-poppy-wash']};
}}
popover.menu modelbutton:disabled {{ color: #{p['ink-soft']}; }}
popover.menu modelbutton accelerator {{ color: #{p['ink-soft']}; font-size: 12px; }}
popover.menu separator {{ margin: 5px 10px; background: #{p['line-strong']}; }}
popover.menu modelbutton.poppy-careful {{ color: #{p['careful-text']}; }}
tooltip {{ border-radius: {r}px; }}
tooltip.background {{ background: #{p['paper-raised']}; color: #{p['ink']}; box-shadow: 0 0 0 1px #{p['line-strong']}; }}

/* Buttons are warm paper with an edge. Poppy marks the next thing to do; a
   button beside a text field is lupine (design: Color). */
button.text-button, button.pill {{
  min-height: {t['control']}px; padding: 0 14px; border-radius: {r}px; font-weight: 550;
  background: #{p['button-paper']}; color: #{p['ink']}; box-shadow: inset 0 0 0 1px #{p['control-edge']};
}}
button.suggested-action {{ background: #{p['poppy']}; color: #{p['on-poppy']}; box-shadow: inset 0 0 0 1px #{poppy_edge}; }}
button.destructive-action {{ background: #{p['careful']}; color: #{p['on-careful']}; box-shadow: inset 0 0 0 1px #{careful_edge}; }}
button.poppy-typing, button.poppy-typing.suggested-action {{
  background: #{p['lupine']}; color: #{p['on-lupine']}; box-shadow: inset 0 0 0 1px #{lupine_edge};
}}
button.text-button:hover, button.pill:hover {{ filter: brightness(0.97); }}
button.text-button:active, button.pill:active {{ filter: brightness(0.94); }}
button.text-button:disabled, button.pill:disabled {{ opacity: 0.45; }}

entry, searchentry, .nautilus-query-editor {{
  min-height: 31px; border-radius: {r}px; background: #{p['paper-raised']}; color: #{p['ink']};
  box-shadow: inset 0 0 0 1px #{p['control-edge']};
}}
entry:focus-within, searchentry:focus-within, .nautilus-query-editor:focus-within {{
  outline: 2px solid #{p['focus-ring']}; outline-offset: 1px;
}}
button:focus-visible, tab:focus-visible, switch:focus-visible, row:focus-visible, gridview > child:focus-visible {{ outline: 2px solid #{p['focus-ring']}; outline-offset: -2px; }}
selection {{ background: alpha(#{p['lupine']}, 0.28); color: inherit; }}

/* Tabs, and the switches in Preferences. */
tabbar .box {{ background: none; box-shadow: none; padding: {sp['xs']}px {side - sp['sm']}px; }}
tabbar tab {{ border-radius: {r}px; min-height: {t['control']}px; font-weight: 500; color: #{p['ink-soft']}; }}
tabbar tab:hover {{ background: #{p['line']}; }}
tabbar tab:selected {{ background: #{p['poppy-wash']}; color: #{p['on-poppy-wash']}; font-weight: 600; }}
switch {{ background: #{p['line-strong']}; }}
switch:checked {{ background: #{c['accent']}; }}

/* Progress and disk space are lupine. */
progressbar > trough {{ background: #{p['line-strong']}; }}
progressbar > trough > progress {{ background: #{p['lupine']}; }}
.disk-space-used {{ color: #{p['lupine']}; }}
.disk-space-free {{ color: #{p['line-strong']}; }}

/* One box per group of settings. */
list.boxed-list, .boxed-list-separate > row {{ border-radius: {t['radius-group']}px; box-shadow: 0 0 0 1px #{p['line']}; background: #{p['paper-raised']}; }}

/* The note at the bottom: what's selected, or a copy in progress. */
.floating-bar {{
  background: #{p['paper-raised']}; color: #{p['ink']}; border-radius: {r}px; padding: {sp['xs']}px;
  box-shadow: 0 0 0 1px #{p['line-strong']}, 0 8px 16px alpha(#281604, 0.10);
}}
.floating-bar:backdrop {{ background: #{p['paper-raised']}; }}
toast {{
  background: #{p['paper-raised']}; color: #{p['ink']}; border-radius: {menu}px;
  box-shadow: 0 0 0 1px #{p['line-strong']}, 0 10px 34px alpha(black, {0.26 if s['appearance']['theme'] == 'light' else 0.4});
}}
statuspage > scrolledwindow > viewport > box > clamp > box > .icon {{ color: #{p['control-edge']}; opacity: 1; }}
statuspage .title {{ font-size: 21px; font-weight: 600; }}
"""
