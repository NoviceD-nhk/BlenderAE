# SPDX-License-Identifier: GPL-3.0-or-later
"""Test native view shading and X-ray without altering the render engine."""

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
    r = engine.create(s, "CUBE", "立方体")
    r.obj.rotation_euler = (0.24, -0.28, 0.32)
    model.select(s, r)
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    space = area.spaces.active
    sh = space.shading
    initial = (s.render.engine, s.render.film_transparent, s.camera, s.world)
    assert sh.type == "RENDERED"
    workspace.redraw(C)
    yield 0.65

    def button(key):
        return hit(("shading", key), "PREVIEW")

    def toggle(key):
        yield from gesture(button(key))
        yield 0.25
        print("着色", key, sh.type, sh.show_xray, sh.show_xray_wireframe, flush=True)
        if key not in {"XRAY", "OPTIONS"}:
            assert sh.type == key
        assert (s.render.engine, s.render.film_transparent, s.camera, s.world) == initial
        assert not paint.errors, paint.errors

    yield from toggle("XRAY")
    assert sh.type == "SOLID" and sh.show_xray
    yield from toggle("XRAY")
    assert not sh.show_xray
    yield from toggle("WIREFRAME")
    old = sh.show_xray_wireframe
    yield from toggle("XRAY")
    assert old != sh.show_xray_wireframe
    yield from toggle("SOLID")
    bpy.ops.screen.screenshot(filepath=str(WORK / "solid-view.png"))
    yield from toggle("OPTIONS")
    bpy.ops.screen.screenshot(filepath=str(WORK / "shading-options.png"))
    yield from press("ESC", button("OPTIONS"))
    yield from toggle("MATERIAL")
    yield 0.8
    yield from toggle("RENDERED")
    assert sh.type == "RENDERED"
    yield 0.48
    bpy.ops.screen.screenshot(filepath=str(WORK / "render-view.png"))
    assert not paint.errors, paint.errors
    print("VIEWSHADING PASS", flush=True)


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
