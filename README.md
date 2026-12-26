# PoppyOS Desktop

A desktop for Hyprland on NixOS. The same preferences drive the GTK interface, window controls and generated desktop configuration. The notch doubles as a place to see a timer, media playback or a change in power status.

**Source preview** · This snapshot is for reading, testing and adapting individual components. It does not install a complete desktop or operating system.

## Desktop previews

These illustrations use the project's theme colors and control layouts, with original wallpaper and sample data. They are design renders, not screenshots of a running session.

![Light desktop with Appearance settings, accent colors and wallpaper choices](docs/images/appearance.svg)

![Dark desktop with Control Center open and a countdown in the notch](docs/images/control-center.svg)

## Explore the desktop

| Feature | Where to start |
| --- | --- |
| Appearance and themes | [Design tokens](aurora-apps/aurora/tokens.json), [defaults](aurora-apps/aurora/defaults.json) and [theme generation](aurora-apps/aurora/generate.py) |
| Dynamic notch and Live Activities | [Shape and motion](aurora-apps/aurora/notch.py), [panel](aurora-apps/aurora/island.py) and [status priorities](aurora-apps/aurora/live_activity.py) |
| Control Center and Settings | [Control Center](aurora-apps/aurora/controlcenter.py), [Settings](aurora-apps/aurora/settings.py) and [preference storage](aurora-apps/aurora/preferences.py) |
| Window management | [Hyprland configuration](hyprland.lua), [decoration rules](aurora-apps/aurora/controls.py) and [overview](aurora-apps/aurora/overview.py) |
| Display clarity | [Font configuration](desktop.nix), [display preview](aurora-apps/aurora/display_preview.py) and [Wayland launch handling](aurora-apps/aurora/retina.py) |

The clarity work includes native Wayland launch handling for ChatGPT and Codex and diagnostics for XWayland scaling. It does not change the GPU driver.

## Try the logic locally

From the repository root with Python 3.11 or newer, run these checks without starting a desktop session.

```sh
cd aurora-apps
python3 -m unittest discover -s tests -p 'check_live_activity.py' -v
python3 -m unittest discover -s tests -p 'check_controls.py' -v
```

The first suite checks which activity appears when several compete and whether brief temperature spikes cause flicker. The second covers window controls, preferences and app launch behavior.

## Integration limits

The full interface uses GTK 4, PyGObject, Pycairo, gtk4-layer-shell and a configured Hyprland session. Some tests require those bindings. A skipped check gives no evidence about the running interface.

Treat `desktop.nix` and `hyprland.lua` as integration references. The original system supplies plugin definitions, hardware capabilities, generated paths, artwork and additional services. Those dependencies are only partially represented here. The Lua configuration assumes a 16-inch MacBook Pro layout. Do not replace a working session configuration with these files directly.

## Origins and acknowledgments

PoppyOS grew out of [aurora-mac-config](https://github.com/JACKROHLOFF/aurora-mac-config), a desktop configuration built on [Aurora NixOS](https://github.com/aurora-silicon/aurora-distributions). Credit goes to the [Aurora Silicon team](https://github.com/aurora-silicon/aurora-installer) and [Asahi Linux contributors](https://asahilinux.org/) for the underlying Apple Silicon Linux work. The original `aurora` Python namespace and command names remain in the source.

This is an independent desktop project. The Aurora installer, firmware, Darling and the compatibility lab are outside this release. See [NOTICE.md](NOTICE.md) for the upstream notice. No separate license has been selected for original PoppyOS contributions.
