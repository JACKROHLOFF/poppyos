import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from aurora import core, display_preview


class PreferencesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"config/settings.json"
        self.legacy = Path(tmp.name)/"old.json"
        self.legacy.write_text('{"display":{"scale":1.5}}')
        for ctx in (patch.object(core, "SETTINGS_PATH", self.path),
                    patch.object(core, "LEGACY_SETTINGS", self.legacy),
                    patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name, HYPRLAND_INSTANCE_SIGNATURE="test")):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_migration_recovery_and_reset(self):
        self.assertEqual(core.load()["display"]["scale"], 1.5)
        self.assertFalse(self.path.exists())
        core.set_value("dock.enabled", False)
        core.set_value("motion.enabled", False)
        self.path.write_text("{")
        self.assertTrue(core.read_preferences()[1])
        self.assertFalse(core.load()["dock"]["enabled"])
        core.reset_section("display")
        self.assertEqual(core.load()["display"]["scale"], 2)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.legacy.read_text()), {"display":{"scale":1.5}})

    def test_invalid_and_concurrent_edits(self):
        for key, value in [("display.scale", 0), ("battery.chargeLimitPercent", 200),
                           ("lock.enabled", None), ("lock.afterMinutes", False),
                           ("appearance.accent", "bad"), ("display.external.DP-1", {"scale": -1})]:
            with self.assertRaises(ValueError):
                core.set_value(key, value)
        keys = ["dock.enabled", "motion.enabled", "topBar.showDate", "lock.enabled"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda key: core.set_value(key, False), keys))
        self.assertFalse(any(core.get(core.load(), key) for key in keys))

    def test_display_confirmation(self):
        with patch.object(core, "spawn"), patch.object(display_preview.subprocess, "run"):
            first = display_preview.begin("display.scale", 2)
            self.assertFalse(self.path.exists())
            self.assertEqual(display_preview.current()["display"]["scale"], 2)
            with patch.object(display_preview, "now", return_value=1e12):
                self.assertFalse(display_preview.finish(first, True))
            self.assertEqual(core.load()["display"]["scale"], 1.5)
            second = display_preview.begin("display.scale", 2)
            self.assertFalse(display_preview.finish(first, False))
            self.assertTrue(display_preview.finish(second, True))
            self.assertEqual(core.load()["display"]["scale"], 2)

    def test_setup_choices(self):
        from aurora import choices
        state = self.path.parent.parent/"state"
        with patch.object(core, "STATE", state), patch.object(core, "SETUP_MARK", state/"setup.json"):
            s = core.load()
            self.assertEqual((core.signs(s), s["appearance"]["density"], s["lock"]["style"]),
                             ("both", "comfortable", "classic"))
            for key, value in [("appearance.signs", "pictures"), ("appearance.density", "tiny"),
                               ("appearance.folderColor", "blue"), ("lock.style", "fancy")]:
                with self.assertRaises(ValueError):
                    core.set_value(key, value)
            # Every lock style Settings offers can be saved.
            for style in ("classic", "poppy", "hillside"):
                core.set_value("lock.style", style)
                self.assertEqual(core.load()["lock"]["style"], style)
            core.set_value("lock.style", "classic")
            # An older "no flowers" still reads as words; choosing keeps both in step.
            core.set_value("appearance.flowers", False)
            self.assertEqual(core.signs(core.load()), "words")
            core.set_signs("flowers")
            self.assertEqual((core.signs(core.load()), core.load()["appearance"]["flowers"]), ("flowers", True))
            # Setup previews in memory, saves only on finish, and remembers it was seen.
            picked = choices.initial(core.load())
            picked.update(theme="dark", density="compact", signs="words", intensity="quiet")
            before = self.path.read_text()
            shown = choices.preview(core.load(), picked)
            self.assertEqual((shown["appearance"]["theme"], shown["appearance"]["flowers"]), ("dark", False))
            self.assertEqual(self.path.read_text(), before)
            self.assertFalse(core.setup_done())
            parts = choices.save(picked)
            s = core.load()
            self.assertTrue(core.setup_done())
            self.assertEqual((s["appearance"]["theme"], s["appearance"]["density"], core.signs(s),
                              s["motion"]["intensity"]), ("dark", "compact", "words", "quiet"))
            self.assertIn("launchpad", parts)
            self.assertNotIn("system", parts)
            self.assertEqual(core.theme(s)["row"], core.theme(s)["control"] - core.theme(s)["space"]["xs"])
            # Folders drop the dots below 40 px and the veins below 24 px; the centre stays.
            core.set_value("appearance.folderColor", "aa3300")
            s = core.load()
            big, mid, small = (core.folder_icon(s, n).read_text() for n in (64, 32, 16))
            self.assertEqual([("dots" in svg, "veins" in svg) for svg in (big, mid, small)],
                             [(True, True), (False, True), (False, False)])
            self.assertTrue(all('stop-color="#ffffff"' in svg for svg in (big, mid, small)))
            self.assertNotIn("447de0", big)  # recoloured
            # With no colour chosen it is the design's drawing, blue for blue.
            for shade in ("5b8eea", "2f5fc4", "f5faff", "b6d3fb", "6fa3f3", "447de0", "2a5cc4", "343c86", "dceaff"):
                self.assertIn("#" + shade, core.folder_svg(core.FOLDER_BLUE, 64))
            t = core.theme(s)
            self.assertEqual(core.chart_color(t, s, "lupine"), t["palette"]["lupine"])
            core.set_value("appearance.chartColors", "accent")
            s = core.load()
            self.assertEqual(core.chart_color(t, s, "poppy"), t["colors"]["accent"])
            self.assertNotEqual(core.chart_color(t, s, "lupine"), t["palette"]["lupine"])


    def test_lock_styles(self):
        from aurora import generate
        state = self.path.parent.parent/"lockstate"
        with patch.object(core, "STATE", state), patch.object(core, "enrolled_fingerprints", return_value=False), \
                patch.object(core, "wallpaper_path", return_value=Path("/w.jpg")):
            s = core.load()
            s["lock"]["name"] = "Poppy"
            generate.lock_screen(s, core.theme(s))
            classic = (state/"hyprlock.conf").read_text()
            s["lock"]["style"] = "poppy"
            generate.lock_screen(s, core.theme(s))
            poppy = (state/"hyprlock.conf").read_text()
        self.assertIn("Poppy", classic)
        self.assertNotIn("Poppy</span>", poppy)
        self.assertIn("fade_on_empty = true", poppy)
        # Light words over a darkened picture in either theme: a wrong
        # password uses careful-text as it reads on a dark ground, in both looks.
        night = core.theme({**s, "appearance": {**s["appearance"], "theme": "dark"}})["palette"]["careful-text"]
        for text in (classic, poppy):
            self.assertIn(f"fail_color = rgba({night}ff)", text)
            self.no_code_shown(text)
        for text in (classic, poppy):
            self.assertIn("That’s not it. Try again.", text)
            self.assertIn("pam {", text)
            self.assertEqual(text.count("input-field {"), 1)

    def no_code_shown(self, text):
        """A single "#" starts a comment in hyprlock's config, "##" is a real
        one. Words cut off inside a tag used to show as code on the screen."""
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("#"):
                continue
            self.assertNotIn("#", line.replace("##", ""), line)
            self.assertEqual(line.count("<"), line.count(">"), line)

    def test_lock_poppy_shows_touch_id(self):
        from aurora import generate
        s = core.load()
        s["lock"]["style"] = "poppy"
        with tempfile.TemporaryDirectory() as directory, patch.object(core, "STATE", Path(directory)), \
                patch.object(core.hw, "supported", return_value=True), \
                patch.object(core, "enrolled_fingerprints", return_value=True):
            generate.lock_screen(s, core.theme(s))
            text = (Path(directory) / "hyprlock.conf").read_text()
            self.assertTrue((Path(directory) / "lock/touchid.png").is_file())
        self.no_code_shown(text)
        self.assertIn("text = $FPRINTPROMPT", text)
        self.assertIn("lock/touchid.png", text)

    def test_lock_hillside(self):
        from aurora import generate, lockinfo
        state = self.path.parent.parent/"hillstate"
        with patch.object(core, "STATE", state), patch.object(core, "enrolled_fingerprints", return_value=False), \
                patch.object(core, "wallpaper_path", return_value=Path("/w.jpg")):
            s = core.load()
            s["lock"]["name"] = "Poppy Field"
            s["lock"]["style"] = "hillside"
            generate.lock_screen(s, core.theme(s))
            text = (state/"hyprlock.conf").read_text()
            for name in ("shade-top", "shade-bottom", "status", "song"):
                self.assertTrue(lockinfo.picture(name).exists(), name)
                self.assertIn(str(lockinfo.picture(name)), text)
        # The greeting comes from lock-info, which also redraws the pictures.
        self.assertIn("text = cmd[update:10000] aurora-desktop lock-info", text)
        self.assertNotIn("Poppy", text)
        self.assertEqual(text.count("input-field {"), 1)
        self.assertIn("That’s not it. Try again.", text)
        self.assertIn("reload_time = 2", text)
        # hyprlock 0.9.7 stops at a key it doesn't know: keep to its keys.
        known = {"image": {"monitor", "path", "size", "rounding", "border_size", "reload_time",
                           "position", "halign", "valign", "zindex"},
                 "label": {"monitor", "text", "color", "font_family", "font_size", "shadow_passes",
                           "shadow_size", "shadow_color", "position", "halign", "valign", "zindex"}}
        block = None
        for line in text.splitlines():
            line = line.strip()
            if line.endswith("{"):
                block = line[:-1].strip()
            elif line == "}":
                block = None
            elif block in known and "=" in line:
                self.assertIn(line.split("=")[0].strip(), known[block], line)
        self.no_code_shown(text)

    def test_lock_hillside_corner(self):
        from aurora import lockinfo
        s = core.load()
        t = lockinfo._night(s)
        with patch.object(core, "notification_state", return_value={"count": 3, "dnd": True}), \
                patch.object(lockinfo, "_battery", return_value=(82, True)):
            parts = lockinfo.status_parts(s, t, 2)
        flowers = [p[1] for p in parts if p[0] == "flower"]
        words = [p[1] for p in parts if p[0] == "words"]
        self.assertEqual(flowers, ["mariposa-lily", "shooting-star", "lupine"])
        self.assertEqual(words, [" 3", " 82%", " charging"])
        with patch.object(core, "notification_state", return_value={"count": 0, "dnd": False}), \
                patch.object(lockinfo, "_battery", return_value=None):
            self.assertEqual(lockinfo.status_parts(s, t, 2), [])
        with patch.object(lockinfo, "_song", return_value=None):
            self.assertEqual(lockinfo.song_parts(t, 2), [])
        with patch.object(lockinfo, "_song", return_value=("Harvest Moon", "Neil Young")):
            self.assertEqual([p[1] for p in lockinfo.song_parts(t, 2)],
                             ["bluebell", "  Harvest Moon", "  Neil Young"])
        s["lock"]["name"] = "Poppy <Field>"
        self.assertIn("Good morning, Poppy.", lockinfo.greeting(s, hour=9))
        self.assertIn("Good evening, Poppy.", lockinfo.greeting(s, hour=20))
        s["lock"]["name"] = "<b>"
        self.assertIn("&lt;b&gt;", lockinfo.greeting(s, hour=13))


if __name__ == "__main__":
    unittest.main()
