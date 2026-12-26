"""Shared GTK pieces for Aurora's own apps: the look, motion and threads.

Settings, App Library and Control Center all import this, so they share one
stylesheet (accent colour, spacing, window buttons) and one feel of motion.
"""

from functools import lru_cache
import os
import subprocess
import threading

# The wrapper preloads gtk4-layer-shell (it must load before Wayland does) for
# the popups. Apps we open from here shouldn't inherit that.
os.environ.pop("LD_PRELOAD", None)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import core  # noqa: E402


def name_label(**props):
    """A label for a file or app name that may wrap onto a second line.
    A name breaks where it must, as on a Mac, without an added hyphen:
    "UI_Physics_Gui / de.txt", never "UI_Physic- / s_Guide.txt"."""
    label = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, **props)
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_insert_hyphens_new(False))
    label.set_attributes(attrs)
    return label

MOTION_SCALE = {"slow": 1.5, "normal": 1.0, "fast": 0.65}

# Fallback icon names when a window class differs from its .desktop file name.
ICON_FALLBACKS = {
    "google-chrome": "google-chrome",
    "google-chrome-stable": "google-chrome",
    "firefox": "firefox",
    "org.gnome.nautilus": "org.gnome.Nautilus",
    "nautilus": "org.gnome.Nautilus",
    "foot": "foot",
    "footclient": "foot",
    "org.gnome.loupe": "org.gnome.Loupe",
    "loupe": "org.gnome.Loupe",
    "io.github.celluloid_player.celluloid": "io.github.celluloid_player.Celluloid",
    "celluloid": "io.github.celluloid_player.Celluloid",
    "org.gnome.texteditor": "org.gnome.TextEditor",
    "gnome-text-editor": "org.gnome.TextEditor",
    "com.anthropic.claude": "claude-desktop",
    "claude": "claude-desktop",
    "claude-desktop": "claude-desktop",
    "chatgpt": "chatgpt",
    "antigravity": "antigravity",
    "dev.aurora.settings": "dev.aurora.Settings",
    "dev.aurora.monitor": "utilities-system-monitor",
    "dev.aurora.launchpad": "view-app-grid-symbolic",
    "dev.poppyos.store": "system-software-install-symbolic",
    "org.gnome.diskutility": "org.gnome.DiskUtility",
    "org.gnome.baobab": "org.gnome.baobab",
    "org.gnome.calculator": "org.gnome.Calculator",
    "org.gnome.fileroller": "org.gnome.FileRoller",
    "org.gnome.logs": "org.gnome.Logs",
    "org.gnome.papers": "org.gnome.Papers",
    "org.gnome.font-viewer": "org.gnome.font-viewer",
    "org.gnome.characters": "org.gnome.Characters",
    "org.gnome.seahorse.application": "org.gnome.seahorse.Application",
    "com.github.finefindus.eyedropper": "com.github.finefindus.eyedropper",
    "com.saivert.pwvucontrol": "com.saivert.pwvucontrol",
}


APP_ART = {
    "org.gnome.nautilus": "files", "foot": "terminal", "footclient": "terminal",
    "google-chrome": "web", "google-chrome-stable": "web", "dev.aurora.settings": "settings",
    "dev.poppyos.store": "store", "org.gnome.loupe": "photos",
    "org.gnome.texteditor": "notes", "org.gnome.calendar": "calendar",
    "io.github.celluloid_player.celluloid": "music", "org.gnome.geary": "mail",
    "org.gnome.calculator": "calculator", "org.gnome.snapshot": "camera",
    "org.gnome.characters": "characters", "org.gnome.papers": "documents",
    "dev.aurora.timer": "timer", "dev.aurora.monitor": "monitor", "cups": "printing", "poppy-installer": "installer",
}


def app_art(ident):
    name = APP_ART.get(ident.lower().removesuffix(".desktop"))
    if name:
        path = core.DESIGN / "Icons" / (name + ".svg")
        if path.is_file():
            return Gio.FileIcon.new(Gio.File.new_for_path(str(path)))


