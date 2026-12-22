# SPDX-License-Identifier: GPL-3.0-or-later
"""Direct manipulation in the native rendered region. All screen coordinates
are region pixels, with the origin at bottom left until the final draw call.
"""

import math

import bpy
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_location_3d,
    region_2d_to_origin_3d,
    region_2d_to_vector_3d,
)
from mathutils import Matrix, Quaternion, Vector
from mathutils.geometry import intersect_point_line, intersect_point_quad_2d

from . import (
    animation,
    canvas,
    compositions,
    engine,
    gizmo,
    layer_space,
    model,
    native_groups,
    picking,
    point_tools,
    toolbar,
    workspace,
)
from .dialogs import finish

state = {}
PASS = {"PASS_THROUGH"}
CANCEL = {"CANCELLED"}
DONE = {"FINISHED"}
MODAL = {"RUNNING_MODAL"}
EXCLUDED = {"SOUND", "CAMERA", "SHOT"}
COLOR = "83bcff"
EDGE = "101519"
SIDE = ((0, 0), (0.5, 0), (1, 0), (1, 0.5), (1, 1), (0.5, 1), (0, 1), (0, 0.5))


def screen(ctx, world):
    return location_3d_to_region_2d(ctx.region, ctx.region_data, world)


def at(ctx, xy, origin):
    return region_2d_to_location_3d(ctx.region, ctx.region_data, xy, origin)


def under(ctx, xy, matrix, plane=0.0, normal=2):
    base = region_2d_to_origin_3d(ctx.region, ctx.region_data, xy)
    ray = region_2d_to_vector_3d(ctx.region, ctx.region_data, xy)
    o = matrix @ base
    d = matrix.to_3x3() @ ray
    if abs(d[normal]) < 1.0e-7:
        return None
    return o - ((o[normal] - plane) / d[normal]) * d


def pixels(event):
    return Vector((event.mouse_region_x, event.mouse_region_y))


def prepare_null(ctx, row, *, place):
    """Return to selection after explicit creation. Leave parenting pivots alone."""
    ctx.scene.bae.show_handles = True
    toolbar.choose(ctx, "SELECT")
    if not place or not ctx.screen:
        return
    area = next((a for a in ctx.screen.areas if a.type == "VIEW_3D"), None)
    c = canvas.views.get(area.as_pointer()) if area else None
    if not c or c.role != "PREVIEW":
        return
    from . import preview

    # Existing Blender shots may look away from the world origin. Only move
    # a fresh, unparented null if the default location is outside the preview.
    with ctx.temp_override(area=area, region=workspace.region(area)):
        rect = preview.frame(ctx, c)
        x, y, right, bottom = rect or (0, 0, c.width, c.height)
        x, y = max(0, x), max(preview.HEAD, y)
        right, bottom = min(c.width, right), min(c.height - preview.BOTTOM, bottom)
        if x >= right or y >= bottom:
            return
        point = screen(ctx, row.obj.location)
        if point is not None:
            u, v = c.coords(*point)
            if x <= u <= right and y <= v <= bottom:
                return
        center = ((x + right) * c.scale / 2, c.px_height - (y + bottom) * c.scale / 2)
        rv = ctx.region_data
        reference = rv.view_location
        if rect:
            reference = rv.view_matrix.inverted_safe() @ Vector((0, 0, -ctx.scene.bae.width))
        row.obj.location = at(ctx, center, reference)


def planar_bounds(ctx, row):
    return row.is_2d and row.kind not in model.CARDS and ctx.region_data.view_perspective == "CAMERA"


def depth(ctx, row):
    if planar_bounds(ctx, row):
        return None
    if row.kind not in {"MESH", "GEOMETRY", "OBJECT"} or row.obj.type not in {
        "MESH",
        "FONT",
        "CURVE",
        "SURFACE",
    }:
        return None
    ev = row.obj.evaluated_get(ctx.evaluated_depsgraph_get())
    zs = [p[2] for p in ev.bound_box]
    if max(zs) - min(zs) < 1.0e-6:
        return None
    facing = (ctx.region_data.view_matrix @ ev.matrix_world)[2][2]
    return (max(zs), min(zs)) if facing >= 0 else (min(zs), max(zs))


def null_axes(ctx, world):
    # A horizontal camera can see the local XY plane exactly edge-on.
    # Use the same alternate plane for the outline and its scale handles.
    view = (ctx.region_data.view_matrix @ world).to_3x3().normalized().inverted_safe().col[2]
    if abs(view.z) >= 0.2 * view.length:
        return (0, 1), 2
    return ((0, 2), 1) if abs(view.y) >= abs(view.x) else ((1, 2), 0)


