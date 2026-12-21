# SPDX-License-Identifier: GPL-3.0-or-later
"""Projected 3D point handles in the real rendered viewport."""

import math

import bpy
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_origin_3d,
    region_2d_to_vector_3d,
)
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform

from . import (
    animation,
    canvas,
    deform,
    layerfx,
    materials,
    model,
    paths,
    warp,
    workspace,
)
from .dialogs import finish

state = {}
handler = None
bindings = []


def stop(scene):
    scene.bae.tool = ""
    state.clear()
    canvas.status.clear()
    workspace.redraw()


def recover(scene):
    """Undo restores the tool string but cannot restore Python or GPU state."""
    previous = dict(state)
    state.clear()
    if not scene or not hasattr(scene, "bae") or not scene.bae.tool:
        return
    p = scene.bae
    row = model.active(scene)
    if row and row.obj and not row.locked:
        if p.tool == "PIN" and row.obj.type == "MESH" and row.kind in deform.SUPPORTED:
            selected = previous.get("selected", ()) if previous.get("uid") == row.name else ()
            state.update(
                uid=row.name,
                points=[],
                modifier="",
                selected=set(selected).intersection(dict(deform.pin_channels(row.obj))),
            )
            return
        if p.tool == "PUPPET":
            from . import puppet_ui

            mods = [m for m in row.obj.modifiers if layerfx.kind_of(m) in puppet_ui.LABELS]
            if mods:
                chosen = next((m for m in mods if m.name == previous.get("modifier")), mods[-1])
                state.update(uid=row.name, points=[], rig=layerfx.kind_of(chosen), modifier=chosen.name)
                return
    # A half-drawn path / missing controller is never an invisible modal tool.
    p.tool = ""


def reconcile(scene):
    if not scene.bae.tool:
        return
    row = model.active(scene)
    if not row or not row.obj or row.locked or state.get("uid") != row.name:
        stop(scene)
        return
    if (
        scene.bae.tool in {"CORNER", "PUPPET"}
        and state.get("modifier")
        and not row.obj.modifiers.get(state["modifier"])
    ):
        stop(scene)


def remove_selected(ctx, r, tags):
    if not r or r.locked or not r.obj:
        raise ValueError("请选择未锁定的图层")
    if not tags or not deform.remove_pins(r, tags):
        raise ValueError("请先选中要删除的图钉")
    if state.get("uid") == r.name:
        state["selected"] = set(state.get("selected", ())) - set(tags)
    canvas.key_selection.clear()
    finish(ctx, sync=False)


def focus_pin(scene, r, tag):
    if r.locked or not r.obj or tag not in dict(deform.pin_channels(r.obj)):
        return
    if scene.bae.focus != r.name:
        model.select(scene, r)
    if scene.bae.tool != "PIN" or state.get("uid") != r.name:
        previous = r.expanded
        previous_scroll = scene.bae.scroll
        hidden = r.hidden_props
        activate(scene, "PIN")
        r.expanded = previous
        r.hidden_props = hidden
        scene.bae.scroll = previous_scroll
    state["selected"] = {tag}


def activate(scene, tool, modifier=""):
    r = model.active(scene)
    if (
        scene.bae.tool == tool
        and state.get("modifier", "") == modifier
        and r
        and state.get("uid") == r.name
    ):
        stop(scene)
        return
    m = r.obj.modifiers.get(modifier) if r and r.obj and modifier else None
    text_path = tool == "CORNER" and m and layerfx.kind_of(m) == "PATH_TEXT"
    if (
        not r
        or not r.obj
        or r.locked
        or (
            not text_path
            and (
                (r.kind not in deform.SUPPORTED and not (tool == "PEN" and r.kind == "ADJUST"))
                or r.obj.type != "MESH"
            )
        )
    ):
        raise ValueError("请先选择未锁定的图片、视频、纯色或平面形状图层")
    if tool == "POINT":
        channel = animation.resolve(r, modifier)
        if not channel:
            raise ValueError("找不到这个位置参数")
        if channel.label == "定位点":
            from . import feature_edits

            feature_edits.manual(r, modifier)
    if tool == "CORNER":
        mod = r.obj.modifiers.get(modifier)
        if not mod or layerfx.kind_of(mod) not in layerfx.CORNERS | {"PATH_TEXT"} or not mod.show_viewport:
            raise ValueError("请先启用所选的变形效果")
    state.clear()
    state.update(
        uid=r.name, points=[], tangents=[], modifier=modifier, append=tool == "PEN" and modifier == "NEW"
    )
    scene.bae.pointer = "SELECT"
    scene.bae.tool = tool
    r.expanded = {"PIN": "I", "CORNER": "E", "PEN": "V", "POINT": "E"}[tool]
    r.hidden_props = ""
    if r.expanded == "E":
        from . import property_groups as groups

        groups.reveal(r, "m:" + modifier if tool == "CORNER" else groups.item_id(modifier))
    scene.bae.scroll = scene.bae.layers.find(r.name) * 22
    canvas.status["text"] = {
        "PIN": "单击添加，拖动变形，Shift 多选，Delete 删除",
        "PEN": "单击画直线，拖出曲线，回车闭合",
        "CORNER": "拖动四角，回车完成",
        "POINT": "单击或拖动定位，回车完成",
    }[tool]
    if tool == "CORNER" and layerfx.kind_of(mod) in {warp.BEZIER, warp.MESH, "PATH_TEXT"}:
        canvas.status["text"] = "拖动顶点或切点，回车完成"
    if tool == "CORNER" and layerfx.kind_of(mod) == warp.LIQUID:
        canvas.status["text"] = "按住画笔在图层上涂抹，回车完成"
    workspace.redraw()


