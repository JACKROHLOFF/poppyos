<p align="center"><img src="docs/images/poppy.webp" width="94" alt="California poppy"></p>
<h1 align="center">PoppyOS Desktop</h1>
<p align="center">A Linux desktop inspired by the wildflowers of California.<br>Built with Hyprland, GTK 4 and NixOS on Aurora.</p>

![PoppyOS Appearance settings over a close-up of orange California poppy petals](docs/images/appearance.webp)

The California poppy is the first thing you see on the desktop. Look closer and you’ll find it tucked inside the Settings gear and marking the day on the Calendar. A lupine grows up the edge of Notes. Baby blue eyes open across the Files folder.

**[Explore the source](#explore-the-desktop) · [Run the checks](#try-the-logic-locally) · [Aurora and credits](#origins-and-acknowledgments)**

This is a **source preview** of the desktop. The two desktop views are illustrations using PoppyOS artwork and sample data. They show the design, not a live session. The full OS and installer are outside this release.

## From wildflowers to icons

<p align="center"><a href="docs/images/flowers.webp"><img src="docs/images/flowers.webp" width="49%" alt="Flower studies including goldfields, Douglas iris, lupine and four views of a poppy"></a> <a href="docs/images/icons.webp"><img src="docs/images/icons.webp" width="49%" alt="PoppyOS icons including Files, Calendar, Settings, Notes, Music and Timer"></a></p>

The flowers shape how you use the desktop, too. Choose **Poppy**, **Goldfields**, **Lupine** or **Baby Blue Eyes** in [Appearance](aurora-apps/aurora/defaults.json) to change the accent on selected rows and switches. In Settings you can pair flowers with words, show flowers alone or keep just the labels.

## After sunset

![Dark poppy wallpaper with Control Center open and a timer in the notch](docs/images/control-center.webp)

Control Center puts Wi-Fi, Bluetooth, Do Not Disturb, brightness and sound together. The notch gives a running timer or a change in battery status a place to appear without covering the window you’re working in.

<details>
<summary><b>More artwork · Lupine, Baby Blue Eyes and the moonlit meadow</b></summary>

<p><img src="docs/images/lupine.webp" width="49%" alt="Purple lupine spires"> <img src="docs/images/blue.webp" width="49%" alt="A close view of baby blue eyes"></p>

![California wildflowers under a full moon](docs/images/moon.webp)

![Bee, California dogface butterfly, hummingbird, ladybug and monarch](docs/images/pollinators.webp)

</details>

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
