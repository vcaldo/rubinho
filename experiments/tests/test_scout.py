"""Preserve knot identity, spacing and independence across the sector search."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import mesh, scout


def node(s, value=0.):
    return mesh.Node(s, value, dict(x=s, y=value, z=0), complex(s, value))


class ScoutTests(unittest.TestCase):
    def test_regions_protect_the_gate_and_separate_simultaneous_clocks(self):
        regions = scout.segments(list(range(10, 4310, 10)))
        self.assertEqual(len(regions), 8)
        for group in (regions[::2], regions[1::2]):
            self.assertTrue(all(b.start > a.end for a, b in zip(group, group[1:])))
        with self.assertRaises(ValueError):
            scout.segments([10., 50., 70.])

    def test_diversity_keeps_a_large_move_ahead_of_similar_clocks(self):
        def arc(height, clock):
            return scout.Arc([node(0.), node(15., height), node(30.)], clock)
        fastest = arc(0.1, -0.07)
        near = arc(0.115, -0.06)
        far = arc(1.0, -0.02)
        self.assertEqual(scout.distinct([near, fastest, far], 2), [fastest, far])
        self.assertAlmostEqual(scout.distance(fastest, far), 0.81)
        self.assertEqual(scout.distinct([near, near, fastest, far], 4), [fastest, far, near])

    def test_displacements_are_capped_and_stay_inside_the_anchors(self):
        start = [node(0.), node(10.), node(20.), node(30.)]
        arc = scout.displace(start, [1., 0.], 0.2, 1., node)
        self.assertEqual(arc, [start[0], node(11., 0.2), *start[2:]])
        for dy, ds in [(scout.CAP+0.1, 0), (0., -10.), (0., 25.)]:
            self.assertFalse(scout.displace(start, [1., 0.], dy, ds, node))

    def test_modified_endpoint_and_overlap_are_rejected(self):
        pts = [node(i*10.) for i in range(10)]
        a = scout.Sector("one", 1, 4, 0, 5)
        b = scout.Sector("two", 4, 8, 3, 9)
        c = scout.Sector("bad", 3, 8, 2, 9)
        left = scout.Arc([pts[1], node(22.), node(31.), pts[4]])
        right = scout.Arc([pts[4], node(52.), *pts[6:9]])
        self.assertEqual([p["x"] for p in scout.join(pts, {b:right, a:left})],
                         [0., 10., 22., 31., 40., 52., 60., 70., 80., 90.])
        with self.assertRaises(ValueError):
            scout.join(pts, {a:left, c:scout.Arc(pts[3:9])})
        left.nodes[-1] = node(41.)
        with self.assertRaises(ValueError):
            scout.join(pts, {a:left})

    def test_local_clock_cancels_the_entry_time(self):
        span = scout.Sector("test", 2, 11, 1, 12)
        self.assertAlmostEqual(span.times(dict(samples=[[6+i*0.2] for i in range(13)])), 2.2)
        pts = [node(i*10.) for i in range(15)]
        start = mesh.Proposal(pts, (0., 140.))
        base = SimpleNamespace(start=start, node=node, allowed=lambda x:None, parameters=[0, 1, 2, 3])
        def result(offset):
            return dict(samples=[[k+offset] for k in range(len(pts))])
        def predict(exe, motor, scenarios, examples, mode):
            return [[result(i+j) for i in range(len(examples))] for j in scenarios]
        population = scout.Population(base, span, 43)
        with patch.object(scout, "BATCH", 10), patch.object(scout.rollout, "predict", predict):
            scout.assess(None, None, base, [population], 1, [[result(0)]]*4)
        self.assertGreater(len(population.elite), 1)
        self.assertTrue(all(math.isclose(c.cost, 0) for c in population.elite))
