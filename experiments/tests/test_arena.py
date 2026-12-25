"""Online posterior, repeatability and input isolation for the sector experiments."""
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from experiments.racing_line import arena, mesh, stride


def candidate(y, clock=0.):
    nodes = []
    for i in range(13):
        v = math.sin(math.pi*i/12)*y if 0<i<12 else 0.
        nodes.append(mesh.Node(i*10.,v,dict(x=10.*i,y=v,z=0.),complex(i*10.,v)))
    return stride.Proposal(nodes,models=(clock,clock,clock),features=stride.describe(nodes))


class OnlineModelTests(unittest.TestCase):
    def test_posterior_lowers_error_and_uncertainty_at_the_new_sample(self):
        a,b = candidate(0),candidate(.55)
        start = arena.Response(1,[(a,0.)])
        trained = arena.Response(1,[(a,0.),(b,-.08)])
        self.assertAlmostEqual(start.predict(b).time,0.)
        self.assertLess(trained.predict(b).time,-.05)
        self.assertLess(trained.predict(b).deviation,start.predict(b).deviation)
        repeated = arena.Response(1,[(a,0.),(b,-.08),(b,-.06)])
        self.assertLess(repeated.predict(b).deviation,trained.predict(b).deviation)
        self.assertAlmostEqual(arena.covariance(a,a),1.)

    def test_batch_is_unique_and_omits_prior_geometry(self):
        a,b,c = candidate(0),candidate(.45),candidate(.85,-.06)
        fit = arena.Response(3,[(a,0.)])
        offered = arena.retain([b,c,b,a,a,c],20)
        picks = fit.choose(offered,4)
        self.assertEqual(len(picks),2)
        self.assertEqual(picks[0][0],c)
        self.assertEqual(picks[1][0],b)
        self.assertEqual(fit.choose([a],1),[])
        with self.assertRaises(ValueError):
            arena.Response(0,[])

    def test_exact_restore_of_unmoved_and_resampled_stations(self):
        arc = candidate(0.)
        p = candidate(.31)
        p.nodes.pop(7)
        group = SimpleNamespace(parent=arc)
        base = SimpleNamespace(node=lambda s,y:mesh.Node(s,y,dict(x=s,y=y,z=0.),complex(s,y)),
                               allowed=lambda t:None)
        entry = dict(signature=arena.signature(p),**p.save())
        copy = arena.restore(base,group,entry)
        self.assertEqual(copy.nodes,p.nodes)
        entry["moves"][2][1] += .2
        with self.assertRaisesRegex(ValueError,"geometry"):
            arena.restore(base,group,entry)

    def test_anchor_ignores_later_results_and_rejects_bad_support(self):
        rows = [dict(line=f"test-{i}",id=str(i),script_sha256=str(i),rolling_lap_s=130.-i,
                     laps=[{},dict(start="rolling",min_support_m=u)]) for i,u in enumerate((.20,.12,.02,.21,.27))]
        frozen = [dict(line=r["line"],script_sha256=r["script_sha256"],paint_m=0.) for r in rows[:4]]
        with patch.object(arena.bench,"read",return_value=dict(scripts=frozen)), \
                patch.object(arena.evidence,"eligible",side_effect=lambda r:r["id"]!="3"):
            name,hashes = arena.initial(Path("temp"),rows,1)
            self.assertEqual(name,"test-1")
            self.assertEqual(hashes,{"0","1","2","3"})
            with self.assertRaises(ValueError):
                arena.initial(Path("temp"),rows[:3],1)
            with self.assertRaises(ValueError):
                arena.initial(Path("temp"),list(reversed(rows)),1)

    def test_bad_round_refuses_to_use_an_unrelated_path(self):
        for tag,i in (("../sample",1),("drive-1",1),("arena",0)):
            with self.assertRaises(ValueError):
                arena.batch(None,None,tag,9,i)

    def test_driver_recovers_an_interrupted_wave_without_replaying_finished_starts(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/"protocol.json").touch()
            arena.campaign.freeze(folder/"reference.json",dict(threshold_s=9.))
            log = dict(through=1,number=1,prefix="arena",pilot=False,version=arena.VERSION,
                       final=False,selected={"c":dict(script_sha256="hash")})
            arena.campaign.freeze(folder/"offline"/"arena-01.json",log)
            wave = dict(scripts=[dict(line="c",script_sha256="hash")])
            arena.campaign.freeze(folder/"waves"/"002.json",wave)
            first = dict(line="a",stage="search",id="first")
            records = [first]
            runs = []

            def complete(*args):
                runs.append(args)
                records.append(dict(line="c",stage="search",id="second",rolling_lap_s=10.))
                for r in records:
                    for part,n in [("diagnostics",r["line"]+".json"),("evidence",r["id"]+".zip")]:
                        (folder/part).mkdir(exist_ok=True)
                        (folder/part/n).touch()

            with patch.object(arena.explore,"setup",return_value=(None,folder)), \
                    patch.object(arena.explore,"waves",return_value=(None,None,["a","c"])), \
                    patch.object(arena.evidence,"eligible",return_value=True), \
                    patch.object(arena.evidence,"records",return_value=records), \
                    patch.object(arena.explore,"run",side_effect=complete),patch("builtins.print"):
                for _ in range(2):
                    arena.drive(None,"tag","arena",1,1,145)
                self.assertEqual(len(runs),1)
