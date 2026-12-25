"""Rebuild the numeric calibration for this particular revision of Gheo Interlagos.

Only needed to audit/recalibrate the contours. Python 3.14 includes compression.zstd.
The dashboard loads the resulting polylines with the regular JSON module.
"""
import json
import math
import sys
import zipfile
from collections import defaultdict

from .build_geometry import border_edges, chains, edges, meshes, polygons
from .interlagos import BASE, REFERENCE

FILES = {
    "art/shapes/nocol/nocol.cdae": 1951084683,
    "art/shapes/base/base.cdae": 378459725,
    "art/shapes/nocol/roadln_ALPH.dds": 854546142,
    "main/MissionGroup/Objs/DAEs/items.level.json": 351260494,
}
ORIGIN = (-67.6481857, -48.7393875, 122.322777)  # TSStatic offset (m)
GATE_INDEX = 431  # outer stripe vertex near the recorded finish
# Narrowing pit merge and split, specified as outer stripe vertex indices.
UNCERTAIN = [(162, 193), (905, 1040)]


def stripes(archive):
    graph = defaultdict(set)
    for _, material, xyz, uv, indices in meshes(archive, "nocol", base=BASE, origin=ORIGIN,
                                               select=lambda name: name == "roadline004"):
        if material == "ROADLINE":
            xy = [p[:2] for p in xyz]
            # White band in roadln_ALPH.dds, U ~0.06..0.19. Follow one continuous
            # rail, excluding the transverse edges between its two sides.
            for i, j in edges(indices):
                if max(uv[i][0], uv[j][0]) < 0.09:
                    graph[xy[i]].add(xy[j])
                    graph[xy[j]].add(xy[i])
    outer, inner, pit = sorted(chains(graph), key=len, reverse=True)[:3]
    assert [len(outer), len(inner), len(pit)] == [2736, 2527, 849]
    if outer[1][1] > outer[0][1]:
        outer = outer[:1] + outer[:0:-1]
    assert math.dist(outer[GATE_INDEX], (-488.37, -264.65)) < 0.1
    result = []
    for i, (x, y) in enumerate(outer):
        a, b = outer[i - 2], outer[(i + 2) % len(outer)]
        dx, dy = ((v - u) / math.dist(a, b) for u, v in zip(a, b))
        hits = []
        for chain in (inner, pit):
            for (u, v), (s, t) in zip(chain, chain[1:]):
                if abs(u - x) > 30 or abs(v - y) > 30:
                    continue
                start = (u - x) * dx + (v - y) * dy
                stop = (s - x) * dx + (t - y) * dy
                if start * stop > 0 or start == stop:
                    continue
                f = start / (start - stop)
                width = (v + f * (t - v) - y) * dx - (u + f * (s - u) - x) * dy
                if 4 < width < 26:
                    hits.append(width)
        valid = bool(hits) and not any(lo <= i <= hi for lo, hi in UNCERTAIN)
        width = min(hits) if hits else 13
        result.append([round(n, 2) for n in (x, y, x - dy * width, y + dx * width)] + [int(valid)])
    return result[GATE_INDEX:] + result[:GATE_INDEX]


def outlines(archive):
    groups = defaultdict(set)
    prefixes = ("1road003", "1outer", "1curb", "1kerb", "1grass", "1sand")
    for _, material, xyz, _, indices in meshes(archive, "base", base=BASE, origin=ORIGIN,
                                               select=lambda name: name.startswith(prefixes)):
        if material.startswith("RMB"):
            group = "kerb"
        elif material in ("GRASSA", "SANDA"):
            group = "grass" if material == "GRASSA" else "gravel"
        elif material.startswith("RDIL"):
            group = "paving"
        else:
            continue
        border_edges(groups[group], xyz, indices)
    return polygons(groups)


def build(path):
    with zipfile.ZipFile(path) as archive:
        if any(archive.getinfo(BASE + k).CRC != v for k, v in FILES.items()):
            raise ValueError("This mod revision needs new calibration")
        return {"files": FILES, "sections": stripes(archive), "outlines": outlines(archive)}


if __name__ == "__main__":
    REFERENCE.write_text(
        json.dumps(build(sys.argv[1]), separators=(",", ":")) + "\n", encoding="utf-8")
