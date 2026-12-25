"""Stress the offline throttle diagnostic without a simulated car."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from experiments.racing_line import opening


def straight(x, lever=.5):
    return dict(x=x,y=0.,z=0.,v=10.,t=x/10.,gear=2,throttle=lever,clutch=0.,brake=0.)


class OpeningTests(unittest.TestCase):
    def setUp(self):
        self.course = SimpleNamespace(locate=lambda x,y:(0,x))
        self.path = [straight(i) for i in range(50)]
        self.engine = Mock()
        self.engine.lookup.return_value = 4.
        self.options = SimpleNamespace(power=1.,loss=.1)

    def simulate(self, paths, area=None):
        segments = opening.observe(self.course,paths)
        return opening.trace(paths,segments,self.engine,self.options,.9,area)

    def test_curvature_and_friction(self):
        self.assertAlmostEqual(opening.curved(10,10j,-10),.1)
        self.assertAlmostEqual(opening.curved(10,-10j,-10),-.1)
        self.assertAlmostEqual(opening.curved(0.,2.,4.),0.)
        self.assertAlmostEqual(opening.available(10,80,.1),6.)
        self.assertEqual(opening.available(10,120,.1),0.)

    def test_zero_on_full_power_and_no_contribution_outside_the_window(self):
        partial = self.simulate(self.path)
        self.assertGreater(partial["saved_s"],0.)
        self.assertGreater(partial["peak_difference_mps"],0.)
        self.assertLess(self.simulate(self.path,(1,4))["saved_s"],partial["saved_s"])
        self.assertAlmostEqual(self.simulate(self.path,(100,140))["saved_s"],0.)
        full = self.simulate([straight(i,1.) for i in range(50)])
        self.assertAlmostEqual(full["saved_s"],0.)
        for k in ("brake","clutch"):
            self.assertAlmostEqual(self.simulate([dict(p,**{k:1.}) for p in self.path])["saved_s"],0.)

    def test_deceleration_is_sufficient_and_base_clock_is_protected(self):
        row = opening.Segment(.1,1.5,0.,0.,3,True,False,50.)
        allowed = opening.allowance(100.,100.,row,8.)
        self.assertTrue(math.isclose(allowed,124.,abs_tol=.001))
        self.assertEqual(opening.allowance(160.,100.,row,8.),160.)
        row.braking = True
        self.assertEqual(opening.allowance(100.,120.,row,8.),100.)
        with self.assertRaises(ValueError):
            opening.observe(self.course,self.path[::3])
