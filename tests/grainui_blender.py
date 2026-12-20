# SPDX-License-Identifier: GPL-3.0-or-later
"""Check measured adjustment grain and mask references in the live EEVEE preview."""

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

    from blender_ae import catalog, references

    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    p.show_handles = False
    rng = np.random.default_rng(1)
    w, h = 1024, 576
    data = np.ones((h, w, 4), np.float32)
    data[:, :, :3] = np.clip(rng.normal(0.31, 0.11, (h, w, 3)), 0.01, 0.77)
    pic = bpy.data.images.new("颗粒测试", width=w, height=h, alpha=True, float_buffer=True)
    pic.colorspace_settings.name = "Linear Rec.709"
    pic.alpha_mode = "PREMUL"
    pic.pixels.foreach_set(data.ravel())
    pic.update()
    pic.pack()
    engine.create(s, "IMAGE", "杂色素材", image=pic, color=(1, 1, 1, 1), size=(10, 5.625))
    data[:, :, :] = 0.0
    data[:, : w // 2, 3] = 0.25
    data[:, w // 2 :, 3] = 0.75
    mask = bpy.data.images.new("遮罩", width=w, height=h, alpha=True, float_buffer=True)
    mask.colorspace_settings.name = "Linear Rec.709"
    mask.alpha_mode = "PREMUL"
    mask.pixels.foreach_set(data.ravel())
    mask.update()
    mask.pack()
    ref = engine.create(s, "IMAGE", "透明度", image=mask, color=(1, 1, 1, 1), size=(10, 5.625))
    ref.enabled = False
    ref_id = ref.name
    r = engine.create(s, "ADJUST", "降噪")
    model.select(s, r)
    n = catalog.apply(s, r, "E13.10")
    n.inputs["查看模式"].default_value = 4
    p.tab = "FX"
    engine.refresh(s)
    path = str(WORK / "grainui.png")

    def find(frame, value):
        n.inputs["纹理"].default_value = value
        s.frame_set(frame)
        workspace.redraw(C)
        yield 1.05
        bpy.ops.screen.screenshot(filepath=path)
        pic = bpy.data.images.load(path, check_existing=False)
        w, h = pic.size
        buf = np.empty(w * h * 4, np.float32)
        pic.pixels.foreach_get(buf)
        bpy.data.images.remove(pic)
        block = buf.reshape(h, w, 4)[cy - 95 : cy + 95, cx - 165 : cx + 165, :3]
        print("NOISE", frame, value, block.mean(), block.std(), paint.errors, flush=True)
        return block

    # The viewport can already show grain while EEVEE still accumulates the
    # updated image. Compare treatments only after the source has settled.
    previous = 0.0
    for i in range(20):
        a = yield from find(i, 1)
        if a.mean() > 0.5 and a.std() > 0.012 and abs(a.mean() - previous) < 0.006:
            break
        previous = a.mean()
    else:
        raise AssertionError("EEVEE 预览未稳定")
    print("READY", i, flush=True)
    b = yield from find(22, 0.1)
    c = yield from find(23, 1)
    assert 0.5 < c.mean() < 0.7 and b.std() < 0.95 * c.std() and abs(c.mean() - b.mean()) < 0.02
    assert not paint.errors
    references.choose(s, r.obj, n, 0, ref_id)
    n.inputs["查看模式"].default_value = 3
    n.inputs["匹配颜色使用"].default_value = 1
    n.inputs["蒙版模式"].default_value = 2
    engine.refresh(s)
    yield from find(24, 0.1)
    d = yield from find(25, 0.1)
    sample = d[:, [55, 275], 0].mean(axis=0)
    print("REF", sample, flush=True)
    assert np.allclose(sample, (0.537, 0.881), atol=0.04)
    assert not paint.errors, paint.errors

    print("GRAINUI PASS", flush=True)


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
