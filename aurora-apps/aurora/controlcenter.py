"""Control Center and the menu-bar menus: small cards that grow out of the menu bar.

    aurora-controlcenter              open or close Control Center (top-right corner)
    aurora-controlcenter --menu       open or close the Poppy menu (under the logo)
    aurora-controlcenter --app-menu   the menu of the app you're using (under its name)
    aurora-controlcenter --wifi       the Wi-Fi menu, under the pointer
    aurora-controlcenter --bluetooth  the Bluetooth menu
    aurora-controlcenter --sound      the Sound menu
    aurora-controlcenter --battery    the Battery menu
    aurora-controlcenter --notifications  your notifications, and Do Not Disturb
    aurora-controlcenter --calendar   today's date and this month
    aurora-controlcenter --screenshot open the ⇧⌘5 Screenshot menu
    aurora-controlcenter --power ACT  Restart / Shut Down / Log Out countdown dialog
    aurora-controlcenter --force-quit ⌥⌘Esc Force Quit Applications picker
    aurora-controlcenter --dnd on|off Do Not Disturb (with OSD indicator)

Control Center has Wi-Fi, Bluetooth and Do Not Disturb, the display and
sound sliders and what's playing. Your notifications open from the shooting
star, the calendar from the clock and the battery menu from the battery. With the
Control Center turned on in settings, this app is also the desktop's
notification service (notifications.py). It talks to the same services
Settings does (nmcli, bluetoothctl, wpctl, brightnessctl, playerctl) and
stays running in the background so everything opens instantly.
"""

import json
import math
import queue
import sys
import threading
import time

from . import ui  # noqa: F401  (must come before Gtk: it sets up layer-shell)
from . import core, popup, hud, island, notifications, notch, slider as slider_ui, switches  # noqa: E402
from .core import ok, run, spawn  # noqa: E402

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

APP_ID = "dev.aurora.ControlCenter"


# The theme's spacing scale (xs 4, sm 8, md 12, lg 16, xl 24): every gap below.
SPACE = core.defaults()["theme"]["space"]


def css(t):
    sp = t["space"]
    inner = t["radius-row"]
    return f"""
.popup-card.notch {{ background: transparent; box-shadow: none; color: white; border: none; border-radius: 0 0 30px 30px; padding: 37px 20px 14px; }}
.notch button {{ color: white; min-width: {t['control']}px; padding: 3px; }}
.notch button:hover {{ background: rgba(255,255,255,0.15); }}
.notch .artist {{ color: #c1bdb8; font-size: 12px; }}
.notch button.timer {{ background: rgba(255,255,255,0.12); color: white; font-weight: normal; font-size: 12px;
    min-height: 0; padding: {sp['xs']}px {sp['sm']}px; border-radius: {t['radiusSmall']}px; box-shadow: none; }}
.notch button.timer:hover {{ background: rgba(255,255,255,0.2); }}
.cc {{ padding: 0; }}
.cc .section {{ padding: {sp['sm']}px; }}
.cc .toggle {{
  background: none; box-shadow: none; border-radius: {inner - sp['xs']}px;
  padding: {sp['xs']}px; min-height: {t['control']}px;
}}
.cc .toggle:hover {{ background: alpha(@text, 0.06); }}
.cc .bubble {{
  min-width: {t['control']}px; min-height: {t['control']}px; border-radius: {t['radiusSmall']}px;
  background: @surfaceHigh; color: @text;
}}
.cc .on .bubble {{ background: @accent; color: @accentText; }}
.cc .name {{ font-weight: 600; }}
.cc .state {{ color: @subtext; font-size: {t['fontSize'] - 2}px; }}
.cc .focus {{ min-height: 0; }}
.cc scale {{ padding: 3px 0; margin: 0 {sp['xs']}px; }}
.cc .heading {{ font-weight: 600; margin: 0 0 {sp['xs']}px; }}
/* No padding: the heading's flower sits right over the slider's mark. */
.cc button.link-heading {{ background: none; box-shadow: none; padding: 0; min-height: 0; }}
.cc button.link-heading:hover {{ color: #{t['palette']['poppy-text']}; }}
.cc .media button {{ min-width: {t['control']}px; min-height: {t['control']}px; border-radius: {t['radiusSmall']}px; }}
.menu .row label {{ font-size: 13.5px; font-weight: 500; }}
.menu .app-title {{ min-height: {t['control']}px; padding: 0 {sp['sm']}px; }}
.menu .shortcut {{ color: @overlay; }}
.menu .row:hover .shortcut {{ color: #{t['palette']['on-poppy-wash']}; }}

/* Wi-Fi, Bluetooth and Sound menus, like macOS: a title with a switch,
   then rows with a round icon that's the accent colour when in use. */
.menu .header {{ min-height: {t['control']}px; padding: {sp['xs']}px {sp['sm']}px; }}
.menu .header label {{ font-weight: 600; }}
.menu .heading {{ color: @subtext; font-size: {t['fontSize'] - 2}px; font-weight: 600; margin: {sp['xs']}px {sp['sm']}px 0; }}
.menu .item {{ padding: {sp['xs'] // 2}px {sp['xs']}px; }}
.menu .item .bubble {{
  min-width: {t['control'] - sp['xs']}px; min-height: {t['control'] - sp['xs']}px; border-radius: {t['radiusSmall']}px;
  background: @surfaceHigh; color: @text;
}}
.menu .item.on .bubble {{ background: @accent; color: @accentText; }}
.menu .item:hover .bubble {{ background: alpha(#{t['palette']['on-poppy-wash']}, 0.15); color: #{t['palette']['on-poppy-wash']}; }}
.menu .item .dim {{ color: @overlay; }}
.menu .item:hover .dim {{ color: #{t['palette']['on-poppy-wash']}; }}
.menu .quiet {{ color: @overlay; padding: {sp['xs']}px {sp['sm']}px; }}
.menu .quiet.warning {{ color: @text; font-weight: 600; }}
.menu calendar.month {{ background: none; border: none; margin: {sp['xs']}px {sp['sm']}px; }}
.menu calendar.month > header {{ border: none; background: none; }}
.menu calendar.month > grid > label:selected {{
  background: @accent; color: @accentText; border-radius: {t['radiusSmall']}px; }}
.menu scale {{ margin: 0 {sp['xs']}px; }}

/* Force Quit Applications picker */
.fq-list {{
  background: alpha(@surface, 0.65);
  border: 1px solid alpha(@surfaceHigh, 0.5);
  border-radius: {inner}px;
  padding: {sp['xs']}px;
}}
.fq-row {{
  border-radius: {max(4, inner - sp['xs'])}px;
  padding: {sp['xs'] + 2}px {sp['sm']}px;
}}
.fq-row:selected {{
  background: @accent;
  color: @accentText;
}}
.fq-row:selected .dim {{ color: alpha(@accentText, 0.78); }}
""" + notifications.css(t)


