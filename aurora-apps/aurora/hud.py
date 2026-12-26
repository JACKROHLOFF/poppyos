"""Non-intrusive, click-through live HUD overlay inside Control Center.

Renders three transient overlays without stealing keyboard or pointer focus:
  1. Hold-⌘Q countdown card (hyprland.lua owns the timer and force-quit)
  2. ⌘Tab App Switcher icon row (hyprland.lua owns selection and focus commit)
  3. On-screen indicators (OSD) for Volume, Brightness, Microphone, and Do Not Disturb
"""

from . import ui  # noqa: F401  (loads gtk4-layer-shell before GTK)

import cairo
from gi.repository import GLib, Gtk, Pango
from gi.repository import Gtk4LayerShell as Layer

from . import core, popup
from .core import osd_icon, switcher_slice

# hyprland.lua shows Hold-⌘Q 180 ms into the press and force-quits at 850 ms.
CMDQ_COUNTDOWN_US = 670_000
CMDQ_LINGER_MS = 900
SWITCHER_MAX_TILES = 9


def css(t):
    sp = t["space"]
    r = t["radius"]
    inner = max(sp["xs"], r - sp["xs"])
    return f"""
window.aurora-hud {{ background: transparent; }}
.hud-card {{
  background: alpha(@panels, 0.96);
  border: 1px solid alpha(@text, 0.14);
  border-radius: {t['radius-menu']}px;
  padding: {sp['md']}px {sp['lg']}px;
  color: @text;
  box-shadow: {t['shadow']['shadow-menu']};
}}
.hud-card.compact {{
  border-radius: {t['radiusSmall']}px;
  padding: {sp['sm'] + 2}px {sp['lg']}px;
}}
.hud-title {{ font-weight: 600; font-size: {t['fontSize'] + 1}px; }}
.hud-sub {{ color: @subtext; font-size: {t['fontSize'] - 1}px; font-feature-settings: "tnum" 1; }}
.hud-meter trough, .hud-meter progress {{
  min-height: 7px; border-radius: 7px; border: none;
}}
.hud-meter trough {{ background: alpha(@text, 0.18); }}
.hud-meter progress {{ background: #{t['palette']['lupine']}; }}
.hud-meter.danger progress {{ background: @red; }}
.switcher-tile {{
  border-radius: {inner}px;
  padding: {sp['sm']}px;
  background: transparent;
}}
.switcher-tile.selected {{
  background: alpha(@accent, 0.24);
  box-shadow: inset 0 0 0 2px @accent;
}}
"""


