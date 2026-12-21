# SPDX-License-Identifier: GPL-3.0-or-later
"""Screen-size translation arrows and axis rotation grips in the composition view."""

from math import atan2, cos, pi, sin, tau

from bpy_extras.view3d_utils import location_3d_to_region_2d as project
from mathutils import Vector

COLORS = ("ff6365", "8ad44f", "449eff")
RADIUS = 29
LENGTH = 55
EDGE = "12171cd5"


def direction(angle):
    return Vector((cos(angle), sin(angle)))


def layout(ctx, row, center):
    from . import layer_space, model

    if row.is_2d:
        view = layer_space.to_view(ctx)
        axes = [view.col[i].xyz.normalized() for i in (0, 1)]
        dirs = [direction(0), direction(pi / 2)]
        arcs = {2: (pi / 4, 0.68)}
        if row.kind not in model.CARDS:
            arcs.update({0: (pi * 1.50, 0.55), 1: (pi, 0.55)})
        return dirs, axes, arcs
    obj = row.obj
    pos = obj.matrix_world.translation
    # Location channels are in the parent's space, even after the layer rotates.
    basis = obj.matrix_world.to_3x3() @ obj.matrix_basis.to_3x3().inverted_safe()
    world = [v.normalized() for v in basis.col]
    rv = ctx.region_data
    projected = {}
    for i, v in enumerate(world):
        xy = project(ctx.region, rv, pos + v * 0.001)
        if xy is not None:
            projected[i] = xy - center
    # A view-aligned axis collapses to a dot. Give it the largest unoccupied
    # sector instead, so depth remains draggable from the composition camera.
    order = sorted(range(3), key=lambda i: projected[i].length if i in projected else 0, reverse=True)
    angles = {}
    peak = max((a.length for a in projected.values()), default=0)
    for i in order:
        d = projected.get(i)
        if (
            d is not None
            and d.length > max(0.00001, 0.2 * peak)
            and all(d.normalized().dot(direction(a)) < 0.78 for a in angles.values())
        ):
            angles[i] = atan2(d.y, d.x) % tau
        else:
            used = sorted(angles.values()) or [0]
            gap, base = max((b - a, a) for a, b in zip(used, used[1:] + [used[0] + tau]))
            angles[i] = (base + gap / 2) % tau
    order = sorted(angles, key=angles.get)
    arcs = {}
    for j, i in enumerate(order):
        left, right = angles[order[j - 2]], angles[order[j - 1]]
        gap = (right - left) % tau
        arcs[i] = (left + gap / 2, min(0.58, gap * 0.34))
    return [direction(angles[i]) for i in range(3)], world, arcs


def pick(c, xy):
    data = getattr(c, "transform_gizmo", None)
    if not data:
        return ()
    uid, center, dirs, _, arcs, movable = data
    delta = (xy - center) / c.scale
    if movable:
        for i, d in enumerate(dirs):
            along = d.dot(delta)
            if 10 <= along <= LENGTH + 9 and abs(d.x * delta.y - d.y * delta.x) < (
                6 if along > LENGTH - 13 else 4.5
            ):
                return ("axis_move", i, uid)
    if abs(delta.length - RADIUS) <= 5:
        angle = atan2(delta.y, delta.x)
        for i, (mid, sweep) in arcs.items():
            if abs((angle - mid + pi) % tau - pi) <= sweep + 0.055:
                return ("axis_rotate", i, uid)
    return ()


def draw(c, ctx, row, center, active):
    dirs, world, arcs = layout(ctx, row, center)
    move = ctx.scene.bae.pointer == "SELECT"
    if not row.is_2d and row.obj.rotation_mode in {"QUATERNION", "AXIS_ANGLE"}:
        arcs = {}
    c.transform_gizmo = (row.name, center, dirs, world, arcs, move)
    hot = active or c.hover

    def pt(v):
        return c.coords(*(center + v * c.scale))

    for i, (mid, sweep) in arcs.items():
        bright = hot[:2] == ("axis_rotate", i)
        color = "ffffff" if bright else COLORS[i]
        path = [pt(direction(mid + sweep * (j / 10 - 1)) * RADIUS) for j in range(21)]
        c.polyline(path, EDGE, 3.3)
        c.polyline(path, color, 2.35 if bright else 1.6)
    if move:
        for i, v in enumerate(dirs):
            bright = hot[:2] == ("axis_move", i)
            color = "ffffff" if bright else COLORS[i]
            side = Vector((-v.y, v.x))
            tip = v * LENGTH
            for tint, margin in ((EDGE, 0.95), (color, 0)):
                c.line(*pt(v * 7), *pt(tip - v * 7), tint, 1.85 + margin * 2)
                base = tip - v * (10 + margin)
                normal = side * (3.65 + margin)
                c.polygon([pt(tip + v * margin), pt(base - normal), pt(base + normal)], tint)
            x, y = pt(tip + v * 8)
            c.label(x + 0.75, y + 0.75, "XYZ"[i], EDGE, 10.5, align="CENTER")
            c.label(x, y, "XYZ"[i], color, 10.5, align="CENTER")