def current(ctx):
    if not workspace.here(ctx) or not ctx.scene.bae.tool or not ctx.area or ctx.area.type != "VIEW_3D":
        return None
    r = model.active(ctx.scene)
    if r and r.obj and r.name == state.get("uid") and not r.locked:
        if ctx.scene.bae.tool == "CORNER" and not r.obj.modifiers.get(state.get("modifier", "")):
            return None
        return r
    return None


def surface_matrix(ctx, obj):
    row = ctx.scene.bae.layers.get(obj.get("bae_id", ""))
    if row and row.is_2d:
        from . import layer_space

        return layer_space.view_matrix(ctx, row)
    if not (row and row.kind == "COMP" and row.source and obj.type == "MESH" and ctx.scene.camera):
        return obj.matrix_world
    # Collapsed effects operate in the projected camera frame, including
    # before the first pen point has created a closed mask.
    from mathutils import Matrix

    scene = ctx.scene
    graph = ctx.evaluated_depsgraph_get()
    cam = scene.camera.evaluated_get(graph)
    lens = cam.calc_matrix_camera(
        graph,
        x=scene.render.resolution_x,
        y=scene.render.resolution_y,
        scale_x=scene.render.pixel_aspect_x,
        scale_y=scene.render.pixel_aspect_y,
    )
    inverse = lens.inverted_safe()
    origin = inverse @ Vector((0.0, 0.0, 0.0, 1.0))
    divisor = origin.w or 1.0
    center = origin.xyz / divisor
    w, h = deform.bounds(obj)
    scale = (inverse[0][0] * 2.0 / (w * divisor), inverse[1][1] * 2.0 / (h * divisor), 1.0, 1.0)
    return cam.matrix_world @ Matrix.Translation(center) @ Matrix.Diagonal(scale)


def anchor(obj):
    mod, key = animation.anchor_info(obj)
    return getattr(mod.properties.inputs, key).value.copy() if mod else Vector((0, 0, 0))


class MaskSurface:
    """Project and pick on the evaluated mesh with exactly its texture coordinates."""

    def __init__(self, mesh, size, offset, transform=None):
        w, h = size
        uv = mesh.uv_layers.active.uv
        raw = [Vector(((v.vector.x - 0.5) * w, (v.vector.y - 0.5) * h, 0)) for v in uv]
        moved = [mesh.vertices[loop.vertex_index].co for loop in mesh.loops]
        if transform is not None:
            moved = [transform @ pt for pt in moved]
        moved = [pt + offset for pt in moved]
        self.indices = [tuple(face.loops) for face in mesh.loop_triangles]
        self.surfaces = (raw, moved)
        self.bvh = tuple(
            BVHTree.FromPolygons(points, self.indices, all_triangles=True) for points in self.surfaces
        )

    def convert(self, point, reverse=False):
        index = int(reverse)
        pos = Vector((point[0], point[1], 0))
        near, _, face, _ = self.bvh[index].find_nearest(pos)
        if face is None:
            return pos
        a, b, c = self.indices[face]
        src, dst = self.surfaces[index], self.surfaces[1 - index]
        # Pen handles may extend beyond the artwork. Keep the outside distance.
        mapped = barycentric_transform(near, src[a], src[b], src[c], dst[a], dst[b], dst[c])
        return mapped + (pos - near)


def mask_surface(ctx, obj):
    if ctx.scene.bae.tool not in {"PEN", "POINT"} and ctx.scene.bae.pointer != "BRUSH":
        return None
    mod = deform.pin_modifier(obj)
    corners = [m for m in layerfx.corners(obj) if m.show_viewport]
    if not (mod and mod.show_viewport) and not corners:
        return None
    offset = anchor(obj)
    key = (
        obj.as_pointer(),
        ctx.scene.frame_current_final,
        tuple(offset),
        tuple(tuple(ch.values()) for _, ch in deform.pin_channels(obj)),
        tuple(tuple(ch.values()) for m in corners for _, ch in materials.mod_controls(m)),
    )
    if state.get("surface_key") != key:
        evaluated = obj.evaluated_get(ctx.evaluated_depsgraph_get())
        mesh = evaluated.data
        if not mesh or not mesh.uv_layers.active or not mesh.polygons:
            return None
        world = surface_matrix(ctx, obj)
        row = ctx.scene.bae.layers.get(obj.get("bae_id", ""))
        xform = world.inverted_safe() @ obj.matrix_world if row and row.kind == "COMP" else None
        state["surface"] = MaskSurface(mesh, deform.bounds(obj), offset, xform)
        state["surface_key"] = key
    return state["surface"]


def project(ctx, obj, p):
    surface = mask_surface(ctx, obj)
    if surface:
        p = surface.convert(p)
    world = surface_matrix(ctx, obj) @ (Vector((p[0], p[1], 0)) - anchor(obj))
    return location_3d_to_region_2d(ctx.region, ctx.region_data, world)


def unproject(ctx, obj, x, y):
    xy = (x - ctx.region.x, y - ctx.region.y)
    origin = region_2d_to_origin_3d(ctx.region, ctx.region_data, xy)
    direction = region_2d_to_vector_3d(ctx.region, ctx.region_data, xy)
    inv = surface_matrix(ctx, obj).inverted_safe()
    local = inv @ origin + anchor(obj)
    ray = inv.to_3x3() @ direction
    if abs(ray.z) < 1e-7:
        return None
    t = -local.z / ray.z
    p = local + t * ray
    surface = mask_surface(ctx, obj)
    if surface:
        p = surface.convert(p, reverse=True)
    return p.x, p.y


