"""Export an attempt-level timing table and a separate, long-form event log."""
import csv

from . import evidence

ATTEMPT_FIELDS = (
    "id", "stage", "line", "status", "standing_s", "rolling_s", "rolling_eligible",
    "standing_exits", "rolling_exits", "rolling_unresolved", "min_support_m", "min_support_at_m",
    "top_speed_kmh", "damage", "vs_original_pct", "vs_selected_control_pct", "reason",
)
EVENT_FIELDS = (
    "id", "line", "lap", "start", "kind", "at_m", "to_m", "start_s", "end_s", "samples", "wheels",
)


def count(lap, kind):
    return sum(event["kind"] == kind for event in lap.get("events", []))


def export(directory, rows):
    base = selected = None
    references = [r for r in rows if r["stage"] == "reference"]
    if references and len(evidence.times(references, references[0]["line"])) >= evidence.MIN_RUNS:
        reference = evidence.reference(rows)
        base = reference["median_s"] if reference["line"] == "base" else None
        selected = reference["median_s"]
        seam = [r for r in rows if r["stage"] == "seam-control"]
        if len(evidence.times(seam, "seam")) >= evidence.MIN_RUNS:
            selected = evidence.control(rows)["median_s"]
    with (directory / "attempts.csv").open("w", newline="", encoding="utf-8") as file, (
        directory / "events.csv"
    ).open("w", newline="", encoding="utf-8") as log:
        runs = csv.writer(file, lineterminator="\n")
        events = csv.DictWriter(log, EVENT_FIELDS, lineterminator="\n")
        runs.writerow(ATTEMPT_FIELDS)
        events.writeheader()
        for r in rows:
            standing, rolling = (r["laps"] + [{}, {}])[:2]
            t = r["rolling_lap_s"]
            gain = round(100 * (base - t) / base, 4) if base and t else None
            improvement = round(100 * (selected - t) / selected, 4) if selected is not None and t and r["line"] not in ("base", "seam") else None
            runs.writerow([r["id"], r["stage"], r["line"], r["status"],
                           next(iter(r["laps_s"]), None), t, evidence.eligible(r),
                           count(standing, "exit") if standing else None,
                           count(rolling, "exit") if rolling else None,
                           count(rolling, "unresolved") if rolling else None,
                           rolling.get("min_support_m"), rolling.get("min_support_at_m"),
                           r["top_speed_kmh"], r["damage"], gain, improvement,
                           r.get("error") or ", ".join(rolling.get("reasons", []))])
            for lap in [*r["laps"], r.get("partial", {})]:
                for event in lap.get("events", []):
                    events.writerow(dict(event, id=r["id"], line=r["line"], lap=lap["lap"],
                                          start=lap["start"], wheels=" ".join(event["wheels"])))
