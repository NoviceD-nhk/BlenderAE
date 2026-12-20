# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick a scene color on a semitransparent keyed card, then an additive composition."""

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
    from ui_events import event

    from blender_ae import catalog, eyedropper

    a = engine.create(s, "SOLID", "幕布", size=(8.0, 4.5), color=(0.04, 0.71, 0.14, 0.68))
    model.select(s, a)
    a.obj.color = (0.04, 0.71, 0.14, 0.68)
    p.tab = "FX"
    spill = catalog.apply(s, a, "P07.09")
    n, clean, last = materials.effects(a.obj)
    assert spill == last and spill.mute and n.inputs["视图"].default_value == 10
    assert spill.inputs["图层参数 · 屏幕颜色"].links[0].from_node == n
    ch = next(((tag, v) for tag, v in materials.fx_controls(n) if v.label == "屏幕颜色"))
    tag, c = ch
    c.insert(0)
    s.frame_set(8)
    workspace.redraw()
    yield 1.8
    reg = workspace.region(eyedropper.view(C))
    pos = reg.x + reg.width // 2 + 56, reg.y + reg.height // 2 + 55
    cp = ("sample_color", a.name, tag)
    yield from gesture(hit(cp, "LEFT"))
    assert eyedropper.state
    event("MOUSEMOVE", pos, "NOTHING")
    yield 1.25
    print("pointer", eyedropper.state.get("rgb"), eyedropper.state.get("error"), flush=True)
    wanted = (0.04, 0.71, 0.14)
    assert np.allclose(eyedropper.state["rgb"], wanted, atol=0.006)
    yield from press("ESC", pos)
    assert not eyedropper.state and all(v == 0 for v in c.values()[:3])
    yield from gesture(hit(cp, "LEFT"))
    event("MOUSEMOVE", pos, "NOTHING", ctrl=True)
    yield 0.95
    assert np.allclose(eyedropper.state["rgb"], wanted, atol=0.006)
    yield from press("LEFTMOUSE", pos, ctrl=True)
    yield 0.5
    print("picked", c.values(), c.times(), paint.errors, flush=True)
    assert not eyedropper.state
    assert abs(c.values()[1] - 0.71) < 0.035
    assert c.times() == [0.0, 8.0]
    assert abs(c.values()[0] - 0.04) < 0.025 and abs(c.values()[2] - 0.14) < 0.025 and c.values()[3] == 1
    from blender_ae import blending, layer_stack

    s.frame_set(0)
    b = engine.create(s, "SOLID", "前景", size=(2, 2), color=(0.2, 0.1, 0.4, 1))
    b.obj.location.z = 0.3
    blending.set_blend(b.obj, "ADD")
    b.obj.color = (0.2, 0.1, 0.4, 1)
    engine.refresh(s)
    model.select(s, p.layers[cp[1]])
    layer_stack.interactive(C, b)
    workspace.redraw()
    yield 0.5
    yield from gesture(hit(cp, "LEFT"))
    event("MOUSEMOVE", pos, "NOTHING")
    yield 0.88
    print("mix", eyedropper.state.get("rgb"), eyedropper.state.get("error"), flush=True)
    expected = np.array([0.2, 0.1, 0.4]) + 0.68 * np.array(wanted)
    assert np.allclose(eyedropper.state["rgb"], expected, atol=0.006)
    path = str(WORK / "sample-ui.png")
    bpy.ops.screen.screenshot(filepath=path)
    pic = bpy.data.images.load(path, check_existing=False)
    w, h = pic.size
    buf = np.empty(w * h * 4, np.float32)
    pic.pixels.foreach_get(buf)
    bpy.data.images.remove(pic)
    x, y = pos
    value = buf.reshape(h, w, 4)[y - 4 : y + 5, x - 4 : x + 5, :3].mean(axis=(0, 1))
    color = ((value + 0.055) / 1.055) ** 2.4
    print("screen", color, "expected", expected, flush=True)
    assert np.allclose(color, expected, atol=0.026)
    yield from press("ESC", pos)
    assert not paint.errors
    print("EYEDROPPER PASS", flush=True)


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
