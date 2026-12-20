# SPDX-License-Identifier: GPL-3.0-or-later
"""Click through the library, apply to multiple layers and undo as one edit."""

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
    animation,
    engine,
    materials,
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

    from blender_ae import fx_apply

    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    a = engine.create(s, "SOLID", "主色").name
    b = engine.create(s, "SOLID", "反光").name

    def items(uid):
        return [fx["kind"] for fx in materials.effects(C.scene.bae.layers[uid].obj)]

    model.select_ids(s, [a, b])
    p.query = ""
    workspace.redraw(C)
    yield 0.4

    def btn(code):
        return hit(("effect", code), "RIGHT")

    def double(xy):
        event("MOUSEMOVE", xy, "NOTHING")
        yield 0.08
        for _ in range(2):
            yield from press("LEFTMOUSE", xy)
        yield 0.42

    yield from press("LEFTMOUSE", btn("FINE"))
    yield from press("LEFTMOUSE", btn("GAMMA"), ctrl=True)
    print("SELECTION", p.library_chosen, flush=True)
    assert p.library_chosen == "FINE|GAMMA"
    yield from double(btn("GAMMA"))
    print("APPLIED", items(a), items(b), flush=True)
    assert items(a) == items(b) == ["FINE", "GAMMA"]
    assert len(model.selection(s)) == 2
    yield from press("E", hit(("bar", a)), ctrl=True, shift=True, alt=True)
    assert items(a) == items(b) == ["FINE", "GAMMA", "GAMMA"]
    yield from press("E", hit(("bar", a)), ctrl=True, shift=True)
    print("REMOVED", items(a), items(b), flush=True)
    assert items(a) == items(b) == []
    yield from press("Z", hit(("bar", a)), ctrl=True)
    yield 0.45
    s = C.scene
    p = s.bae
    assert len(items(a)) == len(items(b)) == 3
    yield from gesture(btn("CLOUD"), hit(("bar", b)))
    assert len(items(a)) == 3 and len(items(b)) == 4
    yield from gesture(hit(("library", "PRESET"), "RIGHT"))
    yield 0.4
    model.select_ids(s, [a, b])
    workspace.redraw(C)
    yield 0.3
    yield from double(btn("P00.01"))
    s.frame_set(31)
    dest = hit(("bar", a))
    yield from press("F", dest, ctrl=True, shift=True, alt=True)
    print("REPEAT", fx_apply.recent, flush=True)
    for key in [a, b]:
        assert 31 in animation.channels(p.layers[key])["T"].times()
    yield from press("F3", dest)
    yield 0.3
    print("F3", p.tab, flush=True)
    assert p.tab == "PROJECT"
    yield from press("F3", dest)
    assert p.tab == "FX"
    assert not paint.errors, paint.errors

    print("MULTIUI PASS", flush=True)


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
