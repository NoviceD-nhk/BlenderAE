# SPDX-License-Identifier: GPL-3.0-or-later
"""Native Blender transform gizmos for the AE composition viewport.

Do not approximate real 3D axes with projected or invented screen arrows. The
built-in object gizmos invoke Blender's transform operators and respect its
orientation, snapping, undo, multi-object transform and Auto Keying settings.
"""

import bpy

from . import model

MODE = {"MOVE": "translate", "SPIN": "rotate", "SCALE": "scale"}
NATIVE_POINTERS = {"MOVE", "SPIN", "SCALE"}
TOOLS = {"MOVE": "builtin.move", "SPIN": "builtin.rotate", "SCALE": "builtin.scale"}
_saved_orientation = {}
_saved_shading = {}
_pending_shading = set()


def native_pointer(ctx):
    p = ctx.scene.bae
    return p.pointer in NATIVE_POINTERS and not p.tool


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
    """Set only the composition region's native gizmo switches; never draw a fake handle."""
    if not ctx.scene or area.type != "VIEW_3D":
        return
    p = ctx.scene.bae
    row = model.active(ctx.scene)
    enabled = bool(p.show_handles and not p.tool and row and row.obj and not row.locked
                   and row.selected and row.kind != "SOUND" and row.enabled
                   and row.first <= ctx.scene.frame_current < row.end)
    mode = MODE.get(p.pointer) if enabled else None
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
