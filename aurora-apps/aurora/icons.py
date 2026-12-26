"""Files on the desktop, as on macOS and Windows.

What's in ~/Desktop sits on the wallpaper, under every window. Drag icons to
arrange them, drag files between the desktop and other apps, double-click to
open, right-click for the rest. Deleting always goes to the Trash.

It's one see-through layer between the wallpaper and the windows, on the
built-in screen, covering the space between the menu bar and the Dock.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys

from . import ui, core, popup, deskfiles  # popup loads the layer-shell bindings before GTK starts

from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk, Pango
from gi.repository import Gtk4LayerShell as Layer

POSITIONS = core.STATE / "desktop-icons.json"
ATTRIBUTES = "standard::*,time::modified,time::modified-usec,thumbnail::path"
THUMBNAILS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="desktop-preview")
THUMBNAIL_LIMIT = 80 * 1024 * 1024  # bigger pictures keep the plain icon
COMMAND = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.META_MASK
SHIFT = Gdk.ModifierType.SHIFT_MASK
SNAP_ZONE = 0.3   # cells: let go this close to a grid square and it settles into it
HOLD_MS = 600     # keep an icon still this long mid-drag and it lands exactly there
COPIED = "x-special/gnome-copied-files"  # how Files tells "cut" from "copy"


def notify(message):
    core.spawn(["notify-send", "--app-name=Desktop", "Desktop", message])


def css(t):
    sp = t["space"]
    return f"""