def bounds(ctx, row, *, back=False):
    obj = row.obj
    ev = obj.evaluated_get(ctx.evaluated_depsgraph_get())
    world = layer_space.view_matrix(ctx, row, ev.matrix_world)
    if row.kind == "NULL":
        size = ev.empty_display_size
        (a, b), _ = null_axes(ctx, world)
        points = []
        for dx, dy in SIDE:
            local = Vector((0, 0, 0))
            local[a], local[b] = (2 * dx - 1) * size, (2 * dy - 1) * size
            points.append(screen(ctx, world @ local))
        return points if all(p is not None for p in points) else []
    if row.native_parts:
        corners = [row.native_bounds[:3], row.native_bounds[3:]]
    elif row.kind == "COMP":
        inverse = world.inverted_safe()
        corners = []
        for src in compositions.proxy_objects(ctx.scene, row.name):
            if src.type not in {"MESH", "FONT", "CURVE"} or src.hide_viewport:
                continue
            child = src.evaluated_get(ctx.evaluated_depsgraph_get())
            m = inverse @ child.matrix_world
            corners.extend(m @ Vector(v) for v in child.bound_box)
        if not corners:
            return []
    elif row.kind == "ADJUST" and obj.type != "MESH":
        w = ctx.scene.bae.width * 0.5
        h = w * engine.aspect(ctx.scene)
        corners = [(-w, -h, 0.0), (w, h, 0.0)]
    elif obj.type in {"MESH", "FONT", "CURVE", "SURFACE"}:
        corners = ev.bound_box
    else:
        return []
    if planar_bounds(ctx, row):
        # A rotated model has one flat canvas box, no perspective depth grips.
        # Project its local bounds using the same orthographic axes as EEVEE.
        from itertools import product

        if row.native_parts:
            corners = product(*zip(*corners))
        points = [ev.matrix_world @ Vector(pt) for pt in corners]
        corners = [(pt.x, pt.y, 0.0) for pt in points]
        world = layer_space.to_view(ctx)
    x, y, z = zip(*corners)
    x0, x1 = min(x), max(x)
    y0, y1 = min(y), max(y)
    if x1 - x0 < 1.0e-6 or y1 - y0 < 1.0e-6:
        return []
    planes = depth(ctx, row)
    mid = planes[int(back)] if planes else (min(z) + max(z)) * 0.5
    points = [
        screen(ctx, world @ Vector((x0 + dx * (x1 - x0), y0 + dy * (y1 - y0), mid))) for dx, dy in SIDE
    ]
    return points if all(p is not None for p in points) else []


def visible(ctx, r):
    # Imported hierarchies may have many internal empties. Show those only
    # on selection and never let invisible outlines intercept the mouse.
    if r.kind == "NULL" and not (ctx.scene.bae.show_handles and (r.managed or r.layout_added or r.selected)):
        return False
    f = ctx.scene.frame_current
    return (
        r.obj
        and r.kind not in EXCLUDED
        and (r.enabled or r.is_matte)
        and r.first <= f < r.end
        and (
            not r.obj.hide_viewport or r.kind in {"COMP", "ADJUST"} and compositions.permitted(ctx.scene, r)
        )
    )


def collapsed(extent):
    return bool(
        extent
        and (
            max(p.x for p in extent) - min(p.x for p in extent) < 16
            or max(p.y for p in extent) - min(p.y for p in extent) < 16
        )
    )


def tick(c, pos, radius, fill, border=EDGE):
    u, v = c.coords(*pos)
    size = 2 * radius
    c.rect(u - radius, v - radius, size, size, border)
    c.rect(u - radius + 0.7, v - radius + 0.7, size - 1.4, size - 1.4, fill)


def segment(c, a, b, col, weight=1.0):
    c.line(*c.coords(*a), *c.coords(*b), col, weight)


def cross(c, p, col):
    x, y = c.coords(*p)
    for i in range(2):
        shade = EDGE if i == 0 else col
        weight = 1.85 if not i else 0.85
        for dx, dy in ((1.0, 0.0), (0.0, 1.0)):
            c.line(x - 7 * dx, y - 7 * dy, x + 7 * dx, y + 7 * dy, shade, weight)
        for j in range(20):
            u, v = j * math.tau / 20, (j + 1) * math.tau / 20
            c.line(
                x + 4 * math.cos(u),
                y + 4 * math.sin(u),
                x + 4 * math.cos(v),
                y + 4 * math.sin(v),
                shade,
                weight,
            )


