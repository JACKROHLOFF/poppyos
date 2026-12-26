# PoppyOS Desktop

A Linux desktop for Apple Silicon MacBooks, designed around California wildflowers.

Status: Active. This repository holds the desktop layer, not the full system or installer.

![PoppyOS Appearance settings over orange poppy petals](docs/images/appearance.webp)

*Design illustration made with PoppyOS artwork and sample data.*

## What it does

- Gives a Linux laptop one consistent look: menu bar, Control Center, Settings, notifications and lock screen.
- Uses the camera notch for timers, music and battery changes instead of leaving it blank.
- Lets you choose a flower theme that changes the accent color across the desktop.
- Applies most settings right away, without rebuilding the system.
- Keeps text sharp on high-resolution screens.

<p><a href="docs/images/flowers.webp"><img src="docs/images/flowers.webp" width="49%" alt="Flower studies, including goldfields, Douglas iris, lupine and four views of a poppy"></a> <a href="docs/images/icons.webp"><img src="docs/images/icons.webp" width="49%" alt="PoppyOS icons, including Files, Calendar, Settings, Notes, Music and Timer"></a></p>

![Dark poppy wallpaper with Control Center open and a timer in the notch](docs/images/control-center.webp)

<details>
<summary>More artwork</summary>

<p><img src="docs/images/lupine.webp" width="49%" alt="Purple lupine spires"> <img src="docs/images/blue.webp" width="49%" alt="A close view of baby blue eyes"></p>

![California wildflowers under a full moon](docs/images/moon.webp)

![Bee, California dogface butterfly, hummingbird, ladybug and monarch](docs/images/pollinators.webp)

</details>

## How it works

Python and GTK 4 apps running on the Hyprland window manager, installed with NixOS.

| Area | Start here |
| --- | --- |
| Colors, sizes and defaults | [`tokens.json`](aurora-apps/aurora/tokens.json), [`defaults.json`](aurora-apps/aurora/defaults.json) |
| Settings turned into each part's configuration | [`generate.py`](aurora-apps/aurora/generate.py) |
| Notch | [`notch.py`](aurora-apps/aurora/notch.py), [`island.py`](aurora-apps/aurora/island.py), [`live_activity.py`](aurora-apps/aurora/live_activity.py) |
| Control Center and Settings | [`controlcenter.py`](aurora-apps/aurora/controlcenter.py), [`settings.py`](aurora-apps/aurora/settings.py) |
| Windows | [`hyprland.lua`](hyprland.lua), [`controls.py`](aurora-apps/aurora/controls.py), [`overview.py`](aurora-apps/aurora/overview.py) |
| System packages and fonts | [`desktop.nix`](desktop.nix) |

- **One source for the look.** Every part reads its colors, spacing and motion from the same files.
- **Logic is kept apart from drawing** where possible, so rules such as which activity wins the notch can be tested without a screen.

The `aurora` package name comes from the system PoppyOS was built on.

## Run locally

The desktop can't be started from this repository alone. `desktop.nix` and `hyprland.lua` refer to plugins, artwork and hardware settings that are not included, and they assume a 16-inch MacBook Pro. Use them as a reference, not as a replacement for a working configuration.

The logic tests run on any computer with Python 3.11 or newer:

```sh
cd aurora-apps
python3 -m unittest discover -s tests -p 'check_live_activity.py' -v
python3 -m unittest discover -s tests -p 'check_controls.py' -v
python3 -m unittest discover -s tests -p 'check_desktop.py' -v
```

The other test files need PyGObject, Pycairo and GTK 4.

## Contributing

- To add a setting, put its default in `defaults.json`, use it in `generate.py`, and add a control in `settings.py`.
- To change which activity shows in the notch, edit `live_activity.py` and its tests.
- Run the three test commands above before opening a pull request.

---

Built on [Aurora NixOS](https://github.com/aurora-silicon/aurora-distributions) and the Apple Silicon work of the [Aurora Silicon team](https://github.com/aurora-silicon/aurora-installer) and [Asahi Linux](https://asahilinux.org/). [NOTICE.md](NOTICE.md) has the upstream notice. PoppyOS is an independent project, and no license has been chosen yet for its original work.
