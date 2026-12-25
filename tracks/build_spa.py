"""Rebuild Spa GP from the local GheoLei V11122026 archive with Python 3.14."""
import json
import math
import sys
import zipfile
from bisect import bisect_right
from collections import defaultdict
from itertools import accumulate

from .build_geometry import border_edges, chains, edges, meshes, polygons
from .spa import BASE, GP_GATE, REFERENCE

ORIGIN = (-67.649231, -48.7391891, 122.314384)  # m, TSStatic offset of the decals and road
FILES = {
    "art/shapes/Base/Base.cdae": 2401060567,
    "art/shapes/Colmesh/Colmesh.cdae": 2804534188,
    "art/shapes/Decals/Decals.cdae": 631725304,
    "art/shapes/Decals/lines_ALPH.dds": 3402248248,
    "main/MissionGroup/Objs/DAEs/items.level.json": 417946064,
    "main/MissionGroup/Objs/NAV/items.level.json": 1098705582,
    "main/MissionGroup/LAYOUTS/items.level.json": 3953992811,
    "forest/eca_aspen_bush_a.forest4.json": 941164526,
}
SPACING = 1.5  # m between neighboring cross sections
GATE_OFFSET = 10  # sections before the timing node, keeping the seam away from the gate
MATERIALS = {"grassz": "grass", "sandz": "gravel", "curbsz": "kerb", "curbs_b": "kerb",
             "asphalt.dark": "paving", "asphaltzz": "paving", "asphalt.newz": "paving",
             "asphzzB": "paving"}


def stripes(archive):
    # The two white bands in lines_ALPH run along U. Omit transverse edges.
    graph = defaultdict(set)
    for _, material, xyz, uv, indices in meshes(archive, "Decals", base=BASE, origin=ORIGIN,
                                               select=lambda obj: obj.startswith("lines")):
        if material != "lines":
            continue
        coords = [tuple(round(n, 3) for n in p) for p in xyz]
        for i, j in edges(indices):
            if -1.88 < uv[i][1] < -1.83 and abs(uv[i][1] - uv[j][1]) < .001:
                a, b = coords[i], coords[j]
                if a != b:
                    graph[a].add(b)
                    graph[b].add(a)

    def length(line):
        return sum(math.dist(a, b) for a, b in zip(line, line[1:]))

    lines = sorted(chains(graph), key=length, reverse=True)
    # Pin the GP branches by their endpoints. The other rails include the kart
    # track, the bike shortcut at Speakers and the two independent pit roads.
    def rail(start, end):
        for line in lines:
            if math.dist(line[0][:2], start) < .04 and math.dist(line[-1][:2], end) < .04:
                return line
        raise ValueError("Missing GP stripe")

    outer = rail((-73.43, -796.16), (275.19, -952.02))
    hairpin = next(line for line in lines if line != outer and line[0][:2] == outer[0][:2]
                   and line[-1][:2] == outer[-1][:2])
    inner = rail((14.22, -504.69), (-66.22, -789.54))
    straight = rail((7.44, -508.94), (239.90, -997.23))
    split = rail((20.79, -511.39), (185.13, -981.06))
    descent = rail((-66.22, -789.54), (250.67, -961.84))
    # Bridge the two openings on the racing side of the pit lane. The merge
    # follows the separator to its tip, then tapers into the downhill stripe.
    left = outer + hairpin[-2:0:-1]
    right = inner[::-1] + straight + split[354:] + descent[161:0:-1]
    return Rail(right), Rail(left)


class Rail:
    def __init__(self, path):
        self.points = path + path[:1]
        self.stations = list(accumulate((math.dist(a[:2], b[:2]) for a, b in
                                         zip(self.points, self.points[1:])), initial=0))
        self.length = self.stations[-1]

    def at(self, s):
        s %= self.length
        i = bisect_right(self.stations, s) - 1
        t = (s - self.stations[i]) / (self.stations[i + 1] - self.stations[i])
        return tuple(a + t * (b - a) for a, b in zip(self.points[i], self.points[i + 1]))


def pair(right, left):
    # At equal total progress, minimize the width of the transverse section.
    total = left.length + right.length
    count = round(total / (2 * SPACING))
    step = total / count
    r = 0
    for i in range(count):
        s = i * step
        lo, hi = (r + 0.1 * step, r + 0.9 * step) if i else (-2, 2)

        def width(t):
            return math.dist(right.at(t)[:2], left.at(s - t)[:2])

        for _ in range(19):
            u, v = (lo * 2 + hi) / 3, (lo + hi * 2) / 3
            if width(u) < width(v):
                hi = v
            else:
                lo = u
        r = (lo + hi) / 2
        yield right.at(r), left.at(s - r)


def outlines(archive):
    groups = defaultdict(set)
    for _, material, xyz, _, indices in meshes(archive, "Base", base=BASE, origin=ORIGIN,
                                               select=lambda s: s.startswith(("grass", "sand", "curbs", "asph"))):
        if material not in MATERIALS:
            continue
        border_edges(groups[MATERIALS[material]], xyz, indices)
    return polygons(groups)


def build(path):
    with zipfile.ZipFile(path) as archive:
        if any(archive.getinfo(BASE + k).CRC != v for k, v in FILES.items()):
            raise ValueError("This mod revision needs new calibration")
        rows = list(pair(*stripes(archive)))
        centers = [tuple((x + y) / 2 for x, y in zip(a, b)) for a, b in rows]
        gate = (GP_GATE["x"], GP_GATE["y"])
        start = min(range(len(rows)), key=lambda i: math.dist(centers[i][:2], gate)) - GATE_OFFSET
        sections = [[round(n, 2) for n in (*a[:2], *b[:2])] + [1] for a, b in rows]
        heights = [round(p[2], 2) for p in centers]
        return dict(files=FILES, sections=sections[start:] + sections[:start],
                    heights=heights[start:] + heights[:start], outlines=outlines(archive))


if __name__ == "__main__":
    REFERENCE.write_text(json.dumps(build(sys.argv[1]), separators=(",", ":")) + "\n",
                         encoding="utf-8", newline="\n")
