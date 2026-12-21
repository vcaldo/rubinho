"""Audit measured tyre positions. No part of this module controls the vehicle."""
import math
from collections import Counter

from dashboard.catalog import MAX_GAP, WHEELS, section_times
from dashboard.track import MARGIN

MAX_HUB_DISTANCE = 5  # m from the vehicle reference point
MAX_PROGRESS_ERROR = 15  # m, allows for the standing placement offset and frame rounding
PIT_WINDOW = 3  # cross sections on either side of the nearest pit estimate
SOFT = {"TRACKGRASS", "GRASS", "TRACKGRAVEL", "GRAVEL", "SAND", "DIRT"}
HARD = {"ASPHALT", "COBBLESTONE", "RUMBLE_STRIP"}
CONTACT_POLICY = {
    "version": "rubinho.contact/2",
    "max_shortfall_m": 0.15,  # m beyond the existing support estimate
    "max_marginal_s": 0.5,  # seconds per continuous event
    "max_missing_samples": 2,  # consecutive samples with missing wheel data
}


def pit_clearance(track, x, y, i):
    """Stay in the narrow common corridor at ambiguous split and merge sections."""
    rows = track.sections
    local = [rows[j % len(rows)] for j in range(i - PIT_WINDOW, i + PIT_WINDOW + 1)]
    if all(r[4] for r in local):
        return None
    a, b, c, d, _ = rows[i]
    width = min(math.dist(r[:2], r[2:4]) for r in local)
    left = ((x - a) * (c - a) + (y - b) * (d - b)) / math.hypot(c - a, d - b)
    return min(left, width - left)


def frame(track, p, index):
    """Return contact groups, number fully out, strongest tyre overlap and pit evidence."""
    hits, outside, overlap, pit = {}, 0, None, False
    contacts = []
    for name in WHEELS:
        w = p.get("wheels", {}).get(name, {})
        if w.get("load", 0) <= 0:
            continue
        surface = w.get("surface", "unknown")
        contacts.append(surface)
        if surface == "RUMBLE_STRIP":
            hits.setdefault("kerb", []).append(name)
        if surface in SOFT:
            hits.setdefault("soft", []).append(name)
        if index is None or any(k not in w for k in ("x", "y")) or w.get("width", 0) <= 0:
            continue
        if math.hypot(w["x"] - p["x"], w["y"] - p["y"]) >= MAX_HUB_DISTANCE:
            continue
        half = w["width"] / 2
        margin = track.clearance(w["x"], w["y"], index)
        if margin is None:
            estimate = pit_clearance(track, w["x"], w["y"], index)
            if estimate is None or surface != "ASPHALT":
                continue
            pit = True
            # At the pit branches require a whole loaded tyre clearly inside.
            support = estimate - MARGIN - half
        else:
            support = margin + half
            if support < -MARGIN:
                outside += 1
                if surface == "ASPHALT":
                    hits.setdefault("painted_runoff", []).append(name)
        if surface not in SOFT and (overlap is None or support > overlap):
            overlap = support
    if outside == len(WHEELS):
        hits["exit"] = list(WHEELS)
    elif overlap is None or overlap < 0:
        hits["unresolved"] = []
    return hits, outside, overlap, pit, contacts


def contact_state(p, index, hits, outside, overlap, contacts, policy):
    """Distinguish measurable marginal support from missing wheel samples."""
    hard = any(surface in HARD for surface in contacts) and all(
        surface in HARD or surface in SOFT for surface in contacts)
    if "exit" in hits:
        return "invalid"
    if "unresolved" not in hits:
        return "confirmed" if hard else "invalid"
    if overlap is not None:
        if hard and overlap >= -policy["max_shortfall_m"] - 1e-9:
            return "marginal"
        return "invalid"
    if index is None or outside or "soft" in hits:
        return "invalid"
    for name in WHEELS:
        wheel = p.get("wheels", {}).get(name, {})
        if "load" not in wheel:
            return "missing"
        if wheel["load"] > 0 and (
                any(k not in wheel for k in ("x", "y", "width", "surface"))
                or wheel["width"] <= 0 or wheel["surface"] == "unknown"
                or math.hypot(wheel["x"] - p["x"], wheel["y"] - p["y"]) >= MAX_HUB_DISTANCE):
            return "missing"
    return "invalid"


