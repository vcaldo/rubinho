"""Identify the engine without importing control signals into a script."""
import math
import unittest

from experiments.racing_line import drive_fit as fit, power


class DriveFitTests(unittest.TestCase):
    def test_slope_correction_and_gear_filter(self):
        path = [dict(t=i*.025, v=20.+i*.05, z=0.1*(20*i*.025+(i*.025)**2),
                     brake=0., throttle=0.87, clutch=0., gear=3, gLat=0.30) for i in range(90)]
        samples = list(fit.windows(path))
        self.assertGreater(len(samples), 10)
        for gear, _, a, lat, pedals in samples:
            self.assertEqual(gear, 3)
            self.assertAlmostEqual(a, 2+fit.G*0.1)
            self.assertAlmostEqual(lat, 1/9)
            self.assertTrue(all(abs(p-.87)<1e-8 for p in pedals))
        for key, value in (("clutch",1.), ("brake",.3), ("gear",0), ("throttle",0.), ("v",50.)):
            self.assertFalse(list(fit.windows([dict(p, **{key:value}) for p in path])))

    def test_normal_equations(self):
        self.assertEqual(fit.solve([[2.,1.],[1.,2.]], [3.,3.]), [1.,1.])
        with self.assertRaises(ValueError):
            fit.solve([[0.,0.],[0.,0.]], [3.,3.])
        for speed, want in ((2.,1.), (12.,1.2), (25.,2.)):
            self.assertAlmostEqual(fit.linear([1.,2.], fit.weights([10.,20.], speed)), want)

    def test_lateral_contact_cannot_add_acceleration(self):
        prior = power.Engine({2:[(13.,4.), (23.,4.)]})
        examples = [(16.+i%5, 4.+math.sin(i)**2, math.sin(i)**2, [1.]) for i in range(1000)]
        estimate = fit.objective(examples, 2, prior, 0)
        self.assertEqual(estimate["lateral"], 0.)
        with self.assertRaises(ValueError):
            fit.objective([], 2, prior, 0)

    def test_clocks_cover_each_sector_and_full_distance(self):
        from experiments.racing_line import chord_check
        arc = [0j, 2j, 2+2j, 2+0j]
        t = chord_check.times(arc, [2.]*4)
        self.assertEqual(t, [0.,1.,2.,3.,4.])
        self.assertEqual(chord_check.sectors(t,[1,2]), [1.,3.])
        with self.assertRaises(ValueError):
            fit.engine(dict(gears={}))
