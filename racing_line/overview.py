"""Make a local results page with links into the measured driving guide."""
import argparse
import csv
import json
from html import escape
from pathlib import Path
from string import Template

from . import bench, confirmation, evidence, explore

TEMPLATE = Path(__file__).with_suffix(".html")
PALETTE = ("#4b7879", "#48988b", "#47ba9c", "#50deb0", "#86ffd1")  # increasing time saved
STUDIES = {"v1": "Geometry", "v2": "Controller response", "primary-dev": "Spacing",
           "primary-preview": "Approach", "primary-blend": "Combinations",
           "primary-polish": "Local refinements", confirmation.NAME: "Confirmation",
           explore.NAME: "Adaptive geometry"}


def records(file):
    with file.open(encoding="utf-8", newline="") as src:
        return list(csv.DictReader(src))


def clock(seconds):
    minutes, ms = divmod(round(seconds * 1000), 60000)
    return f"{minutes}:{ms / 1000:06.3f}"


def diagram(guide, sectors, folder):
    """Use the same measured stations and group boundaries as the local driving page."""
    def trace(points):
        return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)

    xy = [(p[0] / guide["scale"], -p[1] / guide["scale"]) for p in guide["samples"]]
    xs, ys = zip(*xy)
    view = f"{min(xs)-58} {min(ys)-58} {max(xs)-min(xs)+116} {max(ys)-min(ys)+116}"
    route = trace(xy + xy[:1])
    paths = [f'<svg viewBox="{view}" aria-label="Corner links on the measured rolling lap">',
             f'<polyline class="route" points="{route}"/>']
    labels, rows = [], []
    peak = max(.001, max(abs(row["saved_s"]) for row in sectors))
    for section, measured in zip(sectors, guide["turns"], strict=True):
        name, number = escape(section["name"]), escape(str(section["turn"]))
        start, end = measured["start"], measured["end"]
        if (str(measured["number"]) != number or (start, end) != (section["start_m"], section["end_m"])):
            raise ValueError("Measured corner groups and timing report differ")
        gain = section["saved_s"]
        width = 100 * abs(gain) / peak
        color = PALETTE[round(width * (len(PALETTE) - 1) / 100)] if gain >= 0 else "#ffb37d"
        css = "gain" if gain >= 0 else "loss"
        href = f'{folder}/drive.html#T{number.split("–")[0]}'
        caption = f'T{number} · {name} · {gain:+.3f} s saved'
        points = trace((xy + xy[:1])[start:end + 1])
        x, y = xy[(start + end) // 2]
        paths.append(f'<a href="{href}" tabindex="-1"><title>{caption}</title>'
                     f'<polyline class="slice" stroke="{color}" points="{points}"/></a>')
        radius = 37 if len(number) > 2 else 29
        labels.append(f'<a href="{href}" aria-label="{caption}"><title>{caption}</title>'
                      f'<circle cx="{x}" cy="{y}" r="{radius}" stroke="{color}"/>'
                      f'<text x="{x}" y="{y+10}" style="font-size:{23 if radius == 37 else 29}px">{number}</text></a>')
        rows.append(
            f'<tr><td><a href="{href}"><span class="num">T{number}</span>{name}</a></td>'
            f'<td class="times">{section["base_time_s"]:.3f}</td><td class="times">{section["candidate_time_s"]:.3f}</td>'
            f'<td>{section["base_minimum_kmh"]:.1f} → {section["candidate_minimum_kmh"]:.1f}</td>'
            f'<td class="bar"><span style="width:{width:.2f}%;background:{color}"></span></td>'
            f'<td class="{css}">{gain:+.3f}</td></tr>')
    return "".join(paths + labels + ["</svg>"]), "".join(rows)


def wheels(root, study):
    folder = Path(study["attempts_csv"]).parent
    if not explore.allowed_folder(root, folder):
        raise ValueError("Unknown primary study")
    file = root / folder / "tyres.csv"
    rows = [r for r in records(file) if r["line"] == study["line"]]
    if (len(rows) != int(study["candidate_eligible"]) or not rows
            or any(r["start_id"] not in study["ids"].split() for r in rows)):
        raise ValueError("Missing validation tyre evidence")
    whole = min(int(r["minimum_whole"]) for r in rows)
    frames = sum(int(r["soft_frames"]) for r in rows)
    exposure = [float(r["soft_s"]) for r in rows]
    return folder.as_posix(), whole, frames, exposure


def comparison(root, studies, chosen):
    other, rows = [], []
    for study in studies:
        if study["confirmed"] != "True":
            continue
        name = escape(STUDIES.get(study["study"], study["study"].removeprefix("primary-").replace("-", " ").title()))
        line = escape(study["line"])
        folder, whole, frames, exposure = wheels(root, study)
        if study == chosen:
            actual = (f'<article><strong>{line} · measured tyre support</strong>'
                      f'<p>The candidate kept at least {whole} whole loaded tyres inside at every recorded frame. '
                      f'Soft-ground contact lasted {min(exposure):.3f}–{max(exposure):.3f} s per rolling lap. '
                      'The common eligibility check uses tyre overlap and a stricter pit rule.</p>'
                      f'<a href="{folder}/drive.html">Inspect the contact frames →</a></article>')
        elif study["line"] != chosen["line"] and whole >= 2 and frames == 0:
            other.append((float(study["candidate_s"]), folder, line))
        mark = ' class="marked"' if study == chosen else ""
        rows.append(f'<tr{mark}><td>{name}</td><td class="left">{line}</td>'
                    f'<td>{study["base_eligible"]} / {study["candidate_eligible"]}</td>'
                    f'<td>{float(study["base_s"]):.3f}</td><td>{float(study["candidate_s"]):.3f}</td>'
                    f'<td>{float(study["seconds_saved"]):+.3f}</td><td>{float(study["gain_pct"]):.3f}%</td></tr>')
    if not other:
        return "".join(rows), actual, None
    t, alternative, line = min(other)
    secondary = (f'<article><strong>{line} · no measured soft contact</strong>'
                 f'<p>Fastest other validated candidate with at least two whole tyres inside and no observed '
                 f'grass, gravel, sand or dirt contact on any of its eligible rolling laps. Its own median was '
                 f'{clock(t)} in a separate series.</p><a href="{alternative}/drive.html">View this line →</a>'
                 f' &nbsp; <a href="{alternative}/best-line.json" download>Geometry ↓</a></article>')
    return "".join(rows), actual + secondary, alternative


def external(root, samples):
    refs = {r["sample"]: r for r in records(root / "reference-limits.csv")}
    selected = [s for s in samples if s["group"] == "external" and s["outcome"] != "excluded"]
    excluded = [s for s in samples if s["group"] == "external" and s["outcome"] == "excluded"]
    total = sum(int(refs[s["id"]]["starts"]) for s in selected)
    eligible = sum(int(refs[s["id"]]["eligible"]) for s in selected)
    rows = []
    for sample in selected:
        r = refs[sample["id"]]
        ident = escape(sample["id"].removeprefix("replay-"))
        label = " ".join((sample["vehicle"], sample["configuration"])).strip()
        gain = sample["gain_pct"]
        outcome = f"{float(gain):+.3f}%" if gain else escape(sample["outcome"])
        depth = f"{float(r['deepest_m']):.3f}" if r["deepest_m"] else "—"
        rows.append(f'<tr><td>{ident}</td><td class="left">{escape(sample["driver"])}</td>'
                    f'<td class="left">{escape(label)}</td><td>{r["eligible"]} / {r["starts"]}</td>'
                    f'<td>{r["with_exit"]}</td><td>{depth}</td><td>{r["failures"]}</td><td>{outcome}</td></tr>')
    remark = (f'{eligible} of {total} rolling references qualified across {len(selected)} drivers. '
              'Each driver needs three eligible starts before candidate testing. ')
    if selected and all(r["outcome"] == "inconclusive" for r in selected):
        remark += 'There is no external gain estimate or external median. '
    remark += f'{len(excluded)} other recordings were excluded before driving.'
    return "".join(rows), remark


def render(root):
    samples = records(root / "validated.csv")
    primary = next(row for row in samples if row["group"] == "primary")
    studies = records(root / "primary-studies.csv")
    chosen = next(r for r in studies if (r["study"], r["stage"]) == (primary["study"], primary["series"]))
    folder = Path(chosen["attempts_csv"]).parent
    if not explore.allowed_folder(root, folder):
        raise ValueError("Unexpected primary folder")
    work = root / folder
    suffix = chosen["stage"].removeprefix("validation-")
    result = evidence.validation(evidence.records(work), primary["candidate"], chosen["stage"])
    timing = bench.read(work / f"sectors-{suffix}.json")
    page = (work / "drive.html").read_text(encoding="utf-8")
    guide = json.loads(page.split('<script id="data" type="application/json">')[1].split('</script>')[0])
    if (not result["confirmed"] or timing["validation"] != result or guide["comparison"] != result
            or primary["geometry_sha256"] != bench.digest((work / "best-line.json").read_bytes())
            or chosen["line"] != result["line"] or chosen["ids"].split() != result["ids"]
            or any(float(row[key]) != result[key] for row in (chosen, primary)
                   for key in ("base_s", "candidate_s", "gain_pct"))):
        raise ValueError("Rebuild the index and measured guides before rendering")
    name = folder.as_posix()
    drawing, sections = diagram(guide, timing["sector_medians"], name)
    trials, contacts, alternative = comparison(root, studies, chosen)
    drivers, summary = external(root, samples)
    saved, percent = result["base_s"] - result["candidate_s"], result["gain_pct"]
    target = result["threshold_s"]
    gap = result["candidate_s"] - target
    status = "met" if result["met"] else "missed"
    movement = "below" if gap <= 0 else "above"
    goal = (f'<strong>{evidence.TARGET_LABEL} target {status}.</strong> The cutoff was {target:.6f} s. '
            f'The candidate was {abs(gap):.3f} s {movement} the cutoff. '
            f'{len(result["base_clean_s"])} eligible seam laps and {len(result["candidate_clean_s"])} '
            'eligible candidate laps entered these medians.')
    final = primary["study"] == confirmation.NAME
    procedure = ('The fixed winner returned for new starts after selection. Only that confirmation sets the headline. '
                 if final else 'The highlighted row has the lowest candidate median so far. ')
    title = "Independent confirmation" if final else "Candidate selection"
    if (any(r["study"] == confirmation.NAME for r in studies)
            and studies[-1]["study"] != confirmation.NAME):
        title = "Primary validation"
        procedure = ('The first six comparisons selected a line for independent confirmation. The highlighted row '
                     'has the lowest candidate median across that confirmation and the subsequent validation series. ')
    procedure += 'Each series alternated fresh starts, seam first. The comparison excludes all initial references and screens.'
    clocks = 'Eligible clocks in seconds · Seam ' + ' / '.join(f"{n:.3f}" for n in result["base_clean_s"])
    clocks += ' · Candidate ' + ' / '.join(f"{n:.3f}" for n in result["candidate_clean_s"])
    html = Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        series=title, folder=name, suffix=suffix,
        line=escape(result["line"]), base=clock(result["base_s"]), candidate=clock(result["candidate_s"]),
        saved=f"{saved:.3f}", sign="gain" if percent > 0 else "loss", gain=f"{percent:.3f}", goal=goal,
        map=drawing, sections=sections, studies=trials, contacts=contacts, drivers=drivers, external=summary,
        procedure=procedure, clocks=clocks)
    return html, alternative


def build(root):
    html, _ = render(root)
    page = root / "overview.html"
    page.write_text(html, encoding="utf-8", newline="\n")
    print(f"Driving guide and experiment summary in {page}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("experiments"))
    build(parser.parse_args().root)
