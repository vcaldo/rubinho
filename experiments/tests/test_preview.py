"""The preview controls only positions. Real eligibility still depends on wheel telemetry."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import ai as ai_lap
from tracks.interlagos import Track
from experiments.racing_line import approach, bench, campaign, geometry, limits, power, preview, profile, study
from test_racing_line import attempt


def ring(radius=80, count=360):
    for i in range(count):
        theta = 2 * math.pi * i / count
        yield radius * complex(math.cos(theta), math.sin(theta))


def path(radius=80, count=96):
    return [dict(x=p.real, y=p.imag, z=0.0) for p in ring(radius, count)]


def car(index, lateral=0):
    hub = next(p for i, p in enumerate(ring(80 - lateral)) if i == index)
    return dict(x=hub.real, y=hub.imag, t=index / 20, v=25,
                wheels={name: dict(x=hub.real, y=hub.imag, load=1.0, width=0.20, surface="ASPHALT")
                        for name in limits.WHEELS})


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.course = Track([[a.real, a.imag, b.real, b.imag, 1] for a, b in zip(ring(85), ring(75))])

    def test_distance_and_time_components(self):
        self.assertEqual(preview.limit(10, 0), 6)
        self.assertEqual(preview.limit(20, 15), 10)
        self.assertEqual(preview.limit(30, 35), 17.5)
        self.assertEqual(preview.limit(8, 24), 8)
        with self.assertRaises(ValueError):
            preview.limit(-2, 1)
        self.assertEqual(preview.limits([0, 10, 20, 30, 40], [22, 22, 22, 12])[0], 6)
        with self.assertRaises(ValueError):
            preview.limits([0, 25, 50], [11])

    def test_schedule_preserves_gate_and_excludes_all_signals(self):
        source = path()
        source[0].update(dir=dict(x=0, y=1, z=0), up=dict(x=0, y=0, z=1))
        actual = profile.Profile(self.course, [car(i) for i in range(360)])
        engine = power.Engine({})
        curve = preview.Curve(source, engine, self.course, actual)
        coarse = curve.sample(0.90, 0.30)
        dense = curve.sample(0.68, 0.30)
        self.assertEqual(coarse[0], source[0])
        self.assertTrue(all(set(p) == set("xyz") for p in coarse[1:]))
        self.assertLess(len(coarse), len(dense))
        self.assertEqual(len(coarse), len(ai_lap.script_from_lap({"path": coarse})))
        data = preview.describe(self.course, engine, coarse, actual)
        self.assertLess(data["from_trace_max_ratio"], 1)
        self.assertEqual(data["count"], 0)
        with self.assertRaises(ValueError):
            curve.sample(1.2, 0.1)

    def test_observed_support_is_preserved_at_identity_and_changes_sign_with_side(self):
        samples = [car(90, 4.9), car(265, -4.7)]
        source = path()
        shift = approach.Footprint(self.course, source, samples)
        initial, where, sign = shift.worst(source)
        self.assertAlmostEqual(initial, 0.2, places=3)
        self.assertEqual(sign, 1)
        moved, pos, sign = shift.worst(path(radius=79.5))
        self.assertAlmostEqual(moved, -0.3, places=3)
        self.assertAlmostEqual(pos, where)
        moved, pos, sign = shift.worst(path(radius=80.5))
        self.assertLess(moved, 0)
        self.assertEqual(sign, -1)
        adjusted, contact, _, history = shift.protect(source, 0.46)
        self.assertGreaterEqual(contact, 0.46)
        self.assertEqual(len(history), 2)
        self.assertEqual(adjusted[0], source[0])
        self.assertNotEqual(adjusted[24], source[24])
        self.assertEqual(geometry.xy(adjusted[0]), 80 + 0j)

    def test_missing_support_cannot_be_filled(self):
        p = car(10)
        for w in p["wheels"].values():
            w["load"] = 0
        with self.assertRaisesRegex(ValueError, "evidence"):
            approach.Footprint(self.course, path(), [p])

    def test_correct_outline_even_when_predicted_wheel_support_is_positive(self):
        baseline = path()
        proposed = baseline.copy()
        proposed[24] = dict(proposed[24], y=85.03)
        fit = approach.Footprint(self.course, baseline, [car(180)])
        self.assertGreater(fit.worst(proposed)[0], 1)
        self.assertLess(approach.worst_outline(self.course, proposed)[0], 0)
        revised, _, _, changes = fit.protect(proposed, 0.25, 0.06)
        self.assertEqual(changes[0]["constraint"], "outline")
        self.assertGreaterEqual(approach.worst_outline(self.course, revised)[0], 0.06)
        self.assertEqual(proposed[0], revised[0])


class StudyTests(unittest.TestCase):
    def test_interrupted_series_keeps_failed_turn_and_resumes_with_candidate(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        previous, work = root / "initial", root / "later"
        campaign.persist_state(previous, phase="complete")
        campaign.freeze(previous / "protocol.json", {"vehicle_setup": {"selection": "recorded"}, "settings": {}})
        campaign.freeze(work / "lines" / "new.json", {"geometry": "mock"})
        entry = dict(group="primary", parent_work=str(previous), work=str(work), input=str(root / "source"))
        rows = [attempt(i, "seam", 110) for i in range(3)] + [attempt(3, "new", 97, "search")]
        calls = []

        def fake_start(ctx, course, stage, key, records):
            calls.append(key)
            row = attempt(len(records), key, 100 if key == "seam" else 90, stage)
            if len(calls) == 1:
                row.update(status="failed", rolling_lap_s=None, laps=[])
            records.append(row)
            if len(calls) == 1:
                raise KeyboardInterrupt

        def run():
            study.drive(entry, None, 0, root / "samples.json", ["new"], "test")

        with (patch.object(ai_lap, "connect", side_effect=AssertionError("Unexpected game contact")),
              patch.object(campaign, "preflight", return_value={}) as preflight,
              patch.object(study.followup, "initial_evidence"),
              patch.object(study.evidence, "index", return_value=rows),
              patch.object(study.evidence, "records", return_value=rows),
              patch.object(study.control, "verify"), patch.object(campaign, "screen"),
              patch.object(campaign, "start", side_effect=fake_start), patch.object(campaign, "pack_and_export"),
              patch.object(study.guide, "build"), patch("builtins.print")):
            with self.assertRaises(KeyboardInterrupt):
                run()
            run()
            run()
            self.assertEqual(preflight.call_count, 2)
        self.assertEqual(calls, ["seam", "new"] * 4)
        best = bench.read(work / "campaign-state.json")["best"]
        self.assertEqual(best["ids"], list(map(str, range(4, 12))))
        self.assertEqual(best["base_clean_s"], [100] * 3)
        self.assertEqual(best["candidate_clean_s"], [90] * 4)

    def test_resume_only_when_all_screen_ids_and_pair_order_agree(self):
        def attempt(i, stage, key, time):
            return dict(id=str(i), stage=stage, line=key, status="finished", rolling_lap_s=time,
                        script_sha256=key, protocol_sha256="same",
                        laps=[dict(start="standing"), dict(start="rolling", valid=True)])

        keys = ["first", "second"]
        rows = [attempt(i, "reference", "seam", 130) for i in range(3)]
        rows += [attempt(3, "search", "first", 126), attempt(4, "search", "second", 125)]
        study.check_order(rows, keys, "preview")
        series = "validation-preview-1"
        half_pair = rows + [attempt(5, series, "seam", 131)]
        study.check_order(half_pair, keys, "preview")
        with self.assertRaisesRegex(ValueError, "planned"):
            study.check_order(half_pair, [*keys, "other"], "preview")
        study.check_order(half_pair, [*keys, "other"], "preview", ["other"])
        with self.assertRaisesRegex(ValueError, "order"):
            study.check_order(rows + [attempt(7, "search", "second", 125)], keys, "preview")
        with self.assertRaisesRegex(ValueError, "order"):
            study.check_order(rows[:3] + rows[4:], keys, "preview")
        study.check_order(rows[:3] + rows[4:], keys, "preview", ["first"])
        with self.assertRaisesRegex(ValueError, "alternate"):
            study.check_order(half_pair + [attempt(6, series, "first", 125)], keys, "preview")
        with self.assertRaisesRegex(ValueError, "Premature"):
            study.check_order(half_pair + [attempt(6, "validation-preview-2", "seam", 132)], keys, "preview")
