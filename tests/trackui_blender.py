# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick coincident features, Shift-select a plane, delete tracks and lasso."""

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
    import numpy as np
    from film_fixture import write_video

    from blender_ae import catalog, tracking

    w, h = 384, 216
    rng = np.random.default_rng(14)
    tex = rng.integers(15, 245, (h // 6, w // 6, 3), np.uint8).repeat(6, 0).repeat(6, 1)
    tex[32:178, 38:310, 1] //= 2
    frames = [
        np.roll(tex, (int(7 * np.sin(i * 0.8)), int(9 * np.sin(i * 0.52))), axis=(0, 1)) for i in range(18)
    ]
    clip = write_video(WORK / "stable.avi", frames, fps=30)
    r = engine.load(s, clip)
    r.obj.name = "手持镜头"
    from ui_events import event

    from blender_ae import feature_edits as edits
    from blender_ae import fx_geometry, fx_stack, shot, track_points

    m = catalog.apply(s, r, "E15.00")
    controls = tracking.controls(m)
    controls["解算方法"].set(0, 3)
    p.tab = "FX"
    tracking.analyze(s, r, m)
    fx_stack.focus(p, r, [fx_geometry.key(m)])
    p.show_handles = False
    s.frame_set(4)
    engine.refresh(s)
    workspace.redraw(C)
    yield 2.0
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def inspect():
        with C.temp_override(area=area, region=reg):
            data = track_points.active(C, r)
            view = track_points.Points(C, r, *data)
            return view

    def points():
        view = inspect()
        return [
            (int(k), (int(reg.x + u * view.c.scale), int(reg.y + reg.height - v * view.c.scale)))
            for k, (u, v) in zip(view.ids, view.points)
            if 60 < v < view.c.height - 40 and 26 < u < view.c.width - 30
        ]

    choices = points()
    print("features", len(choices), choices[:3], p.pointer, flush=True)
    view = inspect()

    def nearby(xy):
        return view.candidates(view.c.coords(xy[0] - reg.x, xy[1] - reg.y))

    xy = next(xy for k, xy in choices if len(nearby(xy)) >= 2)
    cycle = nearby(xy)
    for uid in (*cycle, cycle[0]):
        yield from gesture(xy)
        assert edits.selection(m.node_group) == (uid,), (uid, cycle, edits.selection(m.node_group))
    print("cycle", cycle, flush=True)
    yield from press("ESC", xy)
    assert not edits.selection(m.node_group)
    bundle = [(k, xy) for k, xy in choices if nearby(xy) == (k,)]
    for i, (key, xy) in enumerate(bundle[:3]):
        event("MOUSEMOVE", xy, "NOTHING")
        yield 0.12
        yield from press("LEFTMOUSE", xy, shift=i > 0)
        print("choice", key, edits.selection(m.node_group), flush=True)
        assert key in edits.selection(m.node_group)
    assert len(edits.selection(m.node_group)) == 3
    yield 0.4
    yield from gesture(hit(("track", m.name, "ground"), "LEFT"))
    yield 0.55
    assert "ground" in shot.get(m.node_group).data
    victim, xy = bundle[4]
    yield from gesture(xy)
    assert edits.selection(m.node_group) == (victim,)
    yield from press("DEL", xy)
    yield 0.6
    assert victim not in shot.get(m.node_group).data["points"][:, 0]
    assert not edits.selection(m.node_group)
    print("deleted", victim, flush=True)
    view = inspect()
    box = np.array([xy for k, xy in points()])
    left, bottom = box.min(axis=0) - 5
    right, top = box.mean(axis=0).astype(int)

    def loc(x, y):
        return int(x), int(y)

    start = loc(left, bottom)
    event("MOUSEMOVE", start, "NOTHING")
    yield 0.15
    event("LEFTMOUSE", start, shift=True)
    yield 0.15
    for pair in (loc(left, top), loc(right, top), loc(right, bottom), start):
        event("MOUSEMOVE", pair, "NOTHING", shift=True)
        yield 0.12
    event("LEFTMOUSE", start, "RELEASE", shift=True)
    yield 0.35
    print("lasso", len(edits.selection(m.node_group)), flush=True)
    assert 5 < len(edits.selection(m.node_group)) < len(view.ids) * 0.6
    assert not paint.errors
    print("TRACKUI PASS", flush=True)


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