def handles(ctx, r):
    if ctx.scene.bae.tool == "PIN":
        yield from deform.pin_channels(r.obj)
    elif ctx.scene.bae.tool == "POINT":
        tag = state.get("modifier", "")
        ch = animation.resolve(r, tag)
        if ch:
            yield tag, ch
    elif ctx.scene.bae.tool == "CORNER":
        mod = r.obj.modifiers.get(state.get("modifier", ""))
        if mod and mod.show_viewport:
            yield from list(materials.mod_controls(mod))[:4]
    else:
        n = editing_mask(r)
        if n:
            for key, ch in deform.mask_channels(r.obj):
                if paths.visible(n, key) and key.split(":")[-1].isdecimal() and ":handle:" not in key:
                    yield key, ch


def surface_modifier(ctx, r):
    if ctx.scene.bae.tool == "CORNER":
        mod = r.obj.modifiers.get(state.get("modifier", ""))
        if mod and mod.show_viewport and layerfx.kind_of(mod) in {warp.BEZIER, warp.MESH, "PATH_TEXT"}:
            return mod
    return None


def surface_projection(ctx, obj):
    matrix = ctx.region_data.perspective_matrix @ surface_matrix(ctx, obj)
    offset = anchor(obj)
    w, h = ctx.region.width * 0.5, ctx.region.height * 0.5

    def project_point(pt):
        p = matrix @ Vector((pt.x - offset.x, pt.y - offset.y, -offset.z, 1))
        if p.w > 1e-9:
            return Vector((w * (1 + p.x / p.w), h * (1 + p.y / p.w)))

    return project_point


