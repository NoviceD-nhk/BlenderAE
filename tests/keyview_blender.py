# SPDX-License-Identifier: GPL-3.0-or-later
"""Use the real live viewport to distinguish two adjustment masks."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK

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

    from blender_ae import catalog, live_adjust, paths

    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    p.show_handles = False
    engine.create(s, "SOLID", "幕布", size=(12, 8), color=(0.0, 1.0, 0.0, 1))
    r = engine.create(s, "ADJUST", "调整")
    model.select(s, r)
    n = catalog.apply(s, r, "E11.08")
    n.inputs["屏幕颜色"].default_value = (0, 1, 0, 1)
    n.inputs["视图"].default_value = 6
    for i, x in enumerate((-2, 2)):
        mask = paths.append(r, [(x - 1, -1.5), (x + 1, -1.5), (x + 1, 1.5), (x - 1, 1.5)])
        paths.socket(mask, i, "模式").default_value = 1
    props = {c.label: c for k, c in materials.controls(r.obj)}
    props["内部蒙版"].set(0, 2)
    props["外部蒙版"].set(0, 3)
    p.tab = "FX"
    engine.refresh(s)
    s.frame_set(3)
    print("STAGES", list(live_adjust.sources(s).keys()), flush=True)
    path = str(WORK / "keyview.png")

    def pixel(name):
        workspace.redraw(C)
        yield 0.96
        bpy.ops.screen.screenshot(filepath=path)
        pic = bpy.data.images.load(path, check_existing=False)
        w, h = pic.size
        buf = np.empty(w * h * 4, np.float32)
        pic.pixels.foreach_get(buf)
        bpy.data.images.remove(pic)
        values = buf.reshape(h, w, 4)[cy - 6 : cy + 6, :, :3].mean(axis=0)
        result = np.array([values[x - 5 : x + 5].mean(axis=0) for x in (cx - 215, cx, cx + 215)])
        print(name, np.round(result, 3), paint.errors, flush=True)
        return result

    expected = np.eye(3)

    def check(v, i):
        assert np.allclose(v, expected[i, :, None], atol=0.04), (v, i)
        assert not paint.errors, paint.errors

    yield from pixel("START")
    check((yield from pixel("IN")), 0)
    n.inputs["视图"].default_value = 7
    s.frame_set(4)
    check((yield from pixel("OUT")), 2)
    r.obj.location.x = 2
    engine.refresh(s)
    n.inputs["视图"].default_value = 6
    s.frame_set(5)
    check((yield from pixel("MOVE")), 1)
    engine.delete(s, r)
    engine.refresh(s)
    assert not live_adjust.sources(s)
    assert not any(t.get(live_adjust.TAG) for t in bpy.data.node_groups)
    assert not any(img.get(live_adjust.TAG) for img in bpy.data.images)

    print("KEYVIEW PASS", flush=True)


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
