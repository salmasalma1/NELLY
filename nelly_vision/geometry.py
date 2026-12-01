"""Box helpers. A box is (x1, y1, x2, y2) in pixels unless the name says _norm."""
from __future__ import annotations

Box = tuple[float, float, float, float]


def area(b: Box) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def intersection(a: Box, b: Box) -> float:
    return area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def iou(a: Box, b: Box) -> float:
    i = intersection(a, b)
    return i / (area(a) + area(b) - i + 1e-9)


def containment(inner: Box, outer: Box) -> float:
    """Share of `inner` that lies inside `outer`."""
    return intersection(inner, outer) / (area(inner) + 1e-9)


def union(boxes: list[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def clip(b: Box, w: float, h: float) -> Box:
    return (min(max(b[0], 0.0), w), min(max(b[1], 0.0), h),
            min(max(b[2], 0.0), w), min(max(b[3], 0.0), h))


def pad(b: Box, frac: float, w: float, h: float) -> Box:
    dx, dy = (b[2] - b[0]) * frac, (b[3] - b[1]) * frac
    return clip((b[0] - dx, b[1] - dy, b[2] + dx, b[3] + dy), w, h)


def offset(b: Box, dx: float, dy: float) -> Box:
    return (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)


def to_norm(b: Box, w: int, h: int) -> tuple[float, float, float, float]:
    """Pixel box -> 0-1 box, clipped, at least one pixel wide / high (valid for UIElement)."""
    x1, y1, x2, y2 = clip(b, w, h)
    x2, y2 = max(x2, min(x1 + 1, w)), max(y2, min(y1 + 1, h))
    x1, y1 = min(x1, x2 - 1), min(y1, y2 - 1)
    return (round(x1 / w, 5), round(y1 / h, 5), round(x2 / w, 5), round(y2 / h, 5))


def center(b: Box) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def reading_order(boxes: list[Box], row_tol: float = 0.5) -> list[int]:
    """Indices sorted top-to-bottom, then left-to-right. Boxes whose centres are within
    row_tol x (median box height) vertically count as one row."""
    if not boxes:
        return []
    heights = sorted(b[3] - b[1] for b in boxes)
    tol = max(1.0, heights[len(heights) // 2] * row_tol)
    order = sorted(range(len(boxes)), key=lambda i: center(boxes[i])[1])
    rows: list[list[int]] = []
    for i in order:
        cy = center(boxes[i])[1]
        if rows and abs(cy - center(boxes[rows[-1][0]])[1]) <= tol:
            rows[-1].append(i)
        else:
            rows.append([i])
    return [i for row in rows for i in sorted(row, key=lambda j: boxes[j][0])]
