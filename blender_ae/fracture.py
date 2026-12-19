# SPDX-License-Identifier: GPL-3.0-or-later
"""Clipped shatter tiles, connected colour regions and first-hit times."""

from math import ceil, cos, floor, pi, radians, sin, sqrt
from random import Random

import numpy as np


def clip(poly, a, b, c):
    """Keep the half plane ax + by <= c, preserving winding."""
    if not poly:
        return []
    x, y = poly[-1]
    before = a * x + b * y - c
    result = []
    for u, v in poly:
        after = a * u + b * v - c
        if (before > 0) != (after > 0):
            t = before / (before - after)
            result.append((x + (u - x) * t, y + (v - y) * t))
        if after <= 0:
            result.append((u, v))
        x, y, before = u, v, after
    return result


def tiles(width, height, kind, count, angle, offset, seed):
    """Tessellate past the boundary, then clip. No holes at rotated edges."""
    size = max(width / count, max(width, height) / 84)
    xstep, ystep = (1, 0.5) if kind == 2 else (1, 1)
    if kind == 4:
        xstep, ystep = 1.5, sqrt(3.0)
    co, si = cos(radians(angle)), sin(radians(angle))
    hx, hy = width * 0.5, height * 0.5
    ox, oy = offset
    limits = [
        ((co * (x - ox) + si * (y - oy)) / size, (-si * (x - ox) + co * (y - oy)) / size)
        for x in (-hx, hx)
        for y in (-hy, hy)
    ]
    xx, yy = zip(*limits)
    rows = range(floor(min(yy) / ystep) - 2, ceil(max(yy) / ystep) + 2)
    cols = range(floor(min(xx) / xstep) - 2, ceil(max(xx) / xstep) + 2)

    def cut(poly):
        pts = [(ox + size * (x * co - y * si), oy + size * (x * si + y * co)) for x, y in poly]
        for a, b, c in ((1, 0, hx), (-1, 0, hx), (0, 1, hy), (0, -1, hy)):
            pts = clip(pts, a, b, c)
            if len(pts) < 3:
                return []
        return pts

    if kind == 1:
        rng = Random(seed)
        sites = {
            (x, y): (x + rng.uniform(0.04, 0.96), y + rng.uniform(0.04, 0.96))
            for x in range(cols.start - 3, cols.stop + 3)
            for y in range(rows.start - 3, rows.stop + 3)
        }

        def voronoi(i, j):
            x, y = sites[i, j]
            poly = [(x - 2, y - 2), (x + 2, y - 2), (x + 2, y + 2), (x - 2, y + 2)]
            for u in range(i - 2, i + 3):
                for v in range(j - 2, j + 3):
                    if i != u or j != v:
                        a, b = sites[u, v]
                        poly = clip(poly, a - x, b - y, ((a - x) * (a + x) + (b - y) * (b + y)) * 0.5)
            return poly

    for i in cols:
        for j in rows:
            x = i * xstep + 0.5 * (j % 2) * (kind == 2)
            y = (j + 0.5 * (i % 2) * (kind == 4)) * ystep
            if kind == 1:
                polygons = [voronoi(i, j)]
            elif kind == 4:
                polygons = [[(x + cos(k * pi / 3), y + sin(k * pi / 3)) for k in range(6)]]
            else:
                base = [(x, y), (x + xstep, y), (x + xstep, y + ystep), (x, y + ystep)]
                if kind == 5:
                    if (i + j) % 2:
                        base = base[1:] + base[:1]
                    polygons = [base[:3], [base[0], *base[2:]]]
                else:
                    polygons = [base]
            for poly in polygons:
                ring = cut(poly)
                if ring:
                    yield [ring], False


