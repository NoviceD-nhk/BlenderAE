# SPDX-License-Identifier: GPL-3.0-or-later
"""Read vmsk/vsms records and recreate source-sized editable pen paths."""

import math
import struct
from dataclasses import dataclass, field


@dataclass
class Contour:
    closed: bool
    operation: int
    knots: list = field(default_factory=list)


@dataclass
class Vector:
    flags: int
    shapes: list = field(default_factory=list)
    initial: bool = False


def decode(data):
    if len(data) < 8 or len(data) % 26 not in (8, 9, 10, 11):
        return None
    version, flags = struct.unpack_from(">II", data)
    if version != 3:
        return None
    result = Vector(flags)
    needed = 0
    for pos in range(8, len(data) - 25, 26):
        tag = struct.unpack_from(">H", data, pos)[0]
        if needed:
            if tag not in (1, 2, 4, 5):
                return None
            coords = struct.unpack_from(">6i", data, pos + 2)
            result.shapes[-1].knots.append((tag in (1, 4), tuple(c / (1 << 24) for c in coords)))
            needed -= 1
        elif tag in (0, 3):
            needed, op = struct.unpack_from(">Hh", data, pos + 2)
            result.shapes.append(Contour(tag == 0, op))
        elif tag == 8:
            result.initial = bool(struct.unpack_from(">H", data, pos + 2)[0])
    if needed:
        return
    result.shapes = [s for s in result.shapes if len(s.knots) >= (3 if s.closed else 2)]
    return result if result.shapes else None


def coordinates(shape, rect, width, height, unit):
    top, left, bottom, right = rect
    points, outgoing, incoming, ratios = [], [], [], []
    for linked, (ay, ax, y, x, by, bx) in shape.knots:
        points.append(
            ((x * width - (left + right) * 0.5) * unit, ((top + bottom) * 0.5 - y * height) * unit)
        )
        a = ((ax - x) * width * unit, (y - ay) * height * unit)
        b = ((bx - x) * width * unit, (y - by) * height * unit)
        u, v = math.hypot(*a), math.hypot(*b)
        # Linked collinear handles can have different lengths. Keep the ratio
        # through editing. Corner knots need two independently keyable arms.
        locked = (
            linked
            and min(u, v) > 1.0e-6
            and abs(a[0] * b[1] - a[1] * b[0]) < 1.0e-4 * u * v
            and sum(i * j for i, j in zip(a, b)) < 0
        )
        incoming.append(None if locked or max(u, v) < 1.0e-6 else a)
        ratios.append(u / v if locked else 1.0)
        outgoing.append(b)
    return points, outgoing, incoming, ratios


def apply(row, item, width, height, unit):
    from . import paths

    mask = item.vector
    rect = (0, 0, height, width) if item.children else item.rect
    node = None
    first = True
    for shape in mask.shapes:
        pts, arms, enter, ratios = coordinates(shape, rect, width, height, unit)
        node = paths.append(row, pts, arms, shape.closed, incoming_arms=enter, ratios=ratios, defer=True)
        i = paths.selected(node)
        if not shape.closed:
            continue
        # Our first subtraction/intersection starts with full coverage.
        # De Morgan's laws let us invert the final shape without changing
        # how the imported individual contours can be edited.
        mode = {0: 7, 1: 2, 2: 3, 3: 4, -1: 7}.get(shape.operation, 2)
        invert = False
        if first:
            invert = mode == 3
            mode = 2
        if mask.flags & 1:
            if first:
                invert = not invert
            elif mode == 2:
                mode = 3
            elif mode == 3:
                mode = 2
            elif mode == 4:
                mode = 2
                invert = True
        if first and item.vector_density < 1:
            mode = 3
            invert = not invert
            paths.socket(node, i, "不透明度").default_value = item.vector_density * 100
        if mask.flags & 4:
            mode = 1
        paths.socket(node, i, "模式").default_value = mode
        paths.socket(node, i, "反转").default_value = float(invert)
        paths.socket(node, i, "羽化").default_value = item.vector_feather * unit
        first = False
    if node:
        paths.rebuild(row.obj, node)
        node[paths.ACTIVE] = 1
        row.expanded = ""
