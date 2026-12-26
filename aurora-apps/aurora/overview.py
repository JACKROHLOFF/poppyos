"""Keyboard and pointer Overview on a temporary layer. No images on disk."""
import re
import subprocess
import sys

from . import core, layout, popup, ui
from .popup import Layer
from .ui import Adw, Gdk, Gio, GLib, Gtk


def scene():
    current = (core.hyprctl_json("activeworkspace") or {}).get("id")
    spaces = {ws["id"] for ws in core.hyprctl_json("workspaces") or [] if ws.get("id", 0) > 0}
    live = {key: w for key, w in layout.clients().items() if w["workspace"].get("id", 0) > 0
            and not w.get("hidden") and w.get("acceptsInput", True)}
    return current, sorted(spaces), live


def capture(key):
    # Hyprland's ext-foreign-toplevel identifier is its hexadecimal stableId.
    if re.fullmatch("[0-9a-f]+", key):
        try:
            result = subprocess.run(["grim", "-T", key, "-t", "jpeg", "-s", "0.35", "-"],
                                    capture_output=True, timeout=0.8)
            if result.returncode == 0:
                return result.stdout
        except (OSError, subprocess.TimeoutExpired):
            pass


class Thumbnail(Gtk.Picture):
    # Never let a texture's native pixel dimensions resize the desktop strip.
    def __init__(self, width, height):
        self.bounds = (width, height)
        super().__init__(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True)

    def do_measure(self, orientation, for_size):
        size = self.bounds[orientation == Gtk.Orientation.VERTICAL]
        return size, size, -1, -1