def draw(c, ctx):
    s = ctx.scene
    p = s.bae
    c.transform_gizmo = None
    if workspace.node_area(ctx) or ctx.screen.is_animation_playing:
        return
    active = p.focus
    if p.show_handles:
        for row in p.layers:
            if not (row.selected or row.kind == "NULL") or not visible(ctx, row):
                continue
            center = screen(ctx, layer_space.view_matrix(ctx, row).translation)
            if center is None:
                continue
            col = COLOR if row.name == active and not row.locked else "93acc9"
            if row.kind == "NULL":
                col = "ed7774" if row.selected else "ed7774bd"
            extent = bounds(ctx, row)
            if extent and depth(ctx, row):
                rear = bounds(ctx, row, back=True)
                for a, b in zip(rear[::2], rear[2::2] + rear[:1]):
                    segment(c, a, b, col + "a9", 0.85)
                for a, b in zip(extent[::2], rear[::2]):
                    segment(c, a, b, col + "c0", 0.95)
            if extent and not collapsed(extent):
                for a, b in zip(extent[::2], extent[2::2] + extent[:1]):
                    segment(c, a, b, "101519b0", 2.25)
                    segment(c, a, b, col, 1.0 if not p.tool else 0.72)
                if row.name == active and not row.locked and not p.tool:
                    for q in extent:
                        tick(c, q, 3.2, col)
            if row.kind == "NULL" and (not extent or collapsed(extent)):
                x, y = c.coords(*center)
                c.stroke(x - 10, y - 10, 20, 20, col, 1.0)
            elif row.kind in {"FIELD", "LIGHT"}:
                x, y = c.coords(*center)
                c.icon(x, y, "LIGHT" if row.kind == "LIGHT" else "FORCE_FORCE", col, 18)
            if row.name == active and not p.tool:
                cross(c, center, col)
                if (not row.locked and ctx.region_data.view_perspective == "CAMERA"
                        and (p.pointer == "SELECT" or row.is_2d and p.pointer in {"MOVE", "SPIN"})):
                    gizmo.draw(c, ctx, row, center, state.get("grip"), extent)
    if state.get("region") != ctx.region.as_pointer():
        return
    mode = state.get("mode")
    for axis, coord in enumerate(state.get("guides", ())):
        if coord is None:
            continue
        if axis:
            c.rect(0, c.coords(0, coord)[1], c.width, 0.7, "ea83cc")
        else:
            c.rect(coord / c.scale, 0, 0.7, c.height, "ea83cc")
    if mode == "BRUSH":
        trail = state["trail"]
        for a, b in zip(trail, trail[1:]):
            segment(c, a, b, "ffffff", 2.25)
    if mode in {"MARQUEE", *toolbar.FORMS} and state.get("box"):
        a, b = state["box"]
        if mode == "MARQUEE":
            x0, y0 = c.coords(*a)
            x1, y1 = c.coords(*b)
            x, y = min(x0, x1), min(y0, y1)
            w, h = abs(x1 - x0), abs(y1 - y0)
            c.rect(x, y, w, h, "238bde1f")
            c.stroke(x, y, w, h, COLOR, 0.7)
        else:
            if mode == "RECT":
                pts = [(a.x, a.y), (b.x, a.y), (b.x, b.y), (a.x, b.y)]
            else:
                n = {"ELLIPSE": 60, "STAR": 10, "TRIANGLE": 3}[mode]
                pts = []
                for i in range(n):
                    t = i * math.tau / n
                    r = 0.23 if mode == "STAR" and i % 2 else 0.5
                    pts.append(
                        (
                            0.5 * (a.x + b.x) + r * abs(b.x - a.x) * math.sin(t),
                            0.5 * (a.y + b.y) + r * abs(b.y - a.y) * math.cos(t),
                        )
                    )
            for a, b in zip(pts, pts[1:] + pts[:1]):
                segment(c, a, b, COLOR, 1.1)


def handle(ctx, xy, r):
    if not r or r.locked or not visible(ctx, r) or not ctx.scene.bae.show_handles:
        return -1
    limit = 5.0 * ctx.preferences.system.ui_scale
    pts = bounds(ctx, r)
    if pts and not collapsed(pts):
        dist = [(pt - xy).length for pt in pts]
        if min(dist) < limit:
            return dist.index(min(dist))
    return -1


def null_hit(ctx, row, xy):
    box = bounds(ctx, row)
    unit = ctx.preferences.system.ui_scale
    if not box or collapsed(box):
        center = screen(ctx, layer_space.view_matrix(ctx, row).translation)
        return center is not None and max(map(abs, xy - center)) <= 11 * unit
    if intersect_point_quad_2d(xy, *box[::2]):
        return True
    # Include the drawn edge even if the mouse lands a few pixels outside it.
    for a, b in zip(box[::2], box[2::2] + box[:1]):
        pt, t = intersect_point_line(xy, a, b)
        if 0 <= t <= 1 and (pt - xy).length <= 3 * unit:
            return True
    return False


