# SPDX-License-Identifier: GPL-3.0-or-later
"""The null is a non-rendering transform with a directly draggable outline."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, press

from blender_ae import animation, canvas, engine, gizmo, model, paint, viewer, workspace

C = bpy.context


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.12
    assert workspace._ready and not paint.errors, paint.errors
    yield 0.6
    scene = C.scene
    p = scene.bae
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    region = workspace.region(area)

    def window(pt):
        return region.x + round(pt.x), region.y + round(pt.y)

    def pick(pt):
        with C.temp_override(area=area, region=region):
            return viewer.hit(C, pt)

    def bounds(row):
        with C.temp_override(area=area, region=region):
            return viewer.bounds(C, row)

    def redraw():
        C.view_layer.update()
        workspace.redraw(C)
        yield 0.32

    card = engine.create(scene, "SOLID", "背景").name
    p.pointer = "RECT"
    p.show_handles = False
    assert bpy.ops.bae.create("INVOKE_DEFAULT", form="NULL") == {"FINISHED"}
    yield from redraw()
    row = model.active(scene)
    uid = row.name
    assert row.kind == "NULL" and row.obj.type == "EMPTY" and row.obj.data is None
    c = canvas.views[area.as_pointer()]
    origin = c.transform_gizmo[1]
    assert p.pointer == "SELECT" and p.show_handles
    assert len(bounds(row)) == 8 and not viewer.collapsed(bounds(row))
    start = origin + Vector((-14, 10)) * c.scale
    assert not gizmo.pick(c, start) and pick(start) == row
    bpy.ops.screen.screenshot(filepath=str(WORK / "null.png"))
    # Clicking inside the outline must beat the solid behind it, even after deselecting.
    model.select(scene, None)
    yield from redraw()
    assert pick(start) == row
    assert pick(bounds(row)[7] - Vector((2, 0))) == row
    row.locked = True
    assert pick(start).name == card
    row.locked = False
    p.show_handles = False
    assert pick(start).name == card
    p.show_handles = True
    row.enabled = False
    assert pick(start).name == card
    row.enabled = True
    engine.set_parent(p.layers[card], row)
    ch = animation.channels(row)["P"]
    ch.insert(0)
    scene.frame_set(15)
    yield from redraw()
    child_origin = p.layers[card].obj.matrix_world.translation.copy()
    a = window(start)
    b = (a[0] + 53, a[1] + 18)
    yield from gesture(a, b, True)
    assert row.obj.location.length < 1e-5 and ch.times() == [0]
    model.select(scene, None)
    yield from redraw()
    yield from gesture(a, b)
    assert model.active(scene).name == uid and ch.times() == [0, 15]
    assert row.obj.location.x > 0 and row.obj.location.y > 0 and abs(row.obj.location.z) < 1e-5
    child_delta = p.layers[card].obj.matrix_world.translation - child_origin
    assert (child_delta - row.obj.location).length < 1e-5, (child_delta, row.obj.location)

    def controls():
        view = canvas.views[area.as_pointer()]
        assert view.transform_gizmo[0] == uid
        return view, view.transform_gizmo

    for i in range(3):
        c, (_, center, dirs, _, _, _) = controls()
        tip = center + dirs[i] * (c.scale * 50)
        assert gizmo.pick(c, tip) == ("axis_move", i, uid)
        old = row.obj.location.copy()
        yield from gesture(window(tip), window(tip + dirs[i] * (c.scale * 15)))
        delta = row.obj.location - old
        assert all(v > 0.02 if k == i else abs(v) < 1e-4 for k, v in enumerate(delta)), delta
        assert tuple(row.obj.scale) == (1, 1, 1)
    c, (_, center, _, _, arcs, _) = controls()
    angle = arcs[2][0]
    start = center + gizmo.direction(angle) * (c.scale * gizmo.RADIUS)
    end = center + gizmo.direction(angle + 0.3) * (c.scale * gizmo.RADIUS)
    yield from gesture(window(start), window(end))
    assert abs(row.obj.rotation_euler.z - 0.3) < 0.05
    row.obj.rotation_euler.z = 0
    # Drag a corner on the usual XY plane, then with the null turned edge-on.
    for angle, axes in ((0, (0, 1)), (1.57079633, (0, 2))):
        row.obj.rotation_euler.x = angle
        yield from redraw()
        corner = bounds(row)[4]
        c, (_, center, *_) = controls()
        assert not gizmo.pick(c, corner)
        old = row.obj.scale.copy()
        yield from gesture(window(corner), window(corner + (corner - center) * 0.4))
        delta = row.obj.scale - old
        assert all(v > 0.15 if k in axes else abs(v) < 1e-4 for k, v in enumerate(delta)), delta
    # A new null should be reachable in an imported shot looking away from the origin.
    model.select(scene, None)
    scene.camera.location.x = 100
    yield from redraw()
    yield from press("Y", window(origin), ctrl=True, shift=True, alt=True)
    yield from redraw()
    fresh = model.active(scene)
    assert fresh.kind == "NULL" and fresh.name != uid
    assert abs(fresh.obj.location.x - 100) < 0.03, tuple(fresh.obj.location)
    assert pick(origin) == fresh
    new_id, initial = fresh.name, fresh.obj.location.copy()
    bpy.ops.ed.undo_push(message="移动空对象前")
    yield from gesture(window(origin), window(origin + Vector((42, 35))))
    assert (fresh.obj.location - initial).length > 0.1
    yield from press("Z", window(origin), ctrl=True)
    yield 0.4
    assert (C.scene.bae.layers[new_id].obj.location - initial).length < 1e-5
    assert not paint.errors, paint.errors
    print("NULLVIEW PASS", flush=True)


steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.3)