def qualify_events(events, states, points, policy):
    warnings = set()
    for event in events:
        if event["kind"] != "unresolved":
            continue
        first, last = event.pop("_first_frame"), event.pop("_last_frame")
        window = states[first:last + 1]
        kinds = {kind for kind, _ in window}
        supports = [value for _, value in window if value is not None]
        event["min_support_m"] = round(min(supports), 4) if supports else None
        event["missing_samples"] = sum(kind == "missing" for kind, _ in window)
        reason = None
        if kinds == {"marginal"} and event["end_s"] - event["start_s"] <= policy["max_marginal_s"] + 1e-9:
            reason = "marginal contact"
        elif (kinds == {"missing"} and len(window) <= policy["max_missing_samples"]
              and first > 0 and last + 1 < len(states)
              and states[first - 1][0] == states[last + 1][0] == "confirmed"
              and 0 < points[first]["t"] - points[first - 1]["t"] <= MAX_GAP
              and 0 < points[last + 1]["t"] - points[last]["t"] <= MAX_GAP):
            reason = "missing wheel samples"
        event["tolerated"] = reason is not None
        if reason:
            event["tolerance_reason"] = reason
            warnings.add(reason)
    return sorted(warnings)


def audit(track, lap, partial=False, *, policy=CONTACT_POLICY):
    """Count even single-frame events, preserving every lap time regardless of eligibility."""
    if not track.sections or lap["level"].lower() != "gheo_interlagos":
        raise ValueError("A calibrated Gheo Interlagos lap is required")
    if policy is not None and policy != CONTACT_POLICY:
        raise ValueError("Unsupported wheel contact policy")
    points = lap["path"]
    events, active, projected = [], {}, []
    states = []
    coverage, pit_frames, gaps = 0.0, 0, 0
    worst, where = math.inf, None
    outside_counts, surfaces = Counter(), Counter()
    for i, p in enumerate(points):
        found = track.locate(p["x"], p["y"])
        index, s = found if found else (None, None)
        hits, outside, overlap, pit, contacts = frame(track, p, index)
        if policy is not None:
            states.append((contact_state(p, index, hits, outside, overlap, contacts, policy), overlap))
        surfaces.update(contacts)
        outside_counts[outside] += 1
        pit_frames += int(pit)
        if overlap is not None and overlap < worst:
            worst, where = overlap, s
        if i:
            last = projected[-1]
            if s is not None and last["s"] is not None:
                ds = s - last["s"]
                coverage += ds - round(ds / track.length) * track.length
            if not 0 < p["t"] - last["t"] <= MAX_GAP:
                active.clear()
                gaps += 1
        projected.append(dict(t=p["t"], s=s))
        for key in list(active):
            if key not in hits:
                active.pop(key)["end_s"] = p["t"]
        for key, names in hits.items():
            if key not in active:
                active[key] = dict(kind=key, start_s=p["t"], at_m=None if s is None else round(s, 2),
                                   wheels=[], samples=0)
                if policy is not None and key == "unresolved":
                    active[key]["_first_frame"] = i
                events.append(active[key])
            event = active[key]
            if policy is not None and key == "unresolved":
                event["_last_frame"] = i
            event.update(end_s=p["t"], to_m=None if s is None else round(s, 2),
                         samples=event["samples"] + 1, wheels=sorted(set(event["wheels"]) | set(names)))
    warnings = qualify_events(events, states, points, policy) if policy is not None else []
    reasons = sorted({e["kind"] for e in events if not e.get("tolerated")} & {"unresolved", "exit"})
    if gaps:
        reasons.append("sample gap")
    approach = lap["start"] == "approach"
    if not approach and abs(coverage - track.length) > MAX_PROGRESS_ERROR:
        reasons.append("incomplete circuit")
    if partial and not approach:
        reasons.append("unfinished")
    t = lap["info"]["time_s"]
    result = dict(lap=lap["lap"], start=lap["start"], time_s=None if partial else t,
                distance_m=lap["info"]["distance_m"], valid=not partial and not reasons, reasons=reasons,
                progress_m=round(coverage, 2), samples=len(points), gaps=gaps,
                pit_frames=pit_frames, min_support_m=None if where is None else round(worst, 4),
                min_support_at_m=None if where is None else round(where, 2),
                outside_frames={str(k): v for k, v in sorted(outside_counts.items())},
                surfaces=dict(surfaces), events=events,
                splits_s=[] if partial else section_times(projected, track.length, t))
    if policy is not None:
        result.update(contact_policy=policy, warnings=warnings)
    return result
