# SPDX-License-Identifier: GPL-3.0-or-later
"""Selection handles in the rendered preview and Blender's native transform tools."""

import bpy
from math import atan2, cos, pi, sin, tau
from mathutils import Vector

from . import model

MODE = {"MOVE": "translate", "SPIN": "rotate", "SCALE": "scale"}
NATIVE_POINTERS = {"MOVE", "SPIN", "SCALE"}
TOOLS = {"MOVE": "builtin.move", "SPIN": "builtin.rotate", "SCALE": "builtin.scale"}
_saved_orientation = {}
_saved_shading = {}
_pending_shading = set()


def native_pointer(ctx):
    p = ctx.scene.bae
    row = model.active(ctx.scene)
    return p.pointer in NATIVE_POINTERS and not p.tool and not (row and row.is_2d)


def orientation(scene, row):
    """For newly camera-aligned cards, object LOCAL is their actual XY plane."""
    slot = scene.transform_orientation_slots[0]
    uid = scene.session_uid
    aligned = bool(row and row.obj and row.obj.get("bae_plane_normal"))
    if aligned:
        if uid not in _saved_orientation:
            _saved_orientation[uid] = slot.type
        if slot.type != "LOCAL":
            slot.type = "LOCAL"
    elif uid in _saved_orientation:
        previous = _saved_orientation.pop(uid)
        if slot.type == "LOCAL":
            try:
                slot.type = previous
            except (TypeError, ValueError):
                slot.type = "GLOBAL"


def configure(ctx, area):
    """Enable native widgets only for the explicit Blender transform tools."""
    if not ctx.scene or area.type != "VIEW_3D":
        return
    p = ctx.scene.bae
    row = model.active(ctx.scene)
    enabled = bool(p.show_handles and not p.tool and row and row.obj and not row.locked
                   and row.selected and row.kind != "SOUND" and row.enabled
                   and row.first <= ctx.scene.frame_current < row.end)
    mode = MODE.get(p.pointer) if enabled and not row.is_2d else None
    space = area.spaces.active
    free_view = space.region_3d.view_perspective != "CAMERA"
    # Blender 5.3's rendered camera view can omit the native transform pass.
    # Temporarily use solid editing to guarantee visible, interactive handles;
    # V (SELECT) restores the original render/material preview and AE effects.
    shade_key = ctx.scene.session_uid, space.as_pointer()
    if mode:
        if shade_key not in _saved_shading:
            _saved_shading[shade_key] = space.shading.type, space.shading.color_type
        # Let the native tool group register and draw first. The switch in the
        # next UI tick refreshes Blender's own transform overlay after EEVEE.
        if space.shading.type != "SOLID" and shade_key not in _pending_shading:
            from . import workspace

            _pending_shading.add(shade_key)
            def editing_shading():
                _pending_shading.discard(shade_key)
                c = bpy.context
                if shade_key not in _saved_shading or not workspace.here(c) or c.scene.session_uid != shade_key[0]:
                    return
                target = next((a for a in c.screen.areas if a.type == "VIEW_3D" and a.spaces.active.as_pointer() == shade_key[1]), None)
                if target and c.scene.bae.show_handles and native_pointer(c):
                    target.spaces.active.shading.type = "SOLID"
                    target.tag_redraw()
            workspace.later(editing_shading, .15)
    elif shade_key in _saved_shading:
        _pending_shading.discard(shade_key)
        shading_type, color_type = _saved_shading.pop(shade_key)
        if space.shading.color_type != color_type:
            space.shading.color_type = color_type
        if space.shading.type != shading_type:
            space.shading.type = shading_type
    # Keep native geometry overlays quiet, but leave Blender's own transform
    # draw pass enabled only while an explicit transform tool is active.
    if space.overlay.show_overlays != bool(mode):
        space.overlay.show_overlays = bool(mode)
    if mode:
        for name in ("show_floor", "show_axis_x", "show_axis_y", "show_axis_z", "show_cursor",
                     "show_text", "show_extras", "show_relationship_lines", "show_outline_selected"):
            if hasattr(space.overlay, name) and getattr(space.overlay, name):
                setattr(space.overlay, name, False)
    native_tool = TOOLS.get(p.pointer) if mode else None
    # Blender initializes its tool widget group from the normal View3D tool
    # header/toolbar. They also expose orientation, pivot and native tool
    # options to the user while manipulating the composition.
    for name in ("show_region_header", "show_region_tool_header", "show_region_toolbar"):
        if getattr(space, name) != bool(native_tool):
            setattr(space, name, bool(native_tool))
    if ctx.mode == "OBJECT" and ctx.workspace:
        target = native_tool or "builtin.select_box"
        tool = ctx.workspace.tools.from_space_view3d_mode("OBJECT", create=False)
        if tool is None or tool.idname != target:
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region:
                with bpy.context.temp_override(area=area, region=region):
                    if bpy.ops.wm.tool_set_by_id.poll():
                        bpy.ops.wm.tool_set_by_id(name=target)
    flags = {
        "show_gizmo": bool(mode or free_view),
        "show_gizmo_tool": bool(native_tool), "show_gizmo_context": bool(mode),
        "show_gizmo_navigate": free_view, "show_gizmo_modifier": False,
        "show_gizmo_empty_image": False, "show_gizmo_empty_force_field": False,
        "show_gizmo_light_size": False, "show_gizmo_light_look_at": False,
        "show_gizmo_camera_lens": False, "show_gizmo_camera_dof_distance": False,
        **{f"show_gizmo_object_{name}": mode == name for name in ("translate", "rotate", "scale")},
    }
    for name, value in flags.items():
        if getattr(space, name) != value:
            setattr(space, name, value)
    orientation(ctx.scene, row if mode else None)


