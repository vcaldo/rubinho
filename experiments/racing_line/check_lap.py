"""Audit one rolling telemetry file or the final rolling lap of an AI summary offline."""
import argparse
import sys
from pathlib import Path

from bench import ai as ai_lap
from shared import catalog
from tracks import interlagos as track
from . import bench, export, geometry, limits


def check(path):
    course = track.load_track()
    if not course.sections:
        raise ValueError("Install the calibrated Gheo Interlagos mod for a wheel audit")
    data = bench.read(path)
    if "telemetry" in data and "rolling_lap_s" in data:
        if not data["telemetry"]:
            raise ValueError("Missing AI telemetry")
        path = path.parent / data["telemetry"][-1]
    lap = catalog.read_lap(path)
    if lap["clock"] != "simulation" or lap["start"] != "rolling":
        raise ValueError("Choose a rolling simulation lap with wheel telemetry")
    if "rolling_lap_s" in data and (lap["source"] != "ai" or lap["run_id"] != path.parent.name
                                    or abs(lap["info"]["time_s"] - data["rolling_lap_s"]) > .000501):
        raise ValueError("AI summary and telemetry differ")
    audit = limits.audit(course, lap)
    print(f"Wheel contact policy: {audit['contact_policy']['version']}")
    print(f"{path.name}  {audit['time_s']:.3f} s  entry {lap['path'][0]['v']:.2f} m/s  "
          f"progress {audit['progress_m']:.1f} m  gaps {audit['gaps']}  exits {export.count(audit, 'exit')}")
    print("Wheel audit passed" if audit["valid"] else "Wheel audit failed: " + ", ".join(audit["reasons"]))
    if audit["warnings"]:
        print("Contact warnings: " + ", ".join(audit["warnings"]))
    if lap["source"] == "human":
        geometry.check_lap(lap, course)
        points = ai_lap.script_from_lap(lap)
        print(f"Human input geometry accepted, {len(points)} AI points")
        try:
            ai_lap.smooth_seam(points)
        except ai_lap.McpError as error:
            print(f"Optional seam correction unavailable: {error}")
    return audit["valid"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    try:
        sys.exit(0 if check(parser.parse_args().file) else 1)
    except (OSError, ValueError, KeyError, ai_lap.McpError) as error:
        sys.exit(f"error: {error}")
