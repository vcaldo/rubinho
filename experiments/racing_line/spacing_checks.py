"""Check the effect of phase and uniform spacing inside the primary braking zones."""
import argparse
from pathlib import Path

from bench import ai as ai_lap
from . import approach, blend, campaign, direct, generate, springs

PHASE_ZONES = ((130, 740), (1180, 1640), (1870, 2140), (2170, 2540), (2590, 2990),
               (3080, 3460), (3500, 4050))  # m along the calibrated circuit
DENSITY_ZONES = ((105, 775), (1100, 1730), (1800, 2140), (2170, 2540), (2575, 2990),
                 (3060, 3550))  # m along the same circuit
TAPER = 65  # m at each end of a knot displacement
PHASES = (-0.8, -0.6, -0.4, -0.2, 0, 0.2, 0.4, 0.6, 0.8)  # fraction of an adjacent chord
INTERVALS = (3.8, 4.6, 5.25, 6.1, 7.0, 8.0, 9.0, 10.5, 12.0, 13.4, 14.9)  # m
FLOOR = 0.24  # m minimum translated tyre overlap
OUTLINE = 0.055  # m minimum sampled clearance for density alternatives


def point(curve, s):
    p, z = curve.at(s)
    return dict(x=round(p.real, 3), y=round(p.imag, 3), z=round(z, 3))


def shift(curve, updates):
    result = curve.points[:]
    for j, phase in updates.items():
        a, b = PHASE_ZONES[j]
        for i, s in enumerate(curve.stations):
            if a < s < b:
                ratio = phase * blend.fade(min(1, (s - a) / TAPER, (b - s) / TAPER))
                ds = curve.grid[i + 1] - curve.grid[i] if ratio > 0 else curve.grid[i] - curve.grid[i - 1]
                result[i] = point(curve, curve.grid[i] + ratio * ds)
    return result


def uniform(curve, gaps):
    """Use unchanged parent knots at both ends of each independent zone."""
    if len(gaps) != len(DENSITY_ZONES):
        raise ValueError("Choose one spacing per braking zone")
    result, last = [], 0
    for (a, b), gap in zip(DENSITY_ZONES, gaps):
        if gap is None:
            continue
        if not blend.MIN_GAP <= gap <= blend.MAX_GAP:
            raise ValueError("Check desired chord length")
        i, j = (min(range(len(curve.points)), key=lambda k: abs(curve.stations[k] - s)) for s in (a, b))
        if i <= last or j <= i:
            raise ValueError("Overlapping density zones")
        result.extend(curve.points[last:i + 1])
        last = j
        x, y = curve.grid[i], curve.grid[j]
        count = round((y - x) / gap)
        result.extend(point(curve, x + (y - x) * k / count) for k in range(1, count))
    return result + curve.points[last:]


def phase_log(course, original, engine, curve, footprint, info):
    def scores(points):
        try:
            paint = generate.geometry_check({"path": points}, original, course)
            if paint >= direct.PAINT:
                return [direct.forecast(points, engine).score_s, springs.compare(points, engine)["estimated_s"], paint]
        except (ai_lap.McpError, ValueError):
            return None

    base = scores(curve.points)
    selected, trials = {}, []
    for j in range(len(PHASE_ZONES)):
        alternatives = []
        for ratio in PHASES:
            result = scores(shift(curve, {j: ratio}))
            trials.append(dict(block=j, phase=ratio, scores=result))
            if result:
                alternatives.append((result[1] - base[1], ratio))
        selected[j] = min(alternatives)[1]
    proposal = shift(curve, selected)
    return dict(parent=info, gates=[list(g) for g in PHASE_ZONES], taper_m=TAPER, baseline=base,
                fields=["direct_score_s", "relaxed_s", "paint_m"], trials=trials, best_phases=list(selected.values()),
                combined=scores(proposal), overlap_m=footprint.worst(proposal)[0],
                rejected="Little predicted gain relative to forecast errors. Not scheduled for a live screen.")


def density_log(course, original, engine, curve, footprint, info):
    trials = []
    for gap in (None, *INTERVALS):
        row = dict(gap_m=gap)
        trials.append(row)
        try:
            points = uniform(curve, [gap] * len(DENSITY_ZONES))
            if gap is None:
                overlap, where, _ = footprint.worst(points)
                moves = []
            else:
                points, overlap, where, moves = footprint.protect(points, FLOOR, OUTLINE)
            paint = generate.geometry_check({"path": points}, original, course)
            model = direct.forecast(points, engine)
            row.update(points=len(points), predicted_overlap_m=overlap, minimum_at_m=where,
                       changes=moves, paint_m=paint, score_s=model.score_s, nominal_s=model.nominal_s,
                       **springs.compare(points, engine))
        except (ValueError, ai_lap.McpError) as error:
            row.update(rejected=str(error))
    return dict(parent=info, zones=[list(g) for g in DENSITY_ZONES], floor_m=FLOOR, outline_m=OUTLINE, trials=trials)


def main(manifest):
    for folder, name in (("response/primary", "exit-pace"), ("primary-dev", "direct-power")):
        root = manifest.parent
        source, course, engine, points, path, info = approach.context(manifest, root / folder, name)
        args = (course, ai_lap.load_lap(source)[1], engine, blend.Curve(course, points),
                approach.Footprint(course, points, path), info)
        if name == "exit-pace":
            campaign.freeze(root / "primary-blend" / "phase-diagnostic.json", phase_log(*args))
        details = density_log(*args)
        campaign.freeze(root / "primary-blend" / f"density-{name}.json", details)
        print(f"Checked {len(details['trials'])} schedules from {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    main(parser.parse_args().manifest)
