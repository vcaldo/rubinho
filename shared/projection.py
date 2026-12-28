"""Project wheel and car positions onto a calibrated closed course in world XY."""
import math
from collections import defaultdict

CELL = 16  # m per spatial index cell
RANGE = 30  # m from reference beyond which projection is ambiguous
HEIGHT = 4  # m above or below the calibrated course surface
MARGIN = 0.35  # m beyond each tyre edge, conservative allowance for stripe and hub projection
END_MARGIN = 1  # m beyond a segment end before skipping the projection


class Track:
    def __init__(self, sections, outlines=None, road=None, *, level=None, layout=None,
                 heights=None, edge_search=4, stacked=False, end_margin=END_MARGIN):
        self.level, self.layout = level, layout
        self.stacked = stacked
        self.edge_search = edge_search
        self.end_margin = end_margin
        self.heights = heights or []
        self.sections = sections
        self.outlines = outlines or {}
        self.road = road or []
        self.grid = defaultdict(list)
        self.segments = []
        self.length = 0
        centers = [((a + c) / 2, (b + d) / 2) for a, b, c, d, _ in sections]
        for i, (x, y) in enumerate(centers):
            u, v = centers[(i + 1) % len(centers)]
            size = math.hypot(u - x, v - y)
            self.segments.append((x, y, (u - x) / size, (v - y) / size, size, self.length))
            self.grid[x // CELL, y // CELL].append(i)
            self.length += size
        self.cells = {}
        for cx, cy in self.grid:
            for i in range(-2, 3):
                for j in range(-2, 3):
                    self.cells.setdefault((cx + i, cy + j), []).extend(self.grid[cx, cy])

    def as_dict(self):
        return dict(sections=self.sections, road=self.road, outlines=self.outlines,
                    length=self.length, margin=MARGIN)

    def locate(self, x, y, z=None):
        """Project onto the reference, independent of start position or driven distance."""
        best, found = RANGE ** 2, None
        for i in self.cells.get((x // CELL, y // CELL), ()):
            a, b, dx, dy, size, s = self.segments[i]
            along = (x - a) * dx + (y - b) * dy
            if along < -self.end_margin or along > size + self.end_margin:
                continue
            along = max(0, min(along, size))
            dist = (x - a - along * dx) ** 2 + (y - b - along * dy) ** 2
            # At the Suzuka bridge both decks share XY coordinates.
            if self.stacked and z is not None:
                if abs(z - self.heights[i]) > HEIGHT:
                    continue
                dist += (z - self.heights[i]) ** 2
            if dist < best:
                best, found = dist, (i, (s + along) % self.length)
        return found

    def limit(self, wheel, index):
        """Classify a loaded tyre with the dashboard's uncertainty allowance."""
        width = wheel.get("width")
        if not width or width <= 0 or wheel.get("load", 0) <= 0:
            return "unknown"
        clearance = self.clearance(wheel["x"], wheel["y"], index)
        if clearance is None:
            return "unknown"
        tolerance = width / 2 + MARGIN
        return "outside" if clearance < -tolerance else "inside" if clearance > tolerance else "unknown"

    def clearance(self, x, y, index):
        """Signed XY metres to the nearer calibrated stripe, or None near uncertain edges."""
        clearance = math.inf
        # A wheel can be on a neighboring section, especially at a tight apex.
        rows = self.sections
        for edge in (0, 2):
            best, side = math.inf, None
            for j in range(index - self.edge_search, index + self.edge_search + 1):
                a, b = rows[j % len(rows)], rows[(j + 1) % len(rows)]
                dx, dy = b[edge] - a[edge], b[edge + 1] - a[edge + 1]
                wx, wy = x - a[edge], y - a[edge + 1]
                length2 = dx * dx + dy * dy
                if length2 < 0.001:
                    continue
                f = max(0, min((wx * dx + wy * dy) / length2, 1))
                distance = (wx - dx * f) ** 2 + (wy - dy * f) ** 2
                if distance < best:
                    best = distance
                    side = ((dx * wy - dy * wx) * (1 if edge == 0 else -1) / math.sqrt(length2)
                            if a[4] and b[4] and abs(j - index) < self.edge_search else None)
            if side is None:
                return None
            clearance = min(clearance, side)
        return clearance