# --- reading state (on a thread) --------------------------------------------------

def read_state():
    wifi_on = run(["nmcli", "radio", "wifi"]).strip() == "enabled"
    ssid = ""
    for line in run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"]).splitlines():
        if line.startswith("yes:"):
            ssid = core.nm_fields(line)[1]
            break
    bt = run(["bluetoothctl", "show"])
    bt_on = "Powered: yes" in bt
    bt_device = ""
    if bt_on:
        for line in run(["bluetoothctl", "devices", "Connected"]).splitlines():
            parts = line.split(" ", 2)
            if len(parts) == 3:
                bt_device = parts[2]
                break
    brightness = core.brightness()
    volume, muted = core.volume()
    media = run(["playerctl", "metadata", "--format", "{{status}}\t{{title}}\t{{artist}}"]).strip().split("\t")
    playing = media if len(media) == 3 and media[1] else None
    return {
        "wifi": wifi_on, "ssid": ssid, "bt": bt_on, "btDevice": bt_device,
        "brightness": brightness, "volume": volume, "muted": muted, "media": playing,
    }


# --- Control Center -----------------------------------------------------------------

def _bubble(icon):
    """Small themes sometimes omit all three status symbols."""
    kwargs = dict(css_classes=["bubble"], valign=Gtk.Align.CENTER)
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if theme.has_icon(icon) or icon not in (
            "network-wireless-symbolic", "bluetooth-symbolic", "notifications-disabled-symbolic"):
        return Gtk.Image(icon_name=icon, **kwargs)

    def draw(widget, cr, width, height):
        color = widget.get_color()
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
        cr.translate(width/2, height/2)
        cr.set_line_width(1.8)
        cr.set_line_cap(1)
        cr.set_line_join(1)
        if icon == "network-wireless-symbolic":
            for r in (10, 6, 2):
                cr.new_sub_path()
                cr.arc(0, 5, r, -2.4, -.74)
        elif icon == "bluetooth-symbolic":
            for x, y in ((-4, -4), (4, 4), (0, 7), (0, -7), (4, -4), (-4, 4)):
                cr.line_to(x, y)
        else:
            cr.arc(0, 0, 6.5, 0, math.tau)
            cr.move_to(-3, 0)
            cr.line_to(3, 0)
        cr.stroke()

    area = Gtk.DrawingArea(**kwargs)
    area.set_draw_func(draw)
    return area


class Toggle(Gtk.Button):
    """A round icon that fills with the accent when on, with a name and state."""

    def __init__(self, icon, name, on_click):
        super().__init__(css_classes=["toggle"], has_frame=False)
        box = Gtk.Box(spacing=SPACE["sm"])  # icon to word, as everywhere
        self.bubble = _bubble(icon)
        box.append(self.bubble)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        text.append(Gtk.Label(label=name, xalign=0, css_classes=["name"]))
        self.state = Gtk.Label(xalign=0, css_classes=["state"], ellipsize=3, max_width_chars=14)
        text.append(self.state)
        box.append(text)
        self.set_child(box)
        self.connect("clicked", lambda *_: on_click())

    def show(self, on, state):
        if on:
            self.add_css_class("on")
        else:
            self.remove_css_class("on")
        self.state.set_label(state)
        self.state.set_visible(bool(state))


def slider(icon, on_change):
    box = Gtk.Box(spacing=SPACE["sm"])
    box.append(Gtk.Image(icon_name=icon, valign=Gtk.Align.CENTER))
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
    scale.set_hexpand(True)
    scale.get_adjustment().set_step_increment(5)
    value = Gtk.Label(label="0%", width_chars=5, xalign=1, valign=Gtk.Align.CENTER, css_classes=["numeric"])
    scale.connect("value-changed", lambda sc: value.set_label(f"{sc.get_value():.0f}%"))
    pending = {"id": 0, "quiet": False}

    def changed(sc):
        if pending["quiet"]:
            return
        if pending["id"]:
            GLib.source_remove(pending["id"])
        pending["id"] = GLib.timeout_add(60, lambda: (on_change(sc.get_value()), pending.update(id=0), False)[2])
    scale.connect("value-changed", changed)
    # Refresh the motion preferences when the resident popup reopens.
    preferences = core.load()
    box.connect("map", lambda *_: preferences.update(core.load()))
    title = "Brightness" if icon == "display-brightness-symbolic" else "Volume"
    track = slider_ui.dress(scale, title, lambda: preferences)
    track.set_size_request(-1, 28)
    box.append(track)
    box.append(value)

    def set_quietly(v):
        if pending["id"] or track.drop.pressed:
            return  # A late background read must not overwrite the user's edit.
        pending["quiet"] = True
        scale.set_value(v)
        pending["quiet"] = False
    box.set_value = set_quietly
    return box


