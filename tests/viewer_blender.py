# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewer tools operate in the actual camera region. No OS-level mouse automation."""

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
from ui_events import WORK, event, gesture, hit, press

from blender_ae import (
    animation,
    engine,
    materials,
    model,
    paint,
    paths,
    point_tools,
    viewer,
    workspace,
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
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    center = (cx, cy)

    def xy(v):
        return (reg.x + round(v.x), reg.y + round(v.y))

    def project(r, pos=(0, 0)):
        with C.temp_override(area=area, region=reg):
            return xy(point_tools.project(C, r.obj, pos))

    def ext(r):
        with C.temp_override(area=area, region=reg):
            return [xy(q) for q in viewer.bounds(C, r)]

    def pick(pos):
        with C.temp_override(area=area, region=reg):
            found = viewer.hit(C, Vector((pos[0] - reg.x, pos[1] - reg.y)))
            return found.name if found else None

    def refresh():
        C.view_layer.update()
        workspace.redraw(C)
        yield 0.25

    yield from gesture(hit(("viewer", "FORM"), "TOOLS"))
    assert p.pointer == "RECT"
    p.fill_ink = (0.124, 0.32, 0.92, 1)
    yield from gesture((cx - 146, cy - 95), (cx + 146, cy + 95))
    r = model.active(s)
    assert r and r.kind == "SHAPE" and len(p.layers) == 2
    assert abs(r.obj.color[0] - 0.124) < 1.0e-6
    assert ext(r)[0] == (cx - 146, cy - 95), ext(r)
    yield from press("V", center)
    assert p.pointer == "SELECT" and pick(center) == r.name
    yield from press("H", center, ctrl=True, shift=True)
    assert not p.show_handles
    yield from press("H", center, ctrl=True, shift=True)
    assert p.show_handles
    ch = animation.channels(r)["P"]
    ch.insert(s.frame_current)
    s.frame_set(16)
    yield 0.23
    yield from gesture(center, (cx + 47, cy - 25))
    assert all(sorted(round(pt.co.x) for pt in f.keyframe_points) == [0, 16] for f in ch.fcurves())
    loc = ch.values()
    assert project(r) == (cx + 47, cy - 25), project(r)
    s.frame_set(40)
    yield 0.12
    yield from gesture(center, (cx - 50, cy + 18), True)
    assert ch.times() == [0, 16] and max(abs(x - y) for x, y in zip(loc, ch.values())) < 1.0e-5, (
        ch.times(),
        ch.values(),
    )
    saved = ext(r)
    yield from press("Y", center)
    assert p.pointer == "ANCHOR"
    yield from gesture(center, (cx + 14, cy + 34))
    assert saved == ext(r), (saved, ext(r))
    assert ch.times() == [0, 16, 40] and animation.channels(r)["A"].values()[1] > 0.15
    yield from press("V", center)
    pos = saved[4]
    yield from gesture(pos, (pos[0] + 33, pos[1] + 20))
    assert r.obj.scale.x > 1.1 and r.obj.scale.y > 1.1, r.obj.scale
    yield from press("W", center)
    yield .55
    # W now uses the real Blender rotation ring, not the old free-drag delta.
    # Grab its front-facing Z ring at 45 degrees and feed several motion events.
    from math import cos, sin, pi
    with C.temp_override(area=area, region=reg):
        pivot=xy(viewer.screen(C,r.obj.matrix_world.translation))
    start_angle=pi/4
    before=r.obj.rotation_euler.z
    for fraction in (1.05, .9, .75, 1.2, .6, 1.35):
        radius=C.preferences.view.gizmo_size*C.preferences.system.ui_scale*fraction
        def ring(a):
            return round(pivot[0]+cos(a)*radius), round(pivot[1]+sin(a)*radius)
        start=ring(start_angle)
        event("MOUSEMOVE",start,"NOTHING");yield .12
        event("LEFTMOUSE",start);yield .12
        for i in range(1,6):
            end=ring(start_angle+.85*i/5)
            event("MOUSEMOVE",end,"NOTHING");yield .10
        event("LEFTMOUSE",end,"RELEASE");yield .25
        if abs(r.obj.rotation_euler.z-before)>.10:
            break
    assert abs(r.obj.rotation_euler.z-before) > 0.1, tuple(r.obj.rotation_euler)
    print("OK transform, animation, cancel and anchor", flush=True)
    yield from press("B", center, ctrl=True)
    assert p.pointer == "BRUSH"
    size = hit(("value", "", "brush_size", 0), "TOOLS")
    yield from gesture(size, (size[0] + 57, size[1]))
    assert p.brush_size > 10
    yield from gesture(size)
    for key in ("ONE", "TWO", "RET"):
        yield from press(key, size)
    assert p.brush_size == 12
    p.brush_ink = (1.0, 0.75, 0.16, 0.86)
    p.brush_hardness = 58
    pts = [
        project(r, pt)
        for pt in (
            (-0.86, 0.24),
            (-0.62, -0.06),
            (-0.35, 0.32),
            (-0.15, 0.03),
            (0.12, 0.37),
            (0.31, 0.08),
            (0.55, 0.51),
        )
    ]
    event("LEFTMOUSE", pts[0])
    yield 0.09
    for q in pts[1:]:
        event("MOUSEMOVE", q, "NOTHING")
        yield 0.08
    event("LEFTMOUSE", pts[-1], "RELEASE")
    yield 1.8
    stack = materials.effects(r.obj)
    assert len(stack) == 1
    fx = stack[0]
    assert fx.inputs["画笔大小"].default_value == 12
    assert fx.inputs["画笔硬度"].default_value == 58
    assert round(fx.inputs["不透明度"].default_value) == 86
    assert abs(fx.inputs["描边颜色"].default_value[1] - 0.75) < 1.0e-4
    assert tuple(ch.values()[0] for _, ch in paths.controls(r.obj, fx)) == (3,)
    print("OK brush drag, input, paint and targeting", flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK / "viewer.png"))
    yield 0.17
    yield from press("ESC", center)
    assert p.pointer == "SELECT"
    view = area.spaces.active.region_3d
    yield from press("H", center)
    assert p.pointer == "HAND", p.pointer
    old = tuple(view.view_camera_offset)
    yield from gesture(center, (cx + 50, cy + 10))
    assert abs(view.view_camera_offset[0] - old[0]) > 0.005
    zoom = view.view_camera_zoom
    yield from press("Z", center)
    assert p.pointer == "ZOOM", p.pointer
    yield from gesture(center)
    assert view.view_camera_zoom > zoom
    yield from press("C", center)
    assert p.pointer == "ORBIT", p.pointer
    yield from gesture(center, (cx + 45, cy + 40))
    assert view.view_perspective != "CAMERA"
    yield from press("NUMPAD_0", center)
    yield 0.25
    assert view.view_perspective == "CAMERA"
    yield from press("V", center)
    print("OK pan, zoom, orbit, return", flush=True)
    base = engine.create(s, "SOLID", "下层", size=(5, 4))
    base_id = base.name
    img = bpy.data.images.new("带透明像素的上层", width=80, height=80, alpha=True)
    data = np.ones((80, 80, 4), dtype=np.float32)
    data[:, :40, 3] = 0
    img.pixels.foreach_set(data.ravel())
    img.update()
    top = engine.create(s, "PSD", "上层", size=(4, 3), image=img)
    yield from refresh()
    left = project(top, (-0.72, 0.0))
    right = project(top, (0.85, 0.0))
    assert pick(left) == base_id and pick(right) == top.name, (pick(left), pick(right), base_id, top.name)
    yield from gesture(left)
    assert model.active(s).name == base_id
    yield from gesture(right)
    assert model.active(s).name == top.name
    paths.append(top, [(0.1, -1.2), (0.53, -1.2), (0.53, 1.2), (0.1, 1.2)])
    yield from refresh()
    assert pick(right) == base_id and pick(project(top, (0.35, 0))) == top.name
    yield from press("G", right)
    assert p.tool == "PEN", (p.pointer, p.tool)
    yield from press("ESC", right)
    yield from press("P", right, ctrl=True)
    assert p.tool == "PIN", (p.pointer, p.tool)
    yield from press("ESC", right)
    assert not p.tool
    event("MIDDLEMOUSE", right)
    yield 0.15
    where = (right[0] + 62, right[1] - 50)
    event("MOUSEMOVE", where, "NOTHING")
    yield 0.13
    event("MIDDLEMOUSE", where, "RELEASE")
    yield 0.18
    assert view.view_perspective != "CAMERA", view.view_perspective
    yield from press("NUMPAD_0", where)
    yield 0.2
    assert view.view_perspective == "CAMERA", view.view_perspective
    print("OK transparent PSD pixels, path clipping, shortcut priority and middle button", flush=True)
    assert not paint.errors, paint.errors
    print("VIEWER PASS", flush=True)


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
