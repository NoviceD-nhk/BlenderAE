# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify GPU programs, rendered colours and visible layer order in a real viewport."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK

from blender_ae import (
    blending,
    engine,
    layer_stack,
    live_mix,
    mixmath,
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
    yield 0.5
    s = C.scene
    p = s.bae
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    a = np.array([0.21, 0.68, 0.79])
    b = np.array([0.78, 0.27, 0.53])
    lo = engine.create(s, "SOLID", "底图", size=(8, 4), color=(*a, 1.0)).obj
    hi = engine.create(s, "SOLID", "上层", size=(4, 2), color=(*b, 1.0)).obj
    p.show_handles = False
    path = str(WORK / "mixUI.png")
    programs = []

    def compile_all():
        if programs:
            return
        programs.append("busy")
        try:
            for mode in mixmath.NAMES:
                live_mix.mix_shader(mode)
                if mode not in mixmath.CUT | mixmath.DISSOLVE | {"ALPHA_ADD"}:
                    live_mix.mix_shader(mode, True)
                live_mix.mix_shader(mode, False, True)
                programs.append(mode)
        except Exception:
            traceback.print_exc()

    tag = bpy.types.SpaceView3D.draw_handler_add(compile_all, (), "WINDOW", "POST_PIXEL")
    workspace.redraw(C)
    yield 0.65
    bpy.types.SpaceView3D.draw_handler_remove(tag, "WINDOW")
    assert len(programs) == 39, programs

    def check(mode, expected, frame=3):
        blending.set_blend(hi, mode)
        engine.refresh(s)
        s.frame_set(frame)
        workspace.redraw(C)
        yield 0.5
        assert not paint.errors, paint.errors
        bpy.ops.screen.screenshot(filepath=path)
        pixels = bpy.data.images.load(path, check_existing=False)
        w, h = pixels.size
        data = np.empty(w * h * 4, np.float32)
        pixels.pixels.foreach_get(data)
        bpy.data.images.remove(pixels)
        value = data.reshape(h, w, 4)[cy - 4 : cy + 5, cx - 4 : cx + 5, :3].mean(axis=(0, 1))
        color = ((value + 0.055) / 1.055) ** 2.4
        print(mode, np.round(color, 3), np.round(expected, 3), flush=True)
        assert np.allclose(color, expected, atol=0.026), (mode, color, expected)

    yield from check("DIFFERENCE", abs(b - a))
    yield from check("MULTIPLY", a * b)
    yield from check("SCREEN", 1 - (1 - a) * (1 - b))
    lo.location.z = 1
    lo.color[3] = 0.4
    yield from check("DIFFERENCE", 0.4 * a + 0.6 * b, 4)
    lo.location.z = 0
    lo.color[3] = 1
    hi.color[3] = 0.45
    yield from check("MULTIPLY", a * (0.55 + 0.45 * b))
    p.layers[0].clipping = True
    yield from check("SCREEN", a + 0.45 * b * (1 - a))
    p.layers[0].clipping = False
    hi.color[3] = 1
    yield from check("NORMAL", b)
    assert not live_mix._sessions and not layer_stack.current(s)
    print("MIXUI PASS", flush=True)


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
