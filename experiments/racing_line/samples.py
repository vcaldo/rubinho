"""Freeze a reproducible cohort from public BeamLap replays and local aliases."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
import re
from urllib.request import Request, urlopen

from bench import ai as ai_lap
from shared import telemetry
from tracks import interlagos as track
from . import bench, control, geometry

SITE = "https://beamlap.com"
BOARD = SITE + "/records?track=1156&all=1"
PRIMARY = "human_runs/human_20261219_230824_832250_lap_002.json"
RULE = ("One eligible lap per driver and distinct submitted seam geometry. Prefer manual "
        "Sunburst, then other Sunburst configurations, then earlier board rank. "
        "Local aliases supplied explicitly take precedence. Cap the external cohort at ten.")
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Microsoft Windows 10.0.26200) PowerShell/7.5.4"}


def fetch(url, media):
    with urlopen(Request(url, headers={**HEADERS, "Accept": media}), timeout=20) as reply:
        return reply.read()


def replay(replay_id, path):
    """Use only the public replay metadata and the untouched sequence of samples."""
    api = f"{SITE}/api/public/v1/laps/{replay_id}"
    detail = json.loads(fetch(api, "application/json"))["lap"]
    trace = json.loads(fetch(api + "/trace", "application/json"))
    course = detail["track"]
    if (detail["lapNo"] != replay_id or trace["lap"]["lapNo"] != replay_id
            or course["trackNo"] != 1156 or course["courseType"] != "circuit"):
        raise ValueError("The public data is not the selected GP replay")
    data = {"direction": detail["direction"], "lapTime": detail["lapTimeMs"] / 1000,
            "course": {"levelId": course["levelId"], "closed": course["courseType"] == "circuit"},
            "trace": {"hz": trace["hz"], "samples": trace["samples"]}}
    if path.exists() and bench.read(path) != data:
        raise ValueError("Public replay input changed since it was saved")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        telemetry.write_json(path, data)
    return detail


def inspect(entry, root, course):
    path = root / entry["input"]
    entry["input_sha256"] = bench.digest(path.read_bytes())
    _, lap = ai_lap.load_lap(path)
    geometry.corridor(lap, course)
    seam = control.geometry_report(lap)
    points = ai_lap.smooth_seam(ai_lap.script_from_lap(lap))
    entry.update(geometry_sha256=bench.digest(json.dumps(ai_lap.target_line(points)).encode()),
                 gate=ai_lap.script_gate(points), recorded_s=lap["info"]["time_s"],
                 samples=len(lap["path"]), seam=seam, eligible=True)
    return entry


def public_rows():
    first = fetch(BOARD, "text/html").decode("utf-8")
    page_links = dict.fromkeys(re.findall(r'href="([^"]+&amp;page=[2-9][0-9]*)"', first))
    pages = [first, *(fetch(SITE + unescape(link), "text/html").decode("utf-8")
                      for link in page_links if unescape(link).startswith("/records?track=1156&"))]
    rows = []
    seen = set()
    for row in re.findall(r"<tr\b.*?</tr>", "".join(pages), re.S):
        replay_id = re.search(r"/replay/(\d+)", row)
        driver = re.search(r'/drivers/[^"]+"[^>]*>([^<]+)', row)
        if replay_id and driver and replay_id[1] not in seen:
            seen.add(replay_id[1])
            fields = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)
            vehicle = unescape(re.sub(r"<[^>]*>", "", fields[4])).strip()
            rank = len(rows) + 1
            tier = 0 if vehicle.startswith("sunburst2") and "(M)" in vehicle else (
                1 if vehicle.startswith("sunburst2") else 2)
            rows.append((tier, rank, int(replay_id[1]), unescape(driver[1]), vehicle))
    if not rows:
        raise ValueError("The BeamLap board contains no replay links")
    return sorted(rows)


def select(path, root, local):
    if path.exists():
        raise ValueError("The selection is frozen. Use a new manifest to change the cohort")
    course = track.load_track()
    primary = inspect(dict(id="primary", source=PRIMARY, input=PRIMARY, group="primary",
                           driver="Primary recording", vehicle="sunburst2",
                           configuration="Rally Asphalt (M)", work="experiments/interlagos"), root, course)
    entries = [primary]
    chosen, seen = set(), {primary["geometry_sha256"]}

    def qualify(entry):
        try:
            inspect(entry, root, course)
            if entry["geometry_sha256"] in seen:
                raise ValueError("Duplicate seam geometry")
            chosen.add(entry["driver"].casefold())
            seen.add(entry["geometry_sha256"])
        except (OSError, KeyError, ValueError, ai_lap.McpError) as error:
            entry.update(eligible=False, reason=str(error))
        entries.append(entry)

    for alias, driver, source in local:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", alias):
            raise ValueError("Use lowercase sample IDs with letters, digits, hyphens or underscores")
        if alias in ("primary", "external", "all") or alias.startswith("replay-") or any(
                entry["id"] == alias for entry in entries):
            raise ValueError("Use a distinct local alias outside the public replay namespace")
        path_source = Path(source)
        target = Path(f"experiments/beamlap/inputs/{alias}.beamlap")
        entry = dict(id=alias, source=f"local:{alias}", input=target.as_posix(),
                     group="external", driver=driver, work=f"experiments/beamlap/{alias}")
        if driver.casefold() in chosen or len(chosen) == 10:
            entries.append(dict(entry, eligible=False, reason="Driver already selected or cohort full"))
            continue
        try:
            if path_source.suffix.lower() != ".beamlap":
                raise ValueError("A local alias needs an offline BeamLap export")
            entry["export_sha256"] = bench.digest(path_source.read_bytes())
            ai_lap.load_lap(path_source)
            raw = json.loads(path_source.read_text(encoding="utf-8-sig"))
            # Only importer fields may enter the repo. Strip surplus columns and metadata.
            data = {k: raw[k] for k in ("direction", "lapTime")}
            if raw.get("course") is not None:
                data["course"] = {k: raw["course"][k] for k in ("closed", "levelId")}
            data["trace"] = {"samples": [sample[:5] for sample in raw["trace"]["samples"]]}
            destination = root / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                if bench.read(destination) != data:
                    raise ValueError("Local alias already represents a different input")
            else:
                telemetry.write_json(destination, data)
        except (OSError, KeyError, ValueError, ai_lap.McpError) as error:
            reason = "Invalid local offline BeamLap export" if isinstance(error, (ai_lap.McpError, OSError)) else str(error)
            entries.append(dict(entry, eligible=False, reason=reason))
        else:
            qualify(entry)
    board = public_rows()

    def download(item):
        _, rank, num, driver, vehicle = item
        alias = f"replay-{num}"
        entry = dict(id=alias, source=f"{SITE}/replay/{num}", replay_id=num, board_rank=rank,
                     input=f"experiments/beamlap/inputs/{alias}.beamlap", group="external",
                     driver=driver, vehicle=vehicle, work=f"experiments/beamlap/{alias}")
        try:
            detail = replay(num, root / entry["input"])
            entry.update(driver=detail["driver"]["name"], vehicle=detail["vehicle"]["id"],
                         configuration=detail["vehicle"]["setup"], human_time_ms=detail["lapTimeMs"])
        except (OSError, KeyError, ValueError) as error:
            entry.update(eligible=False, reason=str(error))
        return entry

    # Download only the best remaining candidate per unrepresented driver in each round.
    remaining = board
    while remaining and len(chosen) < 10:
        first, rest, drivers = [], [], set()
        for row in remaining:
            driver = row[3].casefold()
            if driver in chosen:
                continue
            if driver in drivers:
                rest.append(row)
            else:
                first.append(row)
                drivers.add(driver)
        if not first:
            break
        with ThreadPoolExecutor(max_workers=5) as pool:
            fetched = list(pool.map(download, first[:10 - len(chosen)]))
        for entry in fetched:
            if "eligible" in entry:
                entries.append(entry)
            else:
                qualify(entry)
        remaining = rest + first[len(fetched):]
        remaining.sort()
    inventory = [dict(replay_id=num, driver=driver, board_rank=rank, original_car=vehicle,
                      disposition="inspected" if any(e.get("replay_id") == num for e in entries)
                      else "not sampled under the one-lap-per-driver rule")
                 for _, rank, num, driver, vehicle in sorted(board, key=lambda row: row[1])]
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(schema="rubinho.cohort/1", selected_at=bench.timestamp(), board=BOARD,
                selection_rule=RULE, board_inventory=inventory, samples=entries)
    telemetry.write_json(path, data)
    for e in entries:
        print(f"{e['id']} | {e['driver']} | {e.get('reason') or 'eligible'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("experiments/samples.json"))
    parser.add_argument("--local", nargs=3, action="append", default=[], metavar=("ALIAS", "DRIVER", "FILE"))
    parser.add_argument("--restore", action="store_true", help="restore the public inputs in a frozen manifest")
    args = parser.parse_args()
    if args.restore:
        for entry in bench.read(args.manifest)["samples"]:
            if "replay_id" in entry and entry.get("input_sha256"):
                path = Path(entry["input"])
                replay(entry["replay_id"], path)
                if bench.digest(path.read_bytes()) != entry["input_sha256"]:
                    raise ValueError(f"{entry['id']} differs from the frozen input")
    else:
        select(args.manifest, Path.cwd(), args.local)


if __name__ == "__main__":
    main()