class ControlCenter(Gtk.Box):
    def __init__(self, close, center):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["cc"])
        self.close = close
        self.center = center
        self.s = {}

        # Wi-Fi and Bluetooth on the left, Do Not Disturb on the right.
        top = Gtk.Box(spacing=4, homogeneous=True)
        net = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["section"])
        self.wifi = Toggle("network-wireless-symbolic", "Wi-Fi", lambda: self._switch("wifi"))
        self.bt = Toggle("bluetooth-symbolic", "Bluetooth", lambda: self._switch("bluetooth"))
        net.append(self.wifi)
        net.append(self.bt)
        top.append(net)
        focus = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["section"], valign=Gtk.Align.FILL)
        self.dnd = Toggle("notifications-disabled-symbolic", "Do Not Disturb", lambda: self._switch("dnd"))
        self.dnd.set_vexpand(True)
        focus.append(self.dnd)
        top.append(focus)
        self.append(top)

        self.brightness = slider("display-brightness-symbolic",
                                 lambda v: ok(core.panel_command("-n2", "set", f"{max(1, int(v))}%")))
        self.append(self._section("Display", self.brightness))
        self.volume = slider("audio-volume-high-symbolic",
                             lambda v: ok(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v / 100:.2f}"]))
        self.append(self._section("Sound", self.volume))

        # What's playing, only while something is.
        self.media = Gtk.Box(spacing=SPACE["sm"], css_classes=["section", "media"])
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.title = Gtk.Label(xalign=0, ellipsize=3, css_classes=["name"])
        self.artist = Gtk.Label(xalign=0, ellipsize=3, css_classes=["state"])
        text.append(self.title)
        text.append(self.artist)
        self.media.append(text)
        self.play = None
        for icon, cmd in (("media-skip-backward-symbolic", "previous"), ("media-playback-start-symbolic", "play-pause"),
                          ("media-skip-forward-symbolic", "next")):
            b = Gtk.Button(icon_name=icon, has_frame=False, valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b, c=cmd: (ok(["playerctl", c]), GLib.timeout_add(250, self._later)))
            self.media.append(b)
            if cmd == "play-pause":
                self.play = b
        self.media.set_visible(False)
        self.append(self.media)

        # Read now, while the service starts at login, so the first open
        # already shows the real Wi-Fi, brightness and volume (design:
        # never make anyone wait); each open reads again.
        self.refresh()

    def _section(self, heading, child):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["section"])
        link = Gtk.Button(halign=Gtk.Align.START, css_classes=["heading", "flat", "link-heading"], has_frame=False,
                          tooltip_text=f"Open {heading} Settings")
        link.set_child(ui.sign(core.load(), "sound" if heading == "Sound" else None, heading, indent=True))
        page = "brightness" if heading == "Display" else "output"
        link.connect("clicked", lambda *_: (self.close(), spawn(["aurora-settings", "--page", page])))
        box.append(link)
        box.append(child)
        return box

    def _later(self):
        self.refresh()
        return False

    def refresh(self):
        if getattr(self, "_refreshing", False):
            self._refresh_again = True
            return
        self._refreshing = True
        def received(state):
            self._refreshing = False
            if getattr(self, "_refresh_again", False):
                self._refresh_again = False
                self.refresh()
            else:
                self._show(state)
        ui.in_background(read_state, received)

    def _show(self, s):
        self.s = s
        s["dnd"] = self.center.dnd if self.center else False
        self.wifi.show(s["wifi"], s["ssid"] if s["wifi"] else "Off")
        self.bt.show(s["bt"], s["btDevice"] or ("On" if s["bt"] else "Off"))
        self.dnd.show(s["dnd"], "On" if s["dnd"] else "")
        self.brightness.set_sensitive(s["brightness"] is not None)
        if s["brightness"] is not None:
            self.brightness.set_value(s["brightness"])
        self.volume.set_value(0 if s["muted"] else s["volume"])
        m = s["media"]
        self.media.set_visible(bool(m))
        if m:
            self.title.set_label(m[1])
            self.artist.set_label(m[2])
            self.artist.set_visible(bool(m[2]))
            self.play.set_icon_name("media-playback-pause-symbolic" if m[0] == "Playing" else "media-playback-start-symbolic")

    def _switch(self, what):
        key = {"wifi": "wifi", "bluetooth": "bt", "dnd": "dnd"}[what]
        on = not self.s.get(key, False)
        if what == "dnd":
            if self.center:
                self.center.set_dnd(on)
            self._show(self.s)
            return
        button = self.wifi if what == "wifi" else self.bt
        button.set_sensitive(False)

        def done(result):
            button.set_sensitive(True)
            if result.returncode:
                button.show(self.s.get(key, False), "Change failed")
            GLib.timeout_add(800, self._later)

        ui.in_background(lambda: ok(["aurora-desktop", "switch", what, "on" if on else "off"], timeout=10), done)


class NotificationList(Gtk.Box):
    """Every notification you haven't cleared, newest first, grouped by app."""

    def __init__(self, center, close_panel, clear):
        t = core.theme()
        sp = t["space"]
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=sp["xs"],
                         margin_start=sp["xs"], margin_end=sp["xs"], margin_bottom=sp["xs"])
        self.center = center
        self.close_panel = close_panel
        self.clear = clear
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=sp["xs"])
        # Grows with the list up to a panel's width tall, then scrolls.
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                    max_content_height=t["panelWidth"])
        scroll.set_child(self.list)
        self.append(scroll)
        self.empty = Gtk.Label(label="Nothing new", css_classes=["empty"])
        self.append(self.empty)
        center.watchers.append(self.rebuild)
        self.rebuild()

    def rebuild(self):
        while (child := self.list.get_first_child()):
            self.list.remove(child)
        groups = {}
        for n in self.center.items:
            groups.setdefault(n["appName"], []).append(n)
        for entries in groups.values():
            self.list.append(notifications.card(entries[0], self.center, after_click=self.close_panel))
            if len(entries) > 1:
                rest = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for n in entries[1:]:
                    rest.append(notifications.card(n, self.center, after_click=self.close_panel))
                self.list.append(Gtk.Expander(label=f"{len(entries) - 1} more", child=rest))
        has = bool(self.center.items)
        self.empty.set_visible(not has)
        self.clear.set_visible(has)


class NotificationsMenu(Gtk.Box):
    """Under the shooting star: your notifications, Do Not Disturb, and Settings."""

    def __init__(self, center, close):
        sp = core.theme()["space"]
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu", "cc", "notices"])
        self.center = center
        self.quiet = False
        head = Gtk.Box(css_classes=["header"], spacing=sp["sm"])
        head.append(Gtk.Label(label="Notifications", xalign=0, hexpand=True))
        self.clear = Gtk.Button(label="Clear All", css_classes=["clear"], valign=Gtk.Align.CENTER,
                                visible=False)
        self.clear.connect("clicked", lambda *_: center.clear())
        head.append(self.clear)
        self.append(head)
        self.append(Gtk.Separator())
        if center:
            self.append(NotificationList(center, close, self.clear))
        else:
            self.append(Gtk.Label(label="Notifications show for a moment and aren't kept while "
                                        "Control Center is off", xalign=0, wrap=True, css_classes=["quiet"]))
        self.append(Gtk.Separator())
        dnd = Gtk.Box(css_classes=["header"])
        dnd.append(Gtk.Label(label="Do Not Disturb", xalign=0, hexpand=True))
        self.dnd = switches.toggle("Do Not Disturb", False, core.load)
        self.dnd.connect("toggled", self._toggled)
        self.dnd.set_sensitive(center is not None)
        dnd.append(self.dnd)
        self.append(dnd)
        self.append(Gtk.Separator())
        self.append(_settings_row("Notification Settings…", "notifications", close))
        self.refresh()

    def _toggled(self, sw):
        if not self.quiet and self.center:
            self.center.set_dnd(sw.get_active())

    def refresh(self):
        self.quiet = True
        self.dnd.set_active(bool(self.center and self.center.dnd))
        self.quiet = False
        if self.center:
            for watch in self.center.watchers:
                watch()  # "5m ago" stays true


# --- Wi-Fi, Bluetooth and Sound menus ------------------------------------------------
#
# Clicking one of these icons in the menu bar opens a small menu under it,
# like macOS: a switch at the top, what's nearby, and a way to Settings.

def _header(title, on_toggle=None):
    box = Gtk.Box(css_classes=["header"])
    box.append(Gtk.Label(label=title, xalign=0, hexpand=True))
    switch = None
    if on_toggle:
        switch = switches.toggle(title, False, core.load)
        switch.connect("toggled", lambda sw: on_toggle(sw.get_active()))
        box.append(switch)
    box.switch = switch
    return box


