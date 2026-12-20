# SPDX-License-Identifier: GPL-3.0-or-later
"""Drag a keyframed effect blend and toggle a mask reference in the real inspector."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import gesture, hit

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
    from blender_ae import fx_mix, paths

    for kind in ("SOLID", "ADJUST"):
        r = engine.create(s, kind, "工具" if kind == "SOLID" else "调整")
        model.select(s, r)
        s.frame_set(0)
        paths.append(r, [(-1.0, -1.0), (1.2, -1.0), (1.0, 1.0), (-1.0, 0.7)])
        fx = materials.add(r.obj, "INVERT")
        uid = fx["bae_fx"]
        p.tab = "FX"
        workspace.redraw()
        yield 0.5
        yield from gesture(hit(("compose", uid), "LEFT"))
        assert fx_mix.active(fx) and not materials.edited(fx)
        key = "fx:" + uid + ":weight"
        yield from gesture(hit(("clock", r.name, key), "LEFT"))
        xy = hit(("value", r.name, key, 0), "LEFT")
        s.frame_set(30)
        yield from gesture(xy, (xy[0] - 72, xy[1]))
        _, ch = fx_mix.channel(fx)
        assert len(ch.times()) == 2 and 1 < ch.values()[0] < 99, (ch.times(), ch.values())
        assert hit(("mask_ref", uid), "LEFT")
        commands._run(C, ("mask_ref", uid, "0"))
        yield 0.7
        assert fx_mix.refs(fx) == (0,)
        yield from gesture(hit(("mask_ref", uid, "0"), "LEFT"))
        assert not fx_mix.refs(fx)
        yield from gesture(hit(("fold", "params:" + uid + ":" + fx_mix.HEADING), "LEFT"))
        assert not paint.errors, paint.errors

    print("MASKUI PASS", flush=True)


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
