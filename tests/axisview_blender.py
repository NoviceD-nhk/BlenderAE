# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise all six viewport transform handles, free drag, animation and pin mode on an image."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, press

from blender_ae import (
    animation,
    canvas,
    engine,
    model,
    paint,
    workspace,
)

C = bpy.context


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.12
    assert workspace._ready and not paint.errors, paint.errors
    yield 0.8
    s = C.scene
    p = s.bae
    assert s.bae.version and len(p.layers) == 1
    assert not model.active(s)
    roles = [workspace.role(a) for a in C.screen.areas]
    print("布局", roles, flush=True)
    wide = C.window.width / C.preferences.system.ui_scale >= 1320
    if wide:
        assert "MOTION" in roles
    yield 0.24
    from math import radians

    from mathutils import Vector
    from ui_events import event

    from blender_ae import gizmo, viewer

    pic = bpy.data.images.new("纸片", width=632, height=332, alpha=True)
    pic.generated_color = (0.26, 0.48, 0.67, 1)
    pic.filepath_raw = str(WORK / "卡片.png")
    pic.file_format = "PNG"
    pic.save()
    row = engine.load(s, pic.filepath_raw)
    name = row.name
    row.obj.scale = (1.8955, 1.975, 1)
    model.select(s, row)
    row.expanded = "PRS"
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def window(q):
        return (reg.x + round(q.x), reg.y + round(q.y))

    def view():
        c = canvas.views[area.as_pointer()]
        assert c.transform_gizmo[0] == name
        return c, c.transform_gizmo

    def handle(index, turn):
        c, (_, origin, dirs, _, arcs, _) = view()
        if turn:
            mid = arcs[index][0]
            start = origin + gizmo.direction(mid) * (c.scale * gizmo.RADIUS)
            dest = origin + gizmo.direction(mid + radians(16)) * (c.scale * gizmo.RADIUS)
        else:
            start = origin + dirs[index] * (c.scale * 50)
            dest = start + dirs[index] * (c.scale * 19)
        key = "axis_rotate" if turn else "axis_move"
        assert gizmo.pick(c, start) == (key, index, name)
        return window(start), window(dest)

    s.frame_set(0)
    C.view_layer.update()
    workspace.redraw(C)
    yield 0.6
    with C.temp_override(area=area, region=reg):
        assert len(viewer.bounds(C, row)) == 8
    ch = animation.channels(row)
    for k in ("P", "R"):
        ch[k].insert(0)
    bpy.ops.ed.undo_push(message="图层和秒表")
    for index in range(3):
        for turn in (False, True):
            frame = 4 + index * 6 + int(turn) * 3
            s.frame_set(frame)
            yield 0.22
            key = "R" if turn else "P"
            old = Vector(ch[key].values())
            xy, tip = handle(index, turn)
            if index == 0 and not turn:
                yield from gesture(xy, tip, True)
                assert (Vector(ch[key].values()) - old).length < 0.00001 and ch[key].times() == [0]
            yield from gesture(xy, tip)
            delta = Vector(ch[key].values()) - old
            print("轴向", index, key, tuple(round(v, 4) for v in delta), flush=True)
            assert all(
                abs(v) < 0.001 if j != index else (13 < v < 19 if turn else v > 0.03)
                for j, v in enumerate(delta)
            ), delta
            assert frame in ch[key].times()
    center = window(view()[1][1])
    old = Vector(ch["P"].values())
    yield from gesture(center, (center[0] + 20, center[1] + 12))
    delta = Vector(ch["P"].values()) - old
    assert delta.x > 0.02 and delta.y > 0.02 and abs(delta.z) < 0.001, delta
    bpy.ops.screen.screenshot(filepath=str(WORK / "three-axes.png"))
    yield from gesture(hit(("viewer", "PIN"), "TOOLS"))
    assert p.tool == "PIN" and not getattr(canvas.views[area.as_pointer()], "transform_gizmo", None)
    yield from press("V", center)
    assert p.pointer == "SELECT" and not p.tool
    view()
    # Orbit is Blender's own middle button operation.
    event("MIDDLEMOUSE", center)
    yield 0.12
    dest = (center[0] + 107, center[1] - 85)
    event("MOUSEMOVE", dest, "NOTHING")
    yield 0.2
    event("MIDDLEMOUSE", dest, "RELEASE")
    yield 0.34
    assert area.spaces.active.region_3d.view_perspective != "CAMERA"
    for index in range(3):
        for turn in (True, False):
            handle(index, turn)
    yield from press("NUMPAD_0", center)
    yield 0.4
    assert area.spaces.active.region_3d.view_perspective == "CAMERA"
    cube = engine.create(s, "CUBE", "三维模型")
    cube.obj.rotation_euler = (0.31, -0.38, 0.21)
    uid = cube.name
    model.select(s, cube)
    C.view_layer.update()
    workspace.redraw(C)
    yield 0.45
    with C.temp_override(area=area, region=reg):
        assert len(viewer.bounds(C, cube, back=True)) == 8
        assert viewer.bounds(C, cube) != viewer.bounds(C, cube, back=True)
    name = uid
    start, dest = handle(2, False)
    bpy.ops.ed.undo_push(message="移动前三维模型")
    yield from gesture(start, dest)
    assert cube.obj.location.z > 0.05
    yield from press("Z", center, ctrl=True)
    yield 0.35
    assert abs(C.scene.bae.layers[uid].obj.location.z) < 0.00001
    assert not paint.errors, paint.errors
    print("AXISVIEW PASS", flush=True)


g = run()


def step():
    try:
        return next(g)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.26)
