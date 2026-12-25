"""The guide exposes the same wheel rule and clocks as the measured comparison."""
import unittest

from experiments.racing_line import guide, limits, profile, tyres


class Loop:
    length = 4310
    sections = [(0, -4, 0, 4, True)]

    @classmethod
    def locate(cls, x, y):
        return 0, x % cls.length

    @staticmethod
    def clearance(x, y, i):
        return 4 - abs(y)


def lap(period, risk=None):
    points = []
    for i, x in enumerate(range(0, Loop.length + 1, 5)):
        wheels = {}
        if risk == x:
            for name in limits.WHEELS:
                y = 3.875 if name.endswith("R") else 5.2
                wheels[name] = dict(x=x, y=y, load=1, width=0.2,
                                    surface="ASPHALT" if y < 4 else "RUMBLE_STRIP")
        points.append(dict(x=x, y=4, t=period * i, wheels=wheels))
    return dict(info=dict(time_s=points[-1]["t"]), path=points)


class GuideTests(unittest.TestCase):
    def test_stricter_tyres_are_advisory_and_each_episode_uses_actual_frames(self):
        path = []
        for i in range(3):
            wheels = {name: dict(x=250 + i, y=3.95, load=1, width=.2, surface="ASPHALT")
                      for name in limits.WHEELS}
            for name in list(wheels)[:i]:
                wheels[name].update(y=4.8, surface="GRASS")
            path.append(dict(x=250 + i, y=4, t=i / 10, wheels=wheels))
        groups, summary = tyres.inspect(Loop, path)
        self.assertEqual(summary["minimum_whole"], 0)
        self.assertEqual(summary["worst_full_margin_m"], -.05)
        self.assertEqual(summary["soft_s"], .1)
        self.assertEqual(groups[0]["soft_frames"], 2)
        self.assertEqual(groups[0]["soft"]["count"], 2)
        self.assertEqual(groups[0]["soft"]["t"], .2)
        self.assertAlmostEqual(groups[0]["tightest"]["support"], .15)
        self.assertNotIn("exit", limits.frame(Loop, path[-1], 0)[0])
        self.assertNotIn("unresolved", limits.frame(Loop, path[-1], 0)[0])
        path[0]["wheels"][limits.WHEELS[0]].update(y=0, load=0)
        path[0]["wheels"][limits.WHEELS[1]].update(y=0, surface="unknown")
        self.assertEqual(len(tyres.whole(Loop, path[0], 0)), 2)

    def test_replay_preserves_time_order_through_a_projection_reversal(self):
        x = [4308, 4309, 0, 2, 1, 3, 4, 5, 6, 8, 9, 10, 11]
        path = [dict(x=s, y=0, z=0, t=i / 10, gear=3, v=20, brake=.5 if 3 <= i <= 8 else 0,
                     throttle=.7) for i, s in enumerate(x)]
        playback = guide.timeline(Loop, path)
        self.assertEqual(playback["zones"], [[3, 8, "1"]])
        self.assertEqual(playback["nearest"][:4], [2, 4, 3, 5])
        self.assertEqual([frame[2] for frame in playback["frames"]], x)
        self.assertEqual(playback["frames"][4][3:], [72., 3, 50, 70, 0.])
        self.assertEqual(playback["frames"][4][1] - playback["frames"][3][1], 10)
        self.assertEqual(playback["frames"][-1][0], 1200)
        self.assertIsNone(guide.timeline(Loop, path[:3] + path[10:]))
        del path[0]["gear"]
        self.assertIsNone(guide.timeline(Loop, path))

    def test_timing_line_uses_placement_even_when_the_next_chord_differs(self):
        first = dict(x=1.2417, y=19.2382, z=2.3, dir=dict(x=.79999998, y=.60000003, z=0),
                     up=dict(x=0, y=0, z=1))
        path = [first, dict(x=10.4, y=20.1, z=2.9)]
        self.assertEqual(guide.gate(path), [1.242, 19.238, .8, .6])
        self.assertIsNone(guide.gate(path[1:]))

    def test_section_medians_and_displayed_contact_use_different_evidence(self):
        actual = lap(0.10, 2715)
        series = [("base", lap(p)) for p in (0.12, 0.13, 0.11)]
        series.extend([("candidate", lap(0.09, 2700)), ("candidate", actual), ("candidate", lap(0.11))])
        data = guide.details(Loop, actual, series)
        self.assertEqual(len(data), len(profile.SECTORS))
        self.assertAlmostEqual(sum(d["base"] for d in data), 0.12 * Loop.length / 5)
        self.assertAlmostEqual(sum(d["candidate"] for d in data), 0.10 * Loop.length / 5)
        self.assertIsNone(data[0]["tightest"])
        turn = data[8]
        frame = turn["tightest"]
        self.assertEqual(frame["s"], 2715)
        self.assertAlmostEqual(frame["support"], 0.225)
        self.assertEqual(frame["outside"], 2)
        self.assertEqual(len(frame["wheels"]), 4)
        self.assertFalse(frame["pit"])
        self.assertAlmostEqual(turn["base"] - turn["candidate"], 1.08)

    def test_missing_diagnostic_crossing_keeps_the_rest_of_the_guide(self):
        actual, base = lap(0.10, 2715), lap(0.12)
        del base["path"][68:76]
        self.assertEqual(guide.details(Loop, actual, [("base", base), ("candidate", actual)]), [])
        self.assertEqual(guide.details(Loop, actual, []), [])
