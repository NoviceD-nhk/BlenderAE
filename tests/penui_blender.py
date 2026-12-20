# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit a mask with the pen on the real preview, including insertion and cancellation."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, press

from blender_ae import (
    engine,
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
    from ui_events import event

    from blender_ae import paths

    sys.path.insert(0, str(root / "tools"))
    from swatch_scene import lake

    pic = bpy.data.images.new("帆船", width=960, height=540, alpha=True, float_buffer=True)
    pic.colorspace_settings.name = "Linear Rec.709"
    pic.alpha_mode = "PREMUL"
    pic.pixels.foreach_set(lake().ravel())
    pic.update()
    card = engine.create(s, "IMAGE", "湖面", image=pic, color=(1, 1, 1, 1))
    model.select(s, card)
    n = paths.append(card, [(-3, -1), (3, -1), (2.6, 1.8), (-2.6, 1.8)])
    s.frame_set(0)
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def view(x, y):
        with C.temp_override(area=area, region=reg):
            q = point_tools.project(C, card.obj, (x, y))
            return round(reg.x + q.x), round(reg.y + q.y)

    def action(a, b=None, cancel=False, **mods):
        event("MOUSEMOVE", a, "NOTHING", **mods)
        yield 0.1
        event("LEFTMOUSE", a, **mods)
        yield 0.15
        if b:
            event("MOUSEMOVE", b, "NOTHING", **mods)
            yield 0.2
        if cancel:
            yield from press("ESC", b or a)
        event("LEFTMOUSE", b or a, "RELEASE", **mods)
        yield 0.35

    def points():
        return np.array(point_tools.mask_geometry(n)[0])

    workspace.redraw()
    yield 0.62
    yield from press("G", view(0, 0))
    assert p.tool == "PEN", p.tool
    original = points()
    yield from action(view(0, -1))
    print("ADD", points(), flush=True)
    assert paths.count(n, 0) == 5 and np.allclose(points()[1], (0, -1), atol=0.04)
    yield from action(view(0, -1), view(0, -1.9))
    assert np.allclose(points()[1], (0, -1.9), atol=0.04)
    yield from action(view(0, -1.9), alt=True)
    assert abs(paths.socket(n, 0, "手柄 2").default_value[0]) > 0.5
    yield from action(view(0, -1.9), alt=True)
    assert np.linalg.norm(paths.socket(n, 0, "手柄 2").default_value[:]) == 0
    yield from action(view(0, -1.9), view(1.6, -1.7), alt=True)
    assert abs(paths.socket(n, 0, "手柄 2").default_value[0] - 1.6) < 0.05
    yield from action(view(0, -1.9))
    print("REMOVE", points(), flush=True)
    assert np.allclose(points(), original)
    yield from action(view(0, -1), view(0, -2.1), ctrl=True)
    assert np.allclose(points(), original)
    assert paths.socket(n, 0, "手柄 1").default_value[1] < -1.3
    arm = paths.socket(n, 0, "手柄 1").default_value[:]
    yield from action(view(0, -2.1))
    assert paths.count(n, 0) == 5
    yield from action(view(0, -2.1))
    assert np.allclose(points(), original)
    assert np.allclose(paths.socket(n, 0, "手柄 1").default_value[:], arm, atol=0.02)
    yield from action(view(-3, -1), view(-2, -0.7), True, ctrl=True, alt=True)
    assert np.allclose(points(), original)
    yield from action(view(-3, -1), view(-2.93, -0.92), ctrl=True, alt=True)
    assert np.allclose(points(), original + (0.07, 0.08), atol=0.04)
    yield from action(view(2.67, 1.88), view(1.54, 2.57), alt=True)
    yield from action(view(-2.53, 1.88), view(-3.36, 1.22), alt=True)
    assert not paint.errors, paint.errors
    workspace.redraw()
    yield 0.6
    bpy.ops.screen.screenshot(filepath=str(WORK / "penui.png"))
    yield from press("RET", view(0, 0))
    assert not p.tool and not paint.errors, paint.errors

    print("PENUI PASS", flush=True)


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
