# SPDX-License-Identifier: GPL-3.0-or-later
"""Drag a value, edit an influence in the speed graph and cancel without moving a key."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press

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

    from blender_ae import keys

    row = engine.create(s, "SOLID", "路线", size=(1.7, 1.35))
    uid = row.name
    model.select(s, row)
    row.expanded = "PT"
    for frame, x, y, opacity in ((30, -3, 0, 25), (105, 0, 1.2, 92), (240, 2.8, -0.7, 36)):
        pp = animation.channels(row)
        pp["P"].set(0, x)
        pp["P"].set(1, y)
        pp["P"].insert(frame)
        pp["T"].set(3, opacity)
        pp["T"].insert(frame)
    s.frame_set(63)
    workspace.redraw()
    yield 0.55
    yield from gesture(hit(("property", uid, "P")))
    yield from press("F9", hit(("bar", uid)))
    yield from press("F3", hit(("bar", uid)), shift=True)
    yield 0.3
    assert p.graph_open and not paint.errors, paint.errors

    def point(t, tag="P", axis=-1, speed=True, side=0):
        return hit(("graph_key", uid, tag, float(t), axis, side, speed))

    def handle(t, side, tag="P", axis=-1, speed=True):
        return hit(("graph_handle", uid, tag, float(t), axis, side, speed))

    print("points", point(105), handle(30, 1), handle(105, -1), flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK / "speed.png"))
    xy = handle(30, 1)
    ch = animation.channels(row)["P"]

    def stored():
        return [[keys.Point.read(fc.array_index, pt) for pt in fc.keyframe_points] for fc in ch.fcurves()]

    initial = stored()
    yield from gesture(xy, (xy[0] + 34, xy[1] + 22), True)
    assert initial == stored(), (initial, stored())
    yield from gesture(xy, (xy[0] + 34, xy[1] + 22))
    updated = stored()
    print("changed", updated[0][0], flush=True)
    assert (
        updated != initial
        and updated[0][0].right[0] > initial[0][0].right[0]
        and updated[0][0].right[1] > 0
    )
    yield from gesture(hit(("graph", "kind", "VALUE")))
    assert p.graph_kind == "VALUE"
    yield from gesture(hit(("graph", "reference", "")))
    assert p.graph_reference
    bpy.ops.screen.screenshot(filepath=str(WORK / "position.png"))
    print("axis", point(105, axis=1, speed=False), flush=True)
    # Keep changes to X/Y/Z separate while retiming the combined key.
    reg, c = panel("TIME")
    empty = (
        int(reg.x + (c.track.right - 56) * c.scale),
        int(reg.y + reg.height - (c.graph.top + 28) * c.scale),
    )
    yield from gesture(empty)
    assert not canvas.key_selection and row.selected
    xy = point(105, axis=1, speed=False)
    step = round(14 * c.scale * c.track.px)
    yield from gesture(xy, (xy[0] + step, xy[1] + 32), True)
    assert ch.times() == [30.0, 105.0, 240.0]
    for old, new in zip(updated, stored()):
        assert abs(old[1].value - new[1].value) < 1e-5, (old[1], new[1])
    assert xy == point(105, axis=1, speed=False)
    yield from gesture(xy, (xy[0] + step, xy[1] + 32))
    assert ch.times() == [30.0, 119.0, 240.0], ch.times()
    edited = stored()
    assert abs(edited[0][1].value - updated[0][1].value) < 0.001
    assert edited[1][1].value > updated[1][1].value + 0.2
    xy = handle(119, -1, axis=1, speed=False)
    yield from gesture(xy, (xy[0] - 15, xy[1] + 20))
    assert stored()[1][1].left[1] > edited[1][1].left[1] + 0.1
    yield from gesture(hit(("property", uid, "T")))
    assert point(105, "T", 3, False)
    yield from gesture(hit(("graph", "reference", "")))
    yield from gesture(hit(("graph", "kind", "AUTO")))
    reg, c = panel("TIME")
    assert c.graph_curves[0][1] == "T" and not c.graph_curves[0][3]
    yield from gesture(empty)
    xy = point(30, "T", 3, False)
    yield from press("WHEELUPMOUSE", xy)
    assert p.graph_span > 0, p.graph_span
    yield from gesture(hit(("graph", "height", "")))
    assert p.graph_span == 0
    xy = point(30, "T", 3, False)
    yield from gesture(xy, (xy[0], xy[1] + 32))
    assert animation.channels(row)["T"].fcurves()[0].keyframe_points[0].co.y > 0.26
    xy = point(105, "T", 3, False)
    yield from gesture((xy[0] - 12, xy[1] + 13), (xy[0] + 16, xy[1] - 15))
    assert canvas.key_selection == {(uid, "T", 105.0)}, canvas.key_selection
    yield from gesture(hit(("graph", "snap", "")))
    xy = point(105, "T", 3, False)
    step = round((63 - 105) * c.scale * c.track.px)
    yield from gesture(xy, (xy[0] + step + 4, xy[1]))
    assert animation.channels(row)["T"].times() == [30.0, 63.0, 240.0], animation.channels(row)["T"].times()
    yield from gesture(hit(("graph",)))
    assert not p.graph_open and not paint.errors, paint.errors

    print("GRAPHUI PASS", flush=True)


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
