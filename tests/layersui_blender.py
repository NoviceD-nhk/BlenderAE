# SPDX-License-Identifier: GPL-3.0-or-later
"""Native copy, cut, undo, re-paste and selection order."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import gesture, hit, press

from blender_ae import (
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
    from blender_ae import layer_clip

    a = engine.create(s, "SOLID", "上臂", first=7).name
    b = engine.create(s, "SOLID", "手掌", first=28).name
    c = engine.create(s, "SOLID", "手指", first=34).name
    s.frame_set(45)
    model.select(s, None)
    workspace.redraw(C)
    yield 0.42
    bpy.ops.ed.undo_push(message="准备图层")
    spot = hit(("select", a))
    yield from gesture(spot)
    yield from press("LEFTMOUSE", hit(("select", c)), ctrl=True)
    yield from press("LEFTMOUSE", hit(("select", b)), ctrl=True)
    assert [r.name for r in model.picked(s)] == [a, c, b]
    yield from press("C", spot, ctrl=True)
    assert layer_clip.clipboard
    yield from press("F2", spot)
    print("CLEAR", [(r.title, r.selected) for r in p.layers], flush=True)
    assert not model.selection(s)
    yield from press("V", spot, ctrl=True)
    assert len(p.layers) == 7
    print("COPY", [(r.title, r.first) for r in p.layers], flush=True)
    assert [r.first for r in p.layers][:3] == [7, 34, 28]
    yield from press("Z", spot, ctrl=True)
    yield 0.32
    s = C.scene
    p = s.bae
    print(
        "UNDO", len(p.layers), list(o.name for o in bpy.data.objects if o.get(layer_clip.TAG)), flush=True
    )
    assert len(p.layers) == 4
    yield from press("V", spot, ctrl=True, alt=True)
    print("PASTE", [(r.title, r.first) for r in p.layers], flush=True)
    assert len(p.layers) == 7 and all(r.first == 45 for r in model.selection(s))
    yield from press("X", spot, ctrl=True)
    print("CUT", len(p.layers), flush=True)
    assert len(p.layers) == 4
    yield from press("V", spot, ctrl=True)
    assert len(p.layers) == 7 and len(model.selection(s)) == 3
    yield from press("Z", spot, ctrl=True)
    yield 0.32
    assert len(C.scene.bae.layers) == 4
    yield from press("Z", spot, ctrl=True)
    yield 0.32
    assert len(C.scene.bae.layers) == 7
    yield from press("V", spot, ctrl=True)
    yield 0.22
    assert len(C.scene.bae.layers) == 10 and all(r.first == 45 for r in model.selection(C.scene))
    assert not paint.errors, paint.errors
    print("LAYERSUI PASS", flush=True)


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