@lru_cache(maxsize=96)
def app_gicon(cls):
    """Best GIcon for a window class, matching installed .desktop entries."""
    raw = (cls or "").strip()
    low = raw.lower()
    art = app_art(low)
    if art:
        return art
    candidates = [raw, low]
    if low in ICON_FALLBACKS:
        candidates.append(ICON_FALLBACKS[low])
    for name in candidates:
        if not name:
            continue
        desktop = name if name.endswith(".desktop") else f"{name}.desktop"
        try:
            info = Gio.DesktopAppInfo.new(desktop)
        except TypeError:
            info = None
        if info and info.get_icon():
            return info.get_icon()
    try:
        for app in Gio.AppInfo.get_all():
            aid = (app.get_id() or "").lower()
            wm = (app.get_startup_wm_class() or "").lower() if isinstance(app, Gio.DesktopAppInfo) else ""
            if low and (wm == low or aid == f"{low}.desktop" or aid.endswith(f".{low}.desktop")):
                if app.get_icon():
                    return app.get_icon()
    except Exception:
        pass
    display = Gdk.Display.get_default()
    if display is not None:
        theme_obj = Gtk.IconTheme.get_for_display(display)
        for icon_name in (ICON_FALLBACKS.get(low), low, raw, "application-x-executable"):
            if icon_name and theme_obj.has_icon(icon_name):
                return Gio.ThemedIcon.new(icon_name)
    return Gio.ThemedIcon.new("application-x-executable")


def app_image(cls, size=32, css_classes=None):
    """A crisp HiDPI Gtk.Image for a window class."""
    img = Gtk.Image.new_from_gicon(app_gicon(cls))
    img.set_pixel_size(size)
    if css_classes:
        for c in css_classes:
            img.add_css_class(c)
    return img


def in_background(work, done):
    """Run work() on a thread, then done(result) back on the GTK thread."""
    def go():
        result = work()
        GLib.idle_add(lambda: (done(result), False)[1])
    threading.Thread(target=go, daemon=True).start()


def spring(settings, damping=0.82, stiffness=320.0):
    """Spring settings scaled by Settings → Animations → Speed.

    A spring that is `k` times slower needs 1/k² the stiffness.
    """
    k = MOTION_SCALE.get(settings["motion"]["speed"], 1.0)
    strength = {"quiet": 0.4, "gentle": 0.7, "lively": 1.0}[settings["motion"]["intensity"]]
    return Adw.SpringParams.new(1 - (1 - damping) * strength, 1.0, stiffness / (k * k))


