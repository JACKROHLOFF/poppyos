"""Settings: the Mac-style settings app.

Choices that last (Dock, Menu Bar, Appearance, Trackpad...) go into
settings.json and apply right away through `aurora-desktop refresh`. Things
that change all the time (Wi-Fi, Bluetooth, volume, brightness) talk straight
to the services that run them. Preferences are private to this account.

    aurora-settings [--page DESTINATION]
    aurora-settings --preview-motion
    aurora-settings --setup [--if-new]

Search and --page use the same destinations, including optional General pages.
"""

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from . import ui  # noqa: F401  (sets up GTK)
from . import addons, battery, controls, core, display_preview, fold, generate, glyphs, ink, listmotion, navigation, shortwait, slider, studio, switches  # noqa: E402

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

APP_ID = "dev.aurora.Settings"
from .choices import SIGNS  # noqa: E402
from .touchsign import TouchSign  # noqa: E402


# --- helpers -------------------------------------------------------------------

from .core import ok, run, spawn  # noqa: E402
from .ui import in_background  # noqa: E402


def settings_css(t):
    c = t["colors"]
    return f"""
headerbar.flat {{ background: transparent; box-shadow: none; }}
.page-heading {{ font-size: 25px; font-weight: 720; letter-spacing: -0.6px; margin: {t['space']['xl'] - t['space']['xs']}px {t['space']['lg']}px {t['space']['sm']}px; }}
/* Under Hyprland's title bar the heading shares one line with the search field. */
.page-heading.beside-search {{ margin-top: 0; margin-bottom: 0; }}
/* Home's greeting: design type styles `greeting` and `body` in ink-soft. */
.greeting {{ font-size: 21px; font-weight: 600; }}
.greeting-line {{ font-size: 14px; color: @subtext; }}
.greeting-fine {{ color: @subtext; margin-top: 4px; }}
.navigation-sidebar row {{ min-height: {t['row'] + 2}px; border-radius: {t['radiusSmall']}px; padding: 0; margin: 0 {t['space']['md']}px 1px; }}
.navigation-sidebar row:selected {{ background: transparent; color: #{t['palette']['on-poppy-wash']}; font-weight: 600; }}
list.boxed-list {{ border-radius: 9px; box-shadow: 0 0 0 1px #{t['palette']['line']}; }}
list.boxed-list > row {{ min-height: {t['row'] + t['space']['md'] + 2}px; }}
/* Design: a settings row is space-7 (42 px) tall. libadwaita's own rows are
   50; a row with a second line still grows to fit it. Text-entry rows keep
   libadwaita's height, which their floating title needs. */
list.boxed-list > row:not(.entry) box.header {{ min-height: {t['row'] + t['space']['md'] + 2}px; }}
.swatch {{ min-width: 26px; min-height: 26px; border-radius: 99px; padding: 0; border: 2px solid transparent; }}
.swatch:checked {{ border-color: @text; }}
.wallpaper {{ border-radius: {t['radiusSmall']}px; padding: 3px; border: 2px solid transparent; background: none; }}
.wallpaper:checked {{ border-color: #{c['accent']}; }}
.wallpaper picture {{ border-radius: {t['radiusSmall'] - 2}px; }}
/* Clusters of related sections sit a little apart: no dividers (design: Sidebar). */
.navigation-sidebar row.cluster {{ margin-top: {t['space']['md']}px; }}
/* Home: At a Glance. One raised paper card per tile, never a box in a box. */
.glance {{ background: #{t['palette']['paper-raised']}; color: @text; border-radius: {t['radius-group']}px;
  box-shadow: 0 0 0 1px #{t['palette']['line']}; padding: {t['space']['md']}px {t['space']['lg']}px; min-height: {t['control'] * 3}px; }}
.glance:hover {{ box-shadow: 0 0 0 1px #{t['palette']['line-strong']}; }}
.glance:focus-visible {{ box-shadow: 0 0 0 2px #{t['palette']['focus-ring']}; }}
.update-card {{ padding: 4px 0 8px 0; }}
.update-title {{ font-size: 20px; font-weight: 700; color: @text; }}
.update-line {{ font-size: 14px; color: @subtext; }}
.glance-name {{ font-size: 12px; font-weight: 600; color: @subtext; }}
.glance-line {{ font-weight: 400; }}
.glance-value {{ font-size: 20px; font-weight: 650; letter-spacing: -0.3px; }}
.glance-line {{ font-size: 12px; color: @subtext; }}
levelbar.glance-bar block.filled {{ background: #{t['palette']['goldfield']}; }}
levelbar.glance-bar block.empty {{ background: #{t['palette']['line']}; }}
levelbar.glance-bar trough {{ min-height: 4px; }}
levelbar.glance-bar block {{ min-height: 4px; border-radius: 2px; }}
/* Date & Time: the system clock itself. */
.big-clock {{ font-size: 44px; font-weight: 600; letter-spacing: -1.2px; }}
.big-clock-date {{ font-size: 15px; color: @subtext; }}
/* Appearance: pick a theme by its look. */
.theme-card {{ background: none; padding: {t['space']['xs']}px; border-radius: {t['radius-group'] + t['space']['xs']}px;
  border: 2px solid transparent; }}
.theme-card:checked {{ border-color: #{c['accent']}; }}
.theme-card-name {{ font-weight: 600; margin-top: {t['space']['xs']}px; }}
"""


# --- pages ----------------------------------------------------------------------


def camera_roles(dump):
    """PipeWire node id to "denoised" or "raw", from pw-dump's JSON: the node
    aurora-camera-denoise publishes, and the Mac camera's own (apple-isp)."""
    try:
        objects = json.loads(dump or "[]")
    except ValueError:
        return {}
    roles = {}
    for o in objects if isinstance(objects, list) else ():
        props = ((o or {}).get("info") or {}).get("props") or {}
        if o.get("type") != "PipeWire:Interface:Node" or props.get("media.class") != "Video/Source":
            continue
        if props.get("aurora.camera-denoise") == "output":
            roles[o.get("id")] = "denoised"
        elif props.get("api.v4l2.cap.driver") == "apple-isp":
            roles[o.get("id")] = "raw"
    return roles

class SettingsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Settings", default_width=980, default_height=680)
        self.app = app
        self.s = core.load()
        self.pending_parts = set()
        self.pending_sliders = {}
        self.refresh_source = 0
        self.built = {}
        self._applying_limit = False
        self._fprint_busy = False

        self.toasts = Adw.ToastOverlay()
        self.banner = Adw.Banner(title="Apply the selected battery limit?",
                                 button_label="Apply…", revealed=False)
        self.banner.connect("button-clicked", lambda *_: self.apply_system())

        self.plugin, self.extra = navigation.load_plugin()
        self.pages = {**navigation.PAGES, **self.extra}
        sp = core.theme(self.s)["space"]
        self.search = Gtk.SearchEntry(placeholder_text="Search Settings", margin_start=sp["md"],
                                      margin_end=sp["md"], margin_bottom=sp["sm"])
        self.search.connect("search-changed", self._filter)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.search.connect("activate", self._first_result)
        self.search.connect("stop-search", lambda *_: self.search.set_text(""))
        self.sidebar = listmotion.List(css_classes=["navigation-sidebar"])
        self.sidebar.connect("row-activated", lambda _, row: self.show_page(row.page_id))
        self.sidebar.set_placeholder(Gtk.Label(label="No matching settings", css_classes=["dim-label"]))
        self._filter()
        side_view = Adw.ToolbarView()
        self.side_header = ui.header_bar(show_title=False, show_end_title_buttons=False)
        side_view.add_top_bar(self.side_header)
        side_view.add_top_bar(self.search)
        side_view.set_content(listmotion.scrolled(self.sidebar, lambda: self.s, vexpand=True))
        side_page = Adw.NavigationPage(title="Settings", child=side_view)

        self.stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False, transition_duration=150)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE if self.s["motion"]["enabled"]
                                       else Gtk.StackTransitionType.NONE)
        content_view = Adw.ToolbarView()
        header = ui.header_bar(show_start_title_buttons=False, show_end_title_buttons=False)
        self.back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back", visible=False)
        self.back.connect("clicked", lambda *_: self.show_page(self.section))
        header.pack_start(self.back)
        self.heading = Gtk.Label(css_classes=["page-heading"], xalign=0, hexpand=True)
        header.set_title_widget(self.heading)
        header.add_css_class("flat")
        self.side_header.add_css_class("flat")
        content_view.add_top_bar(header)
        content_view.add_top_bar(self.banner)
        content_view.set_content(self.stack)
        self.content_page = Adw.NavigationPage(title="Settings", child=content_view)

        split = Adw.NavigationSplitView(sidebar=side_page, content=self.content_page,
                                        min_sidebar_width=245, max_sidebar_width=280)
        self.toasts.set_child(split)
        self.set_content(ink.wrap(self.toasts, lambda: self.s))
        self.connect("close-request", self._on_close)
        self.section = "home"
        self._sync_controls()

    def _key(self, _, key, code, mods):
        if key == Gdk.KEY_f and mods & Gdk.ModifierType.CONTROL_MASK:
            self.search.grab_focus()
            self.search.select_region(0, -1)
            return True
        if key == Gdk.KEY_Left and mods & Gdk.ModifierType.ALT_MASK and self.back.get_visible():
            self.show_page(self.section)
            return True
        return False

    def _filter(self, *_):
        query = self.search.get_text().strip()
        self.sidebar.remove_all()
        self.rows = {}
        for pid, title, icon in navigation.results(query, self.pages) if query else (
                (k, *v) for k, v in navigation.SECTIONS.items()):
            sp = core.theme(self.s)["space"]
            box = Gtk.Box(spacing=sp["sm"], margin_top=sp["xs"], margin_bottom=sp["xs"],
                          margin_start=sp["md"], margin_end=sp["md"])
            # A flower sits beside its word where one has that job (design:
            # Flowers, Sidebar); every other section wears a drawn sign in
            # the same weight, never a black system icon. With signs set to
            # Words, the sidebar is words alone.
            if core.signs(self.s) != "words":
                box.append(glyphs.mark(pid, self.s) or Gtk.Box(width_request=18))
            box.append(Gtk.Label(label=title, xalign=0, ellipsize=3, hexpand=True, tooltip_text=title))
            row = ink.sidebar_row(box, lambda: self.s)
            row.page_id = pid
            if not query and pid in navigation.CLUSTERS:
                row.add_css_class("cluster")
            self.sidebar.append(row)
            self.rows[pid] = row
        if not query and hasattr(self, "section"):
            self.sidebar.select_row(self.rows[self.section])

    def _first_result(self, *_):
        if self.rows:
            self.show_page(next(iter(self.rows)))

    def _sync_controls(self):
        uses = controls.uses_header(self.s, APP_ID)
        self.side_header.set_show_start_title_buttons(uses)
        # Under Hyprland's own title bar this header would hold nothing and
        # only push the search field down; a small gap is enough there.
        self.side_header.set_visible(uses)
        self.search.set_margin_top(0 if uses else core.theme(self.s)["space"]["sm"])
        (self.heading.remove_css_class if uses else self.heading.add_css_class)("beside-search")

    def show_page(self, pid):
        pid, target, _ = navigation.TARGETS.get(pid, (pid, None, ""))
        if pid not in self.pages and pid not in navigation.SECTIONS:
            pid = "general"
        self.section = self.pages[pid].section if pid in self.pages else pid
        if self.search.get_text():
            self.search.set_text("")
            self._filter()
        self.sidebar.select_row(self.rows[self.section])
        # Refresh hot-pluggable hardware and changing streams when returning.
        if pid in {"home", "hardware", "displays", "windows", "datetime", "notifications"} and pid in self.built:
            self.stack.remove(self.built.pop(pid))
        self.back.set_visible(pid != self.section)
        self.back.set_tooltip_text("Back to " + navigation.SECTIONS[self.section][0])
        self.content_page.set_title(self.pages[pid].title if pid in self.pages else navigation.SECTIONS[pid][0])
        self.heading.set_text(self.content_page.get_title())
        if pid not in self.built:
            page = Adw.PreferencesPage()
            links = [item for item, dest in self.pages.items() if dest.section == pid]
            if links:
                group = self.group(page)
                for item in links:
                    dest = self.pages[item]
                    row = self.action(group, dest.title, lambda i=item: self.show_page(i), dest.subtitle)
                    row.add_prefix(glyphs.mark(item, self.s, 20) or Gtk.Image(icon_name=dest.icon))
            if pid in self.extra:
                try:
                    self.plugin.build_page(pid, page, self)
                except (Exception, SystemExit):
                    page = Adw.PreferencesPage()
                    self.action(self.group(page), "Couldn’t load this page", lambda: self._rebuild_page(pid),
                                "Try again", "view-refresh-symbolic")
            elif hasattr(self, f"page_{pid}"):
                getattr(self, f"page_{pid}")(page)
            self.built[pid] = page
            self.stack.add_named(page, pid)
        self.stack.set_visible_child_name(pid)
        page = self.built[pid]
        if pid == "bluetooth":
            self._scan()
        if target:
            page.add_tick_callback(self._reveal, target, iter(range(5)))
        else:
            page.scroll_to_top()

    def _reveal(self, page, _clock, title, retries):
        def find(widget):
            if isinstance(widget, (Adw.PreferencesGroup, Adw.PreferencesRow)) and widget.get_title() == title:
                return widget
            child = widget.get_first_child()
            while child:
                if match := find(child):
                    return match
                child = child.get_next_sibling()

        row = find(page)
        if not row:
            return False
        if not row.get_height():
            return page.get_mapped() and next(retries, None) is not None
        scroll = row.get_ancestor(Gtk.ScrolledWindow)
        if scroll:
            ok, rect = row.compute_bounds(scroll)
            if ok:
                adj = scroll.get_vadjustment()
                adj.set_value(adj.get_value() + rect.get_y() - 18)
        row.grab_focus()
        return False

    @property
    def window(self):
        return self

    def settings(self):
        return core.load()

    def open_destination(self, page_id):
        self.show_page(page_id)

    def get_window_control(self, app_id):
        return controls.get(app_id)

    def set_window_control(self, app_id, mode):
        try:
            controls.set_mode(app_id, mode)
        except (OSError, ValueError):
            self.toast("Couldn’t save window controls. Check the app ID and try again.")
            return
        self.s = core.load()
        self._sync_controls()
        if "windows" in self.built and self.stack.get_visible_child_name() != "windows":
            self.stack.remove(self.built.pop("windows"))
        self._refresh(["hyprland"])

    def _refresh(self, parts):
        # A last click may be followed immediately by closing Settings.
        self.app.hold()

        def done(result):
            self.app.release()
            if result.returncode:
                retry = Adw.Toast(title="Saved, but the desktop didn’t refresh", button_label="Retry")
                retry.connect("button-clicked", lambda *_: self._refresh(parts))
                self.toasts.add_toast(retry)
        in_background(lambda: ok(["aurora-desktop", "refresh", "--quiet", *parts]), done)

    def run_task(self, title, argv, env, on_done):
        from . import progress
        return progress.run_dialog(self, core.load, title, argv, env, on_done)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    # -- settings.json bindings -------------------------------------------------------

    def change(self, key, value, label=None):
        if key == battery.KEY:
            self.pending_limit = value
            self.banner.set_title("Apply the selected battery limit?")
            self.banner.set_revealed(True)
            return
        try:
            if core.get(self.s, key) == value:
                return
        except (KeyError, TypeError):
            pass  # a new entry, such as a newly connected display
        if key.startswith("display."):
            self.preview_display(key, value)
            return
        try:
            if key == "appearance.signs":
                core.set_signs(value)
            else:
                core.set_value(key, value)
        except (ValueError, OSError):
            self.toast("Could not save that setting. The previous value is still active.")
            return
        self.s = core.load()
        self._sync_controls()
        if key in ("appearance.flowers", "appearance.signs", "appearance.theme"):
            self._filter()
            # Signs drawn in the old colours, or none at all, wait on pages
            # built earlier; build those again when they are next opened.
            visible = self.stack.get_visible_child_name()
            for pid in [p for p in self.built if p != visible]:
                self.stack.remove(self.built.pop(pid))
        if key == "appearance.density":
            ui.install_css(ui.base_css(core.theme(self.s)) + settings_css(core.theme(self.s)))
        if key == "appearance.theme":
            Adw.StyleManager.get_default().set_color_scheme(
                Adw.ColorScheme.FORCE_LIGHT if value == "light" else Adw.ColorScheme.FORCE_DARK)
            ui.install_css(ui.base_css(core.theme(self.s)) + settings_css(core.theme(self.s)))
        if key == "motion.enabled":
            Gtk.Settings.get_default().set_property("gtk-enable-animations", value)
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE if value else Gtk.StackTransitionType.NONE)
        parts = core.parts_for(key)
        self.pending_parts.update(p for p in parts if p != "system")
        if self.refresh_source:
            GLib.source_remove(self.refresh_source)
        self.refresh_source = GLib.timeout_add(300, self._refresh_now)

    def _refresh_now(self):
        self.refresh_source = 0
        if self.pending_parts:
            self._refresh(sorted(self.pending_parts))
            self.pending_parts.clear()
        return False

    def switch(self, group, title, key, subtitle=None):
        active = bool(core.get(self.s, key))
        row = Adw.ActionRow(title=title, subtitle=subtitle or "")
        toggle = switches.toggle(title, active, lambda: self.s)
        row.add_suffix(toggle)
        row.set_activatable_widget(toggle)

        def save(button):
            self.change(key, button.get_active(), title)
            # A failed write leaves the previous setting in force.
            button.set_active(bool(core.get(self.s, key)))
            if key == "motion.enabled" and not self.s["motion"]["enabled"]:
                button.motion.stop()
                button.motion.snap()

        toggle.connect("toggled", save)
        group.add(row)
        return row

    def choice(self, group, title, key, options, subtitle=None):
        """options: list of (label, value)."""
        labels = [o[0] for o in options]
        values = [o[1] for o in options]
        current = core.get(self.s, key)
        row = Adw.ComboRow(title=title, subtitle=subtitle or "", model=Gtk.StringList.new(labels))
        if current in values:
            row.set_selected(values.index(current))
        row.connect("notify::selected", lambda r, _p: self.change(key, values[r.get_selected()], title))
        group.add(row)
        return row

    def action(self, group, title, on_activate, subtitle=None, icon="go-next-symbolic"):
        """A row that does something here, in this window."""
        row = Adw.ActionRow(use_markup=False, activatable=True)
        row.set_title(title)
        row.set_subtitle(subtitle or "")
        row.add_suffix(Gtk.Image(icon_name=icon))
        row.connect("activated", lambda *_: on_activate())
        group.add(row)
        return row

    def ask(self, heading, body, fields, answer, ok_label="OK"):
        """A small dialog with text fields: fields = [(label, is_password)]."""
        dialog = Adw.AlertDialog(heading=heading, body=body)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        entries = []
        for label, secret in fields:
            e = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True, placeholder_text=label) if secret \
                else Gtk.Entry(activates_default=True, placeholder_text=label)
            box.append(e)
            entries.append(e)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("ok", ok_label)
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.connect("response", lambda _d, r: r == "ok" and answer(*[e.get_text() for e in entries]))
        dialog.present(self)

    def clear(self, group, rows):
        for r in rows:
            group.remove(r)
        rows.clear()

    def slider(self, group, title, lo, hi, value, on_change, step=1, icon=None):
        row = Adw.ActionRow(title=title)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        scale.set_value(value)
        # A fixed width, so every slider in a group starts and ends in one
        # column whatever the length of its row's title.
        scale.set_size_request(core.theme(self.s)["panelWidth"]*3//4, -1)
        value_label = Gtk.Label(width_chars=6, xalign=1, css_classes=["numeric"])
        def update_value(sc):
            value_label.set_label(f"{sc.get_value():.0f}%" if hi == 100 else f"{sc.get_value():.2f}")
        if hi == 100:
            scale.get_adjustment().set_step_increment(5)
        scale.connect("value-changed", update_value)
        update_value(scale)
        scale.set_valign(Gtk.Align.CENTER)

        def commit():
            self.pending_sliders.pop(scale, None)
            on_change(scale.get_value())
            return False

        def changed(sc):
            if sc in self.pending_sliders:
                GLib.source_remove(self.pending_sliders[sc][0])
            self.pending_sliders[sc] = GLib.timeout_add(120, commit), commit
        scale.connect("value-changed", changed)
        if icon:
            row.add_prefix(Gtk.Image(icon_name=icon))
        track = slider.dress(scale, title, lambda: self.s)
        track.set_hexpand(False)
        row.add_suffix(track)
        row.add_suffix(value_label)
        group.add(row)
        return scale

    def group(self, page, title=None, description=None):
        g = Adw.PreferencesGroup(title=title or "", description=description or "")
        page.add(g)
        return g

    # -- Wi-Fi ---------------------------------------------------------------------

    def page_home(self, page):
        issues = []
        try:
            charge = int((battery.BAT / "capacity").read_text())
            if charge < 20:
                issues.append((f"Battery is low at {charge}%", "battery"))
        except (ValueError, OSError):
            pass
        if core.read_preferences()[1]:
            issues.append(("Saved preferences need attention", "doctor"))
        if run(["nmcli", "-t", "-f", "STATE", "general"]).strip() == "disconnected":
            issues.append(("You’re offline", "wifi"))
        # Design: Settings Home. One poppy beside a greeting; what needs you,
        # each with one button; then the Mac at a glance.
        art = ["poppy-above", "poppy-side", "poppy-closed", "poppy-bud"][min(len(issues), 3)]
        hour = GLib.DateTime.new_now_local().get_hour()
        part = "morning" if 5 <= hour < 12 else "afternoon" if hour < 18 else "evening"
        first = (self.s["lock"].get("name") or GLib.get_real_name() or "").split(" ")[0]
        hello = f"Good {part}, {first}" if first and first != "Unknown" else f"Good {part}"
        if issues:
            line = core.words(self.s, "Some things need your attention.", "Your Mac is nearly in full bloom.")
        else:
            line = core.words(self.s, "Nothing needs your attention.", "Your Mac is in full bloom.")

        sp = core.theme(self.s)["space"]
        top = Gtk.Box(spacing=sp["xl"] - sp["xs"], margin_top=sp["sm"], margin_bottom=sp["sm"])
        image = Gtk.Image.new_from_file(str(core.DESIGN / "Flowers" / (art + ".svg")))
        image.set_pixel_size(84)
        top.append(image)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=sp["xs"], valign=Gtk.Align.CENTER)
        words.append(Gtk.Label(label=hello, xalign=0, css_classes=["greeting"]))
        words.append(Gtk.Label(label=line, xalign=0, wrap=True, css_classes=["greeting-line"]))
        top.append(words)
        self.group(page).add(top)

        if issues:
            count = ["One thing needs", "Two things need", "Three things need"][min(len(issues), 3) - 1]
            group = self.group(page, f"{count} you")
            for title, dest in issues:
                self.action(group, title, lambda pid=dest: self.show_page(pid),
                            "Open " + self.pages.get(dest, navigation.PAGES["doctor"]).title
                            if dest in self.pages else "Open Battery")
        self._glance(page)

    # -- Home: At a Glance ------------------------------------------------------------

    def _glance(self, page):
        """Tiles for the things people check most, each opening its page.

        Each tile wears the flower that has that job (design: Flowers):
        lupine for the battery, bluebell for sound, goldfields for storage
        and evening primrose for dark mode. The rest wear a drawn sign.
        """
        g = self.group(page, "At a Glance")
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           min_children_per_line=2, max_children_per_line=3,
                           row_spacing=core.theme(self.s)["space"]["md"],
                           column_spacing=core.theme(self.s)["space"]["md"])
        g.add(flow)
        tiles = {}
        for key, name, dest in (("clock", "Date & Time", "datetime"), ("battery", "Battery", "battery"),
                                ("network", "Wi-Fi", "wifi"), ("sound", "Sound", "sound"),
                                ("storage", "Storage", "about"), ("look", "Appearance", "theme")):
            tiles[key] = self._tile(flow, name, dest)
        self._fill_clock(tiles["clock"])
        look = tiles["look"]
        dark = self.s["appearance"]["theme"] == "dark"
        accent = next((n for n, h in core.defaults()["accents"].items()
                       if h.lower() == core.theme(self.s)["colors"]["accent"]), "Your own color")
        self._set_tile(look, "Dark" if dark else "Light", f"{accent} accent", flower="evening-primrose")
        in_background(self._glance_facts, lambda facts: self._fill_glance(tiles, facts))

    def _tile(self, flow, name, dest):
        sp = core.theme(self.s)["space"]
        box = Gtk.Box(spacing=sp["md"])
        mark = Gtk.Stack(valign=Gtk.Align.CENTER, width_request=40)
        box.append(mark)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER, hexpand=True)
        label = Gtk.Label(label=name, xalign=0, css_classes=["glance-name"])
        value = Gtk.Label(label="…", xalign=0, ellipsize=3, css_classes=["glance-value", "numeric"])
        line = Gtk.Label(label="", xalign=0, ellipsize=3, css_classes=["glance-line"])
        bar = Gtk.LevelBar(css_classes=["glance-bar"], visible=False, margin_top=sp["xs"])
        for w in (label, value, line, bar):
            text.append(w)
        box.append(text)
        button = Gtk.Button(child=box, css_classes=["glance"], tooltip_text="Open " + name)
        button.connect("clicked", lambda *_: self.show_page(dest))
        button.parts = dict(mark=mark, value=value, line=line, bar=bar, name=name)
        flow.append(button)
        return button

    def _set_tile(self, tile, value, line, flower=None, glyph=None, texture=None, level=None):
        parts = tile.parts
        parts["value"].set_label(value)
        parts["line"].set_label(line)
        parts["line"].set_visible(bool(line))
        if level is not None:
            parts["bar"].set_value(level)
            parts["bar"].set_visible(True)
        child = parts["mark"].get_first_child()
        if child:
            parts["mark"].remove(child)
        img = None
        if core.signs(self.s) != "words":
            if texture is not None:
                img = Gtk.Image.new_from_paintable(texture)
                img.set_pixel_size(44)
            elif flower:
                img = glyphs.flower_image(flower, 36)
            elif glyph:
                img = glyphs.image(glyph, self.s, 32)
        parts["mark"].set_visible(img is not None)
        if img:
            parts["mark"].add_child(img)
        tile.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{parts['name']}: {value}. {line}"])

    def _fill_clock(self, tile):
        def tick():
            if tile.get_root() is None and tile.parts.get("ticked"):
                return False
            tile.parts["ticked"] = True
            now = GLib.DateTime.new_now_local()
            fmt = "%H:%M" if self.s["topBar"]["clock24Hour"] else "%-I:%M %p"
            zone = run(["timedatectl", "show", "-p", "Timezone", "--value"]).strip() if "zone" not in tile.parts else tile.parts["zone"]
            tile.parts["zone"] = zone
            self._set_tile(tile, now.format(fmt), now.format("%A, %B %-d"), glyph="clock")
            return True
        tick()
        GLib.timeout_add_seconds(20, tick)

    def _glance_facts(self):
        facts = {}
        dev = next((l.strip() for l in run(["upower", "-e"]).splitlines() if "battery" in l.lower()), None)
        info = run(["upower", "-i", dev]) if dev else ""
        field = lambda name: (re.search(rf"{name}:\s+(.+)", info) or [None, ""])[1].strip()
        facts["battery"] = (field("percentage"), field("state"), field("time to empty"), field("time to full"))
        wifi = [l.split(":", 1)[1] for l in run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"]).splitlines()
                if l.startswith("yes:")]
        facts["wifi"] = wifi[0] if wifi else None
        facts["online"] = run(["nmcli", "-t", "-f", "STATE", "general"]).strip()
        powered = "Powered: yes" in run(["bluetoothctl", "show"])
        devices = run(["bluetoothctl", "devices", "Connected"]).splitlines() if powered else []
        facts["bluetooth"] = (powered, [d.split(" ", 2)[2] for d in devices if d.count(" ") >= 2])
        facts["sound"] = core.volume()
        sinks = core.wpctl_nodes("Sinks")
        facts["output"] = next((n[1] for n in sinks if n[2]), None)
        df = run(["df", "-B1", "--output=size,avail", "/"]).splitlines()
        facts["storage"] = tuple(int(v) for v in df[-1].split()) if len(df) > 1 else None
        return facts

    def _fill_glance(self, tiles, facts):
        percent, state, empty, full = facts["battery"]
        try:
            value = float(percent.rstrip("%").replace(",", "."))
        except ValueError:
            value = None
        if value is None:
            self._set_tile(tiles["battery"], "—", "No battery found", flower="lupine")
        else:
            from . import lupine
            charging = state in ("charging", "pending-charge")
            if state == "fully-charged":
                line = "Fully charged"
            elif charging:
                line = "Charging" + (f", full in {full}" if full else "")
            else:
                line = "On battery" + (f", {empty} left" if empty else "")
            stage = max(1, min(7, round(value / 100 * 6) + 1))
            self._set_tile(tiles["battery"], f"{value:.0f}%", line, texture=lupine.artwork(stage))
        powered, connected = facts["bluetooth"]
        bt = ("Bluetooth: " + ", ".join(connected[:2])) if connected else ("Bluetooth on" if powered else "Bluetooth off")
        if facts["wifi"]:
            self._set_tile(tiles["network"], facts["wifi"], bt, glyph="wifi")
        else:
            self._set_tile(tiles["network"], "Not connected" if facts["online"] != "connected" else "Connected", bt, glyph="wifi")
        vol, muted = facts["sound"]
        self._set_tile(tiles["sound"], "Muted" if muted else f"{vol:.0f}%", facts["output"] or "No output device",
                       flower="bluebell")
        if facts["storage"]:
            size, free = facts["storage"]
            gb = lambda b: f"{b / 1e9:.0f} GB" if b < 1e12 else f"{b / 1e12:.2f} TB"
            self._set_tile(tiles["storage"], f"{gb(free)} free", f"of {gb(size)}", flower="goldfields",
                           level=(size - free) / size if size else 0)
        else:
            self._set_tile(tiles["storage"], "—", "Couldn’t read the disk", flower="goldfields")

    def page_wifi(self, page):
        g = self.group(page)
        on = run(["nmcli", "radio", "wifi"]).strip() == "enabled"
        power = switches.SwitchRow(lambda: self.s, title="Wi-Fi", active=on)
        g.add(power)

        self.wifi_group = self.group(page, "Networks")
        rescan = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                            tooltip_text="Look for networks")
        rescan.connect("clicked", lambda *_: self._load_networks(rescan=True))
        self.wifi_group.set_header_suffix(rescan)
        self.wifi_rows = [Adw.ActionRow(title="Looking for networks…", css_classes=["dim-label"])]
        self.wifi_group.add(self.wifi_rows[0])

        def toggled(row, _p):
            self._run_change(["nmcli", "radio", "wifi", "on" if row.get_active() else "off"])
            GLib.timeout_add(1500, lambda: (self._load_networks(), False)[1])
        power.connect("notify::active", toggled)

        other = self.group(page)
        self.action(other, "Join Other Network…", self._join_hidden, "For networks that don't show their name",
                    icon="list-add-symbolic")

        self.details_group = self.group(page, "This Connection")
        self.details_rows = []
        self.saved_group = self.group(page, "Known Networks", "Networks this Mac joins on its own.")
        self.saved_rows = []
        self._load_networks()
        self._load_saved()

    def _load_networks(self, rescan=False):
        self._wifi_query = request = object()

        def work():
            return core.wifi_networks(rescan)

        def done(nets):
            if request is not self._wifi_query:
                return
            for r in self.wifi_rows:
                self.wifi_group.remove(r)
            self.wifi_rows = []
            if not nets:
                r = Adw.ActionRow(title="No networks found", subtitle="Wi-Fi may be off")
                self.wifi_group.add(r)
                self.wifi_rows.append(r)
            for ssid, n in nets:
                sub = "Connected" if n["inuse"] else ("Secured" if n["security"] else "Open")
                r = Adw.ActionRow(title=GLib.markup_escape_text(ssid), subtitle=sub, activatable=not n["inuse"])
                r.add_prefix(Gtk.Image(icon_name=core.wifi_level(n["signal"])))
                if n["inuse"]:
                    r.add_suffix(Gtk.Image(icon_name="object-select-symbolic"))
                elif n["security"]:
                    r.add_suffix(Gtk.Image(icon_name="channel-secure-symbolic"))
                r.connect("activated", lambda _r, s=ssid, sec=bool(n["security"]): self._join(s, sec))
                self.wifi_group.add(r)
                self.wifi_rows.append(r)
        in_background(work, done)

    def _load_saved(self):
        def work():
            saved = core.wifi_saved()
            dev = next((l.split(":")[0] for l in run(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"]).splitlines()
                        if l.split(":")[1:2] == ["wifi"]), None)
            info = {}
            if dev:
                for l in run(["nmcli", "-t", "-f", "GENERAL.CONNECTION,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,GENERAL.HWADDR",
                              "device", "show", dev]).splitlines():
                    k, _, v = l.partition(":")
                    info.setdefault(k.split("[")[0], v.replace("\\:", ":"))
            return sorted(saved, key=str.lower), info

        def done(result):
            saved, info = result
            self.clear(self.saved_group, self.saved_rows)
            self.clear(self.details_group, self.details_rows)
            for title, key in (("Network", "GENERAL.CONNECTION"), ("IP address", "IP4.ADDRESS"),
                               ("Router", "IP4.GATEWAY"), ("DNS", "IP4.DNS"), ("Wi-Fi address", "GENERAL.HWADDR")):
                if info.get(key):
                    r = Adw.ActionRow(title=title, subtitle=info[key].split("/")[0], subtitle_selectable=True,
                                      css_classes=["property"])
                    self.details_group.add(r)
                    self.details_rows.append(r)
            self.details_group.set_visible(bool(self.details_rows))
            for name in saved:
                r = Adw.ActionRow(title=GLib.markup_escape_text(name))
                forget = Gtk.Button(label="Forget", valign=Gtk.Align.CENTER, css_classes=["flat"])
                forget.connect("clicked", lambda _b, n=name: self._forget(n))
                r.add_suffix(forget)
                self.saved_group.add(r)
                self.saved_rows.append(r)
            if not saved:
                r = Adw.ActionRow(title="None yet")
                self.saved_group.add(r)
                self.saved_rows.append(r)
        in_background(work, done)

    def _forget(self, name):
        dialog = Adw.AlertDialog(heading=f"Forget “{name}”?",
                                 body="This Mac won't join it on its own any more, and you'll need the password again.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("forget", "Forget")
        dialog.set_response_appearance("forget", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_d, r):
            if r == "forget":
                in_background(lambda: ok(["nmcli", "connection", "delete", "id", name]),
                              lambda _r: (self.toast(f"Forgot {name}"), self._load_saved(), self._load_networks()))
        dialog.connect("response", answer)
        dialog.present(self)

    def _join_hidden(self):
        def answer(ssid, password):
            if not ssid.strip():
                return
            self.toast(f"Joining {ssid}…")
            in_background(lambda: core.wifi_join(ssid, password, hidden=True),
                          lambda res: (self.toast(f"Connected to {ssid}" if res.returncode == 0 else f"Couldn't join {ssid}"),
                                       self._load_networks(), self._load_saved()))
        self.ask("Join Other Network", "Type the network's exact name, and its password if it has one.",
                 [("Network name", False), ("Password (if any)", True)], answer, "Join")

    def _join(self, ssid, secured, password=None):
        self.toast(f"Joining {ssid}…")

        def done(res):
            if res.returncode == 0:
                self.toast(f"Connected to {ssid}")
                self._load_networks()
                self._load_saved()
            elif secured and password is None:
                self._ask_password(ssid)
            else:
                self.toast(f"Couldn't join {ssid}" + (": wrong password?" if password else ""))
        in_background(lambda: core.wifi_join(ssid, password), done)

    def _ask_password(self, ssid):
        dialog = Adw.AlertDialog(heading=f"Join “{ssid}”", body="Enter the network's password.")
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("join", "Join")
        dialog.set_response_appearance("join", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("join")
        dialog.connect("response", lambda _d, resp: resp == "join" and self._join(ssid, True, entry.get_text()))
        dialog.present(self)

    # -- Bluetooth -----------------------------------------------------------------

    def page_bluetooth(self, page):
        g = self.group(page)
        powered = "Powered: yes" in run(["bluetoothctl", "show"])
        power = switches.SwitchRow(lambda: self.s, title="Bluetooth", active=powered)
        g.add(power)
        self.bt_group = self.group(page, "My Devices")
        self.bt_rows = []

        def toggled(row, _p):
            self._run_change(["bluetoothctl", "power", "on" if row.get_active() else "off"])
            self._load_devices()
        power.connect("notify::active", toggled)

        # New devices show up here while this page is open; click one to pair.
        self.near_group = self.group(page, "Nearby Devices",
                                     "Devices in pairing mode appear here.")
        spinner = shortwait.Indicator(lambda: self.s, "Searching…")
        self.near_group.set_header_suffix(spinner)
        self.near_spinner = spinner
        self.near_rows = []
        self.scanning = False
        self._load_devices()

    def _load_devices(self):
        self._device_query = request = object()

        def work():
            devices = []
            for line in run(["bluetoothctl", "devices", "Paired"]).splitlines():
                parts = line.split(" ", 2)
                if len(parts) == 3 and parts[0] == "Device":
                    info = run(["bluetoothctl", "info", parts[1]])
                    devices.append((parts[1], parts[2], "Connected: yes" in info,
                                    (re.search(r"Icon: (\S+)", info) or [None, "bluetooth"])[1]))
            return devices

        def done(devices):
            if request is not self._device_query:
                return
            for r in self.bt_rows:
                self.bt_group.remove(r)
            self.bt_rows = []
            if not devices:
                r = Adw.ActionRow(title="No devices yet", subtitle="Pair one from Nearby Devices below")
                self.bt_group.add(r)
                self.bt_rows.append(r)
            for mac, name, connected, icon in devices:
                r = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle="Connected" if connected else "Not connected",
                                  activatable=True)
                r.add_prefix(Gtk.Image(icon_name=f"{icon}-symbolic"))
                action = "disconnect" if connected else "connect"
                r.add_suffix(Gtk.Label(label="Disconnect" if connected else "Connect", css_classes=["dim-label"]))
                forget = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                                    tooltip_text="Forget this device")
                forget.connect("clicked", lambda _b, m=mac, n=name: self._bt_forget(m, n))
                r.add_suffix(forget)
                r.connect("activated", lambda _r, m=mac, a=action, n=name: self._bt(a, m, n))
                self.bt_group.add(r)
                self.bt_rows.append(r)
        in_background(work, done)

    def _scan(self):
        """Look for new devices for a few seconds, then list them."""
        if self.scanning or not self.get_visible() or self.stack.get_visible_child_name() != "bluetooth":
            return
        self.scanning = True
        self.near_spinner.set_visible(True)

        def work():
            run(["bluetoothctl", "--timeout", "8", "scan", "on"], timeout=12)
            paired = {l.split(" ", 2)[1] for l in run(["bluetoothctl", "devices", "Paired"]).splitlines()
                      if l.startswith("Device ")}
            found = []
            for line in run(["bluetoothctl", "devices"]).splitlines():
                parts = line.split(" ", 2)
                if len(parts) == 3 and parts[0] == "Device" and parts[1] not in paired:
                    name = parts[2]
                    if re.fullmatch(r"([0-9A-F]{2}-){5}[0-9A-F]{2}", name):
                        continue  # no name: usually not something you'd pair
                    info = run(["bluetoothctl", "info", parts[1]])
                    found.append((parts[1], name, (re.search(r"Icon: (\S+)", info) or [None, "bluetooth"])[1]))
            return found

        def done(found):
            self.scanning = False
            self.near_spinner.set_visible(False)
            self.clear(self.near_group, self.near_rows)
            for mac, name, icon in found:
                r = Adw.ActionRow(title=GLib.markup_escape_text(name), activatable=True)
                r.add_prefix(Gtk.Image(icon_name=f"{icon}-symbolic"))
                r.add_suffix(Gtk.Label(label="Pair", css_classes=["dim-label"]))
                r.connect("activated", lambda _r, m=mac, n=name: self._pair(m, n))
                self.near_group.add(r)
                self.near_rows.append(r)
            if not found:
                r = Adw.ActionRow(title="Looking…", subtitle="Nothing new nearby yet")
                self.near_group.add(r)
                self.near_rows.append(r)
            GLib.timeout_add_seconds(4, lambda: (self._scan(), False)[1])
        in_background(work, done)

    def _pair(self, mac, name):
        """Pair, trust and connect, answering the device's questions here.

        Keyboards show a code to type on them; others ask to confirm a code.
        bluetoothctl runs as a helper we talk to line by line.
        """
        if not core.system_bus_up():
            self.toast("Bluetooth isn’t running right now")
            return
        self.toast(f"Pairing with {name}…")
        proc = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)

        def send(line):
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, ValueError):
                pass

        def show_code(text):
            dialog = Adw.AlertDialog(heading=f"Pairing with {name}", body=text)
            dialog.add_response("done", "OK")
            dialog.present(self)
            return dialog

        def work():
            send("agent KeyboardDisplay")
            send("default-agent")
            send(f"pair {mac}")
            result, code_dialog = None, []
            clean = lambda l: re.sub(r"\x1b\[[0-9;]*m|\r", "", l)
            for raw in proc.stdout:
                line = clean(raw)
                if "Confirm passkey" in line or "Request confirmation" in line:
                    send("yes")  # the code is shown on the other device too
                m = re.search(r"Passkey: (\d+)|PIN code: (\d+)", line)
                if m:
                    code = m.group(1) or m.group(2)
                    GLib.idle_add(lambda c=code: (code_dialog.append(show_code(
                        f"Type {c} on {name}, then press Return.")), False)[1])
                if "Pairing successful" in line:
                    send(f"trust {mac}")
                    send(f"connect {mac}")
                if "Connection successful" in line or "Failed to connect" in line:
                    result = True
                    break
                if "Failed to pair" in line or "not available" in line:
                    result = False
                    break
            send("quit")
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            for d in code_dialog:
                GLib.idle_add(lambda d=d: (d.close(), False)[1])
            return result

        def done(result):
            self.toast(f"{name} is paired" if result else f"Couldn't pair {name}. Is it in pairing mode?")
            self._load_devices()

        threading.Timer(60, lambda: proc.poll() is None and proc.kill()).start()
        in_background(work, done)

    def _bt_forget(self, mac, name):
        in_background(lambda: ok(["bluetoothctl", "remove", mac]),
                      lambda _r: (self.toast(f"Forgot {name}"), self._load_devices()))

    def _bt(self, action, mac, name):
        self.toast(f"{'Connecting to' if action == 'connect' else 'Disconnecting'} {name}…")
        in_background(lambda: ok(["bluetoothctl", action, mac]),
                      lambda res: (self.toast(f"{name}: {'done' if res.returncode == 0 else 'didn’t work'}"),
                                   self._load_devices()))

    # -- Sound -----------------------------------------------------------------------

    def _wpctl_nodes(self, kind):
        return core.wpctl_nodes(kind)

    def _volume(self, target):
        return core.volume(target)

    def _run_change(self, command, retry=None):
        def done(result):
            if result.returncode:
                toast = Adw.Toast(title="Couldn’t apply this change", button_label="Retry")
                toast.connect("button-clicked", lambda *_: retry() if retry else self._run_change(command))
                self.toasts.add_toast(toast)
        in_background(lambda: ok(command), done)

    def page_light(self, page):
        from . import light
        import configparser
        g = self.group(page, "Ambient Light", "The built-in display adjusts as the light changes.")
        try:
            values = {**light.DEFAULTS, **light.read()["General"]}
        except (OSError, ValueError, configparser.Error):
            self.action(g, "Couldn’t read brightness settings", lambda: self._rebuild_page("light"), "Try again")
            return
        if not core.hw.supported("display.autoBrightness") or core.hw.light_sensor() is None:
            g.add(Adw.ActionRow(title="Ambient light sensor unavailable"))
            return

        def change(key, value):
            g.set_sensitive(False)

            def apply():
                try:
                    light.update(key, value)
                    return True
                except (OSError, ValueError, configparser.Error):
                    return False

            def done(success):
                g.set_sensitive(True)
                if not success:
                    self.toast("Automatic brightness failed. Check Doctor and retry.")
                    if self.stack.get_visible_child_name() == "light":
                        self._rebuild_page("light")
            in_background(apply, done)

        for key, title in [("Enabled", "Automatic brightness"), ("Learn", "Learn from manual adjustments")]:
            row = switches.SwitchRow(lambda: self.s, title=title, active=values[key].lower() in ("true", "yes", "1", "on"))
            row.connect("notify::active", lambda r, _, k=key: change(k, r.get_active()))
            g.add(row)
        for key, choices in [("Profile", ["dimmer", "balanced", "brighter"]), ("Response", ["calm", "balanced", "quick"])]:
            if values[key] not in choices:
                choices.append(values[key])
            self._combo(g, key, [(x.title(), x) for x in choices], values[key], lambda v, k=key: change(k, v))

    # -- Hardware: keyboard, trackpad, sound and camera ------------------------------------

    def page_hardware(self, page):
        self._keyboard(page)
        self._trackpad(page)
        self.page_sound(page)
        self.page_camera(page)

    def page_camera(self, page):
        """The Camera group on Hardware. Cameras are told apart by what
        PipeWire says they are, not by name, the same way Doctor does: the
        kernel has renamed this Mac's camera before. Anything else keeps its name."""
        g = self.group(page, "Camera", "The default for new video calls. Apps can choose another.")
        status = run(["wpctl", "status"]).partition("\nVideo")[2]
        sources = status.partition("Sources:")[2].partition("Filters:")[0]
        nodes = re.findall(r"^.*?(\*?)\s+(\d+)\.\s+(.+?)\s*$", sources, re.M)
        if not nodes:
            self.action(g, "No camera available", lambda: self._rebuild_page("hardware"), "Check again")
            return
        roles = camera_roles(run(["pw-dump"], timeout=6))
        def label(i, name):
            role = roles.get(int(i))
            return {"denoised": "Built-in camera", "raw": "Built-in camera, without noise reduction"}.get(role, name)
        self._combo(g, "Default camera", [(label(i, name), i) for _, i, name in nodes],
                    next((i for active, i, _ in nodes if active), None),
                    lambda i: self._run_change(["wpctl", "set-default", i], lambda: self._rebuild_page("hardware")))

    def page_shortcuts(self, page):
        for title, shortcuts in [
            ("Desktop", [("Overview", "F3"), ("Restore parked windows", "⌃ ⌥ R"), ("App Library", "⌘ Space"), ("Settings", "⌘ ,"), ("Switch desktop", "⌃ ← / →"),
                         ("Move window to desktop", "⌃ ⇧ 1–0"), ("Lock screen", "⌃ ⌘ Q")]),
            ("Windows", [("Switch apps", "⌘ Tab"), ("Minimize", "⌘ M"), ("Zoom", "⌃ ⌘ F"),
                         ("Snap half", "⌃ ⌥ ← / → / ↑ / ↓"), ("Center window", "⌃ ⌥ C"),
                         ("Hide app", "⌘ H"), ("Close", "⌘ W"), ("Quit / Hold to force quit", "⌘ Q"),
                         ("Force Quit Applications", "⌥ ⌘ Esc")]),
            ("Screenshots", [("Entire screen", "⇧ ⌘ 3"), ("Selection", "⇧ ⌘ 4"), ("Screenshot menu", "⇧ ⌘ 5")]),
            ("Add-ons", [(a["label"], a["shown"]) for a in addons.shortcuts(self.s)]),
        ]:
            if not shortcuts:
                continue
            g = self.group(page, title)
            for name, keys in shortcuts:
                row = Adw.ActionRow(title=name)
                row.add_suffix(Gtk.Label(label=keys, css_classes=["dim-label"]))
                g.add(row)

    def page_security(self, page):
        from . import login
        g = self.group(page, "Sign In")
        row = Adw.ActionRow(title="Saved Passwords", subtitle="Checking…")
        g.add(row)

        def done(auth):
            row.set_subtitle(login.plain(auth))
        in_background(login.metadata, done)
        self.action(g, "Passwords and Keys", lambda: spawn(["seahorse"]),
                    "See and manage them. The first sign-in after a restart needs your password; after that Touch ID works.")
        self.action(g, "Check again", lambda: self._rebuild_page("security"), icon="view-refresh-symbolic")

    def page_addons(self, page):
        """Other projects plugged into PoppyOS: a switch each, and what they can do while it's on."""
        here = addons.installed()
        groups = {"devices": ("Your Devices", "For your iPhone, iPad, AirPods and other computers. Everything here is off until you turn it on."),
                  "mac": ("On This Mac", None)}
        states, extras = {}, {}
        for name, (title, about) in groups.items():
            members = {i: a for i, a in here.items() if a.get("group") == name}
            if not members:
                continue
            g = self.group(page, title, about)
            for ident, addon in members.items():
                self._addon(g, ident, addon, states, extras)
        if not here:
            self.group(page, "No Add-ons", "This version of PoppyOS was built without any.")
        elif missing := addons.left_out():
            self.group(page, None, "Left out of this version because of a problem: " + ", ".join(missing) + ". They come back with an update.")

        def show(found):
            for ident, state in found.items():
                if ident not in states:
                    continue
                states[ident].set_subtitle({"failed": "Not running. Turn it off and on to try again", "starting": "Starting…"}.get(
                    state, here[ident].get("summary", "")))
                for row in extras[ident]:
                    row.set_visible(state != "off")

        def look():
            if page.get_root() is None:
                return False
            if page.get_mapped():
                in_background(lambda: addons.states(core.load()), show)
            return True
        show({i: "on" if addons.is_on(i, self.s) else "off" for i in here})
        page.connect("map", lambda *_: look())
        GLib.timeout_add_seconds(4, look)

    def _addon(self, group, ident, addon, states, extras):
        row = self.switch(group, addon["label"], f"addons.{ident}", addon.get("summary"))
        states[ident] = row
        rows = extras[ident] = []
        if addon.get("open"):
            rows.append(self.action(group, f"Open {addon['label']}", lambda: spawn(addon["open"]), addon.get("note"),
                                    "window-new-symbolic"))
        for act in addon.get("actions", []):
            rows.append(self.action(group, act["label"], lambda a=act: spawn(a["command"]), act.get("subtitle")))
        if addon.get("note") and not addon.get("open"):
            note = Adw.ActionRow(use_markup=False, title="How to use it")
            note.set_subtitle(addon["note"])
            group.add(note)
            rows.append(note)

        def flipped(*_):
            on = addons.is_on(ident, self.s)
            for extra in rows:
                extra.set_visible(on)
        row.get_activatable_widget().connect_after("toggled", flipped)

    def page_updates(self, page):
        from . import macapps, updates
        top = self.group(page)
        new = self.group(page, "What’s New")
        rows = []
        card = updates.Card(lambda: self.s, lambda news: updates.fill_changes(self.s, new, rows, news))
        top.add(card)
        new.set_visible(False)
        options = self.group(page)
        self.switch(options, "Check for updates every day", "updates.checkDaily", "Tells you once when there’s something new. Nothing installs by itself.")
        base = self.group(page, "Aurora", "The base system under PoppyOS. A new Aurora is tried with PoppyOS first, and nothing changes unless that works. It asks for permission twice: to try it, and to install it.")
        self.action(base, "Update Aurora", lambda: card.start("aurora"), "Starts with the next restart. The version you have now is kept, so you can go back.")
        macapps.add(self, page)

    def page_doctor(self, page):
        from . import doctor, health
        g = self.group(page)
        row = self.action(g, "Checking this Mac…", lambda: self._rebuild_page("doctor"), "This takes a few seconds",
                          icon="view-refresh-symbolic")
        row.set_sensitive(False)

        def restart():
            def done(result):
                self.toast("The desktop’s parts were restarted" if result.returncode == 0 else "Some parts didn’t restart. Restart the Mac.")
                self._rebuild_page("doctor")
            self.toast("Restarting the desktop’s parts…")
            in_background(lambda: ok(["aurora-desktop", "restart"], timeout=60), done)

        def finding(group, item):
            if item.fix == "restart":
                self.action(group, item.title, restart, item.help, icon="view-refresh-symbolic")
            elif item.fix:
                self.action(group, item.title, lambda: self.show_page(item.fix), item.help)
            else:
                group.add(Adw.ActionRow(title=item.title, subtitle=item.help, use_markup=False))

        def done(report):
            row.set_sensitive(True)
            if not report:
                row.set_title("The check didn’t finish")
                row.set_subtitle("Click to try again.")
                return
            summary = report["summary"]
            found = health.explain(summary)
            title, line = health.verdict(found)
            row.set_title(title)
            row.set_subtitle(line + " Click to check again.")
            for heading, items in (("Needs Attention", found.problems), ("Good to Know", found.advice)):
                if items:
                    group = self.group(page, heading)
                    for item in items:
                        finding(group, item)
            group = self.group(page, "What Was Checked")
            for name, sign, well in found.areas:
                part = Adw.ActionRow(title=name, use_markup=False)
                if core.signs(self.s) != "words":
                    part.add_prefix(glyphs.image(sign, self.s) if sign in glyphs.SHAPES else glyphs.flower_image(sign))
                part.add_suffix(Gtk.Label(label="Working" if well else "Needs attention",
                                          css_classes=["dim-label"] if well else ["error"]))
                group.add(part)
            # The exact findings, for whoever repairs it.
            group = self.group(page)
            exact = Adw.ExpanderRow(title="Technical Details", subtitle="For an AI agent or anyone helping you")
            text = "\n\n".join(f"{key.upper()}\n" + "\n".join(summary[key])
                               for key in ("failed", "warnings", "untested", "active", "available") if summary.get(key))
            copy = Gtk.Button(label="Copy", valign=Gtk.Align.CENTER)

            def copied(*_):
                self.get_clipboard().set(text)
                self.toast("Copied")
            copy.connect("clicked", copied)
            exact.add_suffix(copy)
            space = core.theme(self.s)["space"]["md"]
            exact.add_row(Gtk.Label(label=text, xalign=0, wrap=True, selectable=True, css_classes=["caption", "dim-label"],
                                    margin_top=space, margin_bottom=space, margin_start=space, margin_end=space))
            group.add(exact)

        def collect():
            try:
                return doctor.collect()
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                return None
        in_background(collect, done)

    def page_sound(self, page):
        for kind, target, title in (("Sinks", "@DEFAULT_AUDIO_SINK@", "Output"),
                                    ("Sources", "@DEFAULT_AUDIO_SOURCE@", "Input")):
            nodes = self._wpctl_nodes(kind)
            focus = title == "Output" and any(n[1] == "Focus Stereo" for n in nodes)
            g = self.group(page, "Sound " + title, "Focus Stereo softens muddy low mids and blends the speakers a "
                           "little, then plays through the speakers or headphones. Pick them directly to hear "
                           "the sound untouched." if focus else None)
            if not nodes:
                self.action(g, f"No {title.lower()} device available", lambda: self._rebuild_page("hardware"), "Check again")
                continue
            row = Adw.ComboRow(title="Speakers or headphones" if title == "Output" else "Microphone",
                               model=Gtk.StringList.new([n[1] for n in nodes]))
            row.set_selected(next((i for i, n in enumerate(nodes) if n[2]), 0))
            row.connect("notify::selected", lambda r, _p, nodes=nodes: self._run_change(["wpctl", "set-default", nodes[r.get_selected()][0]]))
            g.add(row)
            vol, muted = self._volume(target)
            self.slider(g, "Volume" if title == "Output" else "Input level", 0, 100, vol,
                        lambda v, t=target: self._run_change(["wpctl", "set-volume", t, f"{v / 100:.2f}"]))
            mute = switches.SwitchRow(lambda: self.s, title="Mute", active=muted)
            mute.connect("notify::active", lambda r, _p, t=target: self._run_change(["wpctl", "set-mute", t, "1" if r.get_active() else "0"]))
            g.add(mute)
        streams = self._streams()
        if not streams:
            return
        apps = self.group(page, "App Volume", "Each app that’s playing sound right now.")
        for sid, name in streams:
            vol, _muted = self._volume(sid)
            self.slider(apps, name, 0, 100, vol, lambda v, i=sid: self._run_change(["wpctl", "set-volume", i, f"{v / 100:.2f}"]))

    def _streams(self):
        """Apps playing sound: [(id, name)] from the Streams part of `wpctl status`."""
        audio = run(["wpctl", "status"]).split("Video")[0]
        m = re.search(r"Streams:\n(.*?)(?:\n\s*\n|\Z)", audio, re.S)
        found = []
        for line in (m.group(1).splitlines() if m else []):
            n = re.match(r"^[\s│]*(\d+)\.\s+(.+?)\s*$", line)
            if n and not re.search(r"[<>]", line):
                found.append((n.group(1), n.group(2)))
        return found

    # -- Displays -------------------------------------------------------------------

    def preview_display(self, key, value):
        try:
            token = display_preview.begin(key, value)
        except (OSError, KeyError, ValueError, subprocess.SubprocessError):
            self.toast("Display preview failed. The saved layout was kept.")
            self._rebuild_page("displays")
            return
        dialog = Adw.AlertDialog(heading="Keep these display settings?")
        dialog.add_response("revert", "Revert")
        dialog.add_response("keep", "Keep Changes")
        dialog.set_close_response("revert")
        dialog.set_default_response("revert")
        seconds = display_preview.TIMEOUT

        def tick():
            nonlocal seconds
            if seconds <= 0 or not display_preview.current():
                dialog.close()
                return False
            dialog.set_body(f"The previous layout returns in {seconds} seconds.")
            seconds -= 1
            return True

        def answer(_dialog, response):
            if GLib.MainContext.default().find_source_by_id(timer):
                GLib.source_remove(timer)
            try:
                display_preview.finish(token, response == "keep")
            except (ValueError, OSError):
                self.toast("Could not save the display change.")
            self.s = core.load()
            self._rebuild_page("displays")

        timer = GLib.timeout_add(1000, tick)
        dialog.connect("response", answer)
        dialog.present(self)
        tick()

    def page_displays(self, page):
        monitors = core.hyprctl_json("monitors all") or []
        g = self.group(page, "Built-in display", core.display_report(monitors))
        level = core.brightness()
        if level is not None:
            self.slider(g, "Brightness", 1, 100, level,
                        lambda v: self._run_change(core.panel_command("-n2", "set", f"{int(v)}%")),
                        icon="display-brightness-symbolic")
        else:
            self.action(g, "Brightness", lambda: self._rebuild_page("displays"), "Unavailable · Check again")
        self.choice(g, "Size of text and windows", "display.scale",
                    [("More space (1×)", 1), ("1.25×", 1.25), ("1.5×", 1.5), ("1.6×", 1.6),
                     ("1.75×", 1.75), ("Default (2×)", 2)])
        g = self.group(page, "Motion and color")
        self.choice(g, "Adaptive refresh (ProMotion)", "display.panelVrr",
                    [("On", 1), ("Only for full-screen apps", 2), ("Off", 0)],
                    "Slows the screen down when nothing moves, to save battery")
        self.choice(g, "Color profile", "display.colorProfile",
                    [("sRGB", "srgb"), ("Display P3", "dp3"), ("Automatic", "auto")])
        self.switch(g, "HDR for videos and games", "display.autoHdr",
                    "Switches the screen to HDR while a full-screen app shows HDR")
        others = [m for m in monitors if not core.hw.internal(m["name"])]
        if not others:
            g = self.group(page, "Other Displays", "Connect a screen and its options appear here.")
            return
        for m in others:
            name = m["name"]
            saved = (self.s["display"].get("external") or {}).get(name, {})
            title = " ".join(filter(None, [m.get("make"), m.get("model")])) or name
            g = self.group(page, title, f"Connected to {name}")

            def set_field(field, value, name=name):
                current = dict((core.load()["display"].get("external") or {}).get(name, {}))
                current[field] = value
                self.change(f"display.external.{name}", current, "Displays")

            places = [("Right of the Mac", "right"), ("Left of the Mac", "left"),
                      ("Above the Mac", "above"), ("Below the Mac", "below")]
            self._combo(g, "Position", places, saved.get("place", "right"), lambda v, set_field=set_field: set_field("place", v))
            modes = []
            for mode in m.get("availableModes", []):
                res, _, hz = mode.partition("@")
                if not re.fullmatch(r"\d+(?:\.\d+)?", hz.rstrip("Hz")):
                    continue
                label = f"{res.replace('x', ' × ')} at {float(hz.rstrip('Hz')):g} Hz"
                if label not in [x[0] for x in modes]:
                    modes.append((label, mode.replace("Hz", "")))
            self._combo(g, "Resolution", [("Best for this screen", "preferred")] + modes,
                        saved.get("mode", "preferred"), lambda v, set_field=set_field: set_field("mode", v))
            self._combo(g, "Size of text and windows",
                        [("Automatic", "auto"), ("1×", 1), ("1.25×", 1.25), ("1.5×", 1.5), ("2×", 2)],
                        saved.get("scale", "auto"), lambda v, set_field=set_field: set_field("scale", v))
            mirror = switches.SwitchRow(lambda: self.s, title="Mirror the built-in display", active=bool(saved.get("mirror")))
            mirror.connect("notify::active", lambda r, _p, set_field=set_field: set_field("mirror", r.get_active()))
            g.add(mirror)

    def _combo(self, group, title, options, current, on_change):
        values = [o[1] for o in options]
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new([o[0] for o in options]))
        if current in values:
            row.set_selected(values.index(current))
        row.connect("notify::selected", lambda r, _p: on_change(values[r.get_selected()]))
        group.add(row)
        return row

    # -- Desktop & Dock ---------------------------------------------------------------

    def page_desktop(self, page):
        d = self.group(page, "Dock")
        self.switch(d, "Show the Dock", "dock.enabled")
        self.switch(d, "Hide automatically", "dock.autoHide", "Shows when you move the pointer to its edge")
        self.choice(d, "Position", "dock.position", [("Bottom", "bottom"), ("Left", "left"), ("Right", "right")])
        self.choice(d, "Size", "dock.iconSize", [("Small", 36), ("Medium", 44), ("Large", 56), ("Extra large", 68)])

        f = self.group(page, "Desktop", "Files in your Desktop folder sit on the wallpaper.")
        self.switch(f, "Show files on the desktop", "desktopIcons.enabled")
        self.choice(f, "Icon size", "desktopIcons.size", [("Small", 48), ("Medium", 64), ("Large", 80)])
        self.switch(f, "Snap to grid", "desktopIcons.snapToGrid", "Icons settle into rows and columns when dropped near one; pause while dragging to place freely")

    def _tile_picker(self):
        from . import layout
        try:
            preview = layout.snapshot()
        except OSError:
            self.toast("Couldn’t read your windows. Try again in a moment.")
            return
        _, windows, _ = preview
        dialog = Adw.AlertDialog(heading="Tile windows on this desktop?",
            body="Unchecked windows are parked separately. Restore All brings them back." if windows else
                 "New windows will tile side by side. There are no eligible windows here yet.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("tile", "Tile Windows")
        dialog.set_response_appearance("tile", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")
        rows = {}
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        names = core.app_names()
        for key, w in windows.items():
            row = Adw.ActionRow(use_markup=False, title_lines=1, subtitle_lines=1)
            row.set_title(core.app_name(w["class"], names))
            row.set_subtitle(w["title"])
            check = Gtk.CheckButton(active=True)
            check.connect("toggled", lambda *_: dialog.set_response_enabled("tile", any(c.get_active() for c in rows.values())))
            row.add_prefix(check)
            row.set_activatable_widget(check)
            rows[key] = check
            box.append(row)
        if rows:
            dialog.set_extra_child(Gtk.ScrolledWindow(child=box, propagate_natural_height=True, max_content_height=330,
                                                       min_content_width=330, hscrollbar_policy=Gtk.PolicyType.NEVER))

        def answer(_, response):
            if response == "tile":
                try:
                    layout.apply(preview, {k for k, row in rows.items() if row.get_active()})
                    self.s = core.load()
                    self._refresh(["hyprland"])
                except (ValueError, OSError) as error:
                    self.s = core.load()
                    self.toast(str(error) + " Use Restore All to recover parked windows.")
            self._rebuild_page("windows")
        dialog.connect("response", answer)
        dialog.present(self)

    def page_windows(self, page):
        w = self.group(page, "Windows")
        self.action(w, "Overview", lambda: spawn(["aurora-overview", "--show"]),
                    "Select a window, add a desktop or drag windows between desktops with F3")
        tiled = self.s["windows"]["style"] == "tiled"
        self.action(w, "Choose tiled windows…" if tiled else "Tile windows…", self._tile_picker,
                    "Tiled" if tiled else "Overlapping")
        if tiled:
            self.action(w, "Return to overlapping windows",
                        lambda: (self.change("windows.style", "overlapping"), self._rebuild_page("windows")),
                        "Restore the original positions and sizes")
        self.action(w, "Restore All", lambda: self._run_change(["aurora-desktop", "restore-all"]),
                    "Bring back parked windows. Minimized windows stay in the Dock.")
        self.switch(w, "Title bars", "windows.titleBars", "Use the slim PoppyOS bar by default on all windows")
        self.choice(w, "Space between windows", "windows.gaps",
                    [("None", "none"), ("Compact", "compact"), ("Comfortable", "comfortable")])
        self.switch(w, "Focus follows the pointer", "windows.focusFollowsMouse",
                    "The window under the pointer becomes active without a click")

        g = self.group(page, "Window Controls", "Choose which apps draw their own controls. Reopen the app after changing its header.")
        catalog = controls.entries()
        ids = {"org.gnome.nautilus", "google-chrome", "foot", *controls.APP_HEADERS, *controls.OWN_BUTTONS,
               *self.s["windows"]["appControls"]}
        aliases = {wm.lower(): i for i, (_, wm) in catalog.items() if wm}
        for client in core.hyprctl_json("clients") or []:
            name = client.get("class", "").lower()
            if name:
                ids.add(aliases.get(name, name))
        names = {i: name for i, (name, _) in catalog.items()}
        names.update(chatgpt="Codex", antigravity="Antigravity")
        for ident in sorted(ids, key=lambda i: core.app_name(i, names).casefold()):
            title = core.app_name(ident, names)
            row = self._combo(g, GLib.markup_escape_text(title), controls.OPTIONS,
                              self.s["windows"]["appControls"].get(ident, "auto"),
                              lambda value, i=ident: self.set_window_control(i, value))
            row.set_tooltip_text(ident)  # the name agents know it by

        c = self.group(page, "Control Center")
        self.switch(c, "Control Center", "controlCenter.enabled",
                    "Wi-Fi, Bluetooth, sound and brightness from the top right of the menu bar")

    # -- Menu Bar -------------------------------------------------------------------

    def page_menubar(self, page):
        g = self.group(page, "Show in the Menu Bar")
        self.switch(g, "Name of the active app", "topBar.showAppName")
        self.switch(g, "Open menus by pointing", "topBar.openOnHover",
                    "Only the menus on the left open on hover. Click status icons to open them.")
        self.switch(g, "Your desktops", "topBar.showDesktopDots",
                    "A dot for each desktop you're using; the filled one is where you are. Click one to go there")
        self.switch(g, "Battery percentage", "topBar.showBatteryPercent")

        # How the time is written (12 or 24 hours) is one choice for the whole
        # system, in General → Date & Time. Only what the menu bar shows is here.
        clock = self.group(page, "Clock in the Menu Bar")
        self.switch(clock, "Show the date", "topBar.showDate")
        self.switch(clock, "Show seconds", "topBar.showSeconds")
        self.switch(clock, "Media notch", "topBar.mediaNotch", "Right-click the clock for playback controls and a timer")
        self.action(clock, "Date & Time", lambda: self.show_page("datetime"),
                    "24-hour time " + ("is on" if self.s["topBar"]["clock24Hour"] else "is off") + ", for the whole system")

    # -- Date & Time ------------------------------------------------------------------

    def page_datetime(self, page):
        # The system clock: the time as the whole Mac shows it, then how it's
        # written everywhere, then where it comes from.
        sp = core.theme(self.s)["space"]
        face = self.group(page)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=sp["xs"], margin_top=sp["sm"],
                      margin_bottom=sp["md"])
        when = Gtk.Label(xalign=0, css_classes=["big-clock", "numeric"])
        day = Gtk.Label(xalign=0, css_classes=["big-clock-date"])
        box.append(when)
        box.append(day)
        face.add(box)
        zone = run(["timedatectl", "show", "-p", "Timezone", "--value"]).strip() or "UTC"

        def tick():
            if not box.get_mapped() and box.get_root() is None and getattr(box, "started", False):
                return False
            box.started = True
            now = GLib.DateTime.new_now_local()
            seconds = ":%S" if self.s["topBar"]["showSeconds"] else ""
            when.set_label(now.format(f"%H:%M{seconds}" if self.s["topBar"]["clock24Hour"] else f"%-I:%M{seconds} %p"))
            day.set_label(now.format("%A, %B %-d, %Y") + " · " + zone.replace("_", " ").replace("/", " / "))
            return True
        tick()
        GLib.timeout_add_seconds(1, tick)

        fmt = self.group(page, "Time Format")
        row = self.switch(fmt, "24-hour time", "topBar.clock24Hour",
                          "Everywhere the time is shown: the menu bar, the lock screen and apps")
        row.get_activatable_widget().connect_after("toggled", lambda *_: tick())

        g = self.group(page, "Time Zone")
        auto = Adw.ActionRow(title="Set automatically", subtitle="From this Mac's location (Wi-Fi), so the clock "
                             "changes when you travel")
        active = ok(["systemctl", "is-active", "--quiet", "automatic-timezoned.service"]).returncode == 0
        auto.add_suffix(Gtk.Label(label="On" if active else "Off", css_classes=["dim-label"]))
        g.add(auto)
        g.add(Adw.ActionRow(title="Time zone", subtitle=zone.replace("_", " "), css_classes=["property"]))
        synced = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]).strip()
        g.add(Adw.ActionRow(title="Network time", subtitle="Synchronized" if synced == "yes" else "Waiting for synchronization"))

        def set_zone(name):
            def done(result):
                if result.returncode:
                    self.toast("Couldn’t change the time zone. Check its name and authorization.")
                else:
                    self._rebuild_page("datetime")
            in_background(lambda: ok(["timedatectl", "set-timezone", name.strip()], timeout=90), done)
        self.action(g, "Set Time Zone…", lambda: self.ask("Time Zone", "Use a region and city, such as America/Los_Angeles.",
                    [("Region/City", False)], set_zone), "Automatic location updates can change this later.")

        bar = self.group(page, "In the Menu Bar")
        self.action(bar, "Clock in the Menu Bar", lambda: self.show_page("clock"),
                    "Date, seconds and the media notch")

    # -- General -------------------------------------------------------------------------

    def page_general(self, page):
        g = self.group(page, "Setup")
        self.action(g, "Run Setup Again", lambda: spawn(["aurora-settings", "--setup"]),
                    "The first-time choices, all on one page")

    # -- Appearance -----------------------------------------------------------------

    def page_appearance(self, page):
        # Design: one box per group, the most-changed things first. How things
        # look (theme and accent), then the wallpaper, then signs and words,
        # then folders, then effects folded away. Motion and custom colors
        # have pages of their own, linked above.
        accents = core.defaults()["accents"]
        theme = self.group(page, "Theme")
        cards = Gtk.Box(spacing=core.theme(self.s)["space"]["lg"], halign=Gtk.Align.START,
                        margin_bottom=core.theme(self.s)["space"]["md"])
        first = None
        for label, mode in (("Light", "light"), ("Dark", "dark")):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            column.append(self._theme_picture(mode))
            column.append(Gtk.Label(label=label, css_classes=["theme-card-name"]))
            b = Gtk.ToggleButton(child=column, css_classes=["theme-card"], tooltip_text=label)
            if first:
                b.set_group(first)
            first = first or b
            b.set_active(self.s["appearance"]["theme"] == mode)
            b.connect("toggled", lambda btn, m=mode: btn.get_active() and self.change("appearance.theme", m, "Theme"))
            cards.append(b)
        theme.add(cards)
        # Rows go in their own box under the cards: a group keeps its rows
        # above anything else it holds.
        theme = self.group(page)
        row = Adw.ActionRow(title="Accent color", subtitle="Selected rows and switches")
        box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        first = None
        current = core.theme(self.s)["colors"]["accent"]
        provider = Gtk.CssProvider()
        provider.load_from_string("".join(f".swatch-{n.lower().replace(' ', '-')} {{ background: #{h}; }}" for n, h in accents.items()))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for name, hexv in accents.items():
            b = Gtk.ToggleButton(css_classes=["swatch", f"swatch-{name.lower().replace(' ', '-')}"], tooltip_text=name)
            if first:
                b.set_group(first)
            first = first or b
            b.set_active(hexv.lower() == current)
            b.connect("toggled", lambda btn, h=hexv, n=name: btn.get_active() and self.change("appearance.accent", h, f"Accent {n}"))
            box.append(b)
        row.add_suffix(box)
        theme.add(row)
        self.switch(theme, "Recolor other apps", "appearance.recolorApps",
                    "Give compatible apps the PoppyOS colors and icons")

        wg = self.group(page, "Wallpaper")
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=2,
                           row_spacing=8, column_spacing=8, homogeneous=True, margin_bottom=8)
        first = None
        chosen = self.s["appearance"]["wallpaper"]
        for name, path in {**core.wallpapers(), **core.pairs(core.wallpaper_mode(self.s))}.items():
            pic = Gtk.Picture.new_for_filename(str(path))
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(160, 100)
            b = Gtk.ToggleButton(child=pic, css_classes=["wallpaper"], tooltip_text=name.replace("-", " "))
            if first:
                b.set_group(first)
            first = first or b
            b.set_active(name == chosen or str(path) == chosen)
            b.connect("toggled", lambda btn, n=name: btn.get_active() and self.change("appearance.wallpaper", n, "Wallpaper"))
            flow.append(b)
        if flow.get_first_child() is None:
            wg.set_description("No wallpapers found yet. Add pictures to ~/Pictures/Wallpapers, or choose one below.")
        wg.add(flow)
        pick = Gtk.Button(label="Choose a Picture…", valign=Gtk.Align.CENTER)
        pick.connect("clicked", lambda *_: self._pick_wallpaper())
        wg.set_header_suffix(pick)
        self.switch(wg, "Change with the time of day", "appearance.daylight",
                    "Paired pictures fade at dawn and dusk. Turn off to follow the theme.")

        look = self.group(page, "Signs and Wording", "How Settings and the desktop talk to you.")
        signs = self.choice(look, "Flower signs", "appearance.signs", SIGNS)
        signs.set_selected([v for _l, v in SIGNS].index(core.signs(self.s)))
        self.choice(look, "Wording", "appearance.wording", [("Plain", "plain"), ("A little playful", "playful")],
                    "Playful lines never replace the facts")
        self.choice(look, "Spacing", "appearance.density", [("Comfortable", "comfortable"), ("Compact", "compact")])

        files = self.group(page, "Folders and Charts")
        self.choice(files, "Folder shape", "appearance.folderShape",
                    [("Baby blue eyes", "flower"), ("Plain pocket", "plain")])
        self._colour_row(files, "Folder color", "appearance.folderColor", "The white center always stays.")
        self.choice(files, "Chart colors", "appearance.chartColors",
                    [("Wildflower meadow", "meadow"), ("Shades of the accent", "accent")])

        fx = self.group(page, "Effects")
        def effects():
            labels = [name for key, name in (("blur", "blur"), ("shadows", "shadows"),
                                            ("roundedCorners", "rounded corners")) if self.s["appearance"][key]]
            if not labels:
                return "All effects are off."
            text = ", ".join(labels[:-1]) + " and " + labels[-1] if len(labels) > 1 else labels[0]
            return text.capitalize() + (" are on." if text != "blur" else " is on.")

        panels = fold.Fold(lambda: self.s, effects())
        fx.add(panels.summary)
        fx.add(panels)
        for group, title, key, subtitle in (
                (panels.top, "See-through blur", "blur", "Behind the App Library and other translucent surfaces"),
                (panels.bottom, "Window shadows", "shadows", ""),
                (panels.bottom, "Rounded corners", "roundedCorners", "")):
            row = self.switch(group, title, "appearance."+key, subtitle)
            row.get_activatable_widget().connect_after(
                "toggled", lambda *_: panels.summary.set_title(effects()))

    def _theme_picture(self, mode):
        """A small Settings window drawn in one theme's own colours."""
        import json
        tokens = json.loads(core.DEFAULTS_PATH.with_name("tokens.json").read_text())
        p = {v["name"]: v["value"][mode].lstrip("#") for v in tokens["color"]["tokens"]}
        accent = core.theme(self.s)["colors"]["accent"]

        def rgb(hexv, alpha=1):
            return (*(int(hexv[i:i + 2], 16) / 255 for i in (0, 2, 4)), alpha)

        def rounded(cr, x, y, w, h, r):
            cr.new_sub_path()
            for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
                cr.arc(cx, cy, r, a * 3.14159 / 180, (a + 90) * 3.14159 / 180)
            cr.close_path()

        def draw(_area, cr, w, h):
            rounded(cr, .5, .5, w - 1, h - 1, 9)
            cr.set_source_rgba(*rgb(p["paper"]))
            cr.fill_preserve()
            cr.set_source_rgba(*rgb(p["line-strong"]))
            cr.set_line_width(1)
            cr.stroke()
            cr.save()
            rounded(cr, .5, .5, w - 1, h - 1, 9)
            cr.clip()
            cr.set_source_rgba(*rgb(p["paper-side"]))
            cr.rectangle(0, 0, w * .32, h)
            cr.fill()
            cr.restore()
            for i, (x, c) in enumerate(((8, "f0501e"), (15, p["poppy-gold"]), (22, p["lupine"]))):
                cr.set_source_rgba(*rgb(c))
                cr.arc(x, 9, 2.6, 0, 6.3)
                cr.fill()
            # Sidebar: the selected row's wash, then words.
            rounded(cr, 5, 19, w * .32 - 10, 9, 3)
            cr.set_source_rgba(*rgb(p["poppy-wash"]))
            cr.fill()
            for i in range(5):
                cr.set_source_rgba(*rgb(p["ink"] if i == 0 else p["ink-soft"], .8 if i == 0 else .45))
                cr.rectangle(9, 22 + i * 12, w * .32 - 24 - (i % 2) * 6, 3)
                cr.fill()
            # Content: a heading, one group of rows and a switch.
            left = w * .32 + 9
            cr.set_source_rgba(*rgb(p["ink"], .85))
            cr.rectangle(left, 10, w * .22, 5)
            cr.fill()
            rounded(cr, left, 22, w - left - 9, h - 32, 5)
            cr.set_source_rgba(*rgb(p["paper-raised"]))
            cr.fill_preserve()
            cr.set_source_rgba(*rgb(p["line"]))
            cr.stroke()
            rows = 3
            step = (h - 32) / rows
            for i in range(rows):
                y = 22 + step * i + step / 2
                cr.set_source_rgba(*rgb(p["ink-soft"], .6))
                cr.rectangle(left + 6, y - 1.5, w * .2 - i * 6, 3)
                cr.fill()
                if i:
                    cr.set_source_rgba(*rgb(p["line"]))
                    cr.rectangle(left + 6, 22 + step * i, w - left - 21, 1)
                    cr.fill()
                rounded(cr, w - 34, y - 4.5, 16, 9, 4.5)
                cr.set_source_rgba(*rgb(accent if i != 1 else p["line-strong"]))
                cr.fill()
                cr.set_source_rgba(*rgb("ffffff"))
                cr.arc(w - 22.5 if i != 1 else w - 29.5, y, 3.3, 0, 6.3)
                cr.fill()

        area = Gtk.DrawingArea(content_width=168, content_height=104)
        area.set_draw_func(draw)
        return area

    def _colour_row(self, group, title, key, subtitle=None, automatic=True):
        """A colour of your own, or "Automatic" to follow the theme."""
        name = key.rsplit(".", 1)[1]
        row = Adw.ActionRow(title=title, subtitle=subtitle or "")
        button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False, title=title),
                                       valign=Gtk.Align.CENTER)
        auto = Gtk.Button(label="Automatic", valign=Gtk.Align.CENTER, css_classes=["flat"])
        quiet = {"on": False}

        def show():
            # What it looks like now: your colour, or the theme's.
            quiet["on"] = True
            rgba = Gdk.RGBA()
            rgba.parse("#" + core.theme(self.s)["colors"][name])
            button.set_rgba(rgba)
            auto.set_sensitive(bool(core.get(self.s, key)))
            quiet["on"] = False

        def picked(b, _p):
            if quiet["on"]:
                return
            c = b.get_rgba()
            hexv = "".join(f"{round(v * 255):02x}" for v in (c.red, c.green, c.blue))
            self.change(key, hexv, title)
            auto.set_sensitive(True)

        def reset_auto(_b):
            self.change(key, None, f"{title}: automatic")
            show()
        button.connect("notify::rgba", picked)
        auto.connect("clicked", reset_auto)
        show()
        if automatic:
            row.add_suffix(auto)
        row.add_suffix(button)
        group.add(row)
        return row

    def page_colors(self, page):
        k = "appearance.colors."
        g = self.group(page, "Window Outline",
                       "The line around the window you're using. Automatic follows the accent color.")
        self._colour_row(g, "Color", k + "outline")
        gradient = switches.SwitchRow(lambda: self.s, title="Gradient", subtitle="Blend into a second color around the window",
                                 active=bool(core.get(self.s, k + "outlineEnd")))
        g.add(gradient)
        end = self._colour_row(g, "Second color", k + "outlineEnd", automatic=False)
        self.choice(g, "Thickness", k + "outlineWidth", [("Thin", 1), ("Medium", 2), ("Thick", 3)])

        def gradient_changed(r, _p):
            on = r.get_active()
            if on and not core.get(self.s, k + "outlineEnd"):
                # Start from a colour that differs from the first one.
                first = core.theme(self.s)["colors"]["outline"]
                accents = [h for h in core.defaults()["accents"].values() if h != first]
                self.change(k + "outlineEnd", accents[0], "Outline gradient")
            elif not on:
                self.change(k + "outlineEnd", None, "Outline gradient off")
            self._rebuild_page("colors")
        gradient.connect("notify::active", gradient_changed)
        end.set_visible(gradient.get_active())

        ui_g = self.group(page, "Interface Colors",
                          "Backgrounds of the parts around your windows. Automatic keeps the theme's.")
        self._colour_row(ui_g, "Title bars", k + "titleBar")
        self._colour_row(ui_g, "Menu bar", k + "menuBar")
        self._colour_row(ui_g, "Dock", k + "dock")
        self._colour_row(ui_g, "Menus and Control Center", k + "panels",
                         "Also notifications and the App Library")

    def _pick_wallpaper(self):
        dialog = Gtk.FileDialog(title="Choose a Wallpaper")
        f = Gtk.FileFilter()
        f.set_name("Pictures")
        f.add_mime_type("image/*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(f)
        dialog.set_filters(filters)

        def done(d, res):
            try:
                file = d.open_finish(res)
            except GLib.Error:
                return
            self.change("appearance.wallpaper", file.get_path(), "Wallpaper")
            self.toast("Wallpaper changed")
        dialog.open(self, None, done)

    # -- Animations -----------------------------------------------------------------

    # The parts people can fine-tune (design: MotionSettings), in the order
    # they meet them.
    MOTION_PARTS = (("switch", "Switches"), ("slider", "Sliders"), ("ink", "Button ink"),
                    ("wash", "Selected row"), ("list", "List edges"), ("fold", "Folded settings"),
                    ("dock", "Dock sway"), ("launch", "App launch"), ("petal", "Window petal"),
                    ("ring", "Desktop ring"), ("notch", "Media notch"), ("message", "Notification banners"),
                    ("progress", "Progress"), ("wait", "Short waits"))

    def page_motion(self, page):
        g = self.group(page, "Animations", "Windows and desktops move on springs, so they speed up and settle naturally.")
        self.switch(g, "Animations", "motion.enabled", "Turn off for instant changes")
        self.choice(g, "How alive", "motion.intensity",
                    [("Quiet", "quiet"), ("Gentle", "gentle"), ("Lively", "lively")])
        self.choice(g, "Speed", "motion.speed", [("Relaxed", "slow"), ("Normal", "normal"), ("Quick", "fast")])
        self.switch(g, "Petal and desktop ring", "motion.petalRing",
                    "A petal traces windows as they open and minimize. A ring follows desktop swipes.")
        self.switch(g, "Move wallpaper between desktops", "motion.wallpaper",
                    "Experimental. Follows horizontal swipes when animations are on.")
        self.choice(g, "Short waits", "appearance.waitStyle", shortwait.STYLES,
                    "What turns while something takes a moment")

        style = self.group(page, "Switches", "Try each one. Trying them doesn’t change any setting.")
        samples = Gtk.Box(homogeneous=True, spacing=8, margin_top=10, margin_bottom=14)
        for label, name in switches.STYLES:
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER)
            column.append(switches.toggle(label, name != "stem", lambda: self.s, name))
            column.append(Gtk.Label(label=label))
            samples.append(column)
        style.add(samples)
        self.choice(style, "Style", "appearance.switchStyle", switches.STYLES, "The switch used everywhere")

        self._fine_tune(page)

    def _fine_tune(self, page):
        """Every part's two dials, behind one sentence (design: AdvancedSettings)."""
        defaults = core.defaults()["settings"]["motion"]

        def tuned():
            return [title for part, title in self.MOTION_PARTS
                    if any(abs(self.s["motion"][part + f] - defaults[part + f]) > 1e-6 for f in ("Speed", "Strength"))]

        def sentence():
            names = tuned()
            if not names:
                return "Every part moves as designed."
            if len(names) == 1:
                return f"{names[0]} are tuned. Everything else moves as designed." if names[0].endswith("s") \
                    else f"{names[0]} is tuned. Everything else moves as designed."
            return f"{len(names)} parts are tuned. Everything else moves as designed."

        g = self.group(page, "Fine-Tuning", "Speed and strength for each moving part, one part at a time.")
        panels = fold.Fold(lambda: self.s, sentence())
        g.add(panels.summary)
        g.add(panels)
        chosen = {"part": self.MOTION_PARTS[0][0]}
        picker = Adw.ComboRow(title="Part", model=Gtk.StringList.new([t for _p, t in self.MOTION_PARTS]))
        panels.top.add(picker)
        quiet = {"on": False}

        def write(field, value):
            if quiet["on"]:
                return
            self.change(f"motion.{chosen['part']}{field}", round(value, 2), field)
            panels.summary.set_title(sentence())
        speed = self.slider(panels.bottom, "Speed", 0.1, 2, self.s["motion"][chosen["part"] + "Speed"],
                            lambda v: write("Speed", v), step=0.05)
        strength = self.slider(panels.bottom, "Strength", 0, 2, self.s["motion"][chosen["part"] + "Strength"],
                               lambda v: write("Strength", v), step=0.05)
        reset_row = Adw.ActionRow(title="Back to its starting values")
        reset = Gtk.Button(label="Reset This Part", valign=Gtk.Align.CENTER)
        reset_row.add_suffix(reset)
        panels.bottom.add(reset_row)

        def show_part(*_):
            chosen["part"] = self.MOTION_PARTS[picker.get_selected()][0]
            # Moving the dials to another part's values must not write them.
            quiet["on"] = True
            speed.set_value(self.s["motion"][chosen["part"] + "Speed"])
            strength.set_value(self.s["motion"][chosen["part"] + "Strength"])
            GLib.timeout_add(200, lambda: quiet.update(on=False))

        def reset_part(_b):
            speed.set_value(defaults[chosen["part"] + "Speed"])
            strength.set_value(defaults[chosen["part"] + "Strength"])
        picker.connect("notify::selected", show_part)
        reset.connect("clicked", reset_part)

    # -- Notifications ------------------------------------------------------------------

    def page_notifications(self, page):
        g = self.group(page)
        if not self.s["controlCenter"]["enabled"]:
            self.action(g, "Enable Control Center", lambda: self.show_page("control-center"),
                        "Turn on Control Center for Do Not Disturb and a notification list.")
            return
        dnd = core.notification_state()["dnd"]
        row = switches.SwitchRow(lambda: self.s, title="Do Not Disturb", subtitle="Keep notifications in the Control Center without showing them",
                            active=dnd)
        row.connect("notify::active", lambda r, _p: ok(["aurora-desktop", "switch", "dnd", "on" if r.get_active() else "off"]))
        g.add(row)

    def _keyboard(self, page):
        k = self.group(page, "Keyboard")
        self.choice(k, "Layout", "input.keyboardLayout",
                    [("English (US)", "us"), ("English (UK)", "gb"), ("German", "de"), ("French", "fr"),
                     ("Spanish", "es"), ("Italian", "it"), ("Portuguese", "pt"), ("Swedish", "se"),
                     ("Norwegian", "no"), ("Danish", "dk"), ("Dutch", "nl"), ("Japanese", "jp")])
        cmd = ["brightnessctl", "-c", "leds", "-d", "*kbd_backlight"]
        level = run([*cmd, "-m"]).strip().split(",")
        if len(level) > 3 and level[3].rstrip("%").isdigit():
            self.slider(k, "Keyboard backlight", 0, 100, int(level[3].rstrip("%")),
                        lambda v: self._run_change([*cmd, "set", f"{int(v)}%"]))
        else:
            k.add(Adw.ActionRow(title="Keyboard backlight", subtitle="Unavailable"))

    def _trackpad(self, page):
        t = self.group(page, "Trackpad")
        self.switch(t, "Try PoppyOS gestures", "input.poppyTrackpad",
                    "Longer swipes and slower scrolling. Turn off to restore your speeds.")
        self.switch(t, "Natural scrolling", "input.naturalScroll", "Content follows your fingers, as on macOS")
        self.switch(t, "Tap to click", "input.tapToClick", "Leave off to require a physical press and prevent accidental taps while typing.")
        self.switch(t, "Swipe between desktops", "input.threeFingerSwipe", "Three fingers left or right to switch, up for Overview and down to close")
        self.switch(t, "Swipe past several desktops", "input.continuousSwipe",
                    "Keep swiping to go further than the next desktop")
        self.slider(t, "Pointer speed", -1, 1, self.s["input"]["pointerSpeed"],
                    lambda v: self.change("input.pointerSpeed", round(v, 2), "Pointer speed"), step=0.05)
        self.choice(t, "Pointer acceleration", "input.acceleration",
                    [("On, as on macOS", "adaptive"), ("Off: the same speed however fast you move", "flat")],
                    "For the trackpad and any mouse")
        self.slider(t, "Scrolling speed", 0.25, 2, self.s["input"]["scrollSpeed"],
                    lambda v: self.change("input.scrollSpeed", round(v, 2), "Scrolling speed"), step=0.05)

    # -- Lock Screen ------------------------------------------------------------------

    def page_lock(self, page):
        g = self.group(page)
        self.switch(g, "Lock automatically", "lock.enabled")
        self.choice(g, "Lock after", "lock.afterMinutes",
                    [("1 minute", 1), ("2 minutes", 2), ("5 minutes", 5), ("10 minutes", 10),
                     ("15 minutes", 15), ("30 minutes", 30), ("1 hour", 60)])
        self.switch(g, "Lock before sleep", "lock.beforeSleep")
        who = self.group(page, description="Classic shows your wallpaper, this name and a password field. "
                                           "Only the time shows the time until you start typing. "
                                           "Hillside adds the date, a greeting, the battery, how many "
                                           "notifications wait and the song playing, never what they say.")
        self.choice(who, "Style", "lock.style",
                    [("Classic", "classic"), ("Only the time", "poppy"), ("Hillside", "hillside")])
        name = Adw.EntryRow(title="Name", text=generate.lock_name(self.s), show_apply_button=True)
        name.connect("apply", lambda r: self.change("lock.name", r.get_text().strip() or None, "Lock screen name"))
        who.add(name)
        now = self.group(page)
        self.action(now, "Lock Now", lambda: spawn(["aurora-desktop", "lock"]), "Or press ⌃ ⌘ Q",
                    icon="system-lock-screen-symbolic")

    # -- Battery ----------------------------------------------------------------------

    def page_battery(self, page):
        g = self.group(page)  # the page is already called Battery
        dev = next((l.strip() for l in run(["upower", "-e"]).splitlines() if "battery" in l.lower()), None)
        info = run(["upower", "-i", dev]) if dev else ""
        field = lambda name: (re.search(rf"{name}:\s+(.+)", info) or [None, "—"])[1].strip()
        from .lupine import ChargeRow
        charge = ChargeRow(dev, field("percentage"), field("state"), lambda: self.s)
        g.add(charge)
        charging = field("state") in ("charging", "pending-charge")
        for title, name, prop in (("Charging at" if charging else "Using", "energy-rate", "EnergyRate"),
                                  ("Time left", "time to empty", "TimeToEmpty"),
                                  ("Time until full", "time to full", "TimeToFull"),
                                  ("Health", "capacity", None)):
            value = field(name)
            if value.endswith("%"):
                try:
                    value = f"{float(value.rstrip('%').replace(',', '.')):.0f}%"
                except ValueError:
                    value = "—"
            elif value.endswith(" W"):
                try:
                    watts = float(value[:-2].replace(",", "."))
                    value = f"{watts:.1f} watts" if watts else "—"
                except ValueError:
                    value = "—"
            detail = Adw.ActionRow(title=title, subtitle=value.replace("-", " "), visible=value != "—")
            g.add(detail)
            if prop:
                charge.details[prop] = detail
        self.power_profiles(g)
        sleep = self.group(page, "Sleep")
        self.action(sleep, "Lock before sleep", lambda: self.show_page("lock"),
                    "On" if self.s["lock"]["beforeSleep"] else "Off")
        self.action(sleep, "Sleep Now", lambda: self._run_change(["aurora-desktop", "power", "sleep"]),
                    "Lock the Mac and put it to sleep")
        h = self.group(page, "Battery Health", "Stopping at 80% keeps the battery healthy when the Mac is usually plugged in.")
        limit = self.pending_limit = self.s["battery"]["chargeLimitPercent"]
        options = [("No limit", None), ("80%", 80)]
        if limit not in (None, 80):
            options.append((f"Unsupported ({limit}%)", limit))
        self.limit_row = self.choice(h, "Charge limit", battery.KEY, options,
                                     subtitle="When on, charging stops at 80% and starts again below 75%.")
        state = battery.thresholds()
        self.limit_row.set_sensitive(bool(state.get("supported")) and not self._applying_limit)
        if not state.get("supported"):
            self.limit_row.set_subtitle("Charge controls unavailable. Check Doctor for device status.")
        elif not battery.matches(state, limit):
            self.banner.set_title("Charge limit unverified. Choose 80% or No limit and apply.")
            self.banner.set_revealed(True)

        usage = self.group(page, "Battery Usage", "Average power draw while discharging over the past six hours. "
                           "Only hours with samples are shown.")
        row = self.action(usage, "Refresh usage", lambda: refresh(), icon="view-refresh-symbolic")
        bars = []

        def done(samples):
            row.set_sensitive(True)
            row.set_subtitle("" if samples else "No recent discharge samples available.")
            for bar in bars:
                usage.remove(bar)
            bars.clear()
            maximum = max([30] + [v for _, v in samples])
            for hour, watts in samples:
                title = "Last hour" if not hour else f"{hour}–{hour + 1} hours ago"
                bar = Adw.ActionRow(title=title)
                bar.add_suffix(Gtk.LevelBar(max_value=maximum, value=watts,
                                            width_request=130, valign=Gtk.Align.CENTER))
                bar.add_suffix(Gtk.Label(label=f"{watts:.1f} W", width_chars=7, xalign=1))
                usage.add(bar)
                bars.append(bar)

        def refresh():
            row.set_sensitive(False)
            in_background(battery.usage, done)
        refresh()

    def power_profiles(self, group):
        # Read the daemon's actual choices. Performance is hardware dependent.
        name = "org.freedesktop.UPower.PowerProfiles"
        row = Adw.ComboRow(title="Power mode", sensitive=False)
        group.add(row)
        try:
            proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, None, name,
                "/org/freedesktop/UPower/PowerProfiles", name, None)
        except GLib.Error:
            row.set_subtitle("Power profiles unavailable")
            return

        labels = {"power-saver": "Power Saver", "balanced": "Balanced", "performance": "Performance"}
        choices = []
        pending = False

        def refresh(*_):
            profiles = proxy.get_cached_property("Profiles")
            active = proxy.get_cached_property("ActiveProfile")
            values = [p["Profile"] for p in profiles.unpack()] if profiles else []
            available = bool(active and active.unpack() in values)
            with row.handler_block(handler):
                if values != choices:
                    choices[:] = values
                    row.set_model(Gtk.StringList.new([labels.get(v, v) for v in choices]))
                row.set_selected(values.index(active.unpack()) if available else Gtk.INVALID_LIST_POSITION)
                row.set_subtitle("" if available else "Power profiles unavailable")
                row.set_sensitive(available and not pending)

        def changed(*_):
            nonlocal pending
            index = row.get_selected()
            if pending or index >= len(choices):
                return
            value = choices[index]
            pending = True
            row.set_sensitive(False)

            def done(result):
                nonlocal pending
                pending = False
                refresh()
                if result.returncode:
                    self.toast("Couldn’t change power mode")

            in_background(lambda: ok(["powerprofilesctl", "set", value]), done)

        handler = row.connect("notify::selected", changed)
        proxy.connect("g-properties-changed", refresh)
        refresh()

    def apply_system(self):
        if self._applying_limit:
            return
        limit = self.pending_limit
        self._applying_limit = True
        self.limit_row.set_sensitive(False)
        self.banner.set_title("Applying battery limit…")
        self.banner.set_sensitive(False)

        def done(error):
            self._applying_limit = False
            self.limit_row.set_sensitive(True)
            self.banner.set_sensitive(True)
            if error:
                self.banner.set_title(error)
            elif self.pending_limit != limit:
                self.banner.set_title("Apply the new battery charge limit?")
            else:
                self.s = core.load()
                self.banner.set_revealed(False)
                self.toast("Battery limit verified.")

        in_background(lambda: battery.apply_limit(limit), done)

    # -- Touch ID -----------------------------------------------------------------------

    def page_touchid(self, page):
        if not core.hw.supported("touchid"):
            self.group(page, "Fingerprints", "Touch ID unavailable on this system. Use your account password.")
            return
        g = self.group(page, "Fingerprints", "Use your finger instead of your password to unlock this Mac and to allow changes.")
        user = os.environ.get("USER", "")
        loading = Adw.ActionRow(title="Looking for saved fingerprints…")
        g.add(loading)
        actions = self.group(page)
        self.action(actions, "Add a Fingerprint…", lambda: self._enroll(user, page),
                    "Touch the sensor several times when asked", icon="list-add-symbolic")

        def done(result):
            g.remove(loading)
            fingers = re.findall(r"- #\d+: (.+)", result.stdout)
            if result.returncode and not fingers:
                g.add(Adw.ActionRow(title="Couldn't read your fingerprints",
                                    subtitle="The Touch ID sensor didn't answer. Try again after a restart."))
                return
            if not fingers:
                g.add(Adw.ActionRow(title="No fingerprints yet"))
                return
            for f in fingers:
                g.add(Adw.ActionRow(title=f.replace("-", " ").title(), subtitle="Saved"))
            self.action(actions, "Test Touch ID…", lambda: self._test_finger(user),
                        "Check that a saved finger is recognized. Changes nothing.",
                        icon="security-high-symbolic")
            remove = Adw.ActionRow(title="Remove All Fingerprints", activatable=True, css_classes=["error"])
            remove.connect("activated", lambda *_: self._remove_fingers(user))
            actions.add(remove)
        in_background(lambda: ok(["fprintd-list", user]), done)

    def _test_finger(self, user):
        """Touch the sensor once and hear whether the finger is recognised."""
        if self._fprint_busy:
            self.toast("A Touch ID action is already in progress")
            return
        try:
            proc = subprocess.Popen(["fprintd-verify", user], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
        except OSError:
            self.toast("Touch ID isn't available right now")
            return
        self._fprint_busy = True
        cancelled = {"yes": False}
        dialog = Adw.AlertDialog(heading="Test Touch ID", body="Touch the sensor with a saved finger.")
        sign = TouchSign(72)
        steady = Gtk.CenterBox(width_request=300)  # the card keeps its width as the words change
        steady.set_center_widget(sign)
        dialog.set_extra_child(steady)
        sign.connect("map", lambda *_: sign.rest())
        dialog.add_response("cancel", "Cancel")

        def on_response(*_):
            cancelled["yes"] = True
            if proc.poll() is None:
                proc.terminate()

        dialog.connect("response", on_response)
        dialog.present(self)

        def work():
            try:
                out, _ = proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return "No finger touched the sensor"
            if cancelled["yes"] or proc.returncode < 0:
                return None  # cancelled
            if "verify-match" in out:
                return "Touch ID recognized your finger"
            if "verify-no-match" in out:
                return "That finger wasn't recognized"
            _kind, msg = core.classify_fprint_error(out, proc.returncode, cancelled["yes"])
            return msg

        def finished(message):
            self._fprint_busy = False
            if message == "Touch ID recognized your finger":
                sign.yes()
                dialog.set_body("That’s you.")
                dialog.set_response_label("cancel", "Done")
                return
            if message == "That finger wasn't recognized":
                sign.no()
                dialog.set_body(message + ".")
                dialog.set_response_label("cancel", "Done")
                return
            dialog.close()
            if message:
                self.toast(message)
        in_background(work, finished)

    def _enroll(self, user, page):
        """Add a fingerprint, showing fprintd-enroll's progress in a dialog."""
        if self._fprint_busy:
            self.toast("A Touch ID action is already in progress")
            return
        self._fprint_busy = True
        cancelled = {"yes": False}
        proc_box = {"proc": None}
        dialog = Adw.AlertDialog(heading="Add a Fingerprint",
                                 body="Confirm with your password if asked, then touch the Touch ID sensor.")
        sign = TouchSign(96)
        steady = Gtk.CenterBox(width_request=300)  # the card keeps its width as the words change
        steady.set_center_widget(sign)
        dialog.set_extra_child(steady)
        sign.connect("map", lambda *_: sign.rest())
        dialog.add_response("cancel", "Cancel")

        def on_response(*_):
            cancelled["yes"] = True
            p = proc_box["proc"]
            if p is not None and p.poll() is None:
                p.terminate()

        dialog.connect("response", on_response)
        dialog.present(self)
        stages = {"n": 0, "total": 10}

        def update(text, fraction=None):
            dialog.set_body(text)
            if fraction is not None:
                sign.learn(fraction)
            return False

        def work():
            # Request interactive Polkit authorization first so stale-agent or
            # cancellation states surface cleanly before claiming the sensor.
            try:
                auth_proc = subprocess.Popen([
                    "pkcheck", "--allow-user-interaction",
                    "--action-id", "net.reactivated.fprint.device.enroll",
                    "--process", str(os.getpid()),
                ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            except OSError:
                auth_proc = None
            if auth_proc is not None:
                proc_box["proc"] = auth_proc
                if cancelled["yes"] and auth_proc.poll() is None:
                    auth_proc.terminate()
                try:
                    auth_out, _ = auth_proc.communicate(timeout=120)
                except subprocess.TimeoutExpired:
                    auth_proc.kill()
                    auth_proc.communicate()
                    return (False, "denied", "Authentication timed out.")
                if cancelled["yes"]:
                    return (False, "cancelled", "")
                if auth_proc.returncode != 0:
                    kind, msg = core.classify_fprint_error(auth_out, auth_proc.returncode, cancelled["yes"])
                    return (False, kind, msg)

            stages["total"] = core.fprint_enroll_stages(default=10)
            GLib.idle_add(update, "Rest your finger on the Touch ID sensor.", 0.0)
            try:
                proc = subprocess.Popen(["fprintd-enroll", user], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1)
            except OSError as e:
                return (False, "unavailable", f"Touch ID sensor is unavailable ({e.strerror}).")
            proc_box["proc"] = proc
            if cancelled["yes"] and proc.poll() is None:
                proc.terminate()

            done_ok = False
            lines = []
            for line in proc.stdout:
                lines.append(line)
                if "enroll-stage-passed" in line:
                    stages["n"] += 1
                    total = max(stages["total"], stages["n"])
                    share = min(0.95, stages["n"] / total)
                    # The sign fills in; a count (it can be 37) only discourages.
                    GLib.idle_add(update, "Lift your finger, then touch again." if share < 0.6
                                  else "Almost there. Now use the edges of your finger.", share)
                elif "enroll-retry-scan" in line or "enroll-swipe-too-short" in line or "enroll-finger-not-centered" in line:
                    GLib.idle_add(update, "Try again: rest your finger flat on the sensor.")
                elif "enroll-completed" in line:
                    done_ok = True
                    GLib.idle_add(update, "Fingerprint saved.", 1.0)
                elif "enroll-duplicate" in line:
                    GLib.idle_add(update, "That finger is already saved.")
                elif "enroll-data-full" in line:
                    GLib.idle_add(update, "Touch ID storage is full.")
            rc = proc.wait()
            if done_ok:
                return (True, "ok", "Fingerprint added")
            kind, msg = core.classify_fprint_error("".join(lines), rc, cancelled["yes"])
            return (False, kind, msg)

        def finished(result):
            self._fprint_busy = False
            done_ok, kind, msg = result
            if done_ok:
                spawn(["/run/current-system/sw/bin/aurora-desktop", "generate", "idle"])
                sign.yes()
                dialog.set_heading("Touch ID is ready")
                dialog.set_body("Use it to unlock this Mac and to allow changes.")
                dialog.set_response_label("cancel", "Done")
                self._rebuild_page("touchid")
                return
            dialog.close()
            if kind != "cancelled":
                self.toast(msg or "No fingerprint added")
            self._rebuild_page("touchid")
        in_background(work, finished)

    def _rebuild_page(self, pid):
        old = self.built.pop(pid, None)
        if old:
            self.stack.remove(old)
        self.show_page(pid)
        if old is not None and self.stack.get_visible_child_name() != pid:
            self.stack.set_visible_child_name(pid)

    def _remove_fingers(self, user):
        if self._fprint_busy:
            self.toast("A Touch ID action is already in progress")
            return
        dialog = Adw.AlertDialog(heading="Remove all fingerprints?", body="You'll use your password until you add one again.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_d, r):
            if r != "remove":
                return
            self._fprint_busy = True

            def done(res):
                self._fprint_busy = False
                if res.returncode == 0:
                    spawn(["/run/current-system/sw/bin/aurora-desktop", "generate", "idle"])
                    self.toast("Fingerprints removed")
                else:
                    _kind, msg = core.classify_fprint_error(res.stdout + "\n" + res.stderr, res.returncode)
                    self.toast(msg or "Couldn't remove your fingerprints")
                self._rebuild_page("touchid")

            in_background(lambda: ok(["fprintd-delete", user]), done)

        dialog.connect("response", answer)
        dialog.present(self)

    # -- About ---------------------------------------------------------------------------

    def page_about(self, page):
        osr = {k: v.strip('"') for k, v in
               (l.split("=", 1) for l in Path("/etc/os-release").read_text().splitlines() if "=" in l)}
        # The system's logo, name and version, like the top of About This Mac.
        t = core.theme(self.s)
        head = self.group(page)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=t["space"]["xs"],
                      margin_bottom=t["space"]["lg"])
        logo = core.DESIGN / "Logos" / "poppy-logo.png"
        if logo.exists():
            pic = Gtk.Image.new_from_file(str(logo))
            pic.set_pixel_size(t["control"] * 4)
            pic.set_margin_bottom(t["space"]["sm"])
            box.append(pic)
        box.append(Gtk.Label(label=osr.get("NAME", "PoppyOS"), css_classes=["title-1"]))
        box.append(Gtk.Label(label=f"Version {osr.get('VERSION_ID', '')}".strip(), css_classes=["dim-label"]))
        box.append(Gtk.Label(label="Built on Aurora", css_classes=["caption", "dim-label"]))
        head.add(box)

        g = self.group(page)
        model = Path("/proc/device-tree/model")
        mem = int(re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) // (1024 * 1024)
        df_lines = run(["df", "-B1", "--output=size,avail", "/"]).splitlines()
        df = [f"{int(n) / 1e9:.0f} GB" for n in df_lines[-1].split()] if len(df_lines) > 1 else []
        rows = [
            ("Model", model.read_text().strip("\x00 \n") if model.exists() else "MacBook Pro"),
            ("Chip", "Apple M4 Pro"),
            ("Memory", f"{next((m for m in (8, 16, 18, 24, 32, 36, 48, 64, 96, 128) if m >= mem), mem)} GB"),
            ("Storage", f"{df[1]} free of {df[0]}" if len(df) == 2 else "—"),
            ("System", osr.get("PRETTY_NAME", "PoppyOS")),
            ("Desktop", run(["hyprctl", "version"]).split("\n")[0].split(" built")[0] or "Hyprland"),
        ]
        for title, value in rows:
            r = Adw.ActionRow(title=title, subtitle=value, subtitle_selectable=True)
            r.add_css_class("property")
            g.add(r)
        files = self.group(page, "Your Settings File", "Every choice here lives in one file that AI agents can edit too.")
        self.action(files, str(core.SETTINGS_PATH).replace(str(core.HOME), "~"),
                    lambda: spawn(["nautilus", "--select", str(core.SETTINGS_PATH)]), "Show in Files",
                    icon="folder-open-symbolic")

    # -- closing --------------------------------------------------------------------

    def _on_close(self, *_):
        if self._applying_limit:
            self.toast("Waiting for battery verification…")
            return True
        # Flush the last drag before the main loop can exit. Each slider
        # owns at most one delayed write, including after a Reset click.
        for source, commit in list(self.pending_sliders.values()):
            GLib.source_remove(source)
            commit()
        if self.refresh_source:
            GLib.source_remove(self.refresh_source)
        self._refresh_now()
        return False


class SettingsApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        ui.start_app()
        ui.install_css(settings_css(core.theme()))

    def do_command_line(self, cmdline):
        args = cmdline.get_arguments()[1:]
        page = args[args.index("--page") + 1] if "--page" in args and args.index("--page") + 1 < len(args) else None
        if self.window is None:
            self.window = SettingsWindow(self)
            page = page or "home"
        self.window.present()
        if page == "tile":
            self.window.show_page("windows")
            self.window._tile_picker()
        elif page:
            self.window.show_page(page)
        return 0


def main():
    if "--setup" in sys.argv[1:]:
        from . import setup
        sys.exit(setup.main(sys.argv))
    if sys.argv[1:] == ["--preview-motion"]:
        app = Adw.Application(application_id="dev.poppyos.MotionPreview", flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.connect("startup", lambda *_: ui.start_app())
        app.connect("activate", studio.showcase)
        sys.exit(app.run(sys.argv[:1]))
    sys.exit(SettingsApp().run(sys.argv))
