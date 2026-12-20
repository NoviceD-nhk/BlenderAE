# SPDX-License-Identifier: GPL-3.0-or-later
"""AE key selection, group scaling, paste, ease and navigation."""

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
    from ui_events import event

    r = engine.create(s, "SOLID", "关键帧测试")
    uid = r.name
    r.expanded = "P"
    x = animation.channels(r)["P"]
    for t, v in ((12, 0), (32, 3), (52, 2)):
        x.set(0, v)
        x.insert(t, 0)
    s.frame_set(0)
    workspace.redraw(C)
    yield 0.5
    points = lambda t: hit(("key", uid, "P", t))
    left, y = points(12)
    right = points(52)[0]
    selection = canvas.key_selection
    yield from gesture((left - 23, y - 10), (right + 24, y + 10))
    print("MARQUEE", selection, flush=True)
    assert len(selection) == 3
    yield from press("C", (right, y), ctrl=True)
    yield from press("RIGHT_ARROW", (right, y), alt=True)
    print("nudge", x.times(), s.frame_current, flush=True)
    assert x.times() == [13, 33, 53]
    s.frame_set(80)
    yield 0.25
    yield from press("V", (right, y), ctrl=True)
    print("paste", x.times(), selection, flush=True)
    assert x.times() == [13, 33, 53, 80, 100, 120]
    assert len(selection) == 3

    def drag(a, b, escape=False, **mods):
        event("MOUSEMOVE", a, "NOTHING")
        yield 0.1
        event("LEFTMOUSE", a, **mods)
        yield 0.1
        event("MOUSEMOVE", b, "NOTHING", **mods)
        yield 0.2
        if escape:
            yield from press("ESC", b)
        event("LEFTMOUSE", b, "RELEASE", **mods)
        yield 0.2

    step = points(100)[0] - points(80)[0]
    end = (points(120)[0] + step, y)
    yield from drag(points(120), end, escape=True, alt=True)
    assert x.times() == [13, 33, 53, 80, 100, 120]
    yield from drag(points(120), end, alt=True)
    print("stretch", x.times(), selection, flush=True)
    assert x.times() == [13, 33, 53, 80, 110, 140]
    s.frame_set(180)
    yield 0.2
    yield from press("V", end, ctrl=True, shift=True)
    print("reverse", x.times(), flush=True)
    assert x.times()[-3:] == [180, 200, 220] and x.fcurves(0)[0].evaluate(180) == 2
    yield from gesture(hit(("property", uid, "P")))
    assert len(selection) == 9
    yield from drag((left - 23, y - 10), (right + 24, y + 9), shift=True)
    assert len(selection) == 6, selection
    yield from press("X", end, ctrl=True)
    assert x.times() == [13, 33, 53] and not selection
    yield from press("V", end, ctrl=True)
    assert len(x.times()) == 9 and len(selection) == 6
    assert not paint.errors, paint.errors
    yield from press("F9", end)
    x = animation.channels(p.layers[uid])["P"]

    pt = x.fcurves()[0].keyframe_points[-2]
    assert (
        pt.interpolation == "BEZIER"
        and pt.handle_left_type == "FREE"
        and abs(pt.co.y - pt.handle_left.y) < 0.0001
    )
    s.frame_set(9)
    yield from press("K", end)
    assert s.frame_current == 13
    yield from press("K", end)
    assert s.frame_current == 33
    yield from press("J", end)
    assert s.frame_current == 13
    bpy.ops.screen.screenshot(filepath=str(WORK / "keysui.png"))
    yield from gesture(points(13))
    yield from press("F9", end, ctrl=True, shift=True)
    print("ease_out", x.fcurves()[0].keyframe_points[0].interpolation, C.area, flush=True)
    assert x.fcurves()[0].keyframe_points[0].interpolation == "BEZIER"
    assert not paint.errors, paint.errors
    print("KEYSUI PASS", flush=True)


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