def hit(ctx, xy):
    s = ctx.scene
    rows = s.bae.layers
    current = model.active(s)
    # A hidden matte is edited from its selected bounds without intercepting
    # clicks on layers below when the user has selected something else.
    if (
        current
        and current.is_matte
        and not current.enabled
        and not current.locked
        and visible(ctx, current)
    ):
        box = bounds(ctx, current)
        if box and intersect_point_quad_2d(xy, *box[::2]):
            return current
    for r in rows:
        if r.kind == "NULL" and not r.locked and visible(ctx, r):
            if null_hit(ctx, r, xy):
                return r
        elif r.kind in {"LIGHT", "FIELD"} and not r.locked and visible(ctx, r):
            location = screen(ctx, layer_space.view_matrix(ctx, r).translation)
            if location is not None and (xy - location).length < 9.0 * ctx.preferences.system.ui_scale:
                return r
    graph = ctx.evaluated_depsgraph_get()
    origin = region_2d_to_origin_3d(ctx.region, ctx.region_data, xy)
    direction = region_2d_to_vector_3d(ctx.region, ctx.region_data, xy)
    aux = s.get(layer_space.STAGE)
    if aux and ctx.region_data.view_perspective == "CAMERA":
        from . import layer_stack

        point = under(ctx, xy, layer_space.to_view(ctx).inverted_safe())
        if point is not None:
            parts = layer_stack.layout(s)
            views = layer_stack.combined_layers(s, parts, layer_stack.layers(s))
            for part in reversed(tuple(layer_stack.walk(parts))):
                view = views.get(part.index)
                if part.only or not part.index or not view or not view.depsgraph or part.mode == "ADJUST":
                    continue
                ray = (Vector((*point.xy, aux.camera.location.z)), Vector((0, 0, -1))) if part.canvas else (
                    origin, direction
                )
                if row := cast(ctx, view.id_data, view.depsgraph, *ray, rows, set(part.objects)):
                    return row
            return None
    return cast(ctx, s, graph, origin, direction, rows)


def cast(ctx, scene, graph, origin, direction, rows, objects=None):
    # Camera-facing cards can be stacked less than a millimetre apart.
    skipped = set()
    for _ in range(max(32, 2 * len(rows))):
        ok, position, normal, face, obj, matrix = scene.ray_cast(graph, origin, direction)
        if not ok or not obj:
            return None
        uid = obj.get(compositions.TAG) or obj.get("bae_id", "")
        row = rows.get(uid) if uid else None
        if not row or row.obj != obj and not obj.get(compositions.TAG):
            row = native_groups.find(rows, obj)
        if (objects is None or obj in objects) and row and not row.locked and visible(ctx, row) and row.kind != "ADJUST":
            if picking.covers(ctx, row, graph, obj, matrix, face, position):
                return row
        key = obj.as_pointer(), face
        origin = position + direction * (0.0001 if key in skipped else 0.000006)
        skipped.add(key)
    return None


def targets(ctx, moving):
    s = ctx.scene
    c = canvas.current(ctx)
    from .preview import frame

    edges = [[], []]

    def add(pts):
        if not pts:
            return
        for i in (0, 1):
            a = min(p[i] for p in pts)
            b = max(p[i] for p in pts)
            edges[i].extend([a, (a + b) * 0.5, b])

    box = frame(ctx, c)
    if box:
        x, y, r, b = box
        add([(x * c.scale, c.px_height - b * c.scale), (r * c.scale, c.px_height - y * c.scale)])
    if len(s.bae.layers) < 150:
        for r in s.bae.layers:
            if r.name not in moving and visible(ctx, r):
                add(bounds(ctx, r))
    return edges


def snap(op, delta, threshold):
    guide = [None, None]
    if not op.screen_box:
        return delta
    for i in (0, 1):
        values = [q[i] for q in op.screen_box]
        left, right = min(values) + delta[i], max(values) + delta[i]
        center = (left + right) * 0.5
        best = min(
            ((abs(p - t), t - p, t) for t in op.targets[i] for p in (left, right, center)), default=None
        )
        if best and best[0] < threshold:
            delta[i] += best[1]
            guide[i] = best[2]
    state["guides"] = guide
    return delta


class Start:
    """One transform snapshot. F-curves are not touched until mouse release."""

    def __init__(self, row, ctx):
        self.uid = row.name
        obj = layer_space.transform(row)
        self.mw = layer_space.view_matrix(ctx, row).copy()
        self.inv = self.mw.inverted_safe()
        self.basis = obj.matrix_basis.to_3x3()
        self.offset = self.basis @ self.inv.to_3x3()
        self.center = self.mw.translation.copy()
        self.values = {}
        for key, ch in animation.channels(row).items():
            if key in {"A", "P", "S", "R"}:
                values = Vector()
                for i, value in zip(ch.indices, ch.values()):
                    values[i] = value
                self.values[key] = values
        self.changed = set()

    def set(self, row, key, value):
        ch = animation.channels(row).get(key)
        if not ch or ch.drivers():
            return
        for i in ch.indices:
            ch.set(i, value[i])
        self.changed.add(key)

    def complete(self, row, t, cancel):
        channels = animation.channels(row)
        for key in self.changed:
            ch = channels.get(key)
            if not ch:
                continue
            if cancel:
                for i in ch.indices:
                    ch.set(i, self.values[key][i])
            elif ch.fcurves():
                for f in ch.fcurves():
                    index = f.array_index
                    if (
                        len(ch.fcurves()) == len(ch.indices)
                        or abs(ch.values()[ch.indices.index(index)] - self.values[key][index]) > 1.0e-7
                    ):
                        ch.insert(t, index)