def _heading(text):
    return Gtk.Label(label=text, xalign=0, css_classes=["heading"])


def _item(icon, label, on, on_click, suffix=None):
    """A row with a round icon (accent when `on`), a name and maybe a small icon after it."""
    row = Gtk.Button(css_classes=["row", "item"] + (["on"] if on else []), has_frame=False)
    box = Gtk.Box(spacing=8)
    box.append(_bubble(icon))
    box.append(Gtk.Label(label=label, xalign=0, hexpand=True, ellipsize=3))
    if suffix:
        box.append(Gtk.Image(icon_name=suffix, css_classes=["dim"]))
    row.set_child(box)
    row.connect("clicked", lambda *_: on_click())
    return row


def _settings_row(label, page, close):
    row = Gtk.Button(css_classes=["row"], has_frame=False)
    row.set_child(Gtk.Label(label=label, xalign=0))
    row.connect("clicked", lambda *_: (close(), spawn(["aurora-settings", "--page", page])))
    return row


class _Menu(Gtk.Box):
    """A menu that rebuilds its middle part from state read on a thread."""

    title = ""
    settings = ("", "")

    def __init__(self, close):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu"])
        self.close = close
        self.quiet = False  # True while we set the switch ourselves
        self.top = _header(self.title, self._toggled if self.has_switch() else None)
        self.append(self.top)
        self.append(Gtk.Separator())
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.append(self.body)
        self.append(Gtk.Separator())
        self.append(_settings_row(self.settings[0], self.settings[1], close))
        # Read once while the service starts, so the first open shows the
        # real state instead of "off" for a moment; each open reads again.
        self.refresh()

    def has_switch(self):
        return True

    def refresh(self):
        ui.in_background(self.read, self._fill)

    def _toggled(self, on):
        if not self.quiet:
            self.toggle(on)

    def _later(self, ms=1500):
        GLib.timeout_add(ms, lambda: (self.refresh(), False)[1])

    def _fill(self, state):
        if self.top.switch is not None:
            self.quiet = True
            self.top.switch.set_active(state["on"])
            self.quiet = False
        while (child := self.body.get_first_child()):
            self.body.remove(child)
        self.fill(state)

    def note(self, text):
        self.body.append(Gtk.Label(label=text, xalign=0, css_classes=["quiet"]))


class WifiMenu(_Menu):
    title = "Wi-Fi"
    settings = ("Wi-Fi Settings…", "wifi")

    def read(self):
        on = run(["nmcli", "radio", "wifi"]).strip() == "enabled"
        return {"on": on, "nets": core.wifi_networks() if on else [], "saved": core.wifi_saved() if on else set()}

    def toggle(self, on):
        ui.in_background(lambda: ok(["nmcli", "radio", "wifi", "on" if on else "off"]), lambda _r: self._later())

    def fill(self, s):
        if not s["on"]:
            return self.note("Wi-Fi is off")
        if not s["nets"]:
            return self.note("Looking for networks…")
        here = [(k, n) for k, n in s["nets"] if n["inuse"]]
        known = [(k, n) for k, n in s["nets"] if not n["inuse"] and k in s["saved"]]
        other = [(k, n) for k, n in s["nets"] if not n["inuse"] and k not in s["saved"]]
        for title, nets in (("Known Network" if len(here + known) == 1 else "Known Networks", here + known),
                            ("Other Networks", other[:6])):
            if not nets:
                continue
            self.body.append(_heading(title))
            for ssid, n in nets:
                lock = "channel-secure-symbolic" if n["security"] else None
                self.body.append(_item(core.wifi_level(n["signal"]), ssid, n["inuse"],
                                       lambda name=ssid, n=n, known=ssid in s["saved"]: self._join(name, n, known),
                                       lock))

    def _join(self, ssid, n, known):
        if n["inuse"]:
            return
        if not known and n["security"]:
            # A new network with a password: Settings asks for it.
            self.close()
            spawn(["aurora-settings", "--page", "wifi"])
            return
        cmd = ["nmcli", "connection", "up", "id", ssid] if known else ["nmcli", "dev", "wifi", "connect", ssid]
        self.close()
        ui.in_background(lambda: ok(cmd, timeout=30),
                         lambda result: spawn(["aurora-settings", "--page", "wifi"]) if result.returncode else None)


class BluetoothMenu(_Menu):
    title = "Bluetooth"
    settings = ("Bluetooth Settings…", "bluetooth")

    def read(self):
        on = "Powered: yes" in run(["bluetoothctl", "show"])
        devices = []
        if on:
            for line in run(["bluetoothctl", "devices", "Paired"]).splitlines():
                parts = line.split(" ", 2)
                if len(parts) == 3:
                    info = run(["bluetoothctl", "info", parts[1]])
                    icon = next((l.split(":", 1)[1].strip() for l in info.splitlines() if "Icon:" in l), "")
                    devices.append({"mac": parts[1], "name": parts[2], "icon": icon,
                                    "connected": "Connected: yes" in info})
        return {"on": on, "devices": devices}

    def toggle(self, on):
        ui.in_background(lambda: ok(["bluetoothctl", "power", "on" if on else "off"]), lambda _r: self._later())

    def fill(self, s):
        if not s["on"]:
            return self.note("Bluetooth is off")
        if not s["devices"]:
            return self.note("No devices yet")
        self.body.append(_heading("Devices"))
        for d in s["devices"]:
            icon = f"{d['icon']}-symbolic" if d["icon"] else "bluetooth-symbolic"
            if not Gtk.IconTheme.get_for_display(self.get_display()).has_icon(icon):
                icon = "bluetooth-symbolic"
            action = "disconnect" if d["connected"] else "connect"
            self.body.append(_item(icon, d["name"], d["connected"],
                                   lambda m=d["mac"], a=action: self._do(a, m)))

    def _do(self, action, mac):
        ui.in_background(lambda: ok(["bluetoothctl", action, mac], timeout=20), lambda _r: self._later(200))


