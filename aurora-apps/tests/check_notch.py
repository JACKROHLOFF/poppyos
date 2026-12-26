"""The notch's timer and shape (runs without a screen; skips without GTK)."""
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

try:
    from aurora import notch
except ImportError as error:  # no gi here
    notch = None
    MISSING = str(error)


class TimerTests(unittest.TestCase):
    def setUp(self):
        if notch is None:
            self.skipTest(MISSING)
        self.now = [1000.0]
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "timer.json"
        self.timer = notch.Timer(self.path, clock=lambda: self.now[0])

    def tearDown(self):
        self.dir.cleanup()

    def test_pause_keeps_the_time_left_and_resume_carries_on(self):
        self.timer.start(2)
        self.now[0] += 30
        self.timer.pause()
        self.now[0] += 500  # paused: nothing passes
        self.assertTrue(self.timer.is_paused())
        self.assertEqual(self.timer.label(), "1:30")
        self.timer.resume()
        self.now[0] += 10
        self.assertEqual(self.timer.left(), 80)

    def test_another_reader_sees_the_same_timer(self):
        self.timer.start(5)
        self.timer.add(60)
        other = notch.Timer(self.path, clock=lambda: self.now[0])
        self.assertEqual(other.left(), 360)
        self.assertEqual(json.loads(self.path.read_text())["total"], 360)
        other.cancel()
        self.timer.reload()
        self.assertFalse(self.timer.active())
        self.assertFalse(self.path.exists())

    def test_add_starts_a_minute_when_nothing_runs(self):
        self.timer.add(60)
        self.assertEqual(self.timer.left(), 60)

    def test_control_center_rings_once_even_after_a_late_tick(self):
        from aurora import controlcenter
        app = Mock(timer=self.timer)
        self.timer.start_seconds(2)
        self.now[0] += 3
        self.timer.reload()
        self.assertFalse(self.timer.active())
        with patch.object(controlcenter, "spawn") as send:
            controlcenter.ControlCenterApp._timer_done(app)
            controlcenter.ControlCenterApp._timer_done(app)
            send.assert_called_once()
            app.island.timer_done.assert_called_once()
        self.assertFalse(self.path.exists())

    def test_cancel_pause_and_extension_beat_old_alarm(self):
        from aurora import controlcenter
        app = Mock(timer=self.timer)
        with patch.object(controlcenter, "spawn") as send:
            for change in (self.timer.cancel, self.timer.pause, self.timer.add):
                self.timer.start_seconds(2)
                change()
                self.now[0] += 3
                controlcenter.ControlCenterApp._timer_done(app)
            app._timer_arm.assert_called_once()
            app.island.timer_done.assert_not_called()
            send.assert_not_called()

    def test_clock_label(self):
        self.assertEqual(notch.clock_label(59), "0:59")
        self.assertEqual(notch.clock_label(3725), "1:02:05")


class FlowTests(unittest.TestCase):
    def setUp(self):
        if notch is None:
            self.skipTest(MISSING)

    def settle(self, flow):
        for _ in range(400):
            flow.step(1 / 60)

    def test_opens_pours_and_comes_back_to_rest(self):
        flow = notch.Flow(194, 37)
        self.assertTrue(flow.at_rest_closed())
        flow.aim(344, 220)
        self.assertGreater(max(flow.belly), 10)  # opening downwards sags once
        self.settle(flow)
        self.assertAlmostEqual(flow.w.x, 344, delta=0.5)
        self.assertAlmostEqual(flow.h.x, 220, delta=0.5)
        self.assertEqual(flow.words(), 1.0)
        flow.aim(194, 37)
        self.settle(flow)
        self.assertTrue(flow.at_rest_closed())

    def test_wings_show_words_at_bar_height(self):
        flow = notch.Flow(194, 37)
        flow.aim(306, 37, shown=True)
        self.settle(flow)
        self.assertEqual(flow.words(), 1.0)
        self.assertEqual(max(flow.belly), 0.0)  # sideways only: no sag

    def test_camera_and_padding_at_retina_scale(self):
        from aurora import island
        monitor = Mock()
        monitor.get_geometry.return_value.width = 1728
        profile = {"panel": {"width": 3456}, "notch": {"width": 420}}
        self.assertEqual(island.closed_size(monitor, profile), (210, 37))
        self.assertIsNone(island.closed_size(None, profile))
        self.assertIsNone(island.closed_size(monitor, {"panel": {"width": 3456}}))
        for length in (0, 26, 49, 54, 63, 72, 107):
            self.assertGreaterEqual(notch.wing_width(length) - length, 20)
        self.assertEqual(notch.wing_width(54, meter=True), notch.wing_width(62, meter=True))

    def test_reversal_and_frame_rate(self):
        for hz in (60, 120):
            flow = notch.Flow(210, 37)
            flow.aim(378, 37, shown=True)
            flow.step(1 / hz)
            self.assertEqual(flow.words(), 0)
            for _ in range(hz // 4):
                flow.step(1 / hz)
            self.assertGreater(flow.words(), .95)
            flow.aim(416, 240)
            flow.step(.075)
            before = (flow.w.x, flow.w.v, flow.h.x, flow.h.v)
            flow.aim(210, 37)
            self.assertEqual(before, (flow.w.x, flow.w.v, flow.h.x, flow.h.v))
            for _ in range(hz):
                flow.step(1 / hz)
                self.assertGreaterEqual(flow.h.x, 37)
            self.assertTrue(flow.at_rest_closed())
            flow.aim(378, 37)
            flow.snap()
            self.assertEqual(flow.words(), 1)

    def test_outline_is_closed_and_inside_its_width(self):
        flow = notch.Flow(194, 37)
        flow.aim(344, 220)
        flow.step(0.1)
        path = flow.outline()
        self.assertEqual(path[0][0], "M")
        self.assertEqual(path[-1], ("Z",))
        xs = [v for cmd in path[:-1] for v in cmd[1::2]]
        self.assertLessEqual(max(abs(x) for x in xs), flow.w.x / 2 + 0.01)


if __name__ == "__main__":
    unittest.main()
