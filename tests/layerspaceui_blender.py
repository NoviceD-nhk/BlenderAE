# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual timeline switch, rendered camera canvas, hit testing and direct manipulation."""
import runpy
import sys
import traceback
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press, wait_hit

from blender_ae import (
    animation, canvas, engine, gizmo, layer_space, layer_stack, live_mix, model,
    paint, point_tools, viewer, workspace,
)

C = bpy.context


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.12
    assert workspace._ready and not paint.errors, paint.errors
    yield 0.5
    s = C.scene
    p = s.bae
    p.show_handles = True
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def xy(v):
        return (reg.x + round(v.x), reg.y + round(v.y))

    def project(r, pos=(0, 0)):
        with C.temp_override(area=area, region=reg):
            return xy(point_tools.project(C, r.obj, pos))

    def pick(pos):
        with C.temp_override(area=area, region=reg):
            found = viewer.hit(C, Vector((pos[0] - reg.x, pos[1] - reg.y)))
            return found.name if found else None

    shots = []
    original = live_mix.Screen.render

    def watch(screen, ctx, scene=None):
        ok = original(screen, ctx, scene)
        if ok and scene is None and not shots:
            w, h = screen.size
            shots.append(np.asarray(screen.color.read(), dtype=np.float32).reshape(h, w, 4))
        return ok

    def capture():
        shots.clear()
        workspace.redraw()
        for _ in range(60):
            yield 0.08
            assert not paint.errors, paint.errors
            if shots:
                break
        assert shots
        assert np.isfinite(shots[0]).all()
        return shots[0]

    live_mix.Screen.render = watch
    s.render.resolution_x, s.render.resolution_y = 384, 216
    cube = engine.create(s, "CUBE", "模型", color=(0.12, 0.75, 0.64, 1))
    cube_id = cube.name
    cube.obj.rotation_euler = (0.28, 0.41, -0.15)
    photo = bpy.data.images.new("透明边框", width=128, height=72, alpha=True)
    pixels = np.zeros((72, 128, 4), dtype=np.float32)
    pixels[:] = (1, 0.45, 0.16, 1)
    pixels[7:-7, 7:-7] = 0
    photo.pixels.foreach_set(pixels.ravel())
    photo.update()
    photo.pack()
    frame = engine.create(s, "IMAGE", "相框", image=photo)
    uid = frame.name
    frame.expanded = "PSR"
    model.select(s, frame)
    s.frame_set(1)
    workspace.redraw()
    button = yield from wait_hit(("layer_2d", uid))
    assert not frame.is_2d and not layer_stack.current(s)
    bpy.ops.ed.undo_push(message="相框与模型")
    yield from gesture(button)
    assert frame.is_2d
    a = yield from capture()
    center = project(frame)
    edge = project(frame, (3.2, -2.55))
    print("TEST FRAME", a.shape, a[6, 6], center, edge, pick(center), pick(edge), flush=True)
    assert a[6, 6, 0] > 0.9 and pick(center) == cube_id and pick(edge) == uid
    s.camera.location.x = 5
    s.camera.rotation_euler.z = 0.21
    s.camera.data.lens = 49
    s.frame_set(2)
    b = yield from capture()
    assert np.allclose(a[:12], b[:12], atol=0.003) and np.max(abs(a - b)) > 0.2
    assert project(frame) == center and pick(edge) == uid
    with C.temp_override(area=area, region=reg):
        pos = point_tools.unproject(C, frame.obj, *edge)
        assert np.allclose(pos, (3.2, -2.55), atol=0.02), pos
        assert len(viewer.bounds(C, frame)) == 8
    props = animation.channels(frame)
    assert props["P"].indices == props["S"].indices == (0, 1) and props["R"].indices == (2,)
    props["P"].insert(2)
    s.frame_set(6)
    yield 0.24
    yield from gesture(edge, (edge[0] - 42, edge[1] + 23))
    print("TEST MOVE", project(frame), props["P"].values(), props["P"].times(), flush=True)
    assert np.allclose(project(frame), (center[0] - 42, center[1] + 23), atol=1)
    assert props["P"].times() == [2, 6]
    c = canvas.views[area.as_pointer()]
    _, origin, dirs, _, arcs, _ = c.transform_gizmo
    assert len(dirs) == 2 and list(arcs) == [2]
    angle = arcs[2][0]
    a1, a2 = (xy(origin + gizmo.direction(t) * (gizmo.RADIUS * c.scale)) for t in (angle, angle + 0.3))
    yield from gesture(a1, a2)
    assert 13 < props["R"].values()[0] < 22, props["R"].values()
    s.camera.location.x = 0
    s.camera.rotation_euler.z = 0
    s.camera.data.lens = 36
    s.frame_set(2)
    yield 0.22
    yield from gesture(hit(("layer_2d", cube_id)))
    assert p.layers[cube_id].is_2d
    d = yield from capture()
    s.camera.location = (4, 2, 18)
    s.camera.data.lens = 21
    s.frame_set(2)
    e = yield from capture()
    assert np.allclose(d, e, atol=0.003), abs(d - e).max()
    assert pick(center) == cube_id
    model.select(s, p.layers[cube_id])
    workspace.redraw()
    yield 0.3
    _, pivot, dirs, _, arcs, _ = canvas.views[area.as_pointer()].transform_gizmo
    assert len(dirs) == 2 and set(arcs) == {0, 1, 2}
    model_rotation = animation.channels(p.layers[cube_id])["R"]
    for index in (0, 1, 2):
        old = model_rotation.values()
        angle = arcs[index][0]
        a1, a2 = (xy(pivot + gizmo.direction(t) * (gizmo.RADIUS * c.scale)) for t in (angle, angle + 0.28))
        yield from gesture(a1, a2)
        diff = np.array(model_rotation.values()) - old
        assert 12 < diff[index] < 21 and np.count_nonzero(abs(diff) > 0.01) == 1, diff
    bpy.ops.screen.screenshot(filepath=str(WORK / "canvas.png"))
    yield from gesture(hit(("layer_2d", uid)))
    assert not frame.is_2d and len(animation.channels(frame)["P"].indices) == 3
    button = hit(("layer_2d", uid))
    yield from press("Z", button, ctrl=True)
    yield 0.4
    yield from wait_hit(("layer_2d", uid))
    assert C.scene.bae.layers[uid].is_2d
    assert animation.channels(C.scene.bae.layers[uid])["P"].times() == [2, 6]
    before = yield from capture()
    for op, enabled in ((bpy.ops.ed.redo, False), (bpy.ops.ed.undo, True)):
        assert op() == {"FINISHED"}
        yield 0.45
        yield from wait_hit(("layer_2d", uid))
        remote = yield from capture()
        assert bool(C.scene.bae.layers[uid].is_2d) == enabled
    assert np.allclose(before, remote, atol=0.005)
    print("TEST undo / redo / undo", flush=True)
    path = str(WORK / "相框与模型.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, relative_remap=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 0.7
    yield from wait_hit(("layer_2d", uid))
    loaded = yield from capture()
    assert C.scene.bae.layers[uid].is_2d and C.scene.bae.layers[cube_id].is_2d
    assert np.allclose(before, loaded, atol=0.005)
    print("TEST reopen rendered view", flush=True)
    live_mix.Screen.render = original
    assert not paint.errors, paint.errors
    print("LAYERSPACEUI PASS", flush=True)


steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.25, persistent=True)