def draw_grid(c, ctx, r, m):
    project_point = surface_projection(ctx, r.obj)
    dims = m.node_group.get("bae_grid", (1, 1))
    segments = max(3, min(22, 60 // max(dims)))

    def xy(p):
        out = project_point(p)
        return c.coords(*out) if out is not None else None

    for curve in warp.curves(m):
        prev = xy(curve[0])
        for i in range(1, segments + 1):
            current = xy(warp.cubic(*curve, i / segments))
            if current and prev:
                c.line(*prev, *current, "102945cc", 2.1)
                c.line(*prev, *current, "85caff", 0.9)
            prev = current
    controls = list(warp.points(m))
    for tag, pt, base in controls:
        if base is not None:
            a, b = xy(pt), xy(base)
            if a and b:
                c.line(*a, *b, "fbc95b", 1)
    for tag, pt, base in controls:
        coord = xy(pt)
        if not coord:
            continue
        x, y = coord
        if base is not None:
            c.dot(x, y, 3.6, "252123")
            c.dot(x, y, 2.6, "ffd576")
        else:
            selected = tag in state.get("selected", ())
            size = 4 if max(dims) < 12 else 2.3
            c.rect(x - size - 1, y - size - 1, 2 * size + 2, 2 * size + 2, "102338")
            c.rect(x - size, y - size, 2 * size, 2 * size, "ffdb86" if selected else "80c7fc")
            if not selected:
                c.rect(x - size / 2, y - size / 2, size, size, "17324c")


def begin_surface_edit(op, m, tag, pos, shift):
    t = m.node_group
    knot = None
    if tag.startswith("warp:"):
        i = int(tag.rsplit(":", 1)[1])
        knot = i // 5
        t["bae_active_knot"] = knot
    selected = state.get("selected", [])
    if not shift and tag not in selected:
        selected = []
    if tag not in selected:
        selected.append(tag)
    tags = [key for key, pt, base in warp.points(m) if base is None and key in selected]
    if tag not in tags:
        tags = [tag]
    state["selected"] = tags
    if layerfx.kind_of(m) == "PATH_TEXT":
        tags = tags + [
            key
            for key, pt, parent in warp.points(m)
            if parent is not None
            and any(anchor in tags and start == parent for anchor, start, _ in warp.points(m))
        ]
    elif knot is None:
        edges = [key for key, ch in list(materials.mod_controls(m))[:12]]
        for key in list(tags):
            ix = edges.index(key)
            if ix % 3 == 0:
                tags = tags + [edges[ix - 1], edges[ix + 1]]
    begin_drag(op, model.active(bpy.context.scene), tags, pos)


def begin_drag(op, r, tags, pos):
    op.grid_edit = {}
    op.grid_start = Vector(pos)
    op.changed = False
    for key in tags:
        ch = animation.resolve(r, key)
        if ch and not ch.drivers():
            op.grid_edit[key] = Vector(ch.values())


def pin_selection(r):
    keys = canvas.key_selection
    if keys:
        return {tag for uid, tag, _ in keys if uid == r.name and tag.startswith("pin:")}
    return set(state.get("selected", []))


def select_pin(r, tag, shift):
    chosen = pin_selection(r)
    if shift:
        chosen.symmetric_difference_update({tag})
    elif tag not in chosen:
        chosen = {tag}
    canvas.key_selection.clear()
    state["selected"] = chosen
    return chosen


def delete_pins(ctx, event):
    # A pin tool keystroke must never fall through to deleting the whole layer.
    r = model.active(ctx.scene)
    if (
        not r
        or not r.obj
        or r.locked
        or state.get("uid") != r.name
        or ctx.scene.bae.tool != "PIN"
        or event.is_repeat
    ):
        return {"CANCELLED"}
    channels = dict(deform.pin_channels(r.obj))
    chosen = pin_selection(r).intersection(channels)
    if not chosen:
        return {"CANCELLED"}
    time = ctx.scene.frame_current_final
    keys = canvas.key_selection
    only_key = len(keys) == 1 and len(chosen) == 1 and not keys.target
    tag = next(iter(chosen))
    if only_key and abs(next(iter(keys))[2] - time) < animation.EPSILON and len(channels[tag].times()) > 1:
        channels[tag].delete(time)
        state["selected"] = chosen
        ctx.scene.frame_set(ctx.scene.frame_current, subframe=ctx.scene.frame_subframe)
    else:
        try:
            remove_selected(ctx, r, chosen)
        except ValueError as exc:
            canvas.status["text"] = str(exc)
            workspace.redraw(ctx)
            return {"CANCELLED"}
        return {"FINISHED"}
    keys.clear()
    finish(ctx, sync=False)
    return {"FINISHED"}


def move_surface(op, ctx, r, event):
    cancel = event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}
    release = event.type == "LEFTMOUSE" and event.value == "RELEASE"
    if event.type == "MOUSEMOVE" or cancel or release:
        delta = Vector((0, 0))
        if not cancel:
            pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
            if not pos:
                return {"CANCELLED"} if release else {"RUNNING_MODAL"}
            delta = Vector(pos) - op.grid_start
        op.changed = delta.length > 1e-7
        for key, initial in op.grid_edit.items():
            ch = animation.resolve(r, key)
            if ch:
                for i, v in enumerate(initial + delta):
                    ch.set(i, v)
                if release and op.changed and ch.fcurves():
                    for curve in ch.fcurves():
                        ch.insert(ctx.scene.frame_current, curve.array_index)
        workspace.redraw(ctx)
    if release or cancel:
        if release and not op.changed and getattr(op, "single_pin", None):
            state["selected"] = {op.single_pin}
        finish(ctx, sync=False)
        return {"FINISHED"} if release and op.changed else {"CANCELLED"}
    return {"RUNNING_MODAL"}


def mask_outline(mask, index):
    """Evaluate the same contour samples as the layer material in local units."""

    def read(i, label):
        p = paths.socket(mask, index, f"{label} {i + 1}")
        return Vector(p.default_value[:2]) if p else None

    points = []
    for a, b, t in paths.samples(paths.count(mask, index)):
        p, q = read(a, "蒙版点"), read(b, "蒙版点")
        if not t or not b and not paths.is_closed(mask, index):
            points.append(p.lerp(q, t))
            continue
        arm = read(a, "手柄")
        label, sign = paths.incoming(mask, index, b)
        other = read(b, label)
        pt = p.lerp(q, t * t * (3 - 2 * t) if arm is not None or other is not None else t)
        if arm is not None:
            pt += arm * (3 * t * (1 - t) ** 2)
        if other is not None:
            pt += other * (sign * 3 * t * t * (1 - t))
        points.append(pt)
    return points


def smear_guide(r, ch):
    if not ch or ch.label != "蒙版位移":
        return None
    fx = getattr(ch.holder, "node", None)
    if not fx or fx.get("kind") != "SMEAR":
        return None
    mask = deform.mask_node(r.obj)
    if not mask:
        return None

    def outline(label):
        attr = "bae_target_" + label
        key = fx.get(attr, fx.node_tree.get(attr, ""))
        i = next((i for i in paths.indices(mask) if paths.record(i) == key), None)
        return mask_outline(mask, i) if i is not None else []

    source = outline("源蒙版")
    if not source:
        return None
    center = sum(source, Vector((0, 0))) / len(source)
    end = center + Vector(ch.values()[:2])
    angle = math.radians(fx.inputs["蒙版旋转"].default_value)
    k = fx.inputs["蒙版缩放"].default_value * 0.01
    u, v = k * math.cos(angle), k * math.sin(angle)
    target = []
    for pt in source:
        x, y = pt - center
        target.append(end + Vector((u * x - v * y, v * x + u * y)))
    return center, end, source, target, outline("边界蒙版")


def draw_smear(c, ctx, r, guide):
    center, end, source, target, bound = guide
    for outline, col in ((bound, "71bdfa"), (source, "ff8787"), (target, "ffd26f")):
        screen = [project(ctx, r.obj, pt) for pt in outline]
        for a, b in zip(screen, screen[1:] + screen[:1]):
            if a is not None and b is not None:
                segment = (*c.coords(*a), *c.coords(*b))
                c.line(*segment, "141619a0", 2.4)
                c.line(*segment, col, 1.0)
    a, b = project(ctx, r.obj, center), project(ctx, r.obj, end)
    if a is not None and b is not None:
        c.line(*c.coords(*a), *c.coords(*b), "ffcd73a8", 1)
        c.dot(*c.coords(*a), 3.2, "ff8787")


def projected(ctx, r):
    m = surface_modifier(ctx, r)
    if m:
        to_view = surface_projection(ctx, r.obj)
        for key, p, base in warp.points(m):
            result = to_view(p)
            if result is not None:
                yield key, result
        return
    pts = []
    for k, ch in handles(ctx, r):
        guide = smear_guide(r, ch) if ctx.scene.bae.tool == "POINT" else None
        pts.append((k, guide[1] if guide else ch.values()))
    if ctx.scene.bae.tool == "PEN" and not pts:
        pts = [(None, p) for p in state.get("points", [])]
    for key, p in pts:
        result = project(ctx, r.obj, p)
        if result is not None:
            yield key, result


def editing_mask(r):
    return None if state.get("append") else deform.mask_node(r.obj)


def path_geometry(r):
    n = editing_mask(r)
    if not n:
        return list(map(Vector, state.get("points", []))), list(map(Vector, state.get("tangents", [])))
    return mask_geometry(n)


def mask_geometry(n):
    pts = []
    tangents = []
    which = paths.selected(n)
    for i in range(paths.count(n, which)):
        pts.append(Vector(paths.socket(n, which, f"蒙版点 {i + 1}").default_value[:2]))
        socket = paths.socket(n, which, f"手柄 {i + 1}")
        tangents.append(Vector(socket.default_value[:2]) if socket else Vector((0, 0)))
    return pts, tangents


def in_handles(n, tangents):
    if not n:
        return [-t for t in tangents]
    i = paths.selected(n)
    arms = []
    for j, t in enumerate(tangents):
        label, factor = paths.incoming(n, i, j)
        if label == "手柄":
            arms.append(t * factor)
        else:
            arms.append(Vector(paths.socket(n, i, f"入手柄 {j + 1}").default_value[:2]))
    return arms


def pen_handles(ctx, r):
    pts, tangents = path_geometry(r)
    entering = in_handles(editing_mask(r), tangents)
    for i, (p, tangent) in enumerate(zip(pts, tangents)):
        for sign, offset in ((1, tangent), (-1, entering[i])):
            if offset.length < 1e-6:
                continue
            xy = project(ctx, r.obj, p + offset)
            if xy is not None:
                yield i, p, sign, xy


def segments(ctx, r):
    pts, tangents = path_geometry(r)
    n = editing_mask(r)
    entering = in_handles(n, tangents)
    closed = bool(n and paths.is_closed(n, paths.selected(n)))
    projected_surface = mask_surface(ctx, r.obj)
    for i in range(len(pts) - (0 if closed else 1)):
        j = (i + 1) % len(pts)
        a, b = pts[i], pts[j]
        ha, hb = tangents[i], -entering[j]
        start = project(ctx, r.obj, a)
        curved = ha.length + hb.length > 1e-6
        steps = deform.CURVE_STEPS if curved or projected_surface else 1
        for step in range(1, steps + 1):
            p = b
            if step < steps:
                if curved:
                    u, v, w = deform.bezier_weights(step)
                    p = a + (b - a) * u + ha * v + hb * w
                else:
                    p = a.lerp(b, step / steps)
            end = project(ctx, r.obj, p)
            if start is not None and end is not None:
                yield i, start, end, step, steps
            start = end


def nearest_segment(lines, xy, radius):
    best = None
    for j, a, b, step, steps in lines:
        d = b - a
        t = max(0, min(1, (xy - a).dot(d) / max(1e-8, d.length_squared)))
        q = a + t * d
        dist = (q - xy).length
        if dist < radius:
            radius = dist
            best = (j, (step - 1 + t) / steps, q)
    return best


def parameter(ctx, r, j, t, pos):
    # Perspective, mesh pins and corner pin can change distances on screen.
    # Refine the time on the source curve at the unprojected pointer.
    pts, arms = path_geometry(r)
    inside = in_handles(editing_mask(r), arms)
    k = (j + 1) % len(pts)
    a, b = pts[j], pts[k]
    v, w = arms[j], inside[k]
    delta = b - a
    if v.length + w.length < 1e-6:
        return max(0.0001, min(0.9999, (Vector(pos) - a).dot(delta) / max(delta.length_squared, 1e-8)))
    for _ in range(5):
        u = 1 - t
        point = a + delta * (t * t * (1 + 2 * u)) + 3 * t * u * (v * u + w * t)
        tangent = 6 * t * u * delta + 3 * u * (1 - 3 * t) * v + 3 * t * (2 - 3 * t) * w
        if tangent.length_squared < 1e-9:
            break
        step = (Vector(pos) - point).dot(tangent) / tangent.length_squared
        t = max(0.0001, min(0.9999, t + max(-0.05, min(0.05, step))))
    return t


def draw_path(c, ctx, r):
    lines = list(segments(ctx, r))
    for _, start, end, _, _ in lines:
        segment = (*c.coords(*start), *c.coords(*end))
        c.line(*segment, "102a45", 3)
        c.line(*segment, "7bc8ff", 1.25)
    near_arm = False
    hover = state.get("pen_hover")
    radius = 12 * ctx.preferences.system.ui_scale
    for _, vertex, _, xy in pen_handles(ctx, r):
        p = project(ctx, r.obj, vertex)
        if p is not None:
            if hover and (xy - hover).length < radius:
                near_arm = True
            x, y = c.coords(*xy)
            c.line(*c.coords(*p), x, y, "ffcb68", 1)
            c.dot(x, y, 4, "382f1d")
            c.dot(x, y, 2.9, "ffcb68")
    if not hover or near_arm or not editing_mask(r):
        return
    minus = any((xy - hover).length < radius for tag, xy in projected(ctx, r))
    if minus or nearest_segment(lines, hover, radius * 0.65):
        x, y = c.coords(*hover)
        x, y = x + 14, y + 12
        c.rect(x - 6, y - 6, 12, 12, "0a162c")
        c.rect(x - 4, y - 1, 8, 2, "e1f2ff")
        if not minus:
            c.rect(x - 1, y - 4, 2, 8, "e1f2ff")


def brush_modifier(r):
    m = r.obj.modifiers.get(state.get("modifier", ""))
    if m and m.show_viewport and layerfx.kind_of(m) == warp.LIQUID:
        return m
    return None


def brush_hover(ctx, event):
    r = current(ctx)
    if r and ctx.scene.bae.tool == "PEN":
        state["pen_hover"] = (
            None
            if (event.ctrl or event.alt or event.shift)
            else Vector((event.mouse_region_x, event.mouse_region_y))
        )
        ctx.area.tag_redraw()
    elif r and brush_modifier(r):
        state["cursor"] = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
        ctx.area.tag_redraw()


def draw():
    ctx = bpy.context
    if ctx.region_data and workspace.here(ctx) and not ctx.scene.bae.tool:
        from . import tracking

        tracking.draw(ctx, model.active(ctx.scene))
    r = current(ctx)
    if not r or not ctx.region_data:
        return
    pen = ctx.scene.bae.tool == "PEN"
    if ctx.scene.bae.tool == "PUPPET":
        from . import puppet_ui

        puppet_ui.overlay(ctx, r)
        return
    c = canvas.Canvas(ctx, "POINTS")
    corner = ctx.scene.bae.tool == "CORNER"
    m = surface_modifier(ctx, r)
    brush = brush_modifier(r)
    pin = ctx.scene.bae.tool == "PIN"
    active_pins = pin_selection(r) if pin else set()
    if brush:
        from . import liquify

        brush_message = liquify.draw(c, brush, state, surface_projection(ctx, r.obj))
        points = []
    elif m:
        draw_grid(c, ctx, r, m)
        points = []
    else:
        locations = list(projected(ctx, r))
        points = [c.coords(*xy) for _, xy in locations]
    guide = None
    if ctx.scene.bae.tool == "POINT":
        guide = smear_guide(r, animation.resolve(r, state.get("modifier", "")))
        if guide:
            draw_smear(c, ctx, r, guide)
    if pen:
        draw_path(c, ctx, r)
    elif corner and len(points) == 4:
        for a, b in ((0, 1), (1, 3), (3, 2), (2, 0)):
            c.line(*points[a], *points[b], "102a45", 2.5)
            c.line(*points[a], *points[b], "7bc8ff", 1)
    for i, (x, y) in enumerate(points):
        if ctx.scene.bae.tool == "POINT":
            for size, col in ((5, "102338"), (3, "ffd26f" if guide else "79bfff")):
                c.dot(x, y, size, col)
            for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                for width, col in ((3, "102338"), (1, "82c5ff")):
                    c.line(x + dx * 5, y + dy * 5, x + dx * 12, y + dy * 12, col, width)
        elif corner:
            c.rect(x - 5, y - 5, 10, 10, "102338")
            c.rect(x - 4, y - 4, 8, 8, "80c7fc")
            c.rect(x - 2, y - 2, 4, 4, "17324c")
        elif pen:
            c.rect(x - 4, y - 4, 8, 8, "122334")
            c.rect(x - 3, y - 3, 6, 6, "ffcb68" if i == 0 else "8fd5ff")
        else:
            selected = locations[i][0] in active_pins
            c.dot(x, y, 6.2, "332518")
            c.dot(x, y, 5.1, "ffbd45")
            c.dot(x, y, 2 if selected else 3.6, "fff6dc" if selected else "51361b")
    if pen:
        message = (
            f"{paths.title(paths.selected(editing_mask(r)))}  ·  点线加点  ·  点顶点删除  ·  Alt 转换  ·  Shift 另画"
            if editing_mask(r)
            else "单击定点  ·  拖出曲线  ·  回车闭合  ·  Shift 回车保留开放路径"
        )
    elif ctx.scene.bae.tool == "POINT":
        ch = animation.resolve(r, state.get("modifier", ""))
        message = (
            "红色为源蒙版  ·  拖动黄色中心定位"
            if guide
            else (ch.label if ch else "") + "  ·  单击或拖动定位  ·  回车完成"
        )
    elif brush:
        message = brush_message
    elif m:
        message = "拖动顶点或切点  ·  Shift 多选  ·  回车完成"
    elif corner:
        message = "拖动四角  ·  回车完成  ·  Esc 退出"
    else:
        message = "单击放置  ·  拖动打帧  ·  Shift 多选  ·  Ctrl 单击删除  ·  Esc 退出"
    width = min(389 if pin else 350 if pen else 254, ctx.region.width / c.scale - 24)
    c.rect(12, 48, width, 22, "151515d8")
    c.label(22, 59, message, canvas.TEXT, 10.8, width - 18)
    c.finish()


def move_point(op, ch, pos):
    if getattr(op, "point_origin", None) is not None:
        pos = Vector(pos) - op.point_origin
    for i, value in enumerate(pos):
        ch.set(i, value)
    if op.armed:
        ch.auto(op.time, 0)
        if len(ch.fcurves()) < len(ch.indices):
            ch.auto(op.time, 1)
    op.changed = True


class BAE_OT_points(bpy.types.Operator):
    bl_idname = "bae.points"
    bl_label = "编辑蒙版、图钉和四角"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, ctx):
        return bool(current(ctx) and ctx.region_data)

    def invoke(self, ctx, event):
        c = canvas.current(ctx)
        if (
            event.type == "LEFTMOUSE"
            and c
            and c.role == "PREVIEW"
            and c.find(*c.coords(event.mouse_region_x, event.mouse_region_y))
        ):
            return {"PASS_THROUGH"}
        r = current(ctx)
        pen = ctx.scene.bae.tool == "PEN"
        if event.type in {"ESC", "RIGHTMOUSE"}:
            stop(ctx.scene)
            return {"CANCELLED"}
        if event.type == "BACK_SPACE":
            if ctx.scene.bae.tool == "PIN":
                return delete_pins(ctx, event)
            if state["points"]:
                state["points"].pop()
                if state.get("tangents"):
                    state["tangents"].pop()
            workspace.redraw(ctx)
            return {"CANCELLED"}
        if ctx.scene.bae.tool == "PUPPET":
            from . import puppet_ui

            try:
                return puppet_ui.invoke(self, ctx, r, event)
            except ValueError as exc:
                self.report({"WARNING"}, str(exc))
                return {"CANCELLED"}
        pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
        if pos is None:
            return {"CANCELLED"}
        m = brush_modifier(r)
        if m:
            from . import liquify

            if event.type in {"RET", "NUMPAD_ENTER"}:
                stop(ctx.scene)
                return {"CANCELLED"}
            if event.alt:
                state["clone"] = pos
                workspace.redraw(ctx)
                return {"CANCELLED"}
            try:
                self.stroke = liquify.Stroke(m, pos, state.get("clone"))
            except ValueError as exc:
                self.report({"WARNING"}, str(exc))
                return {"CANCELLED"}
            self.timer = None
            if self.stroke.tool in liquify.REPEAT:
                self.timer = ctx.window_manager.event_timer_add(1 / 25, window=ctx.window)
            state["cursor"] = pos
            self.stroke.move(pos, True)
            ctx.window_manager.modal_handler_add(self)
            return {"RUNNING_MODAL"}
        self.tag = ""
        self.drawing = False
        self.handle_sign = 0
        self.split = None
        arm = None
        closest = 12 * ctx.preferences.system.ui_scale
        close_path = event.type in {"RET", "NUMPAD_ENTER"}
        if pen and event.shift and not close_path and editing_mask(r):
            state["append"] = True
        if not close_path:
            for i, (tag, xy) in enumerate(projected(ctx, r)):
                dist = (xy - Vector((event.mouse_region_x, event.mouse_region_y))).length
                if dist < closest:
                    closest = dist
                    if tag:
                        self.tag = tag
                    elif i == 0 and len(state["points"]) >= 3:
                        close_path = True
            if pen and editing_mask(r):
                for i, vertex, sign, xy in pen_handles(ctx, r):
                    d = (xy - Vector((event.mouse_region_x, event.mouse_region_y))).length
                    if d < closest:
                        arm = (i, vertex, sign)
                        closest = d
                if arm:
                    i, self.center, side = arm
                    n = editing_mask(r)
                    which = paths.selected(n)
                    if event.alt and paths.split_arm(r, which, i):
                        self.split = (which, i)
                    self.tag, self.handle_sign = paths.arm_key(n, which, i, side)
                if not arm:
                    state.pop("pen_hover", None)
                    self.press_xy = Vector((event.mouse_x, event.mouse_y))
                    self.pen_mode = ""
                    self.pen_started = False
                    j = int(self.tag.rsplit(":", 1)[1]) if self.tag else None
                    t = 0.5
                    if j is None:
                        xy = Vector((event.mouse_region_x, event.mouse_region_y))
                        hit = nearest_segment(segments(ctx, r), xy, closest * 0.65)
                        if hit:
                            j, t, _ = hit
                            t = parameter(ctx, r, j, t, pos)
                            self.pen_mode = (
                                "MOVE" if event.ctrl and event.alt else "BEND" if event.ctrl else "INSERT"
                            )
                    elif event.alt:
                        self.pen_mode = "MOVE" if event.ctrl else "CONVERT"
                    else:
                        self.pen_mode = "VERTEX" if event.ctrl else "DELETE"
                    if self.pen_mode in {"MOVE", "BEND", "CONVERT", "INSERT"}:
                        from . import path_edit

                        try:
                            if self.pen_mode == "INSERT":
                                path_edit.insert(r, j, t)
                                finish(ctx, sync=False)
                                return {"FINISHED"}
                            self.pen_gesture = path_edit.Gesture(
                                r, ctx.scene.frame_current, self.pen_mode, j, pos, t
                            )
                        except ValueError as ex:
                            self.report({"WARNING"}, str(ex))
                            return {"CANCELLED"}
                        ctx.window_manager.modal_handler_add(self)
                        return {"RUNNING_MODAL"}
        if ctx.scene.bae.tool == "POINT" and not close_path:
            self.tag = state.get("modifier", "")
        if self.tag:
            surface = surface_modifier(ctx, r)
            if surface or ctx.scene.bae.tool == "PIN":
                if surface:
                    begin_surface_edit(self, surface, self.tag, pos, event.shift)
                else:
                    if event.ctrl or event.oskey:
                        remove_selected(ctx, r, [self.tag])
                        return {"FINISHED"}
                    self.single_pin = None if event.shift else self.tag
                    chosen = select_pin(r, self.tag, event.shift)
                    begin_drag(self, r, chosen if self.tag in chosen else (), pos)
                workspace.redraw(ctx)
                if not self.grid_edit:
                    return {"CANCELLED"}
                ctx.window_manager.modal_handler_add(self)
                return {"RUNNING_MODAL"}
            ch = animation.resolve(r, self.tag)
            if not ch:
                return {"CANCELLED"}
            self.old = ch.values()
            self.changed = False
            self.time = ctx.scene.frame_current
            self.previous = [
                (fc.array_index, pt.co.y, pt.interpolation) for fc, pt in ch.keys_at(self.time)
            ]
            self.armed = bool(ch.fcurves())
            if ctx.scene.bae.tool == "POINT":
                guide = smear_guide(r, ch)
                self.point_origin = guide[0] if guide else None
                move_point(self, ch, pos)
                from . import layer_stack

                layer_stack.interactive(ctx, r)
                workspace.redraw(ctx)
            ctx.window_manager.modal_handler_add(self)
            return {"RUNNING_MODAL"}
        if ctx.scene.bae.tool in {"CORNER", "POINT"}:
            if close_path:
                stop(ctx.scene)
                return {"CANCELLED"}
            return {"PASS_THROUGH"}
        try:
            if pen:
                if editing_mask(r):
                    if close_path:
                        stop(ctx.scene)
                    return {"CANCELLED"}
                if close_path:
                    deform.mask(r, state["points"], state["tangents"], closed=not event.shift)
                    state["append"] = False
                    state["points"].clear()
                    state["tangents"].clear()
                else:
                    state["points"].append(pos)
                    state["tangents"].append((0, 0))
                    self.drawing = True
                    self.press_xy = Vector((event.mouse_x, event.mouse_y))
                    ctx.window_manager.modal_handler_add(self)
                    workspace.redraw(ctx)
                    return {"RUNNING_MODAL"}
            else:
                if close_path:
                    stop(ctx.scene)
                    return {"CANCELLED"}
                w, h = deform.bounds(r.obj)
                if abs(pos[0]) > w * 0.5 or abs(pos[1]) > h * 0.5:
                    raise ValueError("请在图层边界内添加图钉")
                key = deform.add_pin(r, pos, ctx.scene.frame_current)
                select_pin(r, key, event.shift)
        except ValueError as ex:
            self.report({"WARNING"}, str(ex))
            return {"CANCELLED"}
        finish(ctx, sync=False)
        return {"FINISHED"}

    def modal(self, ctx, event):
        r = current(ctx)
        if hasattr(self, "stroke"):
            cancel = not r or event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}
            done = event.type == "LEFTMOUSE" and event.value == "RELEASE"
            if done or cancel:
                if self.timer:
                    ctx.window_manager.event_timer_remove(self.timer)
                    self.timer = None
                if cancel:
                    self.stroke.cancel()
                finish(ctx, sync=False)
                return {"CANCELLED"} if cancel or not self.stroke.changed else {"FINISHED"}
            if event.type == "MOUSEMOVE" or (
                self.timer and event.type == "TIMER" and event.timer == self.timer
            ):
                pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
                if pos:
                    self.stroke.move(pos, event.type == "TIMER")
                    state["cursor"] = pos
                    workspace.redraw(ctx)
            return {"RUNNING_MODAL"}
        if hasattr(self, "grid_edit"):
            return move_surface(self, ctx, r, event) if r else {"CANCELLED"}
        if self.drawing and r:
            if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
                state["points"].pop()
                state["tangents"].pop()
                workspace.redraw(ctx)
                return {"CANCELLED"}
            if event.type == "MOUSEMOVE":
                pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
                if pos:
                    dist = (Vector((event.mouse_x, event.mouse_y)) - self.press_xy).length
                    offset = Vector(pos) - Vector(state["points"][-1])
                    state["tangents"][-1] = tuple(offset) if dist >= 4 else (0, 0)
                    workspace.redraw(ctx)
            if event.type == "LEFTMOUSE" and event.value == "RELEASE":
                # An unfinished path is editor state. Closing it creates one undo step.
                return {"CANCELLED"}
            return {"RUNNING_MODAL"}
        if getattr(self, "pen_mode", ""):
            from . import path_edit

            if not r:
                return {"CANCELLED"}
            gest = getattr(self, "pen_gesture", None)
            done = event.type == "LEFTMOUSE" and event.value == "RELEASE"
            if event.type == "MOUSEMOVE":
                if (
                    not self.pen_started
                    and (Vector((event.mouse_x, event.mouse_y)) - self.press_xy).length
                    < 3 * ctx.preferences.system.ui_scale
                ):
                    return {"RUNNING_MODAL"}
                self.pen_started = True
            if gest:
                if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
                    gest.cancel(r)
                    finish(ctx, sync=False)
                    return {"CANCELLED"}
                try:
                    if event.type == "MOUSEMOVE":
                        pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
                        if pos:
                            gest.move(r, pos)
                            from . import layer_stack

                            layer_stack.interactive(ctx, r)
                            workspace.redraw(ctx)
                    if done:
                        if not gest.moved and gest.mode == "CONVERT":
                            gest.move(r)
                        finish(ctx, sync=False)
                        return {"FINISHED"} if gest.moved else {"CANCELLED"}
                except ValueError as ex:
                    gest.cancel(r)
                    self.report({"WARNING"}, str(ex))
                    return {"CANCELLED"}
                return {"RUNNING_MODAL"}
            if done and not self.pen_started and self.pen_mode == "DELETE":
                try:
                    path_edit.remove(r, int(self.tag.rsplit(":", 1)[1]))
                except ValueError as ex:
                    self.report({"INFO"}, str(ex))
                    return {"CANCELLED"}
                finish(ctx, sync=False)
                return {"FINISHED"}
        ch = animation.resolve(r, self.tag) if r else None
        if not ch:
            return {"CANCELLED"}
        if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
            if self.changed:
                if self.previous:
                    for i, val, _ in self.previous:
                        ch.set(i, val)
                        ch.insert(self.time, i)
                    for f, pt in ch.keys_at(self.time):
                        pt.interpolation = next(mode for i, _, mode in self.previous if i == f.array_index)
                elif self.armed:
                    ch.delete(self.time)
                for i, value in enumerate(self.old):
                    ch.set(i, value)
            if self.split and r:
                paths.undo_arm(r, *self.split)
            if self.changed or self.split:
                finish(ctx, sync=False)
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
            if pos:
                if self.handle_sign:
                    pos = (Vector(pos) - self.center) * self.handle_sign
                move_point(self, ch, pos)
                from . import layer_stack

                layer_stack.interactive(ctx, r)
                workspace.redraw(ctx)
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            finish(ctx, sync=False)
            return {"FINISHED"} if self.changed or self.split else {"CANCELLED"}
        return {"RUNNING_MODAL"}


def register():
    global handler
    if bpy.app.background:
        return
    handler = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_PIXEL")
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D", region_type="WINDOW")
        for key in ["LEFTMOUSE", "RIGHTMOUSE", "ESC", "RET", "NUMPAD_ENTER", "BACK_SPACE"]:
            bindings.append(
                (
                    km,
                    km.keymap_items.new(
                        "bae.points",
                        key,
                        "PRESS",
                        head=True,
                        any=key in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"},
                    ),
                )
            )


def unregister():
    global handler
    for km, item in bindings:
        km.keymap_items.remove(item)
    bindings.clear()
    if handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(handler, "WINDOW")
        handler = None
    state.clear()