class LiveHud(Gtk.ApplicationWindow):
    """Focus-free, click-through overlay for Hold-⌘Q, ⌘Tab Switcher, and OSD pills."""

    def __init__(self, app):
        super().__init__(application=app, decorated=False, css_classes=["aurora-hud"])
        self.set_can_target(False)
        Layer.init_for_window(self)
        Layer.set_namespace(self, "aurora-notification")
        Layer.set_layer(self, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        Layer.set_exclusive_zone(self, -1)

        sp = core.theme()["space"]
        self.card = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=sp["sm"],
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            # The window must hold the card's whole shadow (shadow-menu is
            # 0 10px 34px): a smaller window cut it off in hard straight
            # edges around the pill.
            margin_top=sp["xl"],
            margin_bottom=sp["xl"] * 2,
            margin_start=sp["xl"] + sp["md"],
            margin_end=sp["xl"] + sp["md"],
            css_classes=["hud-card"],
        )
        self.card.set_can_target(False)
        self.set_child(self.card)
        self.connect("realize", self._make_click_through)
        self.connect("map", self._make_click_through)

        self.kind = None
        self.tiles = {}
        self.hide_timer = 0
        self.cmdq_tick = 0
        self.cmdq_press_seq = 0
        self.cmdq_released_seq = 0
        self.switcher_seq = 0
        self.switcher_hidden_seq = 0
        self.last_osd_ts = 0.0
        self.osd_icon_img = None
        self.osd_bar = None
        self.osd_label = None
        self.switcher_label = None

    def _make_click_through(self, *_):
        surf = self.get_surface()
        if surf is not None:
            surf.set_input_region(cairo.Region())

    def _cancel_hide(self):
        if self.hide_timer:
            GLib.source_remove(self.hide_timer)
            self.hide_timer = 0

    def _clear_card(self):
        if self.cmdq_tick:
            self.card.remove_tick_callback(self.cmdq_tick)
            self.cmdq_tick = 0
        self.tiles.clear()
        self.kind = None
        self.osd_icon_img = None
        self.osd_bar = None
        self.osd_label = None
        self.switcher_label = None
        while (child := self.card.get_first_child()):
            self.card.remove(child)

    def _present_at(self, bottom=False):
        monitor = popup.focused_monitor()[0]
        if monitor is not None:
            Layer.set_monitor(self, monitor)
        Layer.set_anchor(self, Layer.Edge.BOTTOM, bottom)
        Layer.set_anchor(self, Layer.Edge.TOP, False)
        Layer.set_anchor(self, Layer.Edge.LEFT, False)
        Layer.set_anchor(self, Layer.Edge.RIGHT, False)
        # 84 px from the screen's bottom to the pill, less the card's own
        # bottom margin (it grew to hold the shadow).
        sp = core.theme()["space"]
        Layer.set_margin(self, Layer.Edge.BOTTOM, 84 - (sp["xl"] * 2 - sp["lg"]) if bottom else 0)
        self.set_visible(True)
        self._make_click_through()

    def _hide_now(self):
        self._cancel_hide()
        self.set_visible(False)
        self._clear_card()
        return GLib.SOURCE_REMOVE

    def hide_after(self, ms=1100):
        self._cancel_hide()
        self.hide_timer = GLib.timeout_add(ms, self._hide_now)

    # -- Hold-⌘Q countdown card ------------------------------------------------

    def cmdq_press(self, cls, seq=0, graceful=False):
        # Sequence guard prevents a delayed show from flashing after key release.
        if seq and seq <= max(self.cmdq_released_seq, self.cmdq_press_seq):
            return
        if seq:
            self.cmdq_press_seq = seq
        self._cancel_hide()
        self._clear_card()
        self.kind = "cmdq"
        self.card.set_css_classes(["hud-card"])
        sp = core.theme()["space"]
        row = Gtk.Box(spacing=sp["md"], valign=Gtk.Align.CENTER)
        row.append(ui.app_image(cls, size=36))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        col.append(Gtk.Label(
            label="Hold ⌘Q to Quit Codex" if graceful else f"Hold ⌘Q to Force Quit {core.app_name(cls)}",
            xalign=0,
            css_classes=["hud-title"],
        ))
        col.append(Gtk.Label(label="Let go to cancel", xalign=0, css_classes=["hud-sub"]))
        row.append(col)
        self.card.append(row)
        bar = Gtk.ProgressBar(css_classes=["hud-meter", "danger"])
        bar.set_size_request(280, -1)
        bar.set_fraction(0.0)
        self.card.append(bar)
        self._present_at(bottom=False)
        start = GLib.get_monotonic_time()

        def countdown(_widget, clock):
            frac = min(1.0, max(0.0, (clock.get_frame_time() - start) / CMDQ_COUNTDOWN_US))
            bar.set_fraction(frac)
            if frac >= 1.0:
                self.cmdq_tick = 0
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        self.cmdq_tick = self.card.add_tick_callback(countdown)
        self.hide_after(CMDQ_LINGER_MS)

    def cmdq_release(self, seq=0):
        if seq:
            self.cmdq_released_seq = max(self.cmdq_released_seq, seq)
        if self.kind == "cmdq" and (not seq or seq >= self.cmdq_press_seq):
            self._hide_now()

    # -- ⌘Tab App Switcher -----------------------------------------------------

    def show_switcher(self, items, selected_address, seq=0):
        if self.kind == "cmdq":
            return
        if seq and seq <= max(self.switcher_hidden_seq, self.switcher_seq):
            return
        if seq:
            self.switcher_seq = seq
        index, page = switcher_slice(items, selected_address)
        if index is None:
            return
        if self.kind != "switcher" or list(self.tiles) != [item["address"] for item in page]:
            self._cancel_hide()
            self._clear_card()
            self.kind = "switcher"
            self.card.set_css_classes(["hud-card"])
            sp = core.theme()["space"]
            row = Gtk.Box(spacing=sp["sm"], halign=Gtk.Align.CENTER)
            for item in page:
                tile = Gtk.Box(css_classes=["switcher-tile"])
                tile.append(ui.app_image(item["class"], size=48))
                self.tiles[item["address"]] = tile
                row.append(tile)
            self.card.append(row)
            self.switcher_label = Gtk.Label(
                halign=Gtk.Align.CENTER,
                css_classes=["hud-title"],
                width_chars=16,
                max_width_chars=26,
                ellipsize=Pango.EllipsizeMode.END,
            )
            self.card.append(self.switcher_label)
            self._present_at(bottom=False)
        for addr, tile in self.tiles.items():
            if addr == selected_address:
                tile.add_css_class("selected")
            else:
                tile.remove_css_class("selected")
        self.switcher_label.set_label(core.app_name(items[index]["class"]))
        self.hide_after(5000)

    def hide_switcher(self, seq=0):
        if seq:
            self.switcher_hidden_seq = max(self.switcher_hidden_seq, seq)
        if self.kind == "switcher" and (not seq or seq >= self.switcher_seq):
            self._hide_now()

    # -- On-Screen Indicators (Volume, Brightness, Mic, Do Not Disturb) --------

    def show_osd(self, kind, value=0.0, muted=False, label="", ts=0.0):
        if self.kind in ("cmdq", "switcher"):
            return
        if ts and ts < self.last_osd_ts:
            return
        if ts:
            self.last_osd_ts = ts
        icon = osd_icon(kind, value, muted)
        fraction = 0.0 if muted else max(0.0, min(1.0, value / 100.0))
        if self.kind != kind:
            self._cancel_hide()
            self._clear_card()
            self.kind = kind
            self.card.set_css_classes(["hud-card", "compact"])
            sp = core.theme()["space"]
            row = Gtk.Box(spacing=sp["md"], valign=Gtk.Align.CENTER)
            self.osd_icon_img = Gtk.Image(pixel_size=22)
            row.append(self.osd_icon_img)
            if kind in ("volume", "brightness"):
                bar = Gtk.ProgressBar(css_classes=["hud-meter"], valign=Gtk.Align.CENTER)
                bar.set_size_request(164, -1)
                row.append(bar)
                self.osd_bar = bar
            self.osd_label = Gtk.Label(
                width_chars=6 if kind in ("volume", "brightness") else 0,
                xalign=1 if kind in ("volume", "brightness") else 0,
                css_classes=["hud-sub"],
            )
            row.append(self.osd_label)
            self.card.append(row)
            self._present_at(bottom=True)
        self.osd_icon_img.set_from_icon_name(icon)
        if self.osd_bar is not None:
            self.osd_bar.set_fraction(fraction)
            label = "Muted" if muted else f"{round(value)}%"
        self.osd_label.set_label(label or "Do Not Disturb")
        self.hide_after(1200)

    def handle(self, msg):
        """Dispatch one JSON HUD message from hyprland.lua or aurora-desktop."""
        op = msg.get("op")
        if op == "cmdq_press":
            self.cmdq_press(msg.get("class", ""), int(msg.get("seq", 0) or 0), msg.get("graceful", False))
        elif op == "cmdq_release":
            self.cmdq_release(int(msg.get("seq", 0) or 0))
        elif op == "switcher_show":
            self.show_switcher(msg.get("items") or [], msg.get("selected") or "", int(msg.get("seq", 0) or 0))
        elif op == "switcher_hide":
            self.hide_switcher(int(msg.get("seq", 0) or 0))
        elif op == "osd":
            self.show_osd(
                msg.get("kind", ""),
                float(msg.get("value", 0) or 0),
                bool(msg.get("muted", False)),
                msg.get("label", ""),
                float(msg.get("ts", 0) or 0),
            )
