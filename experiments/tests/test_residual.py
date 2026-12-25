"""Cross-check the residual estimator against explicit refits and simple paths."""
import math
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from experiments.racing_line import residual


def distances(x):
    return [x*x]*len(residual.SCALE)


class RegressionTests(unittest.TestCase):
    def test_leave_one_out_matches_separate_fits(self):
        x = [0., .3, .7, .85, 2., 2.]
        y = [.24, .33, .50, .41, .05, -.10]
        k = [[residual.kernel(distances(a-b), "mixed", .64) for a in x] for b in x]
        mat = [[v+.07*(i==j) for j,v in enumerate(row)] for i,row in enumerate(k)]
        model,errors = residual.Factor(mat).fit(y)
        self.assertAlmostEqual(sum(model["coefficients"]),0.)
        for i in range(len(x)):
            others = [j for j in range(len(x)) if j!=i]
            reduced = [[mat[j][t] for t in others] for j in others]
            current,_ = residual.Factor(reduced).fit([y[j] for j in others])
            predicted = current["offset"]+residual.dot(current["coefficients"],[k[i][j] for j in others])
            self.assertAlmostEqual(predicted-y[i], errors[i], places=9)
        with self.assertRaises(ValueError):
            residual.Factor([[1.,1.],[1.,1.]])

    def test_local_features_keep_clocks_and_ignore_human_signals(self):
        course = SimpleNamespace(length=100.,locate=lambda x,y:(0,x))
        route = [z for s in range(0,100,10) for z in [s,1.,2.,0.]]
        forecasts = [dict(estimated_s=10.,samples=[[t,10.,11.,0.] for t in range(10)])]*3
        with patch.object(residual.relay,"GATES",(5.,25.,55.)), \
                patch.object(residual.brake_fit,"map_to_gates",return_value=[(0,.5),(2,.5),(5,.5)]):
            parts = residual.fields(course,route,forecasts)
            self.assertEqual([p.central for p in parts],[2.,3.,5.])
            self.assertAlmostEqual(sum(p.prior for p in parts),10.)
            for p in parts:
                self.assertEqual(p.distance(p),[0.]*8)
                self.assertEqual(residual.kernel(p.distance(p),"positions",1.),1.)
            with self.assertRaisesRegex(ValueError,"geometry"):
                residual.fields(course,route[:-4],forecasts)

    def test_scoring_distinguishes_cancelling_errors(self):
        summary = residual.error_summary([[1.,-1.],[-.5,.5]])
        self.assertEqual(summary["sum_s"],1.5)
        self.assertEqual(summary["mae_s"],0.)
        with self.assertRaisesRegex(ValueError,"wave order"):
            residual.check(None,8,8,10)

    def test_constant_offset_invariant_prediction(self):
        examples = [[residual.Interval([[float(i)]]*8,3.+i,3.+i)] for i in range(7)]
        truth = [dict(actual=[e[0].prior+.51]) for e in examples]
        model = residual.fit(truth,examples,False)
        self.assertEqual(model["selected"]["settings"]["slope"],1.)
        estimate = residual.Estimator(examples,model).predict(examples[1])
        self.assertAlmostEqual(estimate["local"][0],4.51)
        self.assertAlmostEqual(estimate["shifted"][0],4.51)
        self.assertTrue(math.isclose(estimate["nearness"][0],1.))

    def test_sum_of_sector_corrections_matches_the_total(self):
        from experiments.racing_line import learning
        base = dict(local=[3.,4.],blend=[4.,5.],nearness=[.8,.7])
        candidate = dict(local=[3.2,3.8],blend=[4.,5.2],nearness=[.6,.6])
        hook = learning.Correction(learning.Search(500, trust=.5,risk=.2))
        hook.digest = "test"
        groups = [SimpleNamespace(span=s) for s in ("first","second")]
        with patch.object(hook,"estimate",side_effect=[base,candidate,candidate]):
            hook.start([],[],groups)
            hook.prepare([dict(route=[])],[["trace"]])
            first = hook.sector(0,"first")
            second = hook.sector(0,"second")
            self.assertAlmostEqual(first,.14)
            self.assertAlmostEqual(second,-.18)
            trial = {}
            self.assertAlmostEqual(first+second,hook.total([],[],trial))
            self.assertEqual(trial["estimate"],candidate)