class SoundMenu(_Menu):
    title = "Sound"
    settings = ("Sound Settings…", "sound")

    def __init__(self, close):
        super().__init__(close)
        self.slider = slider("audio-volume-high-symbolic",
                             lambda v: ok(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v / 100:.2f}"]))
        sp = core.theme()["space"]
        self.slider.set_margin_start(sp["sm"])
        self.slider.set_margin_end(sp["sm"])
        self.slider.set_margin_bottom(sp["xs"])
        self.insert_child_after(self.slider, self.top)

    def has_switch(self):
        return False

    def read(self):
        vol, muted = core.volume()
        return {"on": True, "volume": 0 if muted else vol, "outputs": core.wpctl_nodes("Sinks")}

    def fill(self, s):
        self.slider.set_value(s["volume"])
        if s["outputs"]:
            self.body.append(_heading("Output"))
        for nid, name, default in s["outputs"]:
            self.body.append(_item("audio-volume-high-symbolic", name, default,
                                   lambda i=nid: (ok(["wpctl", "set-default", i]), self.refresh())))


class BatteryMenu(_Menu):
    title = "Battery"
    settings = ("Battery Settings…", "battery")

    def __init__(self, close):
        self.percent = Gtk.Label(css_classes=["numeric"])
        super().__init__(close)
        self.top.append(self.percent)

    def has_switch(self):
        return False

    def read(self):
        dev = next((l.strip() for l in run(["upower", "-e"]).splitlines() if "battery" in l.lower()), None)
        return {"on": True, "found": bool(dev), **core.battery_facts(run(["upower", "-i", dev]) if dev else "")}

    def fill(self, s):
        self.percent.set_label(f"{s['percent']}%" if s["percent"] is not None else "")
        if not s["found"]:
            return self.note("No battery found")
        self.note(s["source"])
        if s["time"]:
            self.note(s["time"])
        if s["low"]:
            self.body.append(Gtk.Label(label="Your battery is low. Plug in soon.", xalign=0,
                                       wrap=True, css_classes=["quiet", "warning"]))


class CalendarMenu(Gtk.Box):
    """Under the clock: today's date and this month."""

    def __init__(self, close):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu"])
        self.today = Gtk.Label(xalign=0)
        head = Gtk.Box(css_classes=["header"])
        head.append(self.today)
        self.append(head)
        self.append(Gtk.Separator())
        self.calendar = Gtk.Calendar(css_classes=["month"])
        self.append(self.calendar)
        self.append(Gtk.Separator())
        self.append(_settings_row("Date & Time Settings…", "datetime", close))
        self.refresh()

    def refresh(self):
        now = GLib.DateTime.new_now_local()
        self.today.set_label(now.format("%A, %B %-d"))
        self.calendar.select_day(now)


# --- the  menu --------------------------------------------------------------------

MENU = [
    ("About PoppyOS", ["aurora-settings", "--page", "about"], ""),
    None,
    ("System Settings…", ["aurora-settings"], "⌘ ,"),
    ("Activity Monitor", ["aurora-monitor"], ""),
    ("App Library", ["aurora-launchpad"], "⌘ Space"),
    ("Overview", ["aurora-overview", "--show"], "F3"),
    None,
    ("Force Quit…", ["aurora-desktop", "force-quit"], "⌥ ⌘ Esc"),
    None,
    ("Sleep", ["aurora-desktop", "power", "sleep"], ""),
    ("Lock Screen", ["aurora-desktop", "lock"], "⌃ ⌘ Q"),
    None,
    ("Restart…", ["aurora-desktop", "power", "restart"], ""),
    ("Shut Down…", ["aurora-desktop", "power", "shutdown"], ""),
    ("Log Out…", ["aurora-desktop", "power", "logout"], "⇧ ⌘ Q"),
]


def _menu_row(label, keys, on_click, check=False, sign=None):
    """A menu row: its name, a ✓ if it's the current one, and its shortcut.
    sign: one of the fixed flower signs (Sleep), shown as the owner chose."""
    row = Gtk.Button(css_classes=["row"], has_frame=False)
    inside = Gtk.Box(spacing=24)
    if sign and not check:
        name = ui.sign(core.load(), sign, label)
        name.set_hexpand(True)
        inside.append(name)
    else:
        inside.append(Gtk.Label(label=("✓  " if check else "") + label, xalign=0, hexpand=True,
                                ellipsize=3, max_width_chars=32))
    if keys:
        inside.append(Gtk.Label(label=keys, css_classes=["shortcut"]))
    row.set_child(inside)
    row.connect("clicked", lambda *_: on_click())
    return row


def _fill_menu(box, items, close):
    """items: (label, command, shortcut), or None for a line between groups."""
    for item in items:
        if item is None:
            box.append(Gtk.Separator())
        else:
            label, cmd, keys = item
            box.append(_menu_row(label, keys, lambda c=cmd: (close(), spawn(c)),
                                 sign="sleep" if label == "Sleep" else None))


def apple_menu(close):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu"])
    _fill_menu(box, MENU, close)
    return box


class AppMenu(Gtk.Box):
    """The menu under the app's name in the menu bar, like macOS's app menu:
    the app's settings, hiding, its windows (to bring one forward) and quitting."""

    def __init__(self, close):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu"])
        self.close = close

    def fill(self, active):
        while child := self.get_first_child():
            self.remove(child)
        cls, addr = active.get("class") or "", active["address"]
        name = core.app_name(cls)
        app = lambda action: ["aurora-desktop", "app", action, addr]
        win = lambda action, a=addr: ["aurora-desktop", "window", action, a]
        title = Gtk.Label(label=name, xalign=0, css_classes=["title", "app-title"])
        self.append(title)
        window_items = [
            ("Minimize", win("minimize"), "⌘ M"),
            ("Zoom", win("zoom"), "⌃ ⌘ F"),
        ]
        if core.load()["windows"]["style"] != "tiled":
            window_items.extend([
                ("Center Window", win("center"), "⌃ ⌥ C"),
                ("Move to Left Half", win("left"), "⌃ ⌥ ←"),
                ("Move to Right Half", win("right"), "⌃ ⌥ →"),
                ("Move to Top Half", win("top"), "⌃ ⌥ ↑"),
                ("Move to Bottom Half", win("bottom"), "⌃ ⌥ ↓"),
            ])
        window_items.extend([
            ("Tile Windows…", ["aurora-settings", "--page", "tile"], ""),
            ("Restore All", ["aurora-desktop", "restore-all"], "⌃ ⌥ R"),
            ("Close Window", win("close"), "⌘ W"),
        ])
        _fill_menu(self, [
            ("New Window", app("new-window"), "⌘ N"),
            ("Settings…", app("settings"), "⌘ ,"),
            None,
            (f"Hide {name}", app("hide"), "⌘ H"),
            ("Hide Others", app("hide-others"), "⌥ ⌘ H"),
            ("Show All", app("show-all"), ""),
            None,
            *window_items,
        ], self.close)
        # Its windows, the current one ticked: click one to bring it forward.
        windows = [c for c in core.hyprctl_json("clients") or []
                   if c.get("class") == cls and c.get("mapped", True)]
        if len(windows) > 1:
            self.append(Gtk.Separator())
            for c in sorted(windows, key=lambda c: c.get("focusHistoryID", 0)):
                self.append(_menu_row(c.get("title") or name, "",
                                      lambda a=c["address"]: (self.close(), spawn(win("focus", a))),
                                      check=c["address"] == addr))
        self.append(Gtk.Separator())
        _fill_menu(self, [
            (f"Quit {name}", app("quit"), "Hold ⌘ Q" if cls == "chatgpt" else "⌘ Q"),
            (f"Force Quit {name}", app("force-quit"), "⌥ ⌘ Esc" if cls == "chatgpt" else "Hold ⌘ Q"),
        ], self.close)


# --- Screenshot menu (⇧⌘5), Power countdown sheet & Force Quit picker -------------

def build_screenshot_menu(app):
    """⇧⌘5 Screenshot menu popup."""
    close = lambda after=None: app.popups["--screenshot"].dismiss(after=after)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["menu"])
    head = Gtk.Box(spacing=8, css_classes=["header"])
    head.append(Gtk.Image(icon_name="camera-photo-symbolic"))
    head.append(Gtk.Label(label="Screenshot", xalign=0, hexpand=True))
    box.append(head)
    box.append(Gtk.Separator())
    for entry in (
        ("Capture Entire Screen", "full", "⇧ ⌘ 3"),
        ("Capture Active Window", "window", ""),
        ("Capture Selected Area", "area", "⇧ ⌘ 4"),
        None,
        ("Copy Screen to Clipboard", "full-clip", "⌃ ⇧ ⌘ 3"),
        ("Copy Area to Clipboard", "area-clip", "⌃ ⇧ ⌘ 4"),
    ):
        if entry is None:
            box.append(Gtk.Separator())
            continue
        label, mode, keys = entry
        box.append(_menu_row(
            label, keys,
            lambda m=mode: close(lambda: GLib.timeout_add(
                140, lambda: (spawn(["aurora-desktop", "screenshot", m]), False)[1])),
        ))
    return box


