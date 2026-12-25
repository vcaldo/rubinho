"""Alternate full and short launches for two fixed targets. Only 'next' drives, once."""
import argparse
import statistics
import sys
from pathlib import Path

from bench import ai as ai_lap
from beamng import outlap
from beamng import vehicle_config
from shared.catalog import MAX_GAP
from . import archive, bench, campaign, evidence, export, profile, samples

SOURCE = Path(samples.PRIMARY)
BEST = Path("experiments/primary-confirm/best-line.json")
ORDER = (("full", "seam"), ("short", "seam"), ("full", "best-line"), ("short", "best-line"))
SECTOR_END = profile.SECTORS[0][1]  # m on the dashboard reference


def first_sector(course, path):
    """Interpolate only the diagnostic split. The official lap clock stays frame based."""
    previous = None
    for point in path:
        found = course.locate(point["x"], point["y"])
        if found and previous:
            s, t = previous
            dt = point["t"] - t
            if s < SECTOR_END <= found[1] and 0 < dt <= MAX_GAP and found[1] - s < 20:
                return t + dt * (SECTOR_END - s) / (found[1] - s)
        previous = (found[1], point["t"]) if found else None
    return None


def history(root):
    rows = []
    for mode in ("full", "short"):
        folder = root / mode
        if (folder / "protocol.json").exists():
            rows.extend(evidence.records(folder))
    rows.sort(key=lambda r: r["id"])
    for i, row in enumerate(rows):
        if row["stage"] != "pilot" or (row["outlap"]["mode"], row["line"]) != ORDER[i % len(ORDER)]:
            raise ValueError("Unexpected pilot history")
    return rows


def report(root, rows):
    clean = {key: [] for key in ORDER}
    for row in rows:
        mode = row["outlap"]["mode"]
        group = (mode, row["line"])
        print(row["id"], *group, row["status"], "damage", row["damage"], "exits", campaign.exit_count([row]),
              "wall s", row.get("wall_s"), row.get("error", ""))
        if not evidence.eligible(row) or row["damage"] or campaign.exit_count([row]):
            continue
        folder = root / mode
        path = profile.measured(folder, row)["path"]
        sector = first_sector(archive.calibration(folder), path)
        if sector is None:
            print("Missing first sector")
            continue
        clean[group].append([*(path[0][k] for k in "vxyz"), sector, row["rolling_lap_s"], row["wall_s"]])
    for key, group in clean.items():
        print(*key, len(group), "clean starts")
    if min(map(len, clean.values())) < evidence.MIN_RUNS:
        print("Inconclusive. Next start", *ORDER[len(rows) % len(ORDER)])
        return False
    gains = []
    for line in ("seam", "best-line"):
        full, short = (clean[mode, line] for mode in ("full", "short"))
        print(line, "full median/range, short median/range, short minus full")
        for key, a, b in zip(("v_mps", "x_m", "y_m", "z_m", "first_s", "lap_s", "wall_s"),
                             zip(*full), zip(*short)):
            x, y = statistics.median(a), statistics.median(b)
            print(f"  {key} {x:.4f}/{max(a)-min(a):.4f} {y:.4f}/{max(b)-min(b):.4f} {y-x:+.4f}")
            if key == "lap_s":
                gains.append((x, y))
    a, b = (base - candidate for base, candidate in zip(*gains))
    print(f"Optimized advantage, full {a:.3f} s, short {b:.3f} s, change {b-a:+.3f} s")
    return True


def next_start(args, rows):
    root = args.work
    recording = getattr(args, "lap", None) or SOURCE
    best = getattr(args, "best_line", None) or BEST
    source = bench.digest(recording.read_bytes())
    if bench.read(best)["source_sha256"] != source:
        raise ValueError("Use the confirmed geometry for this source")
    if root.exists() and any(root.iterdir()) and not (root / "pilot.json").exists():
        raise ValueError("Use a new pilot directory")
    mode, line = ORDER[len(rows) % len(ORDER)]
    distance = args.short_start if mode == "short" else None
    spec = campaign.fixed_protocol(campaign.preflight(args, recording))
    spec.update(settings=bench.settings(distance), start_mode=mode)
    common = {k: v for k, v in spec.items() if k not in ("settings", "start_mode")}
    campaign.freeze(root / "pilot.json", dict(conditions=common, source=source, best=bench.digest(best.read_bytes()),
                                             full=bench.settings(None), short=bench.settings(args.short_start)))
    folder = root / mode
    try:
        bench.run(folder, recording, None if line == "seam" else best, "pilot", args.port,
                  smooth_seam=line == "seam", expected_protocol=spec, short_start=distance,
                  **campaign.vehicle_choice(args))
    finally:
        if (folder / "protocol.json").exists():
            measured = evidence.index(folder, archive.calibration(folder))
            export.export(folder, measured)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--port", type=int, default=ai_lap.DEFAULT_PORT)
    parser.add_argument("--lap", type=Path, help="original recording")
    parser.add_argument("--best-line", type=Path, help="confirmed optimized geometry for that recording")
    vehicle_config.vehicle_options(parser)
    outlap.option(parser)
    parser.add_argument("action", choices=("report", "next"))
    args = parser.parse_args()
    rows = history(args.work)
    if args.action == "next":
        if args.short_start is None:
            parser.error("Choose --short-start METRES for the pilot")
        if report(args.work, rows):
            return
        next_start(args, rows)
        rows = history(args.work)
    report(args.work, rows)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ai_lap.McpError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("stopped")
