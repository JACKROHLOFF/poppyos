import json
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from aurora import controls, core, desktop, generate, light, retina


class ControlTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in (("SETTINGS_PATH", Path(tmp.name) / "settings.json"), ("LEGACY_SETTINGS", None)):
            p = patch.object(core, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_control_cli(self):
        with patch.object(desktop, "refresh") as refresh:
            desktop.main(["window-control", "set", "Org.Example.App", "system"])
            refresh.assert_called_once_with(["hyprland"])
            with patch("builtins.print") as out:
                desktop.main(["window-control", "get", "org.example.app"])
                out.assert_called_with("system")
            desktop.main(["window-control", "set", "org.example.app", "reset"])
        self.assertEqual(controls.get("org.example.app"), "auto")
        self.assertEqual(core.load()["windows"]["appControls"], {})

    def test_atomic_flat_map(self):
        apps = [f"org.example.app{i}" for i in range(12)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda a: controls.set_mode(a, "app"), apps))
        self.assertEqual(core.load()["windows"]["appControls"], dict.fromkeys(apps, "app"))
        for key, value in [("x", "bad"), ("", "app"), ("x\x7f", "auto"), ("x\n", "system"), ("x", {})]:
            with self.assertRaises(ValueError):
                controls.set_mode(key, value)
        self.assertIn('["a\\"b"]', generate._lua({'a"b': 'x'}))

    def test_chatgpt_new_window(self):
        client = {"class": "chatgpt", "address": "0x123"}
        with patch.object(core, "hyprctl_json", return_value=[client]), patch.object(desktop, "_send") as send:
            desktop.app("new-window", "0x123")
            send.assert_called_once_with("address:0x123", "CTRL + ALT + SHIFT", "n")
            send.reset_mock()
            desktop.app("quit", "0x123")
            send.assert_called_once_with("address:0x123", "CTRL", "q")

    def test_policy(self):
        pattern = controls.header_pattern(core.load())
        self.assertNotRegex("dev.aurora.Settings", pattern)
        self.assertNotRegex("org.gnome.Nautilus", pattern)
        controls.set_mode("org.gnome.nautilus", "system")
        self.assertNotRegex("org.gnome.Nautilus", controls.header_pattern(core.load()))
        self.assertNotRegex("foot", pattern)
        for c in ("google-chrome", "chatgpt", "antigravity"):
            self.assertNotRegex(c, pattern)
        for app in ("com.anthropic.Claude", "firefox", "code", "org.gnome.TextEditor"):
            self.assertNotRegex(app, pattern)
        controls.set_mode("com.anthropic.claude", "system")
        self.assertNotRegex("com.anthropic.Claude", controls.header_pattern(core.load()))
        controls.set_mode("chatgpt", "app")
        self.assertRegex("chatgpt", controls.header_pattern(core.load()))
        controls.set_mode("chatgpt", "system")
        controls.set_mode("org.example", "app")
        with patch.object(controls, "entries", return_value={"org.example": ("Demo", "Example+App")}):
            pattern = controls.header_pattern(core.load())
        self.assertRegex("Example+App", pattern)
        self.assertNotRegex("orgXexample", pattern)
        self.assertNotRegex("chatgpt", pattern)
        cmd = "/nix/store/abc-codex-desktop-1/bin/codex-desktop %U"
        self.assertEqual(retina.wayland_exec(cmd), cmd)

    def test_browser_preferences(self):
        path = core.SETTINGS_PATH.parent / "Default" / "Preferences"
        with patch.object(generate, "CHROME_PREFS", path), patch.object(generate.shutil, "which", return_value="/chrome"), \
                patch.object(subprocess, "run") as pgrep:
            pgrep.return_value.returncode = 1
            controls.set_mode("google-chrome", "system")
            generate.chrome_title_bar(core.load(), None)
            self.assertFalse(json.loads(path.read_text())["browser"]["custom_chrome_frame"])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            before = '{"other": true}'
            path.write_text(before)
            controls.set_mode("google-chrome", "app")
            pgrep.return_value.returncode = 0
            generate.chrome_title_bar(core.load(), None)
            self.assertEqual(path.read_text(), before)
            pgrep.return_value.returncode = 1
            generate.chrome_title_bar(core.load(), None)
            self.assertEqual(json.loads(path.read_text()), {"other": True, "browser": {"custom_chrome_frame": True}})

    def test_light_restart_rollback(self):
        path = core.SETTINGS_PATH.parent / "light"
        with patch.object(light, "PATH", path), patch.object(core, "ok") as restart:
            restart.return_value.returncode = 1
            with self.assertRaises(OSError):
                light.update("Learn", False)
            self.assertFalse(path.exists())
            before = "[General]\nEnabled=true\n[Calibration]\nCurve=15%\n"
            path.write_text(before)
            with self.assertRaises(OSError):
                light.update("Enabled", False)
            self.assertEqual(path.read_text(), before)
            restart.return_value.returncode = 0
            light.update("Enabled", False)
            self.assertFalse(light.read().getboolean("General", "Enabled"))
            self.assertEqual(light.read()["Calibration"]["Curve"], "15%")


if __name__ == "__main__":
    unittest.main()
