import unittest

from aurora import live_activity as live


class LiveTests(unittest.TestCase):
    def test_priority(self):
        state = ("Discharging", 10, 1, 91, 4700)
        self.assertEqual(live.ongoing(state, True)[2], "91°C")
        self.assertEqual(live.ongoing((*state[:3], 50, 0), True)[2], "10%")
        self.assertIsNone(live.ongoing(None, False))
        self.assertEqual(live.ongoing(None, True, .6)[1], .6)
        self.assertEqual(live.ongoing(None, True)[2], "Playing")

    def test_brief_spikes_and_threshold_crossings_do_not_flash(self):
        heat = live.HeatIndicator()
        seen = []
        for temp in [80, 91, 87, 92, 93, 89, 86, 84, 100, None]:
            if heat.observe(temp):
                seen.append((temp, heat.hot))
        self.assertEqual(seen, [(93, True), (84, False), (100, True), (None, False)])

    def test_edges(self):
        state = ("Charging", 38, 1, 55, 0)
        self.assertIsNone(live.event(None, state))
        self.assertIsNone(live.event(state, state))
        self.assertEqual(live.event(state, ("Discharging", 38, 1, 55, 0))[2], "38%")
        self.assertEqual(live.event(state, ("Charging", 38, 0, 55, 0))[2], "Wi-Fi off")
