# SPDX-License-Identifier: GPL-3.0-or-later
"""Stabilize, duplicate with Ctrl+D and restore movement from the effects panel."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, hit, press

from blender_ae import (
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
    m = catalog.apply(s, r, "E07.35")
    p.tab = "FX"
    for k, v in {"取景": 4, "结果": 2, "方法": 4}.items():
        tracking.controls(m)[k].set(0, v)
    tracking.analyze(s, r, m)
    p.show_handles = False
    s.frame_set(10)
    engine.refresh(s)
    workspace.redraw(C)
    yield 3.2
    print("errs", paint.errors, flush=True)
    assert not paint.errors
    assert m.node_group["bae_count"] == 18
    assert materials.tree_for(r.obj).nodes.get("BA.Edges")
    s.frame_set(0)
    yield 0.35
    s.frame_set(10)
    yield 0.45
    assert not paint.errors
    from blender_ae import fx_geometry as geo
    from blender_ae import fx_stack, layerfx

    key = geo.key(m)
    tracking.controls(m)["目标"].set(0, 2)
    fx_stack.focus(p, r, [key])
    s.frame_set(8)
    workspace.redraw(C)
    yield 0.65
    assert not materials.tree_for(r.obj).nodes.get("BA.Edges")
    yield from press("D", hit(("fx_header", key), "LEFT"), ctrl=True)
    mods = [v for v in r.obj.modifiers if layerfx.kind_of(v) == "STABILIZE"]
    print("duplicated", len(mods), p.fx_focus, paint.errors, flush=True)
    assert len(mods) == 2 and p.fx_focus == geo.key(mods[1])
    tracking.controls(mods[1])["目标"].set(0, 3)
    s.frame_set(10)
    workspace.redraw(C)
    yield 1.2
    assert materials.tree_for(r.obj).nodes.get("BA.ReverseCoord")
    yield from press("DEL", hit(("fx_header", p.fx_focus), "LEFT"))
    yield 0.65
    assert len([v for v in r.obj.modifiers if layerfx.kind_of(v) == "STABILIZE"]) == 1
    assert not materials.tree_for(r.obj).nodes.get("BA.ReverseCoord")
    assert not paint.errors
    print("MOTIONUI PASS", flush=True)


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
