import math
import unittest
from types import SimpleNamespace

from experiments.racing_line import density, geometry as geo


class DensityTests(unittest.TestCase):
    def setUp(self):
        self.xy = [complex(math.cos(a), math.sin(a))*30 for a in (0, 0.31, 0.95, 1.87, 2.25, 3.74, 4.65, 5.01, 5.8)]
        self.grid = geo.distances(self.xy)
        self.curve = SimpleNamespace(xy=self.xy, grid=self.grid, z=list(range(len(self.xy))),
                                     points=[dict(x=30, y=0, z=0, dir=[0, 1, 0], up=[0, 0, 1])],
                                     bound=[12]*len(self.xy), curvature=[1/30]*len(self.xy))

    def test_second_derivative_is_periodic(self):
        h = [b-a for a, b in zip(self.grid, self.grid[1:])]
        v = density.derivatives(self.xy)
        for i, p in enumerate(self.xy):
            j = (i+1) % len(self.xy)
            left = (2*v[i-1]+4*v[i]-6*(p-self.xy[i-1])/h[i-1])/h[i-1]
            right = (6*(self.xy[j]-p)/h[i]-4*v[i]-2*v[j])/h[i]
            self.assertLess(abs(left-right), 1e-10)
            self.assertEqual(p, geo.cubic(self.grid, self.xy, v, self.grid[i]))

    def test_route(self):
        for config in density.DESIGNS.values():
            path = density.sample(self.curve, config, 1.)
            self.assertEqual(path[0], self.curve.points[0])
            self.assertTrue(all(set(p) == set("xyz") and 0 <= p["z"] <= len(self.xy)-1 for p in path[1:]))
            self.assertTrue(all(3 < abs(geo.xy(b)-geo.xy(a)) < 16 for a, b in zip(path, path[1:]+path[:1])))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            density.derivatives(self.xy + self.xy[:1])
        with self.assertRaises(ValueError):
            density.desired(self.curve, density.Recipe(angle=-0.1), 1.)