def custom(width, height, rgba, white_fixed):
    """Connected components of the eight primary colours, including holes.

    Merge equal runs vertically. Rectangles of a component share the same
    centroid, mass, angular velocity and impact time.
    """
    code = (rgba[:, :, :3] > 0.5).astype(np.int32) @ np.array([1, 2, 4])
    code = np.where(rgba[:, :, 3] > 0.5, code, 7)
    h, w = code.shape
    parents = []

    def root(i):
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    rectangles = []
    prior = []
    for y, line in enumerate(code):
        cuts = [0, *map(int, np.flatnonzero(line[:-1] != line[1:]) + 1), w]
        runs = []
        j = 0
        for a, b in zip(cuts, cuts[1:]):
            label = line[a]
            while j < len(prior) and prior[j][1] <= a:
                j += 1
            k = j
            component = None
            saved = None
            while k < len(prior) and prior[k][0] < b:
                x0, x1, value, index, rect = prior[k]
                if value == label:
                    if component is None:
                        component = root(index)
                    else:
                        parents[root(index)] = root(component)
                    if x0 == a and x1 == b:
                        saved = rect
                k += 1
            if component is None:
                component = len(parents)
                parents.append(component)
            if saved is not None:
                saved[3] = y + 1
            else:
                saved = [a, y, b, y + 1, component, label]
                rectangles.append(saved)
            runs.append((a, b, label, component, saved))
        prior = runs
    pieces = {}
    for a, b, c, d, index, value in rectangles:
        x0, x1 = (a / w - 0.5) * width, (c / w - 0.5) * width
        y0, y1 = (b / h - 0.5) * height, (d / h - 0.5) * height
        pieces.setdefault((root(index), value == 7 and white_fixed), []).append(
            [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        )
    for (_, fixed), group in pieces.items():
        yield group, fixed


def polygon_data(parts):
    points = []
    faces = []
    indices = []
    centers = []
    area = []
    fixed = []
    for rings, lock in parts:
        moment_x = moment_y = mass = 0.0
        for ring in rings:
            # Remove duplicate vertices introduced by boundary intersections.
            pts = [
                (x, y)
                for i, (x, y) in enumerate(ring)
                if abs(x - ring[i - 1][0]) + abs(y - ring[i - 1][1]) > 1e-7
            ]
            if len(pts) < 3:
                continue
            x, y = pts[-1]
            mx = my = weight = 0.0
            for u, v in pts:
                pair = x * v - y * u
                weight += pair
                mx += pair * (x + u)
                my += pair * (y + v)
                x, y = u, v
            if weight <= 1e-10:
                continue
            moment_x += mx
            moment_y += my
            mass += weight
            faces.append(tuple(range(len(points), len(points) + len(pts))))
            points.extend((x, y, 0.0) for x, y in pts)
            indices.extend([len(centers)] * len(pts))
        if mass > 0:
            centers.append((moment_x / (mass * 3), moment_y / (mass * 3), 0.0))
            area.append(0.5 * mass)
            fixed.append(lock)
    return (
        points,
        faces,
        np.array(indices, np.int32),
        np.asarray(centers),
        np.array(area),
        np.asarray(fixed, bool),
    )


def impacts(points, ids, centers, fixed, gradient, samples):
    """After a vertex is touched, subsequent force motion cannot release it again."""
    count = len(centers)
    when = np.full(count, 1.0e9)
    speed = np.zeros((count, 3))
    for time, threshold, forces in samples:
        can_hit = (when > 1.0e8) & (~fixed)
        if not can_hit.any():
            break
        if threshold <= 0:
            continue
        can_hit &= gradient >= 1 - threshold - 1.0e-6
        if not can_hit.any():
            continue
        for x, y, z, radius, strength in forces:
            if radius <= abs(z):
                continue
            near = np.square(points[:, 0] - x) + np.square(points[:, 1] - y) <= radius * radius - z * z
            contact = np.bincount(ids[near], minlength=count) > 0
            hit = contact & can_hit
            if hit.any():
                d = centers[hit] - (x, y, -z)
                speed[hit] += strength * d / np.maximum(1.0e-6, np.linalg.norm(d, axis=1, keepdims=True))
                when[hit] = time
    return when, speed
