"""Whole-lap clock indices and shape comparisons with variable vertex counts."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import horizon, mesh, scout, stride


def point(s, off=0.):
    return mesh.Node(float(s),off,dict(x=float(s), y=off, z=0.),complex(s,off))


def arc(ns):
    nodes = [point(i) for i in ns]
    return stride.Proposal(nodes,features=stride.describe(nodes))


class CountTests(unittest.TestCase):
    def test_change_in_count_moves_the_following_clock_indices(self):
        parent = [point(i*10) for i in range(25)]
        a = scout.Sector("A",2,6,1,7)
        b = scout.Sector("B",12,16,11,18)
        pts,keys = stride.merge(parent,{a:arc((20,40,60)),b:arc((120,128,136,144,152,160))})
        self.assertEqual(len(pts),24)
        self.assertEqual(keys[a],(1,5))
        self.assertEqual(keys[b],(9,17))
        for span,(begin,end) in keys.items():
            self.assertEqual(pts[begin],parent[span.start].xyz)
            self.assertEqual(pts[end],parent[span.end].xyz)
        with self.assertRaises(ValueError):
            stride.merge(parent,{a:arc((20,40,63))})

    def test_shared_anchor_is_only_emitted_once(self):
        parent = [point(i*10) for i in range(12)]
        a = scout.Sector("A",2,6,1,7)
        b = scout.Sector("B",6,9,5,10)
        pts,_ = stride.merge(parent,{a:arc((20,40,60)),b:arc((60,75,90))})
        self.assertEqual(sum(p["x"]==60 for p in pts),1)
        self.assertEqual(pts[0],parent[0].xyz)
        self.assertEqual(pts[-1],parent[-1].xyz)

    def test_diversity_includes_chord_length(self):
        a,b = arc((10,20,30,40,50)),arc((10,30,50))
        self.assertEqual(stride.varied([b,b,a]),[b,a])
        self.assertEqual(stride.interpolate(a.nodes,[10,20,30,40,50],27), (27+0j,10))
        self.assertEqual(len(a.features),3*stride.POINTS)

    def test_batched_search_with_constant_speed_and_unequal_counts(self):
        x = [i*11. for i in range(35)]
        nodes = [point(s) for s in x]
        specs = stride.Search(557,iterations=4,batch=10)
        base = SimpleNamespace(start=mesh.Proposal(nodes,(0.,x[-1])),node=point,
                               allowed=lambda t:None,grid=x+[x[-1]+11.])
        curve = SimpleNamespace(bound=[15.]*len(x),curvature=[.005]*len(x))
        regions = [scout.Sector("one",2,14,1,16),scout.Sector("two",14,29,12,31)]
        groups=[stride.Group(base,g,specs,i,curve) for i,g in enumerate(regions)]

        def simulate(exe, motor, scenarios, cases, mode):
            return [[dict(estimated_s=50.,samples=[[v/35.,35.,38.,0.] for v in q["route"][::4]])
                     for q in cases] for _ in scenarios]
        with patch.object(stride.rollout,"predict",simulate):
            stride.local_search(None,None,[horizon.Settings()]*3,nodes,groups,specs)
        for group in groups:
            self.assertGreater(len(group.top),1)
            self.assertTrue(all(math.isclose(c.score,0.,abs_tol=1.e-10) for c in group.top))

    def test_scenario_calibrations_are_separate(self):
        old = horizon.Settings(power=.95, braking=.92)
        new = horizon.Settings(power=.94, braking=1.025)
        with patch.object(stride.drive_fit,"load",return_value=(0,old)), \
                patch.object(stride.brake_fit,"load",return_value=(1,new)):
            initial, model = stride.settings(None, "stride-hard")
            second, altered = stride.settings(None, "stop-rapid")
            self.assertEqual((initial,second), (0,1))
            self.assertEqual(model[0], old)
            self.assertEqual([s.braking for s in model], [.92]*3)
            self.assertEqual([s.braking for s in altered], [1.025,1.20,1.08])
