"""Reproduce the four GheoLei calibrations from local archives with Python 3.14."""
import argparse
import hashlib
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path

from . import gp_strecke, marina_bay, nordschleife, suzuka
from .build_geometry import chains, edges, meshes
from .build_spa import GATE_OFFSET, Rail, pair

# TSStatic positions in world metres. The transforms and shape files are pinned below.
SHAPES = {
    suzuka: ("Nocol", "SUZUKAWHTLINES1", (-67.9550018, -40.3190002, 192.266998)),
    marina_bay: ("Base", "whiteline", (-67.6850967, -50.5733986, 135)),
    gp_strecke: ("GP_DECAL", "linez", (255, 255, 255)),
    nordschleife: ("Decals24", "linez", (255, 255, 255)),
}


def markings(archive, course):
    name, paint, origin = SHAPES[course]
    graph = defaultdict(set)
    for _, material, xyz, uv, indices in meshes(archive, name, base=course.BASE, origin=origin,
                                               select=lambda _: True):
        if material != paint:
            continue
        # Follow the low-U edge of each painted band, excluding triangle diagonals.
        for i, j in edges(indices):
            if max(uv[i][0], uv[j][0]) < .5 and abs(uv[i][0] - uv[j][0]) < .02:
                a, b = [tuple(round(n, 2) for n in xyz[h]) for h in (i, j)]
                if a != b:
                    graph[a].add(b)
                    graph[b].add(a)

    def length(line):
        return sum(math.dist(a, b) for a, b in zip(line, line[1:]))

    return sorted(chains(graph), key=length, reverse=True)


def boundaries(course, p):
    """Indices refer to connected paint chains, longest first, in the exact pinned mesh."""
    if course is suzuka:
        # The two decks meet in XY only. Take the car chicane around the painted island
        # and stay on the racing side of the west paddock, hairpin and pit separators.
        return ((p[0][:1388] + p[27][::-1] + p[13][80:] + p[25] + p[0][1496:])[::-1] + p[2],
                (p[10][31:7:-1] + p[1][29:585] + p[14][24::-1] + p[1][699:] + p[17]
                 + p[3][:928] + p[6][::-1] + p[7][209:55:-1] + p[24] + p[4][259:32:-1])[::-1])
    if course is marina_bay:
        # The 2026 straight uses the long uninterrupted stripes 9 and 10.
        return (p[0][123:] + p[8][::-1] + p[15][::-1] + p[3][::-1] + p[10],
                p[1][::-1] + p[7][::-1] + p[2][::-1] + p[9][::-1] + p[4][101:]
                + p[11][:20] + p[14][:33] + p[5][::-1] + p[13][::-1] + p[12][:5][::-1])
    if course is gp_strecke:
        # Node 10 requires the tight chicane. Chain 6 separates the pit exit.
        return (p[0][::-1],
                (p[1][:20] + p[7][104::-1] + p[1][103:2249] + p[6][35:] + p[1][2271:])[::-1])
    if course is nordschleife:
        # Close the T13 loop without entering the GP circuit. Bridge the broken
        # stripe along the tourist entrance using its racing-side endpoints.
        return (p[5] + p[3] + p[25][::-1] + p[21][::-1] + p[0][::-1] + p[27][::-1]
                + p[10] + p[30] + p[11] + p[13] + p[7] + p[19] + p[29],
                p[12][228::-1] + p[8] + p[1] + p[26] + p[4][:-1] + p[16][1:-1]
                + p[2][-2::-1] + p[28][::-1] + p[9] + p[31] + p[6] + p[15][-2:73:-1]
                + p[14][110:] + p[18][:89:-1])
    raise ValueError("No painted reference for this layout")


def build(archive, course):
    files = {}
    for name, digest in course.SIGNATURES.items():
        with archive.open(name) as member:
            if hashlib.file_digest(member, "sha1").hexdigest() != digest:
                raise ValueError(f"Unrecognized calibration input: {name}")
        if name.startswith(course.BASE):
            files[name[len(course.BASE):]] = archive.getinfo(name).CRC
    gate = course.GP_GATE
    origin = [gate[k] for k in "xyz"]

    def align(path):
        i = min(range(len(path)), key=lambda j: math.dist(path[j], origin))
        x, y, _ = path[i]
        side = (y - gate["y"]) * gate["dir"]["x"] - (x - gate["x"]) * gate["dir"]["y"]
        return side, Rail(path[i:] + path[:i])

    right, left = sorted(map(align, boundaries(course, markings(archive, course))))
    if not right[0] < 0 < left[0]:
        raise ValueError("Timing node outside markings")
    rows = list(pair(right[1], left[1]))
    rows = rows[-GATE_OFFSET:] + rows[:-GATE_OFFSET]
    sections = [[round(n, 2) for n in (*a[:2], *b[:2])] + [1] for a, b in rows]
    heights = [round((a[2] + b[2]) / 2, 2) for a, b in rows]
    return dict(files=files, sections=sections, heights=heights, outlines={})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="directory with the original ZIPs")
    parser.add_argument("--check", action="store_true", help="compare without writing")
    args = parser.parse_args()
    for profile in SHAPES:
        with zipfile.ZipFile(args.folder.expanduser() / profile.ARCHIVE) as source:
            data = build(source, profile)
        raw = json.dumps(data, separators=(",", ":")) + "\n"
        if args.check:
            if raw != profile.REFERENCE.read_text(encoding="utf-8"):
                raise ValueError(f"Calibration mismatch: {profile.REFERENCE.name}")
        else:
            profile.REFERENCE.write_text(raw, encoding="utf-8", newline="\n")
        print(profile.REFERENCE.name, len(data["sections"]))
