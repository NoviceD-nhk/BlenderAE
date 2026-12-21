# SPDX-License-Identifier: GPL-3.0-or-later
"""Native transform gizmo integration and real event-based transform regression."""
import runpy
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, event, gesture, hit
from blender_ae import animation, engine, gizmo, model, paint, toolbar, viewer, workspace, layer_stack

C = bpy.context


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield .12
    assert workspace._ready and not paint.errors, paint.errors
    yield .65
    scene = C.scene
    p = scene.bae
    row = engine.create(scene, "SOLID", "Native axis test")
    model.select(scene, row)
    C.view_layer.update()
    workspace.redraw(C)
    yield .35
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    region = workspace.region(area)
    space = area.spaces.active
    axes = ("translate", "rotate", "scale")

    def flags():
        return tuple(getattr(space, "show_gizmo_object_" + axis) for axis in axes)

    def window(pt):
        return (region.x + round(pt.x), region.y + round(pt.y))

    def point(axis=None):
        mw = row.obj.matrix_world
        with C.temp_override(area=area, region=region):
            a = viewer.screen(C, mw.translation)
            if axis is None:
                return a
            b = viewer.screen(C, mw.translation + mw.to_3x3().normalized().col[axis] * .2)
            return a, (b - a).normalized()

    for mode, expect in [("SELECT",(0,0,0)),("MOVE",(1,0,0)),("SPIN",(0,1,0)),("SCALE",(0,0,1)),("HAND",(0,0,0))]:
        toolbar.choose(C, mode)
        workspace.redraw(C)
        yield .14
        assert flags() == expect, (mode,flags())
        assert space.show_gizmo == bool(sum(expect))
    assert space.shading.type == "RENDERED"
    toolbar.choose(C, "MOVE")
    yield .65
    assert gizmo.native_pointer(C) and space.shading.type == "SOLID"
    # A local camera-facing layer's true local orientation is Blender's slot.
    if row.obj.get("bae_plane_normal"):
        assert scene.transform_orientation_slots[0].type == "LOCAL"
    center,direction=point(0)
    print("NATIVE",tuple(center),tuple(direction),C.preferences.view.gizmo_size,C.preferences.system.ui_scale, "active", C.view_layer.objects.active, "selected", C.selected_objects, "tool", C.workspace.tools.from_space_view3d_mode("OBJECT",create=False).idname, "flags",flags(),space.show_gizmo,space.show_gizmo_tool,space.overlay.show_overlays,"live_stack",bool(layer_stack.current(scene)),flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK/"native-move.png"))
    def native_drag(start, end):
        # Blender's generic gizmo maps CLICK_DRAG, unlike the AE modal tools
        # which begin at PRESS. The first motion initiates the native drag;
        # subsequent move events deliver the transform delta.
        event("MOUSEMOVE", start, "NOTHING")
        yield .15
        event("LEFTMOUSE", start)
        yield .1
        for t in (.25,.55,.8,1):
            pos=tuple(round(start[i]+t*(end[i]-start[i])) for i in (0,1))
            event("MOUSEMOVE",pos,"NOTHING")
            yield .12
        event("LEFTMOUSE",end,"RELEASE")
        yield .25

    # Native gizmos are actual Blender operators, not a forged screen-space
    # drag. Probe their real X arrow, keep only a successful constrained drag.
    old = row.obj.matrix_world.translation.copy()
    result = None
    for fraction in (1.05,.75,.60,.90,.45,1.20,1.35):
        distance = C.preferences.view.gizmo_size * C.preferences.system.ui_scale * fraction
        pt = center + direction * distance
        yield from native_drag(window(pt),window(pt+direction*42))
        C.view_layer.update()
        delta = row.obj.matrix_world.translation-old
        print("PROBE",fraction,tuple(delta),flush=True)
        if delta.length > .001:
            result=delta
            break
    assert result is not None,"Native arrow never received the drag"
    axis=row.obj.matrix_world.to_3x3().normalized().col[0]
    assert abs(result.normalized().dot(axis))>.99, result
    bpy.ops.screen.screenshot(filepath=str(WORK/"native-move-after.png"))
    # Native Auto Keying remains Blender's own setting. Enable it on this
    # isolated scene and verify a real gizmo drag yields frame 16 on the track.
    ch=animation.channels(row)["P"]
    ch.insert(scene.frame_current)
    scene.frame_set(16)
    scene.tool_settings.use_keyframe_insert_auto=True
    C.view_layer.update()
    center,direction=point(0)
    pt=center+direction*distance
    yield from native_drag(window(pt),window(pt+direction*42))
    C.view_layer.update()
    assert 16 in ch.times(), ch.times()
    scene.tool_settings.use_keyframe_insert_auto=False
    # Native transform operator paths for rotation/scale are used, and the
    # explicit mode disables the old custom drag handler.
    for mode, op, args in (
        ("SPIN", bpy.ops.transform.rotate, {"value":.25,"orient_axis":"Z","orient_type":"LOCAL"}),
        ("SCALE", bpy.ops.transform.resize, {"value":(1.2,1,1),"orient_type":"LOCAL","constraint_axis":(True,False,False)}),
    ):
        toolbar.choose(C,mode)
        assert gizmo.native_pointer(C)
        with C.temp_override(area=area, region=region):
            assert "FINISHED" in op(**args)
    assert abs(row.obj.rotation_euler.z)>0.1 or row.obj.rotation_mode=="QUATERNION"
    assert row.obj.scale.x>1.0
    p.show_handles=False
    workspace.redraw(C)
    assert not space.show_gizmo and not any(flags()) and space.shading.type=="RENDERED"
    p.show_handles=True
    toolbar.choose(C,"MOVE")
    yield .3
    assert flags()==(1,0,0)
    toolbar.choose(C,"SELECT")
    assert not space.show_gizmo and space.shading.type=="RENDERED"
    toolbar.choose(C,"MOVE")
    model.select(scene,None)
    workspace.redraw(C)
    assert not space.show_gizmo and not any(flags())
    # Rotate the composition camera in all three dimensions. A newly
    # camera-facing card has a non-global X axis, but the native red gizmo
    # must constrain motion to that exact local axis, not world or screen X.
    scene.bae.auto_camera = False
    scene.camera.rotation_euler = (.37, -.52, .63)
    scene.camera.location = (2, -3, 9)
    C.view_layer.update()
    row = engine.create(scene, "SOLID", "Rotated camera native axis")
    model.select(scene,row)
    workspace.redraw(C)
    yield .65
    assert scene.transform_orientation_slots[0].type == "LOCAL"
    center,direction = point(0)
    axis = row.obj.matrix_world.to_3x3().normalized().col[0].copy()
    assert abs(axis.x) < .98, axis
    old = row.obj.matrix_world.translation.copy()
    bpy.ops.screen.screenshot(filepath=str(WORK/"rotated-move.png"))
    for fraction in (1.05,.9,.75,.6,1.2,1.35):
        pt = center + direction * C.preferences.view.gizmo_size * C.preferences.system.ui_scale * fraction
        yield from native_drag(window(pt),window(pt+direction*42))
        C.view_layer.update()
        delta = row.obj.matrix_world.translation-old
        if delta.length > .001:
            break
    assert delta.length > .001 and abs(delta.normalized().dot(axis)) > .99,(delta,axis)
    print("ROTATED NATIVE MOVE",tuple(delta),tuple(axis),flush=True)
    toolbar.choose(C,"SCALE")
    yield .65
    center,direction=point(0)
    old_scale=row.obj.scale.copy()
    bpy.ops.screen.screenshot(filepath=str(WORK/"rotated-scale.png"))
    for fraction in (1.05,.9,.75,.6,1.2,1.35):
        pt = center + direction * C.preferences.view.gizmo_size * C.preferences.system.ui_scale * fraction
        yield from native_drag(window(pt),window(pt+direction*42))
        C.view_layer.update()
        change=row.obj.scale-old_scale
        if change.length > .001:
            break
    assert abs(change.x)>.001 and abs(change.y)<1e-4 and abs(change.z)<1e-4,change
    print("ROTATED NATIVE SCALE",tuple(change),flush=True)
    toolbar.choose(C,"SELECT")
    assert space.shading.type=="RENDERED"
    assert not paint.errors,paint.errors
    print("AXISVIEW PASS",flush=True)


g=run()
def step():
    try:
        return next(g)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()
bpy.app.timers.register(step,first_interval=.25)
