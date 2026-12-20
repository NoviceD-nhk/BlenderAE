# SPDX-License-Identifier: GPL-3.0-or-later
"""Drag a timeline pick whip onto a layer, bar or property and unparent."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press, wait_hit

from blender_ae import (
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
    from ui_events import event

    a = engine.create(s, "NULL", "手臂").name
    b = engine.create(s, "RECT", "手掌").name
    d = engine.create(s, "ELLIPSE", "装饰").name

    def obj(uid):
        return C.scene.bae.layers[uid].obj

    obj(a).location = (0.51, 0.64, -0.95)
    obj(a).rotation_euler = (0.15, 0, 0.55)
    obj(a).scale = (1.15, 1.33, 1.2)
    obj(b).location = (-0.64, 0.4, 0.1)
    obj(d).location = (0.41, -0.76, 0)
    model.select(s, p.layers[b])
    C.view_layer.update()
    original = obj(b).matrix_world.copy()

    def unchanged():
        assert all(abs(v) < 0.00005 for line in (obj(b).matrix_world - original) for v in line), obj(
            b
        ).matrix_world

    workspace.redraw()
    start = yield from wait_hit(("parent_wire", b))
    end = hit(("select", a))
    yield from gesture(start, end, escape=True)
    assert not obj(b).parent and not canvas.drag
    event("MOUSEMOVE", start, "NOTHING")
    yield 0.12
    event("LEFTMOUSE", start)
    yield 0.12
    event("MOUSEMOVE", end, "NOTHING")
    yield 0.32
    assert canvas.drag["parent_wire"][-1] == a, canvas.drag
    bpy.ops.screen.screenshot(filepath=str(WORK / "parent-wire.png"))
    event("LEFTMOUSE", end, "RELEASE")
    yield 0.38
    assert obj(b).parent == obj(a) and not canvas.drag, (obj(b).parent, canvas.drag)
    unchanged()
    yield from gesture(hit(("parent_wire", a)), hit(("bar", b)))
    assert not obj(a).parent and obj(b).parent == obj(a)
    yield from press("LEFTMOUSE", hit(("parent_wire", b)), alt=True)
    assert not obj(b).parent
    unchanged()
    model.select_ids(s, [b, d], focus=b)
    workspace.redraw()
    yield 0.21
    cmd = (
        "pick_parent" if any(v[-1] == ("pick_parent", b) for v in panel("TIME")[1].hits) else "parent_wire"
    )
    yield from gesture(hit((cmd, b)), hit(("bar", a)))
    assert obj(b).parent == obj(d).parent == obj(a)
    unchanged()
    yield from press("Z", start, ctrl=True)
    yield 0.5
    assert not obj(b).parent and not obj(d).parent
    assert not paint.errors, paint.errors
    print("PARENTWIRE PASS", flush=True)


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
