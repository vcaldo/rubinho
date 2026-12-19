"""Rebuild the numeric calibration for this particular revision of Gheo Interlagos.

Only needed to audit/recalibrate the contours. Python 3.14 includes compression.zstd.
The dashboard loads the resulting polylines with the regular JSON module.
"""
import io
import json
import math
import struct
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

BASE = "levels/Gheo_Interlagos/"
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


def unpack(data):
    """MessagePack scalar, array and blob types used in these two shape bodies."""
    stream = io.BytesIO(data)

    def number(n):
        return int.from_bytes(stream.read(n), "big")

    def read():
        tag = number(1)
        if tag < 128:
            return tag
        if tag >= 224:
            return tag - 256
        if 160 <= tag <= 191:
            return stream.read(tag - 160).decode()
        if 144 <= tag <= 159:
            return [read() for _ in range(tag - 144)]
        if 196 <= tag <= 198:
            return stream.read(number(1 << (tag - 196)))
        if 217 <= tag <= 219:
            return stream.read(number(1 << (tag - 217))).decode()
        if 202 <= tag <= 211:
            fmt = ">" + "fdBHIQbhiq"[tag - 202]
            return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))[0]
        raise ValueError(f"Unknown field at {stream.tell()}")

    while stream.tell() < len(data):
        yield read()


def meshes(archive, name):
    from compression import zstd

    raw = archive.read(BASE + f"art/shapes/{name}/{name}.cdae")
    offset = 8 + struct.unpack_from("<I", raw, 4)[0]
    fields = list(unpack(zstd.decompress(raw[offset:])))
    # Fixed layouts for the CRC-checked shapes. One detail level, 36 entries per mesh.
    start = 65 + fields[63]
    materials = start + 36 * fields[9] + 2
    for key, _, index, *_ in struct.iter_unpack("<6i", fields[11]):
        obj = fields[64 + key]
        if obj != "roadline004" and not obj.startswith(("1road003", "1outer", "1curb", "1kerb", "1grass", "1sand")):
            continue
        off = start + index * 36
        # The shape node rotates the original X,Y,Z axes to X,-Z,Y.
        xy = [(x + ORIGIN[0], -z + ORIGIN[1]) for x, _, z in struct.iter_unpack("<3f", fields[off + 9])]
        uv = list(struct.iter_unpack("<2f", fields[off + 12]))
        indices = [i for i, in struct.iter_unpack("<I", fields[off + 30])]
        for first, count, material in struct.iter_unpack("<3I", fields[off + 27]):
            yield obj, fields[materials + 7 * (material & 65535)], xy, uv, indices[first:first + count]


def edges(indices):
    for a, b, c in zip(indices[::3], indices[1::3], indices[2::3]):
        yield a, b
        yield b, c
        yield c, a


def chains(graph):
    seen = set()
    for p in sorted(graph, key=lambda x: len(graph[x])):
        if p in seen:
            continue
        chain = []
        while p is not None:
            seen.add(p)
            chain.append(p)
            p = next((q for q in sorted(graph[p]) if q not in seen), None)
        yield chain


def stripes(archive):
    graph = defaultdict(set)
    for obj, material, xy, uv, indices in meshes(archive, "nocol"):
        if obj == "roadline004" and material == "ROADLINE":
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
    for obj, material, xy, _, indices in meshes(archive, "base"):
        if material.startswith("RMB"):
            group = "kerb"
        elif material in ("GRASSA", "SANDA"):
            group = "grass" if material == "GRASSA" else "gravel"
        elif material.startswith("RDIL"):
            group = "paving"
        else:
            continue
        border = groups[group]
        points = [(round(x, 2), round(y, 2)) for x, y in xy]
        for i, j in edges(indices):
            a, b = points[i], points[j]
            if a != b:
                border.symmetric_difference_update([(min(a, b), max(a, b))])
    out = defaultdict(list)
    for group, border in groups.items():
        graph = defaultdict(set)
        for a, b in border:
            graph[a].add(b)
            graph[b].add(a)
        for start in sorted(graph):
            while graph[start]:
                p = start
                loop = [p]
                while graph[p]:
                    q = min(graph[p])
                    graph[p].remove(q)
                    graph[q].remove(p)
                    p = q
                    loop.append(p)
                    if p == start:
                        break
                if len(loop) >= 4 and p == start:
                    out[group].append(loop)
    return out


def build(path):
    with zipfile.ZipFile(path) as archive:
        if any(archive.getinfo(BASE + k).CRC != v for k, v in FILES.items()):
            raise ValueError("This mod revision needs new calibration")
        return {"files": FILES, "sections": stripes(archive), "outlines": outlines(archive)}


if __name__ == "__main__":
    Path(__file__).with_name("interlagos.json").write_text(
        json.dumps(build(sys.argv[1]), separators=(",", ":")) + "\n", encoding="utf-8")
