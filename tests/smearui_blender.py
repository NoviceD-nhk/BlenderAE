# SPDX-License-Identifier: GPL-3.0-or-later
"""Move the mask center in the composition, key it and cancel a later drag."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, press, wait_hit

from blender_ae import (
    engine,
    materials,
    model,
    paint,
    point_tools,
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

    from blender_ae import deform, paths

    sys.path.insert(0, str(root / "tools"))
    from swatch_scene import lake

    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    pic = bpy.data.images.new("帆船", width=960, height=540, alpha=True, float_buffer=True)
    pic.colorspace_settings.name = "Linear Rec.709"
    pic.alpha_mode = "PREMUL"
    pic.pixels.foreach_set(lake().ravel())
    pic.update()
    card = engine.create(s, "IMAGE", "帆船", image=pic, color=(1, 1, 1, 1))
    uid = card.name
    model.select(s, card)

    def box(x, y, w, h):
        mask = deform.mask(
            card, [(x + u * w * 0.5, y + v * h * 0.5) for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        )
        paths.socket(mask, paths.selected(mask), "模式").default_value = 1

    box(0, 0, 9.5, 5.1)
    box(-1.9, -0.8, 2.66, 2.55)
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def view(x, y):
        with C.temp_override(area=area, region=reg):
            q = point_tools.project(C, card.obj, (x, y))
            return round(reg.x + q.x), round(reg.y + q.y)

    s.frame_set(0)
    p.query = "涂抹"
    workspace.redraw()
    yield 0.55
    xy = yield from wait_hit(("effect", "E07.29"), "RIGHT")
    yield from gesture(xy, hit(("bar", uid)))
    yield 0.35
    fx = materials.effects(card.obj)[-1]
    fx.inputs["百分比"].default_value = 100
    tag, ch = next((k, v) for k, v in materials.fx_controls(fx) if v.label == "蒙版位移")
    print("guide", tag, ch.values(), point_tools.smear_guide(card, ch)[:2], flush=True)
    yield from gesture((yield from wait_hit(("clock", uid, tag), "LEFT")))
    yield from gesture((yield from wait_hit(("tool", "POINT", tag), "LEFT")))
    assert p.tool == "POINT"
    s.frame_set(24)
    yield 0.52
    start = view(-1.9, -0.8)
    end = view(0.85, -0.15)
    with C.temp_override(area=area, region=reg):
        projected = next(point_tools.projected(C, card))[1]
        assert np.allclose((reg.x + projected.x, reg.y + projected.y), start, atol=1)
    yield from gesture(start, end)
    yield 0.42
    print("offset", ch.values(), ch.times(), flush=True)
    assert np.allclose(ch.values(), (2.75, 0.65), atol=0.04) and ch.times() == [0, 24]
    s.frame_set(48)
    yield 0.24
    yield from gesture(end, view(1.42, 0.73), escape=True)
    assert np.allclose(ch.values(), (2.75, 0.65), atol=0.04) and ch.times() == [0, 24]
    s.frame_set(24)
    workspace.redraw()
    yield 0.62
    bpy.ops.screen.screenshot(filepath=str(WORK / "smearui.png"))
    yield from press("RET", end)
    assert not p.tool and not paint.errors, paint.errors
    print("SMEARUI PASS", flush=True)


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
