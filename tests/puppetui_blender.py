# SPDX-License-Identifier: GPL-3.0-or-later
"""Place IK and strand controls with the viewport mouse."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import gesture, hit, press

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

    from blender_ae import puppet

    panel_row = engine.create(s, "SOLID", "手臂", color=(0.1, 0.31, 0.56, 1), size=(5.25, 4))
    model.select(s, panel_row)
    s.frame_set(0)
    if not wide:
        p.dock_motion = True
    role = "MOTION" if wide else "RIGHT"
    workspace.redraw(C)
    yield 0.5
    yield from gesture(hit(("motion_page", "BIND"), role))
    assert p.motion_page == "BIND"
    yield from gesture(hit(("puppet", "ARM"), role))
    assert p.tool == "PUPPET"
    a = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(a)

    def view(x, y):
        with C.temp_override(area=a, region=reg):
            q = point_tools.project(C, panel_row.obj, (x, y))
        return round(reg.x + q.x), round(reg.y + q.y)

    yield from gesture(view(-1.5, 0))
    yield from gesture(view(0.5, 0.7))
    yield from press("BACK_SPACE", view(0.5, 0.7))
    assert len(point_tools.state["points"]) == 1
    yield from gesture(view(0, -1.15))
    yield from gesture(view(1.5, 0))
    print("Binding", point_tools.state, flush=True)
    m = panel_row.obj.modifiers[point_tools.state["modifier"]]
    assert m.node_group["bae_layerfx"] == "ARM"
    wrist = puppet.connectors(m)["手腕"]
    assert wrist.times() == [0]
    s.frame_set(15)
    yield 0.25
    yield from gesture(view(1.5, 0), view(0.7, 1.1), True)
    assert wrist.times() == [0]
    yield from gesture(view(1.5, 0), view(0.7, 1.1))
    print("IK handle", wrist.values(), wrist.times(), flush=True)
    assert wrist.times() == [0, 15] and np.allclose(wrist.values(), (0.7, 1.1), atol=0.025)
    a0, b0, c0 = puppet.pose(m)
    yield from gesture(view(*b0))
    assert (puppet.pose(m)[1] - b0).length > 1
    yield from press("ESC", view(0.75, 0))
    assert not p.tool
    yield from gesture(hit(("puppet", "STRAND"), role))
    yield from gesture(view(-2, 1.33))
    yield from gesture(view(-2, -1.33))
    mod = panel_row.obj.modifiers[point_tools.state["modifier"]]
    print("Sway", mod.name, flush=True)
    assert mod.node_group["bae_layerfx"] == "STRAND"
    assert not paint.errors, paint.errors
    yield from gesture(hit(("puppet", "END"), role))
    assert not p.tool
    yield from gesture(hit(("puppet", "EDIT", m.name), role))
    assert p.tool == "PUPPET" and point_tools.state["modifier"] == m.name
    yield from press("ESC", view(0.2, 0))
    assert not paint.errors

    print("PUPPETUI PASS", flush=True)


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