def begin(op, ctx, event):
    p = ctx.scene.bae
    if p.tool or workspace.node_area(ctx) or ctx.screen.is_animation_playing:
        return PASS
    c = canvas.current(ctx)
    op.xy = pixels(event)
    y = c.coords(*op.xy)[1]
    if y < 45 or y > c.height - 21:
        return CANCEL
    mode = p.pointer
    if mode in {"DOLLY", "TRUCK", "PAN_TILT"}:
        from . import camera_motion

        try:
            op.motion = camera_motion.Gesture(ctx, mode)
        except ValueError as exc:
            op.report({"WARNING"}, str(exc))
            return CANCEL
    r = model.active(ctx.scene)
    op.handle = -1
    op.transforms = []
    op.target = ""
    op.did_drag = False
    op.shift = event.shift
    op.angle = 0.0
    op.axis = Vector((0.0, 0.0))
    op.add = event.shift or event.ctrl
    # In explicit transform modes Blender owns the modal interaction. Its own
    # gizmo handlers have priority, and a plain click passes through to native
    # selection. SELECT restores the full AE preview/free drag and edge resize.
    if gizmo.native_pointer(ctx):
        return PASS
    grip = gizmo.pick(c, op.xy) if r and (r.is_2d or mode == "SELECT") else ()
    op.index = 2
    if mode in {"SELECT", "SCALE"}:
        op.handle = handle(ctx, op.xy, r)
    if op.handle >= 0:
        mode = "SCALE"
        grip = ()
    elif (
        mode in {"SPIN", "SELECT", "MOVE"}
        and grip
        and r
        and r.name == grip[2]
        and p.show_handles
        and visible(ctx, r)
        and not r.locked
    ):
        op.index = grip[1]
        if grip[0] == "axis_rotate":
            mode = "SPIN"
        elif mode in {"SELECT", "MOVE"}:
            mode = "AXIS"
            _, center, dirs, axes, _, _ = c.transform_gizmo
            op.direction = dirs[op.index]
            pivot = layer_space.view_matrix(ctx, r).translation
            size = (at(ctx, op.xy + Vector((1, 0)), pivot) - at(ctx, op.xy, pivot)).length
            op.step = axes[op.index] * size
    elif mode == "SCALE" and r and r.is_2d:
        return CANCEL
    elif mode in {"SELECT", "MOVE"}:
        target = None
        if r and visible(ctx, r) and not r.locked and p.show_handles:
            center = screen(ctx, layer_space.view_matrix(ctx, r).translation)
            if center is not None and (op.xy - center).length < 8 * c.scale:
                target = r
            elif r.kind == "NULL" and not op.add and null_hit(ctx, r, op.xy):
                target = r
        if not target:
            target = hit(ctx, op.xy)
        if not target and r and visible(ctx, r) and not r.locked and p.show_handles and not op.add:
            box = bounds(ctx, r)
            if box and intersect_point_quad_2d(op.xy, *box[::2]):
                target = r
        canvas.key_selection.clear()
        if target:
            if not target.selected or op.add:
                model.select(ctx.scene, target, toggle=op.add)
                if not target.selected:
                    workspace.redraw(ctx)
                    return CANCEL
            p.focus = target.name
            if not target.first <= ctx.scene.frame_current < target.end:
                return CANCEL
            r = target
            mode = "MOVE"
        else:
            mode = "MARQUEE"
    elif mode == "TEXT":
        target = hit(ctx, op.xy)
        if not (target and target.obj.type == "FONT"):
            target = next((
                a for a in p.layers
                if a.obj and a.obj.type == "FONT" and not a.locked and visible(ctx, a)
                and (box := bounds(ctx, a)) and intersect_point_quad_2d(op.xy, *box[::2])
            ), None)
        if target and not target.locked:
            bpy.ops.bae.type_text("INVOKE_DEFAULT", uid=target.name, at_mouse=True)
            return CANCEL
        plane = engine.camera_plane(ctx.scene)
        if plane:
            basis = plane[0]
            hit_point = under(ctx, op.xy, basis.inverted_safe())
            loc = basis @ hit_point if hit_point is not None else basis.translation
            view_angles = basis.to_euler()[:]
        else:
            loc = at(ctx, op.xy, Vector())
            view_angles = ctx.region_data.view_rotation.to_euler()[:]
        bpy.ops.bae.type_text(
            "INVOKE_DEFAULT",
            place_at=True,
            cursor=loc,
            view_angles=view_angles,
        )
        return CANCEL
    elif mode == "BRUSH":
        if not r or not r.obj or r.locked or not r.obj.get("bae_size"):
            op.report({"WARNING"}, "请先选择图片、视频或平面图层")
            return CANCEL
        op.target = r.name
    if mode in {"SCALE", "MOVE", "ANCHOR", "SPIN", "AXIS"}:
        if not r or not r.obj or r.locked or r.kind in EXCLUDED:
            op.report({"WARNING"}, "请先选择可编辑的图层")
            return CANCEL
        if mode == "ANCHOR" and "A" not in animation.channels(r):
            return CANCEL
        op.target = r.name
        rows = model.selection(ctx.scene, unlocked=True) if mode in {"MOVE", "AXIS"} else [r]
        moving = {row.obj for row in rows if row.obj}
        for row in rows:
            if (
                row.obj
                and row.kind not in EXCLUDED
                and "P" in animation.channels(row)
                and (row.is_2d or row.obj.parent not in moving)
            ):
                op.transforms.append(Start(row, ctx))
        if not op.transforms:
            return CANCEL
        if mode == "SCALE":
            if planar_bounds(ctx, r):
                pivot = r.obj.matrix_world.translation.copy()
                pivot.z = 0
                op.transforms[0].inv = Matrix.Translation(-pivot) @ layer_space.to_view(ctx).inverted_safe()
            op.plane = (depth(ctx, r) or (0,))[0]
            op.axes, op.normal = null_axes(ctx, op.transforms[0].mw) if r.kind == "NULL" else ((0, 1), 2)
            op.local = under(ctx, op.xy, op.transforms[0].inv, op.plane, op.normal)
            if op.local is None:
                return CANCEL
        elif mode == "SPIN":
            op.pivot = screen(ctx, layer_space.view_matrix(ctx, r).translation)
            if op.pivot is None:
                return CANCEL
            op.axis = op.xy - op.pivot
        elif mode == "MOVE":
            op.screen_box = bounds(ctx, r)
            op.targets = targets(ctx, {a.uid for a in op.transforms}) if p.snapping or event.ctrl else None
    rv = ctx.region_data
    op.view = (
        rv.view_camera_zoom,
        Vector(rv.view_camera_offset),
        rv.view_distance,
        rv.view_location.copy(),
        rv.view_rotation.copy(),
        rv.view_perspective,
    )
    op.mode = mode
    state.clear()
    state.update(region=ctx.region.as_pointer(), mode=mode, trail=[op.xy], grip=grip)
    workspace.redraw(ctx)
    ctx.window_manager.modal_handler_add(op)
    return MODAL


