# SPDX-License-Identifier: GPL-3.0-or-later
"""A click opens the profile list and keeps it open for the next action."""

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
    from blender_ae import catalog, icc_fx

    a = engine.create(s, "SOLID", "色板", size=(4.0, 3.0), color=(0.2, 0.3, 0.5, 1.0))
    model.select(s, a)
    p.tab = "FX"
    n = catalog.apply(s, a, "E21.03")
    uid = n["bae_fx"]

    def key(k):
        return hit(("icc", uid, k), "LEFT")

    workspace.redraw()
    yield 0.5
    yield from gesture(key("lin_dst"))
    assert icc_fx.settings(n.node_tree)["lin_dst"]
    commands._run(C, ("icc", uid, "dst|p3"))
    assert icc_fx.settings(n.node_tree)["dst"] == "p3"
    yield 0.4
    yield from gesture(key("compensate"))
    assert icc_fx.settings(n.node_tree)["compensate"]
    assert key("scene_ref")
    commands._run(C, ("icc", uid, "scene_ref|off"))
    assert icc_fx.settings(n.node_tree)["scene_ref"] == "off"
    yield 0.3
    bpy.ops.screen.screenshot(filepath=str(WORK / "profileui.png"))
    yield from gesture(key("src"))
    yield 0.3
    yield from press("DOWN_ARROW", key("src"))
    yield from press("RET", key("src"))
    yield 0.25
    print("selected", icc_fx.settings(n.node_tree), flush=True)
    assert icc_fx.settings(n.node_tree)["src"] == "srgb"
    yield from gesture(key("intent"))
    yield from press("ESC", key("intent"))
    yield from gesture(hit(("fx_reset", uid), "LEFT"))
    assert icc_fx.settings(n.node_tree) == icc_fx.DEFAULT
    assert not paint.errors, paint.errors
    print("PROFILEUI PASS", flush=True)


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
