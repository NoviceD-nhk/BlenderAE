# SPDX-License-Identifier: GPL-3.0-or-later
"""Source histograms and keyed, cancelable Levels sliders."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel

from blender_ae import (
    animation,
    commands,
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

    from blender_ae import catalog, tone_scope

    w, h = 384, 216
    y, x = np.mgrid[:h, :w]
    pic = bpy.data.images.new("灰阶图", width=w, height=h, alpha=True, float_buffer=True)
    raw = np.stack(
        [(x / (w - 1)) ** 2, ((h - y) / h) ** 0.65, np.sin(x * 3 / w) * 0.36 + 0.12, np.ones_like(x)],
        axis=-1,
    ).astype(np.float32)
    pic.colorspace_settings.name = "Linear Rec.709"
    pic.alpha_mode = "PREMUL"
    pic.pixels.foreach_set(raw.ravel())
    pic.update()
    pic.pack()
    row = engine.create(s, "IMAGE", "色阶测试", image=pic, color=(1, 1, 1, 1))
    n = catalog.apply(s, row, "E06.24")
    p.tab = "FX"
    workspace.redraw(C)
    yield 0.84
    check = next(iter(tone_scope.preview.values()))[0]
    # Blender normally uploads float images as RGBA16F. 32F is also valid.
    for precision in (np.float16, np.float32):
        expected = raw.astype(precision).astype(np.float32).reshape(-1, 4)
        if np.array_equal(check, tone_scope.distribution(expected)):
            break
    else:
        raise AssertionError("图像直方图和取样结果不符")
    assert not paint.errors, paint.errors
    assert tone_scope.preview, "NO PREVIEW"

    def tag(name):
        return "fx:" + n["bae_fx"] + ":" + n.inputs[name].identifier

    def locate(name):
        return hit(
            next(k for *_, k in panel("LEFT")[1].hits if k[:3] == ("level_stop", row.name, tag(name))),
            "LEFT",
        )

    bpy.ops.screen.screenshot(filepath=str(WORK / "levelsw.png"))
    yield from gesture(hit(("clock", row.name, tag("灰度系数")), "LEFT"))
    s.frame_set(27)
    yield 0.3
    pos = locate("灰度系数")
    yield from gesture(pos, (pos[0] - 40, pos[1]), True)
    assert animation.resolve(row, tag("灰度系数")).times() == [0]
    assert abs(n.inputs["灰度系数"].default_value - 1) < 0.001
    yield from gesture(pos, (pos[0] - 40, pos[1]))
    print("GAMMA", n.inputs["灰度系数"].default_value, flush=True)
    assert animation.resolve(row, tag("灰度系数")).times() == [0, 27]
    assert n.inputs["灰度系数"].default_value > 1.08
    yield from gesture(hit(("hist_channels", n["bae_fx"]), "LEFT"))
    assert not n.get("bae_hist_colors", True)
    commands._run(C, ("set_value", row.name, tag("通道") + "|2"))
    yield 0.25
    pos = locate("红色输入白色")
    yield from gesture(pos, (pos[0] - 34, pos[1]))
    print("RED", n.inputs["红色输入白色"].default_value, flush=True)
    assert n.inputs["红色输入白色"].default_value < 0.99 and n.inputs["输入白色"].default_value == 1
    assert not paint.errors, paint.errors
    print("TONALUI PASS", flush=True)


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
