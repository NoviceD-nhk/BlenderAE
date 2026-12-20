# SPDX-License-Identifier: GPL-3.0-or-later
"""Keyframe a color dial and edit an individual hue range in the real panel."""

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
    from blender_ae import catalog

    row = engine.create(s, "SOLID", "色相测试", color=(0.9, 0.05, 0.03, 1.0), size=(3, 2))
    model.select(s, row)
    n = catalog.apply(s, row, "E06.22")
    p.tab = "FX"

    def tag(name):
        return "fx:" + n["bae_fx"] + ":" + n.inputs[name].identifier

    def locate(op, name):
        return hit(next(k for *_, k in panel("LEFT")[1].hits if k[:3] == (op, row.name, tag(name))), "LEFT")

    workspace.redraw()
    yield 0.6
    assert not paint.errors, paint.errors
    commands._run(C, ("set_value", row.name, tag("通道控制") + "|2"))
    yield 0.4
    assert n.inputs["通道控制"].default_value == 2
    tag_hue = tag("红色色相")
    yield from gesture(hit(("clock", row.name, tag_hue), "LEFT"))
    s.frame_set(32)
    yield 0.15
    x, y = locate("dial", "红色色相")
    yield from gesture((x, y + 18), (x + 18, y), True)
    assert n.inputs["红色色相"].default_value == 0
    yield from gesture((x, y + 18), (x + 18, y))
    control = animation.resolve(row, tag_hue)
    print("dial", control.values(), control.times(), flush=True)
    assert 86 < control.values()[0] < 94 and control.times() == [0, 32]
    x, y = locate("range_stop", "红色右羽化")
    yield from gesture((x, y), (x + 36, y), True)
    assert abs(n.inputs["红色右羽化"].default_value - 45) < 0.01
    yield from gesture((x, y), (x + 36, y))
    assert n.inputs["红色右羽化"].default_value > 60
    yield from gesture(hit(("fold", "params:" + n["bae_fx"] + ":通道范围"), "LEFT"))
    assert hit(("value", row.name, tag("红色右羽化"), 0), "LEFT")
    assert not paint.errors, paint.errors
    bpy.ops.screen.screenshot(filepath=str(WORK / "hue.png"))
    yield from gesture(hit(("check_value", row.name, tag("彩色化")), "LEFT"))
    assert locate("dial", "着色色相")

    print("HUEUI PASS", flush=True)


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
