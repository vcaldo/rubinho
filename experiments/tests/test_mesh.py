import math
import unittest
from unittest.mock import patch

from experiments.racing_line import geometry as geo, horizon, mesh


def node(s, value=0.):
    return mesh.Node(s, value, dict(x=s, y=value, z=0), complex(s, value))


class MeshTests(unittest.TestCase):
    def test_merge_and_interpolate(self):
        parent = mesh.Proposal([node(i*100.) for i in range(7)], (0., 600.))
        def trial(lo, hi, change):
            original = parent.nodes
            children = original[:lo+1] + [node(change, 1.)] + original[hi:]
            return mesh.Proposal(children, (original[lo].s, original[hi].s))
        a = trial(0, 2, 130.)
        b = trial(1, 3, 250.)
        c = trial(4, 6, 480.)
        combo, = mesh.Mesh.merge(None, parent, [a, b, c])
        self.assertEqual([x.s for x in combo.nodes], [0., 130., 200., 300., 400., 480., 600.])
        self.assertAlmostEqual(mesh.sample(combo.nodes, 165.), 0.5)
        with self.assertRaises(ValueError):
            mesh.sample(combo.nodes, -1)

    def test_worst_case_component(self):
        parent = (100., 110., 130.)
        self.assertAlmostEqual(mesh.score(parent, parent, 0.15), 0.)
        new = (99., 111., 128.)
        self.assertAlmostEqual(mesh.score(new, parent, 1.), 1.)
        self.assertAlmostEqual(mesh.score(new, parent, 0.), -0.6)

    def test_offline_rounds(self):
        n = 75
        points = [dict(x=100*math.cos(2*math.pi*i/n), y=100*math.sin(2*math.pi*i/n), z=0.)
                  for i in range(n)]
        def unconstrained(obj, course, fp):
            obj.distance = list(obj.grid[:-1])
            obj.guards = [(s, xy, normal, [2., 2.]) for s, xy, normal in
                          zip(obj.grid, obj.position, obj.normals)]
        def results(exe, engine, scenarios, examples):
            return [[dict(estimated_s=50.+0.001*len(e["route"])) for e in examples] for _ in scenarios]
        with patch.object(mesh.Mesh, "bounds", unconstrained):
            solver = mesh.Mesh(mesh.Recipe(91, iterations=4), None, points, None, horizon.Settings())
        with patch.object(mesh.rollout, "predict", results), patch.object(mesh, "PER_BATCH", 12):
            snapshots, log = solver.optimize(None, None)
        step, winner = snapshots[-1]
        self.assertEqual(step, 4)
        self.assertGreater(log["tested"], 30)
        self.assertLessEqual(len(winner.nodes), n)
        self.assertEqual(winner.nodes[0].xyz, points[0])
        self.assertEqual(winner.nodes[-1].xyz, points[-1])
        self.assertGreater(min(abs(a.xy-b.xy) for a, b in zip(winner.nodes, winner.nodes[1:])), 3.)
        self.assertEqual([geo.xy(p) for p in winner.path()], [k.xy for k in winner.nodes])