def nav(op, ctx, xy, event, click=False):
    rv = ctx.region_data
    zoom, offset, dist, center, rot, persp = op.view
    delta = xy - op.xy
    if op.mode == "ORBIT":
        if rv.view_perspective == "CAMERA":
            rv.view_perspective = "PERSP"
            obj = model.active(ctx.scene)
            rv.view_location = (
                obj.obj.matrix_world.translation if obj and obj.obj and obj.kind not in EXCLUDED else center
            )
        rv.view_rotation = (
            Quaternion((0, 0, 1), -delta.x * 0.008) @ rot @ Quaternion((1, 0, 0), delta.y * 0.008)
        )
    elif op.mode == "HAND":
        if persp == "CAMERA":
            amount = (math.sqrt(2.0) + zoom / 50) ** 2 / 4
            rv.view_camera_offset = (
                offset.x - delta.x / (ctx.region.width * 2.0 * amount),
                offset.y - delta.y / (ctx.region.height * 2.0 * amount),
            )
        else:
            rv.view_location = center + at(ctx, op.xy, center) - at(ctx, xy, center)
    elif op.mode == "ZOOM":
        factor = (
            (0.5 if event.alt else 2.0)
            if click
            else math.exp(min(5.0, max(-5.0, (delta.y + 0.25 * delta.x) * 0.009)))
        )
        if persp == "CAMERA":
            old = (math.sqrt(2.0) + zoom / 50) ** 2 / 4
            new = min(6.8, max(0.035, old * factor))
            rv.view_camera_zoom = 50 * (2.0 * math.sqrt(new) - math.sqrt(2.0))
            rv.view_camera_offset = (
                offset.x + (op.xy.x / ctx.region.width - 0.5) * 0.5 * (1.0 / old - 1.0 / new),
                offset.y + (op.xy.y / ctx.region.height - 0.5) * 0.5 * (1.0 / old - 1.0 / new),
            )
        else:
            rv.view_distance = max(0.001, dist / factor)
            where = at(ctx, op.xy, center)
            rv.view_location = center + (where - center) * (factor - 1.0)


