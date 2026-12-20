# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample the same signed paths and mask operations as the material for layer analysis."""

import numpy as np

from . import deform, fx_mix, materials, paths


def path_points(node, i, read):
    corners = []
    for j in range(paths.count(node, i)):

        def point(name):
            s = paths.socket(node, i, name + " " + str(j + 1))
            return (read(s, 0), read(s, 1)) if s else (0, 0)

        label, factor = paths.incoming(node, i, j)
        corners.append((point("蒙版点"), point("手柄"), tuple(-v * factor for v in point(label))))
    points = []
    for (a, ha, _), (b, _, hb) in zip(corners, corners[1:] + corners[:1]):
        points.append(a)
        if not any(ha + hb):
            continue
        for step in range(1, deform.CURVE_STEPS):
            u, v, w = deform.bezier_weights(step)
            points.append(tuple(a[k] + u * (b[k] - a[k]) + v * ha[k] + w * hb[k] for k in (0, 1)))
    return tuple(points)


def capture(obj, read, only=None):
    """Evaluate all layer masks, or the closed paths assigned to one effect."""
    node = materials.tree_for(obj).nodes.get("BA.Mask")
    if not node:
        return ()
    used = {i for n in materials.effects(obj) for i in fx_mix.refs(n)}
    layers = []
    for i in paths.indices(node):
        if (i in used if only is None else i not in only) or not paths.is_closed(node, i):
            continue

        def attr(name, default=0):
            s = paths.socket(node, i, name)
            return read(s) if s else default

        mode = round(attr("模式", 2))
        if mode <= 1:
            continue
        outline = path_points(node, i, read)
        if len(outline) >= 3:
            layers.append(
                (outline, mode, attr("不透明度", 100) * 0.01, attr("反转"), attr("羽化"), attr("扩张"))
            )
    return (tuple(deform.bounds(obj)), tuple(layers)) if layers else ()


def coverage(x, y, points, feather, grow):
    """Only solve segment distances inside the feather/expansion band."""
    height, width = len(y), len(x)
    edge = max(1e-5, feather)
    reach = abs(grow) + edge * 0.5
    dist = np.full((height, width), reach * reach, np.float32)
    # One transition for each scan-line intersection. Cumulative parity
    # gives the even/odd winding rule, including self-intersecting paths.
    parity = np.zeros((height, width + 1), np.bool_)
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        dx, dy = bx - ax, by - ay
        if abs(dy) > 1e-12:
            rows = np.flatnonzero((y >= min(ay, by)) & (y < max(ay, by)))
            crossing = ax + (y[rows] - ay) * (dx / dy)
            parity[rows, np.searchsorted(x, crossing)] ^= True
        x0, x1 = np.searchsorted(x, (min(ax, bx) - reach, max(ax, bx) + reach))
        y0, y1 = np.searchsorted(y, (min(ay, by) - reach, max(ay, by) + reach))
        if x0 >= x1 or y0 >= y1:
            continue
        u = x[None, x0:x1] - ax
        v = y[y0:y1, None] - ay
        t = ((u * dx + v * dy) / max(1e-20, dx * dx + dy * dy)).clip(0, 1)
        part = dist[y0:y1, x0:x1]
        np.minimum(part, (u - t * dx) ** 2 + (v - t * dy) ** 2, out=part)
    inside = (np.cumsum(parity[:, :-1], axis=1, dtype=np.int32) & 1) != 0
    np.sqrt(dist, out=dist)
    dist[~inside] *= -1
    return ((dist + grow) / edge + 0.5).clip(0, 1)


def alpha(mask, w, h, first, last, left=0, right=None):
    (width, height), layers = mask
    x = ((np.arange(left, w if right is None else right, dtype=np.float32) + 0.5) / w - 0.5) * width
    y = ((np.arange(first, last, dtype=np.float32) + 0.5) / h - 0.5) * height
    previous = 0.0
    for i, (points, mode, opacity, inv, feather, grow) in enumerate(layers):
        a = abs(coverage(x, y, points, feather, grow) - inv) * opacity
        base = previous if i else 1.0
        if mode == 2:
            previous = previous + (1 - previous) * a
        elif mode == 3:
            previous = base * (1 - a)
        elif mode == 4:
            previous = base * a
        elif mode == 5:
            previous = np.maximum(a, previous)
        elif mode == 6:
            previous = np.minimum(a, base)
        elif mode == 7:
            previous = abs(a - previous)
    return previous


def effect_weight(fx, mask, w, h, first=0, last=None):
    """An assigned path may be open or disabled, leaving no coverage to rasterize."""
    if mask:
        return alpha(mask, w, h, first, h if last is None else last)
    return np.ones(1, np.float32) if fx_mix.refs(fx) else None