def release(scene):
    if scene and scene.session_uid in _saved_orientation:
        orientation(scene, None)


COLORS = ("ff6365", "8ad44f", "449eff")
RADIUS = 29
LENGTH = 86
EDGE = "12171cd5"


def direction(angle):
    return Vector((cos(angle), sin(angle)))


def layout(ctx, row, center):
    from . import layer_space
    if not row.is_2d:
        # Location keys use parent space. Match the displayed axes to the
        # actual P channels even after the layer itself has rotated.
        obj = row.obj
        parent = obj.matrix_world.to_3x3() @ obj.matrix_basis.to_3x3().inverted_safe()
        axes = [parent.col[i].normalized() for i in range(3)]
        view = ctx.region_data.view_matrix.to_3x3()
        projected = [(view @ v).xy for v in axes]
        # A front-facing depth axis collapses to a point. Give the least
        # visible axis a separate drag direction in the widest empty sector.
        order = sorted(range(3), key=lambda i: -projected[i].length)
        angles = {}
        for i in order:
            v = projected[i]
            angle = atan2(v.y, v.x) % tau
            if len(angles) == 2 and (v.length < .32 or any(
                    abs((angle - t + pi) % tau - pi) < .58 for t in angles.values())):
                a, b = sorted(angles.values())
                angle = ((a + b) * .5 + (pi if b - a < pi else 0)) % tau
            angles[i] = angle
        dirs = [direction(angles[i]) for i in range(3)]
        arcs = {}
        ordered = sorted(angles, key=angles.get)
        for j, axis in enumerate(ordered):
            left = angles[ordered[j - 2]]
            gap = (angles[ordered[j - 1]] - left) % tau
            arcs[axis] = (left + gap / 2, min(.66, gap * .5 - .24))
        return dirs, axes, arcs
    view = layer_space.to_view(ctx)
    axes = [view.col[i].xyz.normalized() for i in (0, 1)]
    dirs = [direction(0), direction(pi / 2)]
    arcs = {2: (pi / 4, 0.68)}
    if row.kind not in model.CARDS:
        arcs.update({0: (pi * 1.50, 0.55), 1: (pi, 0.55)})
    return dirs, axes, arcs


def pick(c, xy):
    data = getattr(c, "transform_gizmo", None)
    if not data:
        return ()
    uid, center, dirs, _, arcs, movable = data
    delta = (xy - center) / c.scale
    length = c.axis_length
    if movable:
        for i, d in enumerate(dirs):
            along = d.dot(delta)
            if 10 <= along <= length + 9 and abs(d.x * delta.y - d.y * delta.x) < (
                6 if along > length - 13 else 4.5
            ):
                return ("axis_move", i, uid)
    if abs(delta.length - RADIUS) <= 5:
        angle = atan2(delta.y, delta.x)
        for i, (mid, sweep) in arcs.items():
            if abs((angle - mid + pi) % tau - pi) <= sweep + 0.055:
                return ("axis_rotate", i, uid)
    return ()


def draw(c, ctx, row, center, active, extent):
    dirs, world, arcs = layout(ctx, row, center)
    move = ctx.scene.bae.pointer in {"SELECT", "MOVE"}
    if not row.is_2d and row.obj.rotation_mode in {"QUATERNION", "AXIS_ANGLE"}:
        arcs = {}
    c.transform_gizmo = (row.name, center, dirs, world, arcs, move)
    # Keep the arrowheads clear of the eight existing scale grips.
    length = 55 if row.is_2d else LENGTH
    distances = sorted((pt - center).length / c.scale for pt in extent)
    for d in distances:
        if length - 16 < d < length + 14:
            length = d + 16
    c.axis_length = length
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
            tip = v * length
            for tint, margin in ((EDGE, 0.95), (color, 0)):
                c.line(*pt(v * 7), *pt(tip - v * 7), tint, 1.85 + margin * 2)
                base = tip - v * (10 + margin)
                normal = side * (3.65 + margin)
                c.polygon([pt(tip + v * margin), pt(base - normal), pt(base + normal)], tint)
            x, y = pt(tip + v * 8)
            c.label(x + 0.75, y + 0.75, "XYZ"[i], EDGE, 10.5, align="CENTER")
            c.label(x, y, "XYZ"[i], color, 10.5, align="CENTER")