window.desktop-icons {{ background: transparent; }}
.desktop-icons .item {{ padding: 0 {sp['xs']}px; }}
.desktop-icons .item .icon {{ padding: {sp['xs']}px; border-radius: {t['radiusSmall']}px; }}
.desktop-icons .item label {{
  color: white; font-size: {t['fontSize']}px; font-weight: 500;
  padding: 0 {sp['xs']}px; border-radius: {sp['xs']}px;
  text-shadow: 0 1px 3px alpha(black, 0.9), 0 0 6px alpha(black, 0.55);
}}
.desktop-icons .item .icon, .desktop-icons .item label {{ transition: background 120ms ease; }}
.desktop-icons .item.selected .icon {{ background: alpha(white, 0.16); }}
.desktop-icons .item.selected label {{ background: #{t['palette']['poppy-wash']}; color: #{t['palette']['on-poppy-wash']}; text-shadow: none; }}
.desktop-icons .item.target .icon {{ background: alpha(white, 0.28); box-shadow: inset 0 0 0 2px alpha(#{t['palette']['lupine']}, 0.85); }}
.desktop-icons .item.faded {{ opacity: 0.35; }}
.desktop-icons .item.lifted {{ opacity: 0; }}
.desktop-icons .ghost {{ background: alpha(white, 0.12); border: 1px solid alpha(white, 0.35); border-radius: {t['radiusSmall']}px; transition: background 120ms ease, border-color 120ms ease; }}
.desktop-icons .ghost.exact {{ background: alpha(white, 0.06); border: 1px dashed alpha(white, 0.8); }}
.desktop-icons .band {{ background: alpha(#{t['palette']['lupine']}, 0.12); border: 1px solid alpha(#{t['palette']['lupine']}, 0.65); border-radius: 3px; }}
.desktop-icons .item.naming label {{ opacity: 0; }}
.popup-card.naming {{ padding: 2px; border-radius: {t['radiusSmall']}px; }}
.popup-card.naming entry {{ min-height: {sp['xl']}px; padding: 0 {sp['xs']}px; font-size: {t['fontSize']}px; font-weight: 500;
  background: none; border: none; box-shadow: none; outline: none; }}
.popup-card.naming .dim {{ padding: 0 {sp['xs']}px {sp['xs']}px; }}
.popup-card .row.careful label {{ color: #{t['palette']['careful-text']}; }}
.popup-card .row:disabled {{ color: @overlay; }}
"""


def thumbnail(path, pixels):
    """A small copy of a picture, or None. Runs off the main thread."""
    try:
        if os.path.getsize(path) > THUMBNAIL_LIMIT:
            return None
        image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), pixels, pixels, True)
        return Gdk.Texture.new_for_pixbuf(image.apply_embedded_orientation() or image)
    except (OSError, GLib.Error):
        return None


class Item(Gtk.Box):
    """One file or folder: its icon over its name."""

    def __init__(self, path, info, size, scale, spacing, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, css_classes=["item"])
        self.path = path
        self.is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
        self.kind = info.get_content_type() or ""
        self.modified = (info.get_attribute_uint64("time::modified"), info.get_attribute_uint32("time::modified-usec"))
        self.stamp = (self.modified, self.is_dir, os.access(path, os.X_OK))
        # A launcher runs a command, so only one marked as a program counts
        # as an app. A downloaded one just shows as the text file it is.
        self.launcher = None
        if path.suffix == ".desktop" and not self.is_dir and os.access(path, os.X_OK):
            try:
                self.launcher = Gio.DesktopAppInfo.new_from_filename(str(path))
            except TypeError:  # not a working launcher
                pass
        self.title = self.launcher.get_display_name() if self.launcher else info.get_display_name()

        self.image = Gtk.Image(pixel_size=size)
        icon = (self.launcher and self.launcher.get_icon()) or info.get_icon()
        if self.is_dir:
            self.image.set_from_file(str(core.folder_icon(settings, size)))
        elif icon:
            self.image.set_from_gicon(icon)
        self.frame = Gtk.Box(halign=Gtk.Align.CENTER, css_classes=["icon"])
        self.frame.append(self.image)
        self.label = ui.name_label(label=self.title, lines=2,
                                   ellipsize=Pango.EllipsizeMode.MIDDLE, justify=Gtk.Justification.CENTER,
                                   halign=Gtk.Align.CENTER)
        self.append(self.frame)
        self.append(self.label)
        self.set_tooltip_text(self.title)

        preview = path if self.kind.startswith("image/") else info.get_attribute_byte_string("thumbnail::path")
        if preview and not self.is_dir and not self.launcher:
            def ready(future):
                if future.cancelled():
                    return
                texture = future.result()
                if texture:
                    GLib.idle_add(self.image.set_from_paintable, texture)
            self.preview = THUMBNAILS.submit(thumbnail, preview, size * scale)
            self.preview.add_done_callback(ready)

    def retire(self):
        if hasattr(self, "preview"):
            self.preview.cancel()
        self.unparent()

    def mark(self, name, on):
        (self.add_css_class if on else self.remove_css_class)(name)


class Canvas(Gtk.Widget):
    """Holds the icons wherever the desktop says they go."""

    def __init__(self, desktop):
        super().__init__(focusable=True, hexpand=True, vexpand=True)
        self.desktop = desktop

    def do_measure(self, _orientation, _for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        self.desktop.allocate(width, height)

    def do_snapshot(self, snapshot):
        child = self.get_first_child()
        while child:
            self.snapshot_child(child, snapshot)
            child = child.get_next_sibling()


class Menu(popup.Popup):
    """A right-click menu, or the small card for renaming."""

    def __init__(self, app, width):
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        super().__init__(app, self.box, width=width, menu_keys=True)
        self.context_menu = True

    def clear(self):
        while child := self.box.get_first_child():
            self.box.remove(child)

    def show_rows(self, rows, anchor):
        """rows: (label, action) pairs, None for a line; a None action greys out."""
        self.anchor = anchor
        self.clear()
        for row in rows:
            if row is None:
                self.box.append(Gtk.Separator())
                continue
            label, action = row
            button = Gtk.Button(child=Gtk.Label(label=label, xalign=0), css_classes=["row"],
                                sensitive=action is not None)
            button.connect("clicked", lambda _b, a=action: self._pick(a))
            if label == "Move to Trash":
                button.add_css_class("careful")
            self.box.append(button)
        self.show_at(anchor, "top-left")

    def _pick(self, action):
        if isinstance(action, list):
            self.show_rows(action, self.anchor)
            return
        self.dismiss()
        action()


class Namer(Menu):
    """The name under an icon, being typed. It sits exactly where the name is.
    Return and clicking anywhere else both keep what was typed; only Esc
    leaves the old name."""

    def __init__(self, app, width):
        super().__init__(app, -1)
        self.entry = Gtk.Entry(width_chars=4, max_width_chars=28, xalign=0.5, has_frame=False)
        self.entry.get_delegate().set_propagate_text_width(True)  # grows with the name
        self.problem = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False,
                                 css_classes=["dim"], max_width_chars=22)
        self.box.append(self.entry)
        self.box.append(self.problem)
        self.box.set_size_request(width, -1)
        self.keep = lambda away: None
        self.entry.connect("activate", lambda *_: self.keep(False))
        self.entry.connect("changed", lambda *_: self.problem.set_visible(False))

    def ask(self, text, stem, anchor, keep):
        self.keep = keep
        self.entry.set_text(text)
        self.problem.set_visible(False)
        self.show_at(anchor, "top-center")
        self.card.add_css_class("naming")
        self.entry.grab_focus()
        self.entry.select_region(0, stem or -1)

    def say(self, message):
        self.problem.set_label(message)
        self.problem.set_visible(True)

    def _pressed(self, gesture, clicks, x, y):
        if not self.stage.inside_card(x, y):
            self.keep(True)
        super()._pressed(gesture, clicks, x, y)


class Desktop(Gtk.ApplicationWindow):
    def __init__(self, app, folder):
        super().__init__(application=app, decorated=False, css_classes=["desktop-icons"])
        self.folder = folder
        self.settings = core.load()
        self.theme = core.theme(self.settings)
        options = self.settings["desktopIcons"]
        sp = self.theme["space"]
        self.size = int(options["size"])
        self.snap = bool(options["snapToGrid"])
        self.cell = (self.size + 2 * sp["xl"], self.size + 2 * self.theme["control"])
        self.edge = self.theme["edge"]

        self.items = {}       # file name -> Item
        self.saved = self._load()  # file name -> [column, row], as arranged
        self.shown = {}       # file name -> (column, row) on this screen
        self.selected = set()
        self.cut = set()      # paths waiting to be moved by Paste
        self.width = self.height = 0
        self.cols = self.rows = 1
        self.dirty = True
        self.dragged = []     # names being dragged from here
        self.press = (0, 0)
        self.band_start = None
        self.collapse = None  # clicked one of several selected: keep only it on release
        self.last_pressed = None
        self.typed = ""
        self.typed_timer = 0
        self.line_start = 0   # when Shift+Home last arrived (⌘⌫ sends it first)
        self.rescan_timer = 0
        self.glide_from = {}
        self.glide = 1.0
        self.ghosts = {}      # name -> outline showing where a dragged icon will land
        self.ghost_cells = {}
        self.hold = False     # the drag has paused long enough to land exactly
        self.hold_timer = 0
        self.hover = None     # last pointer position over the desktop mid-drag

        Layer.init_for_window(self)
        Layer.set_namespace(self, "aurora-desktop-icons")
        Layer.set_layer(self, Layer.Layer.BOTTOM)
        # Some compositors focus ON_DEMAND surfaces on hover. Only opt in
        # after a press, and disarm when another window takes focus.
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)
        self.connect("notify::is-active", self._focus_changed)
        for edge in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
            Layer.set_anchor(self, edge, True)

        self.canvas = Canvas(self)
        self.set_child(self.canvas)
        self.band = Gtk.Box(css_classes=["band"], can_target=False, visible=False)
        self.band.set_parent(self.canvas)
        self.band_rect = (0, 0, 0, 0)

        self.menu = Menu(app, self.theme["control"] * 8)
        self.namer = Namer(app, self.cell[0])
        self.namer.on_dismiss = self._named
        self.naming = None    # the file whose name is being typed

        target = Adw.CallbackAnimationTarget.new(self._glide_step)
        self.animation = Adw.TimedAnimation.new(self.canvas, 0.0, 1.0, 220, target)
        self.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)

        self._add_input()
        self._pick_screen()
        Gdk.Display.get_default().get_monitors().connect("items-changed", lambda *_: self._pick_screen())

        self.monitor = Gio.File.new_for_path(str(folder)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.monitor.connect("changed", self._changed)
        self.rescan()

    # -- the screen ----------------------------------------------------------

    def _pick_screen(self):
        """The built-in screen if it's on, otherwise the first one."""
        monitors = Gdk.Display.get_default().get_monitors()
        screens = [monitors.get_item(i) for i in range(monitors.get_n_items())]
        screen = next((m for m in screens if core.hw.internal(m.get_connector())), screens[0] if screens else None)
        if screen:
            Layer.set_monitor(self, screen)
            self.screen = screen

    def origin(self):
        """Where this layer starts, in screen coordinates (for the popups)."""
        name = self.screen.get_connector()
        for m in core.hyprctl_json("monitors") or []:
            if m.get("name") == name:
                reserved = m.get("reserved") or [0, 0, 0, 0]
                return m["x"] + reserved[0], m["y"] + reserved[1]
        g = self.screen.get_geometry()
        return g.x, g.y

    # -- the files -------------------------------------------------------------

    def _load(self):
        try:
            saved = json.loads(POSITIONS.read_text())
            return {k: v for k, v in saved.items() if isinstance(v, list) and len(v) == 2}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save(self):
        POSITIONS.parent.mkdir(parents=True, exist_ok=True)
        tmp = POSITIONS.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.saved, indent=1) + "\n")
        tmp.replace(POSITIONS)

    def _changed(self, _monitor, file, other, event):
        if event == Gio.FileMonitorEvent.RENAMED and other is not None:
            old, new = file.get_basename(), other.get_basename()
            if old in self.saved:
                self.saved[new] = self.saved.pop(old)
            if old in self.selected:
                self.selected.add(new)
        if not self.rescan_timer:
            self.rescan_timer = GLib.timeout_add(150, self.rescan)

    def rescan(self):
        self.rescan_timer = 0
        try:
            found = Gio.File.new_for_path(str(self.folder)).enumerate_children(
                ATTRIBUTES, Gio.FileQueryInfoFlags.NONE, None)
            infos = {i.get_name(): i for i in found if not (i.get_is_hidden() or i.get_is_backup())}
        except GLib.Error as e:
            print(f"aurora-icons: can't read {self.folder}: {e.message}", file=sys.stderr)
            return GLib.SOURCE_REMOVE
        for name in list(self.items):
            if name not in infos:
                self.items.pop(name).retire()
                if name in self.ghosts:
                    self.ghosts.pop(name).unparent()
                    self.ghost_cells.pop(name, None)
        for name, info in infos.items():
            path = self.folder / name
            old = self.items.get(name)
            stamp = ((info.get_attribute_uint64("time::modified"), info.get_attribute_uint32("time::modified-usec")),
                     info.get_file_type() == Gio.FileType.DIRECTORY, os.access(path, os.X_OK))
            if old and old.stamp == stamp:
                continue
            if old:
                old.retire()
            item = Item(path, info, self.size, self.canvas.get_scale_factor(), self.theme["space"]["xs"],
                            self.settings)
            item.insert_before(self.canvas, self.band)
            self.items[name] = item
        self.selected &= set(self.items)
        self.saved = {k: v for k, v in self.saved.items() if k in self.items}
        self._paint()
        self.dirty = True
        self.canvas.queue_allocate()
        return GLib.SOURCE_REMOVE

    # -- layout ----------------------------------------------------------------

    def _order(self):
        return sorted(self.items, key=lambda n: (not self.items[n].is_dir, n.casefold()))

    def _arrange(self):
        # Saved spots are kept as they are; snapping happens when an icon is dropped.
        self.shown = deskfiles.arrange(self._order(), self.saved, self.cols, self.rows, False)
        new = {n: list(p) for n, p in self.shown.items() if n not in self.saved}
        if new:
            self.saved.update(new)
            self._save()

    def xy(self, cell):
        """A cell's top-left corner on the canvas."""
        return (self.width - self.edge - (cell[0] + 1) * self.cell[0], self.edge + cell[1] * self.cell[1])

    def cell_at(self, x, y):
        """The (column, row) a cell centred on this point would be."""
        return ((self.width - self.edge - x) / self.cell[0] - 0.5, (y - self.edge) / self.cell[1] - 0.5)

    def allocate(self, width, height):
        if (width, height) != (self.width, self.height) or self.dirty:
            self.width, self.height = width, height
            self.cols = max(1, (width - 2 * self.edge) // self.cell[0])
            self.rows = max(1, (height - 2 * self.edge) // self.cell[1])
            self.dirty = False
            self._arrange()
        for name, item in self.items.items():
            if name not in self.shown:
                continue
            x, y = self.xy(self.shown[name])
            if name in self.glide_from:
                fx, fy = self.glide_from[name]
                x, y = fx + (x - fx) * self.glide, fy + (y - fy) * self.glide
            _, natural, _, _ = item.measure(Gtk.Orientation.VERTICAL, self.cell[0])
            item.allocate(self.cell[0], min(natural, self.cell[1]), -1,
                          Gsk.Transform.new().translate(Graphene.Point().init(round(x), round(y))))
        if self.band.get_visible():
            x, y, w, h = self.band_rect
            self.band.measure(Gtk.Orientation.HORIZONTAL, -1)
            self.band.allocate(max(1, int(w)), max(1, int(h)), -1,
                               Gsk.Transform.new().translate(Graphene.Point().init(x, y)))
        for name, ghost in self.ghosts.items():
            if ghost.get_visible() and name in self.ghost_cells:
                ghost.measure(Gtk.Orientation.HORIZONTAL, -1)
                gx, gy = self.xy(self.ghost_cells[name])
                ghost.allocate(self.cell[0], ghost.get_size_request()[1], -1,
                               Gsk.Transform.new().translate(Graphene.Point().init(round(gx), round(gy))))

    def _glide_step(self, value):
        self.glide = value
        if value >= 1.0:
            self.glide_from = {}
        self.canvas.queue_allocate()

    def _start_glide(self, from_xy):
        if not self.settings["motion"]["enabled"]:
            return
        self.animation.reset()
        self.glide_from, self.glide = from_xy, 0.0
        self.animation.set_duration(int(220 * ui.MOTION_SCALE.get(self.settings["motion"]["speed"], 1.0)))
        self.animation.play()

    def plan(self, names, dx, dy, exact):
        """Where icons dragged by (dx, dy) pixels would land."""
        names = [n for n in names if n in self.shown]
        fixed = {n: p for n, p in self.shown.items() if n not in names}
        wants = {n: (self.shown[n][0] - dx / self.cell[0], self.shown[n][1] + dy / self.cell[1]) for n in names}
        return deskfiles.place(fixed, wants, self.cols, self.rows,
                               None if exact or not self.snap else SNAP_ZONE)

    def move_icons(self, names, dx, dy, exact=False):
        """Move icons by a drag of (dx, dy) pixels and keep them there."""
        names = [n for n in names if n in self.shown]
        dropped = {n: (self.xy(self.shown[n])[0] + dx, self.xy(self.shown[n])[1] + dy) for n in names}
        self.shown.update(self.plan(names, dx, dy, exact))
        for n in names:
            self.saved[n] = list(self.shown[n])
        self._save()
        self._start_glide(dropped)
        self.canvas.queue_allocate()

    def sort(self, key):
        """Lay every icon out again from the top right, in this order."""
        keys = {"name": lambda n: (not self.items[n].is_dir, n.casefold()),
                "kind": lambda n: (not self.items[n].is_dir, self.items[n].kind, n.casefold()),
                "date": lambda n: (-self.items[n].modified[0], n.casefold())}
        old = {n: self.xy(p) for n, p in self.shown.items()}
        self.shown = deskfiles.arrange(sorted(self.items, key=keys[key]), {}, self.cols, self.rows, True)
        self.saved = {n: list(p) for n, p in self.shown.items()}
        self._save()
        self._start_glide(old)
        self.canvas.queue_allocate()

    def clean_up(self):
        """Put every icon in the nearest grid square."""
        old = {n: self.xy(p) for n, p in self.shown.items()}
        order = sorted(self.shown, key=lambda n: (self.shown[n][0], self.shown[n][1]))
        self.shown = deskfiles.arrange(order, self.shown, self.cols, self.rows, True)
        self.saved = {n: list(p) for n, p in self.shown.items()}
        self._save()
        self._start_glide(old)
        self.canvas.queue_allocate()

    # -- selection ---------------------------------------------------------------

    def _paint(self):
        for name, item in self.items.items():
            item.mark("selected", name in self.selected)
            item.mark("faded", item.path in self.cut)

    def select(self, names):
        self.selected = set(names) & set(self.items)
        self._paint()

    def _parts(self, item):
        """The icon's and the name's rectangles, which is what you can click."""
        for widget in (item.frame, item.label):
            ok, bounds = widget.compute_bounds(self.canvas)
            if ok:
                yield bounds.get_x(), bounds.get_y(), bounds.get_width(), bounds.get_height()

    def hit(self, x, y):
        """The name of the icon at a point, or None. Later icons are on top."""
        for name in reversed(list(self.items)):
            if any(bx <= x <= bx + bw and by <= y <= by + bh for bx, by, bw, bh in self._parts(self.items[name])):
                return name
        return None

    def selection(self):
        return [self.items[n].path for n in self._order() if n in self.selected]

    # -- input -------------------------------------------------------------------

    def _add_input(self):
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._pressed)
        click.connect("released", self._released)
        self.canvas.add_controller(click)

        band = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        band.connect("drag-begin", self._band_begin)
        band.connect("drag-update", self._band_update)
        band.connect("drag-end", self._band_end)
        self.canvas.add_controller(band)

        source = Gtk.DragSource(actions=Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        source.connect("prepare", self._drag_prepare)
        source.connect("drag-begin", self._drag_begin)
        source.connect("drag-end", self._drag_end)
        self.canvas.add_controller(source)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        drop.connect("enter", self._drop_motion)
        drop.connect("motion", self._drop_motion)
        drop.connect("leave", lambda *_: (self._target(None), self._stop_hover()))
        drop.connect("drop", self._dropped)
        self.canvas.add_controller(drop)

        # A drag can end without the compositor ever granting focus.
        motion = Gtk.EventControllerMotion()
        motion.connect("leave", self._focus_changed)
        self.canvas.add_controller(motion)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

    def _focus_changed(self, *_):
        if not self.is_active():
            Layer.set_keyboard_mode(self, Layer.KeyboardMode.NONE)

    def _pressed(self, gesture, clicks, x, y):
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.ON_DEMAND)
        self.canvas.grab_focus()
        button = gesture.get_current_button()
        state = gesture.get_current_event_state()
        name = self.hit(x, y)
        same, self.last_pressed = name == self.last_pressed, name
        self.collapse = None
        if button == Gdk.BUTTON_SECONDARY:
            if name not in self.selected:
                self.select([name] if name else [])
            self._open_menu(x, y, name)
            return
        if button != Gdk.BUTTON_PRIMARY:
            return
        if not name:
            if not state & (COMMAND | SHIFT):
                self.select([])
        elif state & COMMAND:
            self.select(self.selected ^ {name})
        elif state & SHIFT:
            self.select(self.selected | {name})
        else:
            if name not in self.selected:
                self.select([name])
            elif len(self.selected) > 1:
                self.collapse = name
            if clicks == 2 and same:
                self.open_selected()

    def _released(self, _gesture, _clicks, _x, _y):
        if self.collapse:
            self.select([self.collapse])
            self.collapse = None

    # A box dragged out over empty desktop selects what it touches.

    def _band_begin(self, gesture, x, y):
        if self.hit(x, y):
            self.band_start = None
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        add = gesture.get_current_event_state() & (COMMAND | SHIFT)
        self.band_start = (x, y)
        self.band_base = set(self.selected) if add else set()

    def _band_update(self, _gesture, dx, dy):
        if not self.band_start:
            return
        x, y = self.band_start
        left, top, width, height = min(x, x + dx), min(y, y + dy), abs(dx), abs(dy)
        self.band_rect = (left, top, width, height)
        self.band.set_visible(width > 2 or height > 2)
        inside = {name for name, item in self.items.items()
                  if any(bx < left + width and bx + bw > left and by < top + height and by + bh > top
                         for bx, by, bw, bh in self._parts(item))}
        self.select(self.band_base ^ inside)
        self.canvas.queue_allocate()

    def _band_end(self, *_):
        self.band_start = None
        self.band.set_visible(False)

    # -- drag and drop -----------------------------------------------------------

    def _drag_prepare(self, _source, x, y):
        name = self.hit(x, y)
        if not name:
            return None
        if name not in self.selected:
            self.select([name])
        self.collapse = None
        self.press = (x, y)
        self.dragged = [n for n in self._order() if n in self.selected]
        files = [Gio.File.new_for_path(str(self.items[n].path)) for n in self.dragged]
        return Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(files))

    def _drag_begin(self, _source, drag):
        """Carry a picture of every dragged icon, as they're arranged."""
        corners = {n: self.xy(self.shown[n]) for n in self.dragged if n in self.shown}
        if not corners:
            return
        left = min(x for x, _ in corners.values())
        top = min(y for _, y in corners.values())
        stack = Gtk.Fixed()
        for name, (x, y) in corners.items():
            item = self.items[name]
            picture = Gtk.Picture.new_for_paintable(Gtk.WidgetPaintable.new(item).get_current_image())
            picture.set_size_request(item.get_width(), item.get_height())
            picture.set_opacity(0.85)
            stack.put(picture, x - left, y - top)
        Gtk.DragIcon.get_for_drag(drag).set_child(stack)
        drag.set_hotspot(int(self.press[0] - left), int(self.press[1] - top))
        for name in corners:
            self.items[name].mark("faded", True)

    def _drag_end(self, _source, _drag, _delete):
        self._stop_hover()
        # Whatever took the files has already moved or copied them; the
        # folder watcher picks up the difference. Nothing is deleted here.
        self.dragged = []
        self._paint()

    def _folder_at(self, x, y, local):
        name = self.hit(x, y)
        if name and self.items[name].is_dir and not (local and name in self.dragged):
            return name
        return None

    def _stop_hover(self):
        """The drag has left or ended: forget the pause and hide the outlines."""
        if self.hold_timer:
            GLib.source_remove(self.hold_timer)
        self.hold_timer, self.hold, self.hover = 0, False, None
        for ghost in self.ghosts.values():
            ghost.set_visible(False)
        for item in self.items.values():
            item.mark("lifted", False)
        self.canvas.queue_allocate()

    def _hold_fired(self):
        self.hold_timer, self.hold = 0, True
        self._ghosts()
        return GLib.SOURCE_REMOVE

    def _ghosts(self):
        """Outline where the dragged icons will land if let go now."""
        if not self.hover or not self.dragged:
            return
        plan = self.plan(self.dragged, self.hover[0] - self.press[0], self.hover[1] - self.press[1], self.hold)
        for name, cell in plan.items():
            ghost = self.ghosts.get(name)
            if not ghost:
                ghost = self.ghosts[name] = Gtk.Box(css_classes=["ghost"], can_target=False)
                ghost.set_parent(self.canvas)
            ghost.set_size_request(self.cell[0], max(1, min(self.items[name].get_height(), self.cell[1])))
            (ghost.add_css_class if self.hold else ghost.remove_css_class)("exact")
            ghost.set_visible(True)
            self.ghost_cells[name] = cell
            self.items[name].mark("lifted", True)
        for name, ghost in self.ghosts.items():
            if name not in plan:
                ghost.set_visible(False)
        self.canvas.queue_allocate()

    def _target(self, name):
        for other, item in self.items.items():
            item.mark("target", other == name)

    def _drop_motion(self, target, x, y):
        drop = target.get_current_drop()
        local = bool(drop and drop.get_drag() and self.dragged)
        folder = self._folder_at(x, y, local)
        self._target(folder)
        if local and not folder:
            # Pausing mid-drag means "right here": the outline stops snapping.
            if not self.hover or abs(x - self.hover[0]) + abs(y - self.hover[1]) > 4:
                if self.hold_timer:
                    GLib.source_remove(self.hold_timer)
                self.hold = False
                self.hold_timer = GLib.timeout_add(HOLD_MS, self._hold_fired)
            self.hover = (x, y)
            self._ghosts()
        elif local:
            self._stop_hover()
        actions = drop.get_actions() if drop else Gdk.DragAction.COPY
        return Gdk.DragAction.MOVE if actions & Gdk.DragAction.MOVE else Gdk.DragAction.COPY

    def _dropped(self, target, value, x, y):
        drop = target.get_current_drop()
        local = bool(drop.get_drag() and self.dragged)
        folder = self._folder_at(x, y, local)
        self._target(None)
        exact = self.hold
        self._stop_hover()
        if local and not folder:
            self.move_icons(self.dragged, x - self.press[0], y - self.press[1], exact)
            return True
        paths = [f.get_path() for f in value.get_files() if f.get_path()]
        if not paths:
            return False
        destination = self.items[folder].path if folder else self.folder
        # Within a disk it moves, as on macOS; holding Ctrl copies.
        move = local or (bool(drop.get_actions() & Gdk.DragAction.MOVE)
                         and all(deskfiles.same_disk(p, destination) for p in paths))
        self.transfer(paths, destination, move, None if folder else self.cell_at(x, y))
        return True

    def transfer(self, paths, destination, move, at=None):
        """Move or copy files; those landing on the desktop go at cell `at`."""
        def done(result):
            made, errors = result
            for message in errors:
                notify(message)
            if destination == self.folder:
                if at is not None:
                    fixed = {n: p for n, p in self.shown.items() if n not in {p.name for p in made}}
                    wants = {p.name: (at[0], at[1] + step) for step, p in enumerate(made)}
                    for n, cell in deskfiles.place(fixed, wants, self.cols, self.rows,
                                                   SNAP_ZONE if self.snap else None).items():
                        self.saved[n] = list(cell)
                self.selected = {p.name for p in made}
                self._save()
            self.rescan()
        ui.in_background(lambda: deskfiles.transfer(paths, destination, move), done)

    # -- what you can do ---------------------------------------------------------

    def properties(self, paths):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error:
                core.spawn(["nautilus", "--select", *map(str, paths)])

        self.get_application().get_dbus_connection().call(
            "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1", "ShowItemProperties",
            GLib.Variant("(ass)", ([p.as_uri() for p in paths], "")), None,
            Gio.DBusCallFlags.NONE, 3000, None, done)

    def open_with(self, path):
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(path)))
        launcher.set_always_ask(True)
        launcher.launch(None, None, None)

    def open_selected(self):
        context = core.launch_context(Gdk.Display.get_default())
        for path in self.selection():
            item = self.items[path.name]
            try:
                if item.launcher:
                    item.launcher.launch([], context)
                elif item.is_dir:
                    core.spawn(["nautilus", "--new-window", str(path)])
                else:
                    Gio.AppInfo.launch_default_for_uri(path.as_uri(), context)
            except GLib.Error:
                notify(f"Nothing here can open “{item.title}”.")

    def trash(self):
        for path in self.selection():
            try:
                Gio.File.new_for_path(str(path)).trash(None)
            except GLib.Error as e:
                notify(f"Couldn’t move “{path.name}” to the Trash: {e.message}")
        self.rescan()

    def duplicate(self):
        paths = self.selection()
        if paths:
            self.transfer(paths, self.folder, False)

    def copy(self, cut=False):
        paths = self.selection()
        if not paths:
            return
        files = [Gio.File.new_for_path(str(p)) for p in paths]
        copied = "\n".join(["cut" if cut else "copy", *(f.get_uri() for f in files)])
        self.get_clipboard().set_content(Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(files)),
            Gdk.ContentProvider.new_for_bytes(COPIED, GLib.Bytes.new(copied.encode())),
            Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8",
                                              GLib.Bytes.new("\n".join(map(str, paths)).encode())),
        ]))
        self.cut = set(paths) if cut else set()
        self._paint()

    def copy_path(self, paths=None):
        chosen = paths if paths is not None else (self.selection() or [self.folder])
        text = "\n".join(map(str, chosen))
        if not core.copy_text(text):
            self.get_clipboard().set(text)

    def open_terminal(self, path):
        if path and path.is_dir():
            core.spawn(["foot", f"--working-directory={path}"], cwd=str(path))

    def can_paste(self):
        formats = self.get_clipboard().get_formats()
        return formats.contain_mime_type(COPIED) or formats.contain_mime_type("text/uri-list") \
            or formats.contain_gtype(Gdk.FileList)

    def paste(self, at=None):
        clipboard = self.get_clipboard()

        def read(_clipboard, result):
            try:
                stream, mime = clipboard.read_finish(result)
            except GLib.Error:
                return
            out = Gio.MemoryOutputStream.new_resizable()
            out.splice_async(stream, Gio.OutputStreamSpliceFlags.CLOSE_SOURCE
                             | Gio.OutputStreamSpliceFlags.CLOSE_TARGET,
                             GLib.PRIORITY_DEFAULT, None, lambda o, r: finished(o, r, mime))

        def finished(out, result, mime):
            out.splice_finish(result)
            lines = out.steal_as_bytes().get_data().decode(errors="replace").split()
            cut = mime == COPIED and lines[:1] == ["cut"]
            paths = [p for p in (Gio.File.new_for_uri(u).get_path() for u in lines if "://" in u) if p]
            if not paths:
                return
            if cut:
                clipboard.set_content(None)
                self.cut = set()
            self.transfer(paths, self.folder, cut, at)

        clipboard.read_async([COPIED, "text/uri-list"], GLib.PRIORITY_DEFAULT, None, read)

    def new(self, directory, at=None):
        name = deskfiles.unique_name(self.folder, "untitled folder" if directory else "untitled.txt",
                                     is_dir=directory)
        try:
            if directory:
                (self.folder / name).mkdir()
            else:
                (self.folder / name).touch(exist_ok=False)
        except OSError as e:
            notify(f"Couldn’t make “{name}”: {e.strerror}.")
            return
        if at is not None:
            self.saved[name] = list(at)
        self.rescan()
        self.select([name])
        GLib.timeout_add(100, lambda: self.rename(name) or False)

    def rename(self, name=None):
        """Type over the name where it stands."""
        name = name or (next(iter(self.selected)) if len(self.selected) == 1 else None)
        item = self.items.get(name)
        if not item or name not in self.shown or self.naming:
            return

        def keep(away):
            new = deskfiles.typed_name(name, self.namer.entry.get_text(), item.is_dir)
            if not new:
                self.namer.dismiss()
                return
            if new.casefold() != name.casefold() and os.path.lexists(self.folder / new):
                if not away:
                    self.namer.say(f"There’s already a “{new}” here.")
                    return
                new = deskfiles.unique_name(self.folder, new, is_dir=item.is_dir)
            try:
                Gio.File.new_for_path(str(self.folder / name)).set_display_name(new, None)
            except GLib.Error as error:
                if away:
                    notify(f"Couldn’t rename “{name}”: {error.message}.")
                else:
                    self.namer.say("Couldn’t use that name.")
                return
            if name in self.saved:
                self.saved[new] = self.saved.pop(name)
                self._save()
            self.rescan()
            self.select([new])
            self.namer.dismiss()

        self.naming = name
        item.mark("naming", True)
        ox, oy = self.origin()
        x, y = self.xy(self.shown[name])
        ok, bounds = item.label.compute_bounds(self.canvas)
        top = bounds.get_y() if ok else y + self.size + self.theme["space"]["lg"]
        stem, _ = deskfiles.split_name(name, item.is_dir)
        self.namer.ask(name, len(stem), (ox + x + self.cell[0] / 2, oy + top - self.theme["space"]["xs"]), keep)

    def _named(self):
        self.naming = None
        for item in self.items.values():
            item.mark("naming", False)

    def _open_menu(self, x, y, name):
        at = self.cell_at(x, y)
        if name:
            paths = self.selection()
            one = len(paths) == 1
            copy_label = "Copy Path" if one else f"Copy {len(paths)} Paths"
            rows = [("Open", self.open_selected),
                    *([("Open With…", lambda: self.open_with(paths[0]))] if one and paths[0].is_file() else []),
                    ("Get Info", lambda: self.properties(paths)),
                    ("Show in Files", lambda: core.spawn(["nautilus", "--select", *map(str, paths)])),
                    *([("Open in Terminal", lambda p=paths[0]: self.open_terminal(p))] if one and paths[0].is_dir() else []),
                    None,
                    *([("Rename", lambda: GLib.timeout_add(100, lambda: self.rename() or False))] if one else []),
                    (copy_label, lambda ps=paths: self.copy_path(ps)),
                    None,
                    ("Move to Trash", self.trash),
                    ("More  ›", [("Copy", self.copy), ("Cut", lambda: self.copy(cut=True)),
                                 ("Duplicate", self.duplicate),
                                 ("Paste", (lambda: self.paste(at)) if self.can_paste() else None)])]
            rows[-1][1].extend([None, ("‹  Back", rows)])
        else:
            rows = [("New Folder", lambda: self.new(True, at)),
                    ("New Text Document", lambda: self.new(False, at)),
                    ("Paste", (lambda: self.paste(at)) if self.can_paste() else None),
                    None,
                    ("Clean Up", self.clean_up),
                    ("Sort by Name", lambda: self.sort("name")),
                    ("Sort by Kind", lambda: self.sort("kind")),
                    ("Sort by Date Changed", lambda: self.sort("date")),
                    None,
                    ("Open in Terminal", lambda: self.open_terminal(self.folder)),
                    ("Copy Path", lambda: self.copy_path([self.folder])),
                    ("Open Desktop Folder", lambda: core.spawn(["nautilus", "--new-window", str(self.folder)])),
                    ("Change Wallpaper…", lambda: core.spawn(["aurora-settings", "--page", "appearance"])),
                    ("Desktop Settings…", lambda: core.spawn(["aurora-settings", "--page", "desktop"]))]
        pointer = core.run(["hyprctl", "cursorpos"]).replace(",", " ").split()
        try:
            anchor = (float(pointer[0]), float(pointer[1]))
        except (IndexError, ValueError):
            ox, oy = self.origin()
            anchor = (ox + x, oy + y)
        self.menu.show_rows(rows, anchor)

    # -- the keyboard ------------------------------------------------------------

    def _key(self, _controller, keyval, _code, state):
        # ⌘ arrives from Hyprland as Ctrl, and Mac text keys as Linux's
        # (hyprland.lua), so ⌘⌫ is Shift+Home then BackSpace.
        command, shift = bool(state & COMMAND), bool(state & SHIFT)
        key = Gdk.keyval_name(Gdk.keyval_to_lower(keyval)) or ""
        now = GLib.get_monotonic_time()
        if shift and not command and key == "Home":
            self.line_start = now
            return True
        if (key == "Delete" and not shift) or (key == "BackSpace" and (command or now - self.line_start < 250_000)) \
                or (command and key == "u"):
            self.line_start = 0
            self.trash()
        elif command and shift and key == "n":
            self.new(True)
        elif command and key == "a":
            self.select(self.items)
        elif (command and key == "c") or (command and key == "Insert"):
            self.copy()
        elif (command and key == "x") or (shift and key == "Delete"):
            self.copy(cut=True)
        elif (command and key == "v") or (shift and key == "Insert"):
            self.paste()
        elif command and key == "d":
            self.duplicate()
        elif command and key in ("o", "Down", "End"):
            self.open_selected()
        elif not command and key in ("Return", "KP_Enter", "F2"):
            self.rename()
        elif key == "Escape":
            self.select([])
        elif not command and key in ("Left", "Right", "Up", "Down"):
            self._step_to(key)
        elif not command and (char := Gdk.keyval_to_unicode(keyval)) and chr(char).isprintable():
            self._type(chr(char))
        else:
            return False
        return True

    def _step_to(self, direction):
        """Arrow keys: the next icon that way."""
        if not self.shown:
            return
        current = next((n for n in self._order() if n in self.selected and n in self.shown), None)
        if current is None:
            self.select([min(self.shown, key=lambda n: (self.shown[n][0], self.shown[n][1]))])
            return
        cx, cy = self.xy(self.shown[current])
        dx, dy = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}[direction]
        ahead = []
        for name, cell in self.shown.items():
            x, y = self.xy(cell)
            along = (x - cx) * dx + (y - cy) * dy
            if along > 0:
                ahead.append((along + 2 * abs((x - cx) * dy) + 2 * abs((y - cy) * dx), name))
        if ahead:
            self.select([min(ahead)[1]])

    def _type(self, char):
        """Typing a name selects it."""
        if self.typed_timer:
            GLib.source_remove(self.typed_timer)
        self.typed += char.casefold()

        def forget():
            self.typed, self.typed_timer = "", 0
            return GLib.SOURCE_REMOVE
        self.typed_timer = GLib.timeout_add(900, forget)
        match = next((n for n in sorted(self.items, key=str.casefold)
                      if self.items[n].title.casefold().startswith(self.typed)), None)
        if match:
            self.select([match])


class IconsApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="dev.aurora.Icons")
        self.desktop = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        ui.start_app()
        ui.install_css(css(core.theme()))

    def do_activate(self):
        if self.desktop:
            return
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP) or str(core.HOME / "Desktop")
        folder = core.Path(folder)
        if folder == core.HOME:  # some setups switch the desktop folder off this way
            folder = core.HOME / "Desktop"
        folder.mkdir(parents=True, exist_ok=True)
        self.desktop = Desktop(self, folder)
        self.desktop.present()


def main():
    sys.exit(IconsApp().run(sys.argv))
