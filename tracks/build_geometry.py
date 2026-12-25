"""Common mesh and painted rail extraction for the pinned GheoLei archives."""
import io
import struct
from collections import defaultdict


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


def meshes(archive, name, *, base, origin, select):
    from compression import zstd

    raw = archive.read(base + f"art/shapes/{name}/{name}.cdae")
    offset = 8 + struct.unpack_from("<I", raw, 4)[0]
    fields = list(unpack(zstd.decompress(raw[offset:])))
    # Fixed layouts for the CRC-checked shapes. One detail level, 36 entries per mesh.
    start = 65 + fields[63]
    materials = start + 36 * fields[9] + 2
    for key, _, index, *_ in struct.iter_unpack("<6i", fields[11]):
        obj = fields[64 + key]
        if not select(obj):
            continue
        off = start + index * 36
        # The shape node rotates the original X,Y,Z axes to X,-Z,Y.
        xyz = [(x + origin[0], -z + origin[1], y + origin[2])
               for x, y, z in struct.iter_unpack("<3f", fields[off + 9])]
        uv = list(struct.iter_unpack("<2f", fields[off + 12]))
        indices = [i for i, in struct.iter_unpack("<I", fields[off + 30])]
        for first, count, material in struct.iter_unpack("<3I", fields[off + 27]):
            yield obj, fields[materials + 7 * (material & 65535)], xyz, uv, indices[first:first + count]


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


def border_edges(border, xyz, indices):
    """Cancel shared edges before tracing the terrain outline."""
    points = [(round(x, 2), round(y, 2)) for x, y, _ in xyz]
    for i, j in edges(indices):
        a, b = points[i], points[j]
        if a != b:
            border.symmetric_difference_update([(min(a, b), max(a, b))])


def polygons(groups):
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