def update(op, ctx, event):
    p = ctx.scene.bae
    xy = pixels(event)
    delta = xy - op.xy
    if not op.did_drag and delta.length < 2.5:
        return
    op.did_drag = True
    mode = op.mode
    if mode in {"DOLLY", "TRUCK", "PAN_TILT"}:
        op.motion.move(delta * (.2 if event.shift else 1))
    elif mode in {"HAND", "ZOOM", "ORBIT"}:
        nav(op, ctx, xy, event)
    elif mode in toolbar.FORMS:
        if event.shift:
            delta = Vector(
                (
                    math.copysign(max(abs(delta.x), abs(delta.y)), delta.x),
                    math.copysign(max(abs(delta.x), abs(delta.y)), delta.y),
                )
            )
        state["box"] = (op.xy - delta if event.alt else op.xy, op.xy + delta)
    elif mode == "MARQUEE":
        state["box"] = (op.xy, xy)
    elif mode == "BRUSH":
        if (state["trail"][-1] - xy).length > 1.0:
            state["trail"].append(xy)
    elif mode == "AXIS":
        amount = delta.dot(op.direction)
        world = op.step * amount
        if event.shift and op.step.length > 0:
            world = op.step.normalized() * (round(amount * op.step.length, 1))
        for item in op.transforms:
            row = p.layers.get(item.uid)
            if row:
                item.set(row, "P", item.values["P"] + item.offset @ world)
    elif mode == "SPIN":
        arm = xy - op.pivot
        if arm.length > 1.0 and op.axis.length > 1.0:
            op.angle += math.atan2(op.axis.x * arm.y - op.axis.y * arm.x, op.axis.dot(arm))
        op.axis = arm
        degrees = math.degrees(op.angle)
        if event.shift:
            snap_angle = 15 if state.get("grip") else 45
            degrees = snap_angle * round(degrees / snap_angle)
        item = op.transforms[0]
        r = p.layers.get(item.uid)
        if r and "R" in item.values:
            value = item.values["R"].copy()
            value[op.index] += degrees
            item.set(r, "R", value)
    elif mode == "SCALE":
        r = p.layers.get(op.target)
        start = op.transforms[0]
        active = under(ctx, xy, start.inv, op.plane, op.normal)
        if r and active is not None:
            scale = start.values["S"].copy()
            ratios = []
            for side, axis in enumerate(op.axes):
                if SIDE[op.handle][side] == 0.5 or abs(op.local[axis]) < 1.0e-5:
                    continue
                ratio = active[axis] / op.local[axis]
                if event.ctrl:
                    ratio = round(ratio, 1)
                ratios.append(ratio)
                scale[axis] *= ratio
            if ratios and event.shift:
                mult = max(ratios, key=lambda t: abs(t - 1.0))
                scale = start.values["S"] * mult
            start.set(r, "S", scale)
    elif mode in {"MOVE", "ANCHOR"}:
        if event.shift:
            delta[1 if abs(delta.x) > abs(delta.y) else 0] = 0.0
        if mode == "MOVE" and (p.snapping != event.ctrl):
            if op.targets is None:
                op.targets = targets(ctx, {a.uid for a in op.transforms})
            delta = snap(op, delta, 5.0 * ctx.preferences.system.ui_scale)
        else:
            state["guides"] = []
        for item in op.transforms:
            r = p.layers.get(item.uid)
            if not r:
                continue
            if mode == "ANCHOR":
                a, b = under(ctx, op.xy, item.inv), under(ctx, op.xy + delta, item.inv)
                if a is None or b is None:
                    continue
                shift = b - a
                shift.z = 0
                item.set(r, "A", item.values["A"] + shift)
                change = item.basis @ shift
            else:
                world = at(ctx, op.xy + delta, item.center) - at(ctx, op.xy, item.center)
                change = item.offset @ world
            item.set(r, "P", item.values["P"] + change)
    if mode in {"SCALE", "MOVE", "ANCHOR", "SPIN", "AXIS"}:
        from . import layer_stack

        layer_stack.interactive(ctx, p.layers.get(op.target))
    workspace.redraw(ctx)


def draw_shape(op, ctx):
    if state.get("box"):
        a, b = state["box"]
    else:
        a, b = op.xy - Vector((45, 45)), op.xy + Vector((45, 45))
    if min(abs(b.x - a.x), abs(b.y - a.y)) < 1.0:
        return False
    plane = engine.camera_plane(ctx.scene)
    if plane:
        basis, unit, _ = plane
        inv = basis.inverted_safe()
        left = under(ctx, a, inv)
        right = under(ctx, b, inv)
        if left is None or right is None:
            return False
        size = (abs(right.x-left.x)/unit, abs(right.y-left.y)/unit)
        if min(size) < 1e-7:
            return False
        row = engine.create(ctx.scene, op.mode, size=size, color=tuple(ctx.scene.bae.fill_ink))
        row.obj.location = basis @ ((left + right) * 0.5)
    else:
        left = at(ctx, a, Vector())
        right = at(ctx, b, Vector())
        across = at(ctx, Vector((b.x, a.y)), Vector())
        size = ((across - left).length, (across - right).length)
        row = engine.create(ctx.scene, op.mode, size=size, color=tuple(ctx.scene.bae.fill_ink), align_camera=False)
        row.obj.location = (left + right) * 0.5
        row.obj.rotation_euler = ctx.region_data.view_rotation.to_euler()
    ctx.scene.bae.scroll = 0
    toolbar.choose(ctx, "SELECT")
    return True


