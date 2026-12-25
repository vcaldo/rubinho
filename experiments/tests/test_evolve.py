"""The offline evolution keeps placements fixed even when it shifts knot progress."""
import math
import unittest
from unittest.mock import patch

from experiments.racing_line import evolve, geometry as geo, power, rollout


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        points = [dict(x=100.0*math.cos(i*math.tau/80), y=100.0*math.sin(i*math.tau/80), z=0.1*i)
                  for i in range(80)]
        points[0].update(dir=dict(x=0, y=1, z=0), up=dict(x=0, y=0, z=1))
        self.points = points
        self.engine = power.Engine({})
        self.enterContext(patch.object(evolve.sparse, "stations", return_value=[]))
        self.enterContext(patch.object(evolve.sparse, "bands", return_value=[(0.1, 0.2)]*len(points)))

    def search(self, along):
        design = evolve.Recipe(672, travel=along, iterations=1)
        return evolve.Search(design, None, self.points, self.engine, None, rollout.Settings())

    def test_seed_and_caps(self):
        for along in (0, 1):
            first, second = self.search(along), self.search(along)
            for _ in range(12):
                a, b = first.mutate(first.start, 0), second.mutate(second.start, 0)
                self.assertEqual(a, b)
                if a is None:
                    continue
                self.assertEqual(self.points[0], a.path[0])
                self.assertEqual(self.points[-1], a.path[-1])
                self.assertTrue(all(set(p) == set("xyz") for p in a.path[1:]))
                self.assertTrue(all(-0.1 <= dx <= 0.2 and abs(ds)<=4 for dx, ds in a.position))
                self.assertTrue(all(3 < abs(geo.xy(x)-geo.xy(y)) < 16
                                    for x, y in zip(a.path, a.path[1:] + a.path[:1])))

    def test_only_disjoint_changes_combine(self):
        search = self.search(0)
        base = search.start
        def child(index):
            path = base.path[:]
            path[index] = dict(path[index], x=10.0)
            return evolve.Individual(base.position, path, (index, index))
        result, = search.merge(base, [child(10), child(11), child(50)])
        self.assertEqual(result.affected, (10, 50))
        self.assertEqual(result.path[11], base.path[11])
        self.assertEqual(result.path[50]["x"], 10)

    def test_objective_agrees_with_weights(self):
        self.assertEqual(evolve.score([105, 110, 125], 0), 105)
        self.assertAlmostEqual(evolve.score([105, 110, 125], 1), 116)


if __name__ == "__main__":
    unittest.main()