POWER_SPECS = {
    "shutdown": ("Shut down this Mac?", "shut down", "Shut Down", "suggested-action"),
    "restart": ("Restart this Mac?", "restart", "Restart", "suggested-action"),
    "logout": ("Log out of PoppyOS?", "log out", "Log Out", "suggested-action"),
}


class PowerSheet(Gtk.Box):
    """macOS-style Restart / Shut Down / Log Out confirmation dialog with 60s countdown."""

    def __init__(self, close):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=SPACE["md"], css_classes=["ask"])
        self.close = close
        self.action = "shutdown"
        self.remaining = 60
        self.deadline = 0.0
        self.timer_id = 0

        logo = core.BRANDING / "poppy-logo.svg"
        icon = Gtk.Image(pixel_size=56)
        if logo.is_file():
            icon.set_from_file(str(logo))
        else:
            icon.set_from_icon_name("system-shutdown-symbolic")
        self.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACE["xs"])
        self.heading = Gtk.Label(css_classes=["ask-title"])
        self.body = Gtk.Label(wrap=True, max_width_chars=34, justify=Gtk.Justification.CENTER,
                              css_classes=["ask-body", "numeric"])
        text.append(self.heading)
        text.append(self.body)
        self.append(text)

        btns = Gtk.Box(spacing=SPACE["sm"], homogeneous=True, margin_top=SPACE["xs"])
        self.cancel_btn = Gtk.Button(label="Cancel")
        self.cancel_btn.connect("clicked", lambda *_: self.cancel())
        self.confirm_btn = Gtk.Button(label="Shut Down")
        self.confirm_btn.connect("clicked", lambda *_: self.confirm())
        btns.append(self.cancel_btn)
        btns.append(self.confirm_btn)
        self.append(btns)

    def configure(self, action):
        self.stop_timer()
        self.action = action
        heading, _verb, btn_label, style = POWER_SPECS[self.action]
        self.heading.set_label(heading)
        self.confirm_btn.set_label(btn_label)
        self.confirm_btn.set_css_classes(["text-button", style])
        self.remaining = 60
        self._update_label()
        self.deadline = time.monotonic() + 60
        self.timer_id = GLib.timeout_add(1000, self._tick)

    def _update_label(self):
        verb = POWER_SPECS[self.action][1]
        unit = "second" if self.remaining == 1 else "seconds"
        self.body.set_label(f"If you do nothing, it will {verb} by itself in {self.remaining} {unit}.")

    def _tick(self):
        self.remaining = math.ceil(self.deadline - time.monotonic())
        if self.remaining <= 0:
            self.timer_id = 0
            self.confirm()
            return False
        self._update_label()
        return True

    def stop_timer(self):
        if self.timer_id:
            GLib.source_remove(self.timer_id)
            self.timer_id = 0

    def cancel(self):
        self.stop_timer()
        self.close()

    def confirm(self):
        self.stop_timer()
        act = self.action
        self.close(after=lambda: spawn(["aurora-desktop", "power", act, "--now"]))

    def on_key(self, keyval, _state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.cancel_btn.has_focus():
                self.cancel()
            else:
                self.confirm()
            return True
        if keyval == Gdk.KEY_Escape:
            self.cancel()
            return True
        return False


class ForceQuitSheet(Gtk.Box):
    """macOS ⌥⌘Esc Force Quit Applications picker window."""

    def __init__(self, close):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12, css_classes=["dialog-sheet"])
        self.close = close
        self.apps = []

        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        head.append(Gtk.Label(label="Force Quit Applications", xalign=0, css_classes=["sheet-title"]))
        head.append(Gtk.Label(
            label="If an app doesn’t respond for a while, select its name and click Force Quit.",
            xalign=0, wrap=True, max_width_chars=42, css_classes=["sheet-body"],
        ))
        self.append(head)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["fq-list"])
        self.listbox.connect("row-selected", lambda _lb, row: self.kill_btn.set_sensitive(row is not None))
        scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            min_content_height=180,
            max_content_height=260,
            propagate_natural_height=True,
        )
        scroll.set_child(self.listbox)
        self.append(scroll)

        btns = Gtk.Box(spacing=8)
        self.monitor_btn = Gtk.Button(label="Activity Monitor…", css_classes=["text-button"])
        self.monitor_btn.connect("clicked", lambda *_: (self.close(), core.spawn(["aurora-monitor"])))
        btns.append(self.monitor_btn)
        spacer = Gtk.Box(hexpand=True)
        btns.append(spacer)
        self.cancel_btn = Gtk.Button(label="Cancel", css_classes=["text-button"])
        self.cancel_btn.connect("clicked", lambda *_: self.close())
        self.kill_btn = Gtk.Button(label="Force Quit", css_classes=["text-button", "destructive-action"],
                                   sensitive=False)
        self.kill_btn.connect("clicked", lambda *_: self.force_selected())
        btns.append(self.cancel_btn)
        btns.append(self.kill_btn)
        self.append(btns)

    def refresh(self):
        while (child := self.listbox.get_first_child()):
            self.listbox.remove(child)
        clients = [c for c in (core.hyprctl_json("clients") or []) if c.get("mapped") and c.get("class")]
        clients.sort(key=lambda c: c.get("focusHistoryID", 9999))
        grouped = {}
        for c in clients:
            cls = c["class"]
            if cls in ("dev.aurora.ControlCenter", "dev.aurora.Launchpad"):
                continue
            g = grouped.setdefault(cls, {"cls": cls, "windows": []})
            g["windows"].append(c)
        self.apps = list(grouped.values())
        if not self.apps:
            empty = Gtk.Label(label="No applications are currently open.", css_classes=["sheet-body"],
                              margin_top=24, margin_bottom=24)
            self.listbox.append(Gtk.ListBoxRow(child=empty, selectable=False, activatable=False))
            self.kill_btn.set_sensitive(False)
            return
        names = core.app_names()
        for entry in self.apps:
            box = Gtk.Box(spacing=SPACE["sm"])
            box.append(ui.app_image(entry["cls"], size=28))
            box.append(Gtk.Label(label=core.app_name(entry["cls"], names), xalign=0, hexpand=True, css_classes=["title"]))
            if len(entry["windows"]) > 1:
                box.append(Gtk.Label(label=f"{len(entry['windows'])} windows", css_classes=["dim", "sheet-body"]))
            row = Gtk.ListBoxRow(child=box, css_classes=["fq-row"])
            row.app_entry = entry
            self.listbox.append(row)
        first = self.listbox.get_row_at_index(0)
        if first:
            self.listbox.select_row(first)

    def force_selected(self):
        row = self.listbox.get_selected_row()
        entry = getattr(row, "app_entry", None) if row else None
        if not entry:
            return
        self.close(after=lambda: core.force_kill_app(entry["windows"]))

    def on_key(self, keyval, _state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.cancel_btn.has_focus():
                self.close()
            else:
                self.force_selected()
            return True
        return False




# --- the app ------------------------------------------------------------------------

MENUS = {"--wifi": WifiMenu, "--bluetooth": BluetoothMenu, "--sound": SoundMenu,
         "--battery": BatteryMenu, "--calendar": CalendarMenu}


# The same menus' names in the menu bar (topbar.py), which shows them when it's ours.
BAR_KEYS = {"--menu": "poppy", "--app-menu": "app", "--notifications": "notifications",
            **{flag: flag[2:] for flag in MENUS}}


class ControlCenterApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.SEND_ENVIRONMENT)
        self.popups = {}
        self.center = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        ui.start_app("panels")
        panels = core.on(core.theme(), "panels")
        ui.install_css(css(panels) + hud.css(panels) + island.css(core.theme()))
        self.hold()  # stay running so the next open is instant
        t = core.theme()
        # Notifications are ours while Control Center is on; otherwise mako
        # shows them (aurora-desktop starts one or the other).
        if core.load()["controlCenter"]["enabled"]:
            self.center = notifications.Center(self)
        self.cc = ControlCenter(close=lambda: self.popups["cc"].dismiss(), center=self.center)
        self.popups["cc"] = popup.Popup(self, self.cc, width=t["panelWidth"])
        self.popups["--menu"] = popup.Popup(
            self, apple_menu(close=lambda: self.popups["--menu"].dismiss()), width=240, menu_keys=True)
        self.app_menu = AppMenu(close=lambda: self.popups["--app-menu"].dismiss())
        self.popups["--app-menu"] = popup.Popup(
            self, self.app_menu, width=t["panelWidth"] * 3 // 4, menu_keys=True)
        self.popups["--screenshot"] = popup.Popup(
            self, build_screenshot_menu(self), width=264, menu_keys=True)
        self.power_sheet = PowerSheet(
            close=lambda after=None: self.popups["--power"].dismiss(after=after))
        self.popups["--power"] = popup.Popup(
            self, self.power_sheet, width=400,
            on_key=self.power_sheet.on_key, on_dismiss=self.power_sheet.stop_timer)
        self.fq_sheet = ForceQuitSheet(
            close=lambda after=None: self.popups["--force-quit"].dismiss(after=after))
        self.popups["--force-quit"] = popup.Popup(
            self, self.fq_sheet, width=420, on_key=self.fq_sheet.on_key)
        self.menus = {}
        for flag, kind in MENUS.items():
            menu = kind(close=lambda f=flag: self.popups[f].dismiss())
            self.menus[flag] = menu
            self.popups[flag] = popup.Popup(self, menu, width=t["panelWidth"])
        self.menus["--notifications"] = NotificationsMenu(
            self.center, close=lambda: self.popups["--notifications"].dismiss())
        self.popups["--notifications"] = popup.Popup(self, self.menus["--notifications"], width=t["panelWidth"])
        self.timer = notch.Timer(core.STATE / "timer.json")
        self.timer_end_source = 0
        self.island = island.Island(self, self.timer)
        if self.center:
            self.center.watchers.append(self._notices_changed)
            self._notices_changed()
        # The Timer app and the notch both write timer.json; we keep the alarm.
        self.timer_watch = Gio.File.new_for_path(str(self.timer.path)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.timer_watch.connect("changed", lambda *_: self.timer_changed())
        self._timer_arm()
        self._add_hud_actions()

    # -- Timer: the notch shows it, the Timer app sets it, we ring it ----------------
    # Calls would sit here too, but nothing on this Mac reports calls yet.

    def _notices_changed(self):
        self.island.notices_changed(len(self.center.items), self.center.dnd)

    def timer_start(self, minutes):
        self.timer.start(minutes)
        self.timer_changed()

    def timer_stop(self):
        self.timer.cancel()
        self.timer_changed()

    def timer_changed(self):
        self.timer.reload()
        self._timer_arm()
        self.island.refresh()

    def _timer_arm(self):
        """One wake-up at the end; nothing ticks unless the notch shows it."""
        if self.timer_end_source:
            GLib.source_remove(self.timer_end_source)
            self.timer_end_source = 0
        if self.timer.end is not None:
            remaining = self.timer.end - self.timer.clock()
            self.timer_end_source = GLib.timeout_add(max(1, math.ceil(remaining * 1000)), self._timer_done)

    def _timer_done(self):
        self.timer_end_source = 0
        # Ordinary readers ignore expired records. The alarm owner needs to
        # distinguish a completed countdown from a cancelled or paused one.
        self.timer.reload(include_finished=True)
        if self.timer.is_paused():
            return False
        if self.timer.left():  # the clock moved, or time was added; wait the rest
            self._timer_arm()
            return False
        if not self.timer.active():
            return False
        self.timer.cancel()
        spawn(["notify-send", "--app-name=Timer", "--icon=alarm-symbolic", "Timer", "Time’s up."])
        self.island.timer_done()
        return False

    def show_osd(self, kind, value=0.0, muted=False, label="", ts=0.0):
        """On the built-in screen the notch shows it; elsewhere the pill does."""
        monitor = popup.focused_monitor()[0]
        if monitor is None:  # lid closed and no other screen: nowhere to show it
            return
        if island.wants_osd() and self.island.on_screen(monitor.get_connector()):
            self.island.show_osd(kind, value, muted, label)
        else:
            self.hud.show_osd(kind, value, muted, label, ts)

    def _add_hud_actions(self):
        """hyprland.lua and aurora-desktop drive Hold-⌘Q, ⌘Tab switcher, and OSD over D-Bus."""
        self.hud = hud.LiveHud(self)
        self.quit_hold = self.hud

        def on_hud(_action, payload):
            try:
                msg = json.loads(payload.get_string())
            except json.JSONDecodeError:
                return
            if isinstance(msg, dict) and msg.get("op") == "osd":
                self.show_osd(msg.get("kind", ""), float(msg.get("value", 0) or 0),
                              bool(msg.get("muted", False)), msg.get("label", ""), float(msg.get("ts", 0) or 0))
            elif isinstance(msg, dict):
                self.hud.handle(msg)

        hud_action = Gio.SimpleAction.new("hud", GLib.VariantType("s"))
        hud_action.connect("activate", on_hud)
        self.add_action(hud_action)

        # The quick way in (default.nix, "quick"): the same requests as the
        # commands, without starting Python for each click.
        ask = Gio.SimpleAction.new("open", GLib.VariantType("s"))
        ask.connect("activate", lambda _a, text: self.command(text.get_string().split()))
        self.add_action(ask)
        self.requests = queue.SimpleQueue()
        threading.Thread(target=self._serve, daemon=True).start()
        do = Gio.SimpleAction.new("desktop", GLib.VariantType("s"))
        do.connect("activate", lambda _a, text: self.requests.put(text.get_string().split()))
        self.add_action(do)

        # Backwards-compatible Hold-⌘Q action names.
        show = Gio.SimpleAction.new("quit-hold", GLib.VariantType("s"))
        show.connect("activate", lambda _a, cls: self.hud.cmdq_press(cls.get_string()))
        release = Gio.SimpleAction.new("quit-release", None)
        release.connect("activate", lambda *_: self.hud.cmdq_release())
        self.add_action(show)
        self.add_action(release)

    def _serve(self):
        """`aurora-desktop window|media …`, one at a time and in order."""
        from . import desktop
        while True:
            verb, *args = self.requests.get() or [""]
            try:
                if verb == "window" and args:
                    desktop.window(args[0], args[1] if len(args) > 1 else None)
                elif verb == "media" and args:
                    desktop.media(args[0])
            except (Exception, SystemExit) as error:  # one bad request mustn't end the rest
                print(f"aurora-controlcenter: {verb} {' '.join(args)}: {error}", flush=True)

    def _dismiss_others(self, keep):
        for k, p in self.popups.items():
            if k != keep:
                p.dismiss()

    def open_power(self, action):
        if action not in POWER_SPECS:
            return
        self._dismiss_others("--power")
        self.power_sheet.configure(action)
        self.popups["--power"].show_at(popup.screen_center(), "center")
        self.power_sheet.confirm_btn.grab_focus()

    def open_force_quit(self):
        self._dismiss_others("--force-quit")
        self.fq_sheet.refresh()
        self.popups["--force-quit"].show_at(popup.screen_center(), "center")
        self.fq_sheet.listbox.grab_focus()

    @staticmethod
    def _ask_bar(key):
        try:
            Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
                "dev.aurora.TopBar", "/dev/aurora/TopBar", "org.freedesktop.Application", "ActivateAction",
                GLib.Variant("(sava{sv})", ("open", [GLib.Variant("s", key)], {})), None,
                Gio.DBusCallFlags.NO_AUTO_START, 400, None)
            return True
        except GLib.Error:
            return False

    def _open(self, key, anchor, origin, output=None):
        self._dismiss_others(key)
        p = self.popups[key]
        if not p.get_visible():
            if key == "cc":
                self.cc.refresh()
            elif key in self.menus:
                self.menus[key].refresh()
        p.toggle_at(anchor, origin, output)

    def do_command_line(self, cmdline):
        return self.command(cmdline.get_arguments()[1:], cmdline.getenv)

    def command(self, args, getenv=lambda _name: None):
        if "--gapplication-service" in args:
            return 0
        if "--dnd" in args:
            if self.center:
                idx = args.index("--dnd")
                want = args[idx + 1] if len(args) > idx + 1 else "toggle"
                new_state = not self.center.dnd if want == "toggle" else want == "on"
                self.center.set_dnd(new_state)
                self.show_osd(
                    "dnd",
                    label="Do Not Disturb On" if new_state else "Do Not Disturb Off",
                    ts=time.monotonic(),
                )
            return 0
        if "--power" in args:
            idx = args.index("--power")
            act = args[idx + 1] if len(args) > idx + 1 else None
            self.open_power(act)
            return 0
        if "--force-quit" in args:
            self.open_force_quit()
            return 0
        if "--timer" in args:
            idx = args.index("--timer")
            want = args[idx + 1] if len(args) > idx + 1 else ""
            if want == "cancel":
                self.timer_stop()
            elif want.isdigit() and 0 < int(want) <= 24 * 60:
                self.timer_start(int(want))
            else:
                # Old launchers: the Timer is its own app now.
                spawn(["poppy-timer"])
            return 0
        # The menu bar opens these itself, under their own marks.
        bar_key = next((BAR_KEYS[a] for a in args if a in BAR_KEYS), None if args else "cc")
        if bar_key and core.own_bar(core.load()) and self._ask_bar(bar_key):
            return 0
        widget = popup.widget_anchor(args, getenv)
        if "--playing" in args:
            if self.island.on_screen() or self.island.place():
                self.island.toggle()
        elif "--menu" in args:
            self._open("--menu", *(widget or (popup.bar_logo(), "top-left")))
        elif "--app-menu" in args:
            # Read the app before the menu takes the keyboard. No app in
            # front (an empty desktop): nothing to show.
            active = core.hyprctl_json("activewindow") or {}
            if not active.get("address") and not self.popups["--app-menu"].get_visible():
                return 0
            if active.get("address"):
                self.app_menu.fill(active)
            self._open("--app-menu", *(widget or (popup.bar_pointer(), "top-left")))
        elif "--screenshot" in args:
            self._open("--screenshot", popup.screen_center(), "center")
        elif any(a in self.menus for a in args):
            self._open(next(a for a in args if a in self.menus), *(widget or (popup.bar_pointer(), "top-center")))
        else:
            self._open("cc", *(widget or (popup.bar_corner(), "top-right")))
        return 0


def main():
    sys.exit(ControlCenterApp().run(sys.argv))