class Overview(Gtk.ApplicationWindow):
    def __init__(self, app, state):
        super().__init__(application=app, decorated=False, css_classes=["overview"])
        Layer.init_for_window(self)
        Layer.set_namespace(self, "aurora-overview")
        Layer.set_layer(self, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.EXCLUSIVE)
        Layer.set_exclusive_zone(self, 0)
        for edge in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
            Layer.set_anchor(self, edge, True)
        self.monitor = popup.focused_monitor()[0]
        Layer.set_monitor(self, self.monitor)
        self.focus = (core.hyprctl_json("activewindow") or {}).get("stableId")
        self.names = core.app_names()
        self.pictures = {}
        self.closed = self.busy = False
        self.connect("close-request", lambda *_: self.finish())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.add_controller(keys)
        self.build(state)
        self.present()
        self.tick()
        GLib.timeout_add(250, self.tick)

    def build(self, state):
        self.current, self.spaces, self.live = state
        self.pictures.clear()
        self.last_frames = {}
        self.buttons = {}
        self.new = max(self.spaces, default=0) + 1
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       margin_start=24, margin_end=24, margin_top=20, margin_bottom=20)
        strip = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        root.append(Gtk.ScrolledWindow(child=strip, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                       propagate_natural_height=True, max_content_height=110))
        for n in [*self.spaces, self.new]:
            contents = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            preview = Gtk.Box(halign=Gtk.Align.CENTER, spacing=4, height_request=54, valign=Gtk.Align.CENTER)
            contents.append(preview)
            if n == self.new:
                preview.append(Gtk.Image(icon_name="list-add-symbolic", pixel_size=28))
            else:
                matches = [k for k, w in self.live.items() if w["workspace"]["id"] == n]
                for k in matches[:2]:
                    preview.append(self.picture(k, 66, 50))
                if not matches:
                    preview.append(Gtk.Image(icon_name="user-desktop-symbolic", pixel_size=24))
            contents.append(Gtk.Label(label="New Desktop" if n == self.new else f"Desktop {n}"))
            button = Gtk.Button(child=contents, width_request=150, css_classes=["space"])
            if n == self.current:
                button.add_css_class("current")
            button.connect("clicked", lambda _, num=n: self.go(num))
            drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
            drop.connect("drop", lambda _, key, x, y, num=n: self.go(num, key))
            button.add_controller(drop)
            strip.append(button)

        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           row_spacing=core.theme()["space"]["md"], column_spacing=core.theme()["space"]["md"], min_children_per_line=1,
                           max_children_per_line=4, valign=Gtk.Align.CENTER)
        for key, w in self.live.items():
            if w["workspace"]["id"] != self.current:
                continue
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.append(self.picture(key, 210, 112 if self.monitor.get_geometry().height < 600 else 150))
            name = core.app_name(w["class"], self.names)
            card.append(Gtk.Label(label=name, css_classes=["heading"]))
            card.append(Gtk.Label(label=w.get("title", ""), max_width_chars=30, ellipsize=3,
                                  css_classes=["dim-label", "caption"]))
            button = Gtk.Button(child=card, css_classes=["tile"])
            button.connect("clicked", lambda _, k=key: self.choose(k))
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.set_content(Gdk.ContentProvider.new_for_value(key))
            button.add_controller(drag)
            flow.append(button)
            self.buttons[key] = button
        if self.buttons:
            root.append(Gtk.ScrolledWindow(child=flow, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        else:
            root.append(Adw.StatusPage(title="No open windows", icon_name="user-desktop-symbolic", vexpand=True))
        root.append(Gtk.Label(label="Drag a window to a desktop   ·   Shift + number moves it   ·   Esc returns",
                              css_classes=["dim-label"], wrap=True))
        self.set_child(root)
        if self.buttons:
            self.buttons.get(self.focus, next(iter(self.buttons.values()))).grab_focus()

    def picture(self, key, width, height):
        image = Thumbnail(width, height)
        self.pictures.setdefault(key, []).append(image)
        return image

    def finish(self, restore=True):
        if self.closed:
            return True
        self.closed = True
        for images in self.pictures.values():
            for image in images:
                image.set_paintable(None)
        self.pictures.clear()
        self.last_frames = {}
        self.live.clear()
        self.destroy()
        # Let the compositor release exclusive layer focus before selecting a client.
        Gdk.Display.get_default().sync()
        if restore and self.focus and core.session_locked() is False:
            try:
                window = layout.clients().get(self.focus)
                if window and window["workspace"].get("id") == self.current:
                    layout.dispatch(f"hl.dsp.focus({{{layout.selector(window)}}})")
            except OSError:
                pass
        return True

    def choose(self, key):
        w = self.live.get(key)
        if w and core.session_locked() is False:
            self.finish(False)
            from .desktop import window
            window("focus", w["address"])

    def go(self, n, key=None):
        if core.session_locked() is not False or (key and key not in self.live):
            return False
        commands = []
        if key:
            w = layout.clients().get(key)
            if not w or w["workspace"].get("id") != self.current:
                return False
            commands.append(layout.move(w, n))
        commands.append(f"hl.dsp.focus({{workspace={int(n)}}})")
        if key:
            commands.append(f"hl.dsp.focus({{{layout.selector(w)}}})")
        self.finish(False)
        layout.dispatch(*commands)
        return True

    def key(self, _, key, code, mods):
        if key == Gdk.KEY_Escape or Gdk.keyval_name(key) in ("XF86LaunchA", "LaunchA"):
            return self.finish()
        # Shift changes the keysym on most layouts. Match the physical number row too.
        if Gdk.KEY_0 <= key <= Gdk.KEY_9 or 10 <= code <= 19:
            n = code - 9 if 10 <= code <= 19 else (key - Gdk.KEY_0 or 10)
            if mods & Gdk.ModifierType.SHIFT_MASK:
                selected = next((k for k, b in self.buttons.items() if b.has_focus()), None)
                return self.go(n, selected) if selected else False
            return self.go(n)
        if key in (Gdk.KEY_plus, Gdk.KEY_KP_Add):
            return self.go(self.new)
        return False

    def tick(self):
        if self.closed:
            return False
        if not self.monitor.is_valid() or core.session_locked() is not False:
            self.finish(False)
            return False
        if self.busy:
            return True
        self.busy = True
        keys = list(self.pictures)

        def work():
            try:
                state = scene()
                frames = {}
                for k in keys:
                    if k in state[2] and not self.closed and core.session_locked() is False:
                        frames[k] = capture(k)
                return state, frames
            except OSError:
                return None

        def done(result):
            self.busy = False
            if self.closed:
                return
            if not result or core.session_locked() is not False:
                self.finish(False)
                return
            state, frames = result
            if state[0] != self.current:
                self.finish(False)
                return
            def membership(live):
                return [(k, w["workspace"]["id"]) for k, w in live.items()]
            if state[1] != self.spaces or membership(state[2]) != membership(self.live):
                self.build(state)
            for k, data in frames.items():
                if not data or self.last_frames.get(k) == data:
                    continue
                try:
                    texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
                except GLib.Error:
                    continue
                self.last_frames[k] = data
                for image in self.pictures.get(k, []):
                    image.set_paintable(texture)
        ui.in_background(work, done)
        return True


class OverviewApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="dev.aurora.Overview", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        ui.start_app()
        ui.install_css("""
        window.overview { background: alpha(@base, 0.95); color: @text; }
        .overview button { border-radius: 9px; background: @surface; padding: 12px; color: @text; }
        .overview .current { box-shadow: inset 0 0 0 2px @accent; }
        .overview button:hover, .overview button:focus-visible, .overview button:drop(active) {
            background: @surfaceHigh; outline: 2px solid var(--accent-color); }
        """)

    def do_command_line(self, cmdline):
        window = self.get_active_window()
        args = cmdline.get_arguments()[1:]
        if window:
            if "--show" not in args:
                window.finish()
        elif "--dismiss" not in args and core.session_locked() is False:
            state = scene()
            if state[0]:
                Overview(self, state)
        return 0


def in_compositor(args):
    """Let the poppy-overview plugin draw it. False if it isn't loaded."""
    action = "show" if "--show" in args else "dismiss" if "--dismiss" in args else "toggle"
    try:
        result = core.ok(["hyprctl", "poppy-overview", action])
    except OSError:
        return False
    return result.returncode == 0 and result.stdout.strip() == "ok"


def main():
    if in_compositor(sys.argv[1:]):
        return
    sys.exit(OverviewApp().run(sys.argv))
