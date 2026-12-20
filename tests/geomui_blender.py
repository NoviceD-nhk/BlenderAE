# SPDX-License-Identifier: GPL-3.0-or-later
"""Work with Corner Pin on the effect clipboard and move it with a drag."""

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
    commands,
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

    from blender_ae import fx_geometry as geo
    from blender_ae import layerfx

    a = engine.create(s, "SOLID", "平面变形", size=(4, 2), color=(0.9, 0.4, 0.3, 1.0)).name
    model.select(s, p.layers[a])
    commands._run(C, ("add", "E07.16"))
    yield 0.65
    assert not paint.errors, paint.errors
    m = next(layerfx.corners(p.layers[a].obj))
    assert p.fx_focus == geo.key(m)
    key = geo.key(m)

    def cap(key):
        return hit(("fx_header", key), "LEFT")

    tag, ch = next(materials.mod_controls(m))
    ch.set(0, -1.12)
    yield 0.25
    yield from gesture(hit(("fx_reset", key), "LEFT"))
    print("reset", ch.values(), flush=True)
    assert abs(ch.values()[0] + 2) < 0.001
    ch.set(0, -1.12)
    ch.insert(16)
    s.frame_set(16)
    yield 0.24
    yield from press("C", cap(key), ctrl=True)
    yield from press("D", cap(key), ctrl=True)
    assert len(list(layerfx.corners(p.layers[a].obj))) == 2
    print("copy", p.fx_focus, flush=True)
    yield from press("DEL", cap(p.fx_focus))
    assert len(list(layerfx.corners(p.layers[a].obj))) == 1
    yield from press("V", cap(key), ctrl=True)
    assert len(list(layerfx.corners(p.layers[a].obj))) == 1
    m = next(layerfx.corners(p.layers[a].obj))
    ch = next(materials.mod_controls(m))[1]
    print("pasted", ch.values(), ch.times(), flush=True)
    assert abs(ch.values()[0] + 1.12) < 0.001 and ch.times() == [16]
    key = geo.key(m)
    yield from gesture(hit(("stack_fold", key), "LEFT"))
    commands._run(C, ("add", "E07.09"))
    yield 0.4
    m2 = list(layerfx.corners(p.layers[a].obj))[1]
    xy = cap(key)
    yield from gesture(cap(geo.key(m2)), (xy[0], xy[1] + 12))
    print("reorder", [layerfx.kind_of(m) for m in layerfx.corners(p.layers[a].obj)], flush=True)
    assert next(layerfx.corners(p.layers[a].obj)) == m2
    assert not paint.errors, paint.errors

    print("GEOMUI PASS", flush=True)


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