def marquee(op, ctx):
    if not op.add:
        model.select(ctx.scene, None, sync=False)
    if state.get("box"):
        a, b = state["box"]
        for r in ctx.scene.bae.layers:
            if not visible(ctx, r) or r.locked:
                continue
            center = screen(ctx, layer_space.view_matrix(ctx, r).translation)
            if center is None:
                continue
            pts = bounds(ctx, r) or [center]
            if all(
                min(p[i] for p in pts) <= max(a[i], b[i]) and max(p[i] for p in pts) >= min(a[i], b[i])
                for i in (0, 1)
            ):
                r.selected = True
                ctx.scene.bae.focus = r.name
    model.sync_view(ctx.scene)


def simplify(points, tolerance):
    if len(points) < 3:
        return points
    keep = {0, len(points) - 1}
    tasks = [(0, len(points) - 1)]
    while tasks and len(keep) < 48:
        a, b = tasks.pop()
        if a + 1 >= b:
            continue
        d = points[b] - points[a]

        def error(i):
            v = points[i] - points[a]
            return (v - d * max(0.0, min(1.0, v.dot(d) / max(0.0001, d.length_squared)))).length

        index = max(range(a + 1, b), key=error)
        if error(index) > tolerance:
            keep.add(index)
            tasks.extend([(a, index), (index, b)])
    return [points[i] for i in sorted(keep)]


def paint_stroke(ctx, op):
    from . import catalog, paths

    r = ctx.scene.bae.layers.get(op.target)
    if not r or not r.obj:
        return False
    points = simplify(state["trail"], ctx.preferences.system.ui_scale * 0.85)
    if len(points) < 2:
        points.append(points[0] + Vector((0.35, 0.0)))
    coords = [point_tools.unproject(ctx, r.obj, pt.x + ctx.region.x, pt.y + ctx.region.y) for pt in points]
    if None in coords:
        return False
    mask = paths.append(r, coords, closed=False)
    try:
        fx = catalog.apply(ctx.scene, r, "E09.23")
        fx.label = "画笔描边"
        p = ctx.scene.bae
        fx.inputs["描边颜色"].default_value = (*p.brush_ink[:3], 1.0)
        fx.inputs["画笔大小"].default_value = p.brush_size
        fx.inputs["画笔硬度"].default_value = p.brush_hardness
        fx.inputs["不透明度"].default_value = min(100.0, 100.0 * p.brush_ink[3])
        for _, ch in list(paths.controls(r.obj, fx)):
            ch.set(0, ch.targets.index(paths.record(paths.selected(mask))) + 1)
    except Exception:
        paths.remove(r)
        raise
    ctx.scene.bae.tab = "FX"
    ctx.scene.bae.inspector_scroll = 0
    return True


def end(op, ctx, event, cancel):
    changed = False
    try:
        if op.mode in {"DOLLY", "TRUCK", "PAN_TILT"}:
            if op.did_drag:
                changed = op.motion.complete(ctx, cancel)
        elif cancel:
            if op.mode in {"HAND", "ZOOM", "ORBIT"}:
                rv = ctx.region_data
                (
                    rv.view_camera_zoom,
                    rv.view_camera_offset,
                    rv.view_distance,
                    rv.view_location,
                    rv.view_rotation,
                    rv.view_perspective,
                ) = op.view
        elif not op.did_drag and ctx.scene.bae.pointer == "SELECT" and state.get("grip"):
            # A stationary click should still reach a visible layer under a handle.
            target = hit(ctx, op.xy)
            if target and (not target.selected or op.add):
                model.select(ctx.scene, target, toggle=op.add)
                canvas.key_selection.clear()
        elif op.mode in toolbar.FORMS:
            changed = draw_shape(op, ctx)
        elif op.mode == "MARQUEE":
            marquee(op, ctx)
        elif op.mode == "BRUSH":
            changed = paint_stroke(ctx, op)
        elif op.mode == "ZOOM" and not op.did_drag:
            nav(op, ctx, pixels(event), event, True)
        for item in op.transforms:
            row = ctx.scene.bae.layers.get(item.uid)
            if row and row.obj and item.changed:
                item.complete(row, ctx.scene.frame_current_final, cancel)
                changed = True
        if changed:
            finish(ctx)
        return DONE if changed and not cancel else CANCEL
    except (ValueError, RuntimeError) as exc:
        op.report({"WARNING"}, str(exc))
        return CANCEL
    finally:
        state.clear()
        workspace.redraw(ctx)


def modal(op, ctx, event):
    if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
        return end(op, ctx, event, True)
    if event.type == "MOUSEMOVE":
        update(op, ctx, event)
    if event.type == "LEFTMOUSE" and event.value == "RELEASE":
        if not op.did_drag and (pixels(event) - op.xy).length >= 2.5:
            update(op, ctx, event)
        return end(op, ctx, event, False)
    return MODAL
