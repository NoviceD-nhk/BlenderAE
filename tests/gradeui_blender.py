# SPDX-License-Identifier: GPL-3.0-or-later
"""Color wheels, lookup slots and the three secondary selectors in a scrolled inspector."""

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
    from ui_events import event

    from blender_ae import catalog, eyedropper

    w, h = 384, 216
    y, x = np.mgrid[:h, :w]
    pic = bpy.data.images.new("渐变色", width=w, height=h, alpha=True, float_buffer=True)
    raw = np.stack(
        [(x / (w - 1)) ** 2, ((h - y) / h) ** 0.65, np.sin(x * 3 / w) * 0.36 + 0.12, np.ones_like(x)],
        axis=-1,
    ).astype(np.float32)
    pic.colorspace_settings.name = "Linear Rec.709"
    pic.alpha_mode = "PREMUL"
    pic.pixels.foreach_set(raw.ravel())
    pic.update()
    pic.pack()
    row = engine.create(s, "IMAGE", "色彩渐变", image=pic, color=(1, 1, 1, 1))
    n = catalog.apply(s, row, "E06.26")
    p.tab = "FX"
    workspace.redraw(C)
    yield 0.84

    uid = n["bae_fx"]

    assert not paint.errors, paint.errors

    def pick(name):
        return hit(("fold", "params:" + uid + ":" + name), "LEFT")

    yield from gesture(pick("色轮与匹配"))
    assert not paint.errors, paint.errors

    def wheel(index, kind="grade_wheel"):
        return [k for *_, k in panel("LEFT")[1].hits if k[0] == kind][index]

    code = wheel(1)
    ch = animation.resolve(row, code[2])
    middle = hit(code, "LEFT")
    ch.insert(0)
    s.frame_set(20)
    yield 0.22
    print("WHEEL", code, ch.label, ch.values(), flush=True)
    yield from gesture(middle, (middle[0] + 25, middle[1] + 21), True)
    print(ch.values(), ch.times(), flush=True)
    assert ch.times() == [0] and all(abs(0.5 - v) < 0.001 for v in ch.values()[:3])
    yield 0.5
    yield from gesture(middle, (middle[0] + 25, middle[1] + 21))
    print(ch.values(), ch.times(), flush=True)
    assert ch.times() == [0, 20] and ch.values()[0] > 0.68
    light = wheel(1, "grade_light")
    pos = hit(light, "LEFT")
    yield from gesture(pos, (pos[0], pos[1] + 15))
    assert animation.resolve(row, light[2]).values()[0] > 10
    bpy.ops.screen.screenshot(filepath=str(WORK / "wheels.png"))
    yield from press("LEFTMOUSE", middle)
    yield from press("LEFTMOUSE", middle)
    assert all(abs(0.5 - v) < 0.001 for v in ch.values()[:3])
    yield from gesture(pick("色轮与匹配"))
    yield from gesture(pick("基本校正"))
    assert hit(("table", row.name, uid, "Input"), "LEFT")
    assert hit(("sample_color", row.name, "lm:" + uid + ":white"), "LEFT")
    yield from gesture(pick("基本校正"))
    yield from gesture(pick("创意"))
    assert hit(("table", row.name, uid, "Look"), "LEFT")
    assert wheel(0)
    assert not paint.errors, paint.errors

    yield from gesture(pick("创意"))
    yield from gesture(pick("HSL 辅助"))
    assert not paint.errors, paint.errors
    cp = ("sample_color", row.name, "lm:" + uid + ":set")
    reg = workspace.region(eyedropper.view(C))
    pos = reg.x + reg.width // 2 + 36, reg.y + reg.height // 2 + 55
    yield from gesture(hit(cp, "LEFT"))
    event("MOUSEMOVE", pos, "NOTHING")
    yield 0.8
    print("SET", eyedropper.state.get("rgb"), flush=True)
    yield from press("LEFTMOUSE", pos)
    yield 0.3
    from blender_ae import grade_hsl as hsl

    orig = hsl.values(n, 0)
    print(orig, flush=True)
    assert abs((orig[1] - orig[0]) - 0.125) < 0.003

    def field(i, k):
        return hit(
            next(
                cmd for *_, cmd in panel("LEFT")[1].hits if cmd[:5] == ("grade_range", row.name, uid, i, k)
            ),
            "LEFT",
        )

    for key, delta in (("move", -20), ("left", -35), ("soft_right", 14)):
        pt = field(0, key)
        yield from gesture(pt, (pt[0] + delta, pt[1]), True)
        assert hsl.values(n, 0) == orig
        yield from gesture(pt, (pt[0] + delta, pt[1]))
        after = hsl.values(n, 0)
        print(key, orig, after, flush=True)
        assert after != orig
        orig = after
    p.inspector_scroll = 152
    workspace.redraw()
    yield 0.35
    bpy.ops.screen.screenshot(filepath=str(WORK / "hsldemo.png"))
    yield from gesture(hit(("reset_hsl", row.name, uid), "LEFT"))
    assert n.inputs["选择色相"].default_value == 110
    assert not paint.errors, paint.errors

    print("GRADEUI PASS", flush=True)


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