def base_css(t):
    """What every Aurora app shares: accent, sizes, Mac window buttons, popup cards."""
    c, sp = t["colors"], t["space"]
    r = t["radius"]
    inner = max(sp["xs"], r - sp["xs"])  # nested corners: inner radius = outer radius - padding
    p = t["palette"]
    red_text = p["on-careful"]
    return core.gtk_colors(t) + f"""
:root {{
  --accent-bg-color: #{c['accent']};
  --accent-color: #{p['poppy-text']};
  --window-bg-color: @base;
  --window-fg-color: @text;
  --sidebar-bg-color: @mantle;
  --sidebar-fg-color: @text;
  --view-bg-color: @base;
  --view-fg-color: @text;
  --card-bg-color: @surface;
  --card-fg-color: @text;
  --popover-bg-color: @surface;
  --popover-fg-color: @text;
  --dialog-bg-color: @base;
  --dialog-fg-color: @text;
  --destructive-bg-color: #{p['careful']};
  --destructive-fg-color: #{p['on-careful']};
  --destructive-color: @red;
  --accent-fg-color: #{c['accentText']};
  --window-radius: {r}px;
}}
scale.poppy-slider trough, scale.poppy-slider highlight, scale.poppy-slider slider {{
  background: transparent; border-color: transparent; box-shadow: none;
}}
window, popover, label, entry, button {{ font-family: "{t['font']}", sans-serif; }}
window {{ font-size: 13px; font-feature-settings: "tnum" 1; }}
button.text-button, entry, searchentry {{
  background: @surfaceHigh; color: @text; border-radius: {t['radiusSmall']}px;
  box-shadow: inset 0 0 0 1px @overlay;
}}
entry, searchentry {{ background: @surface; }}
button.text-button {{ font-weight: 550; }}
/* No colour on hover, as in Files: the ink of the press is the response. */
button.text-button:hover {{ filter: brightness(0.97); }}
button.text-button:active {{ filter: brightness(0.94); }}
/* A filled button's edge is a shade darker than its fill (design: Button). */
button.suggested-action {{ background: @accent; color: @accentText; box-shadow: inset 0 0 0 1px #{core.button_edge(t, 'accent')}; }}
button.destructive-action {{ background: #{p['careful']}; color: #{p['on-careful']}; box-shadow: inset 0 0 0 1px #{core.button_edge(t, 'careful')}; }}
button.typing, progressbar progress, scale highlight {{ background: #{p['lupine']}; color: #{p['on-lupine']}; }}
button.typing {{ box-shadow: inset 0 0 0 1px #{core.button_edge(t, 'lupine')}; }}
/* `:focus` too: GTK marks every box around the control focus-visible as well,
   which drew the ring round whole dialogs. */
*:focus:focus-visible {{ outline: 2px solid #{p['focus-ring']}; outline-offset: 1px; }}
/* Only the control in use is ringed, never the card or field around it. */
window:focus-visible, .popup-card:focus-visible, .popup-card > *:focus-visible, text:focus-visible {{ outline: none; }}
/* A text field being typed in is ringed in lupine, never poppy (design: Color). */
entry:focus-within, searchentry:focus-within, spinbutton:focus-within {{
  /* It takes the edge's place: one line around the field, not two. */
  outline: 2px solid #{p['focus-ring']}; outline-offset: -1px; box-shadow: none;
}}
switch:checked {{ background: @accent; }}
/* Our own switch (switches.py) draws itself: no button behind it, anywhere. */
button.poppy-switch, button.poppy-switch:checked {{
  background: transparent; box-shadow: none; border: none; padding: {sp['xs']}px; min-height: {t['control'] - sp['xs']}px;
}}
button.poppy-switch:hover {{ background: alpha(@text, 0.05); }}
switch slider {{ background: @surface; }}
popover > contents {{ border-radius: {t['radius-menu']}px; }}
.numeric {{ font-feature-settings: "tnum" 1; }}

/* Window buttons: red, yellow, green circles that always show their symbol,
   12 px across with 8 px between them (design: Window). */
windowcontrols {{ margin: 0 {sp['xs']}px; }}
windowcontrols > button {{ min-width: {sp['md']}px; min-height: {sp['md']}px; padding: 0; margin: 0 {sp['xs']}px; background: none; box-shadow: none; }}
windowcontrols > button > image {{
  min-width: {sp['md']}px; min-height: {sp['md']}px; padding: 0; border-radius: 99px;
  color: #{core.BUTTON_GLYPH}; -gtk-icon-size: {sp['sm']}px;
}}
windowcontrols > button.close > image {{ background: #{c['close']}; }}
windowcontrols > button.minimize > image {{ background: #{c['minimize']}; }}
windowcontrols > button.maximize > image {{ background: #{c['zoom']}; }}
window:backdrop windowcontrols > button > image {{ background: #{c['buttonIdle']}; color: transparent; }}

/* Popups: a transparent full-screen layer holding one card. */
window.aurora-popup {{ background: transparent; }}
.popup-card {{
  background: alpha(@panels, 0.95);
  border: 1px solid #{p['line-strong']};
  border-radius: {t['radius-menu']}px;
  padding: {sp['xs']}px;
  color: @text;
  box-shadow: {t['shadow']['shadow-menu']};
}}
/* A question you must answer sits on plain paper: nothing shows through. */
.popup-card.question {{ background: alpha(@panels, 0.99); border-radius: {t['radius']}px; }}
.popup-card.solid {{ background: @panels; }}
.popup-card .section, .bar-menu .section {{ background: @surface; border-radius: {t['radius-group']}px; padding: {sp['sm']}px; }}
/* A row sits one inset inside the card, so its corners are the card's
   less that inset. */
.popup-card .row, .bar-menu .row {{
  min-height: {t['row']}px; padding: 0 {sp['sm']}px; border-radius: {t['radius-menu'] - sp['xs']}px;
  background: none; box-shadow: none; color: @text;
}}
.popup-card .row:hover, .popup-card .row:focus-visible, .bar-menu .row:hover, .bar-menu .row:focus-visible {{ background: #{p['poppy-wash']}; color: #{p['on-poppy-wash']}; }}
.popup-card separator, .bar-menu separator {{ background: #{p['line-strong']}; min-height: 1px; margin: {sp['xs']}px {sp['sm']}px; }}
.popup-card .title, .bar-menu .title {{ font-weight: 700; }}
.popup-card .dim, .bar-menu .dim {{ color: @subtext; }}

/* Centered macOS-style modal sheets (Shut Down, Restart, Log Out, Force Quit). */
.ask {{ padding: {sp['lg']}px {sp['md']}px {sp['md']}px; }}
.ask .ask-title {{ font-size: {t['fontSize'] + 2}px; font-weight: 700; }}
.ask .ask-body {{ color: @subtext; }}
.ask .ask-note {{ color: @subtext; font-size: {t['fontSize'] - 1}px; min-height: {sp['lg']}px; }}
.ask .ask-note.wrong {{ color: #{p['careful-text']}; }}
.ask passwordentry {{ min-height: {t['control'] + sp['xs']}px; border-radius: {t['radiusSmall']}px; }}
.ask button.text-button {{ min-height: {t['control'] + sp['xs']}px; }}
.dialog-sheet {{ padding: {sp['lg']}px; }}
.dialog-sheet .sheet-title {{ font-size: {t['fontSize'] + 3}px; font-weight: 600; }}
.dialog-sheet .sheet-body {{ color: @subtext; font-size: {t['fontSize'] - 1}px; }}
.dialog-btn {{
  min-height: {t['control'] + sp['xs']}px; padding: 0 {sp['lg']}px; border-radius: {inner}px;
  background: alpha(@surfaceHigh, 0.85); color: @text; font-weight: 500; box-shadow: none;
}}
.dialog-btn:hover {{ background: @surfaceHigh; }}
.dialog-btn.primary {{ background: @accent; color: @accentText; font-weight: 600; }}
.dialog-btn.destructive {{ background: #{p['careful']}; color: #{red_text}; font-weight: 600; }}
"""


