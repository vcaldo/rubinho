"""Pedal and geometry checks for the early acceleration objective."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from experiments.racing_line import horizon, release


class ThrustEstimateTests(unittest.TestCase):
    def test_acceleration_is_limited_before_comparing_demands(self):
        p = release.Sample(0,200.,20.,4.,.25,.1)
        self.assertAlmostEqual(release.changeset(p,12.,7.),0.)
        self.assertAlmostEqual(release.changeset(p,-1.,-2.),0.)
        self.assertAlmostEqual(release.changeset(p,2.,4.),-.20)
        self.assertAlmostEqual(release.changeset(p,2.,-3.), .10)
        self.assertAlmostEqual(release.changeset(p,.1,10.),-.30)

    def test_probe_filter_and_response_delay(self):
        course = SimpleNamespace(locate=lambda x,y:(0,x), length=4300.)
        engine = Mock()
        engine.lookup.return_value = 4.
        path = [dict(t=i*.1, x=200.+i*2, y=0., v=20., gear=3, clutch=0.,
                     brake=0., throttle=.4, gLat=.15) for i in range(12)]
        path[0]["brake"] = .2
        path[2]["clutch"] = .5
        path[3]["gear"] = 0
        path[4]["throttle"] = 1.
        path[5]["x"] = 11.
        with patch.object(release.relay,"price",return_value=[.05]*len(path)):
            probes = release.probes(course,path,engine,horizon.Settings(),.1)
            self.assertEqual(len(probes),5)
            self.assertAlmostEqual(probes[0].s,210.)
            self.assertAlmostEqual(probes[-1].weight,.005)
            self.assertTrue(all(v.sector==0 for v in probes))

    def test_no_reward_for_same_projected_driver_response(self):
        model = release.Correction(release.Search(50),[])
        model.course = SimpleNamespace(locate=lambda x,y:(0,x))
        model.probes = [release.Sample(0,12.,10.,4.,.25,.1)]
        model.scenarios = [horizon.Settings()]*3
        route = [z for s in (0.,20.,10.,30.) for z in (s,0.,0.,0.)]
        fixed = [dict(samples=[[i,10.,11.,0.] for i in range(4)])]*3
        model.start(route,fixed,[SimpleNamespace(span=0)])
        trial = {}
        self.assertAlmostEqual(model.total(route,fixed,trial),0.)
        faster = [dict(samples=[[i,10.,12.,0.] for i in range(4)])]*3
        self.assertLess(model.total(route,faster,trial),0.)
