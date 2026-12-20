# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable four-contour lower/left thirds, in the layer's own space."""

from . import catalog, deform, paths
from .timing import nearest, rate


def outline(width, height, lower, pal, index, phase):
    # Four asymmetric ovals cross the edge of the layer. Keep all controls
    # outside the crop intact so users can drag them back into the picture.
    gap = (0.39, 0.346, 0.314, 0.268)[index]
    sweep = (0, 0.048, 0.026, 0.05)[index] * phase
    reach = gap + sweep
    span = (0.98, 0.82, 0.91, 0.845)[index] + (0.07 if pal else 0) - sweep
    slant = (-0.075, 0.1, -0.12, 0.03)[index] * (1 - 1.8 * phase)
    center = (0.44, 0.585, 0.39, 0.52)[index] + slant
    radius = reach + (0.20 if lower else 0.24)
    k = 0.55228475
    points, arms = [], []

    def project(x, y):
        return (width * y, height * x) if lower else (width * x, height * y)

    for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        u = reach - 0.5 + radius * (c - 1) + slant * s
        v = center - 0.5 + s * span
        points.append(project(u, v))
        arms.append(project(k * (slant * c - radius * s), k * span * c))
    return points, arms


def apply(scene, row, code):
    if not row or row.locked or not row.obj or row.kind not in deform.SUPPORTED | {"ADJUST"}:
        raise ValueError("请选择未锁定的平面画面图层")
    start = scene.frame_current
    duration = min(row.end - 1, scene.frame_end, start + nearest(rate(scene) * 60.06)) - start
    if start < row.first or duration < 2:
        raise ValueError("请将播放头放在图层内并留出至少三帧")
    spec = catalog.MASK_PRESETS[code]
    lower, pal = spec >= 23, spec % 2 == 0
    w, h = deform.bounds(row.obj)
    feather = w / 720 * (2 if lower else 3)
    mid = start + min(duration - 1, max(1, nearest(duration * (0.508 if spec == 22 else 0.5))))
    n = deform.mask_node(row.obj)
    active = n.get(paths.ACTIVE, 1) if n else 1
    original = row.expanded
    created = []
    try:
        for index in range(4):
            n = paths.append(row, *outline(w, h, lower, pal, index, 0), defer=True)
            i = paths.selected(n)
            created.append(i)
            paths.socket(n, i, "羽化").default_value = feather
            paths.socket(n, i, "不透明度").default_value = 95 if index == 3 else 40 if lower else 50
        paths.rebuild(row.obj, n)
        controls = dict(paths.channels(row.obj))
        for index, i in enumerate(created[1:], 1):
            for t, phase in ((start, 0), (mid, 1), (start + duration, 0)):
                points, arms = outline(w, h, lower, pal, index, phase)
                for prefix, coords in (("", points), ("handle:", arms)):
                    for j, xy in enumerate(coords):
                        ch = controls[paths.tag(i, prefix + str(j))]
                        for a, value in enumerate(xy):
                            ch.set(a, value)
                        ch.insert(t)
                        ch.ease(t, "BEZIER")
        scene.frame_set(start)
        return n
    except Exception:
        for i in reversed(created):
            n[paths.ACTIVE] = paths.indices(n).index(i) + 1
            paths.remove(row)
        if n := deform.mask_node(row.obj):
            n[paths.ACTIVE] = active
        row.expanded = original
        raise