def install_css(css):
    provider = Gtk.CssProvider()
    provider.load_from_string(css)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return provider


def sign(settings, name, word, size=16, indent=False):
    """A sign as the owner chose: its word, the flower beside the word, or,
    for the five fixed signs only, the flower alone with the word on pointing.
    Screen readers always get the word.

    indent: a word with no flower of its own, among words with flowers,
    keeps their indent instead of sitting further left."""
    mode = core.signs(settings)
    flower = core.SOLO_SIGNS.get(name)
    path = core.DESIGN / "Flowers" / f"{flower}.svg" if flower else None
    label = Gtk.Label(label=word, xalign=0)
    gap = core.theme(settings)["space"]["sm"]  # between an icon and its word
    if mode == "words" or not path or not path.is_file():
        if indent and mode == "both":
            box = Gtk.Box(spacing=gap)
            box.append(Gtk.Box(width_request=size))
            box.append(label)
            return box
        return label
    image = Gtk.Image.new_from_file(str(path))
    image.set_pixel_size(size)
    image.update_property([Gtk.AccessibleProperty.LABEL], [word])
    if mode == "flowers":
        image.set_tooltip_text(word)
        return image
    box = Gtk.Box(spacing=gap)
    box.append(image)
    box.append(label)
    return box


def header_bar(**props):
    """An Adw.HeaderBar whose red, yellow and green buttons work like everyone else's.

    GTK's own buttons ask the compositor, and Hyprland ignores a minimize
    request. So the buttons' actions are answered here, before they reach the
    window, and go through `aurora-desktop window` like Hyprland's title bars.
    """
    from . import controls
    app = Gio.Application.get_default()
    if app and not controls.uses_header(core.load(), app.get_application_id() or ""):
        props.update(show_start_title_buttons=False, show_end_title_buttons=False)
    bar = Adw.HeaderBar(**props)
    actions = Gio.SimpleActionGroup()
    for name, what in (("close", "close"), ("minimize", "minimize"), ("toggle-maximized", "zoom")):
        action = Gio.SimpleAction(name=name)
        if name == "close":
            action.connect("activate", lambda *_: bar.get_root().close())
        else:
            action.connect("activate", lambda *_, w=what: subprocess.Popen(
                ["aurora-desktop", "window", w], start_new_session=True))
        actions.add_action(action)
    bar.insert_action_group("window", actions)
    return bar


def start_app(surface=None):
    """Call from do_startup: dark style plus the shared stylesheet.

    surface: the colour the app's content sits on ("panels" for the popups),
    so its text is readable even when the owner picks a light colour.
    """
    light = core.load()["appearance"]["theme"] == "light"
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)
    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-decoration-layout", "close,minimize,maximize:")
    settings.set_property("gtk-enable-animations", core.load()["motion"]["enabled"])
    # Text drawn like macOS and like the rest of the desktop (fontconfig in
    # desktop.nix): smooth, unhinted, no coloured fringes. GTK 4.16+ only;
    # each screen keeps its own scale.
    if settings.find_property("gtk-font-rendering") and hasattr(Gtk, "FontRendering"):
        settings.set_property("gtk-font-rendering", Gtk.FontRendering.MANUAL)
        settings.set_property("gtk-hint-font-metrics", False)
        settings.set_property("gtk-xft-antialias", 1)
        settings.set_property("gtk-xft-hinting", 0)
        settings.set_property("gtk-xft-hintstyle", "hintnone")
        settings.set_property("gtk-xft-rgba", "none")
    t = core.theme()
    install_css(base_css(core.on(t, surface) if surface else t))
