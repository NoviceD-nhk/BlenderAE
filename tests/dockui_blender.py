# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise dock icons, editing swatches, timeline focus and release-to-open dialogs."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press, wait_hit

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
    from ui_events import event

    from blender_ae import motion_focus as focus
    from blender_ae import motion_ink as ink
    from blender_ae import motion_tools as tools

    layer = engine.create(s, "RECT", "图形", size=(3.0, 2.1))
    uid = layer.name
    model.select(s, layer)
    if not wide:
        p.dock_motion = True
    role = "MOTION" if wide else "RIGHT"
    s.frame_set(0)
    workspace.redraw(C)
    yield 0.42

    def click(*cmd):
        xy = yield from wait_hit(cmd, role)
        yield from gesture(xy)

    def snap(k):
        assert not paint.errors, paint.errors
        reg, c = panel(role)
        print(k, c.width, c.height, reg.x, reg.y, reg.width, reg.height, flush=True)
        bpy.ops.screen.screenshot(filepath=str(WORK / (k + ".png")))

    snap("mthome")
    from blender_ae import animation, keys

    yield from click("motion_page", "MORE")
    yield from click("anchor_range", "COMP")
    assert p.motion_page == "HOME" and p.anchor_range == "COMP"
    yield from click("snap", 0)
    yield from click("motion_page", "MORE")
    yield from click("anchor_range", "LAYER")
    yield from click("snap", 4)
    assert layer.obj.location.length < 1e-4
    ch = animation.channels(layer)["P"]
    ch.insert(0)
    ch.set(1, 1.0)
    ch.insert(30)
    s.frame_set(0)
    keys.highlight(s, {(uid, "P", 0), (uid, "P", 30)})
    p.ease_in, p.ease_out = 38.0, 65.0
    yield from click("curve", "user")
    yield from click("motion_page", "MORE")
    yield from click("motion_page", "EASE")
    hit(("value", "", "ease_in", 0), role)
    hit(("value", "", "ease_out", 0), role)
    p.ease_in, p.ease_out = 10.0, 10.0
    yield from click("motion_ease", "pick")
    assert abs(p.ease_in - 38) < 0.01 and abs(p.ease_out - 65) < 0.01
    yield from click("motion_ease", "new")
    yield 0.2
    yield from press("RET", hit(("motion_ease", "new"), role))
    yield 0.22
    assert len(p.motion_eases) == 1
    yield from click("curve", "auto")
    yield from click("motion_ease", "apply", 0)
    assert ch.fcurves(1)[0].keyframe_points[0].handle_right_type == "FREE"
    snap("mteases")
    yield from click("motion_ease", "remove", 0)
    assert not p.motion_eases
    yield from click("motion_page", "HOME")
    ch.disable()
    model.select(s, layer)
    yield from click("motion_page", "TOOLS")
    snap("mttools")
    for t in tools.TOOLS:
        hit(("motion_tool", t), role)
    yield from click("motion_tool", "fliph")
    assert layer.obj.scale.x == -1.0
    xy = hit(("motion_tool", "vector"), role)
    event("LEFTMOUSE", xy, ctrl=True)
    yield 0.12
    event("LEFTMOUSE", xy, "RELEASE", ctrl=True)
    yield 0.16
    print("fav", p.motion_fast)
    assert "vector" in p.motion_fast
    yield from click("motion_page", "COLOR")
    yield from click("motion_color", "target", "STROKE")
    assert ink.stroke(layer.obj)
    yield from click("motion_color", "swatch", 6)
    snap("mtcolor")
    cmd = next(item for *_, item in panel(role)[1].hits if item[:2] == ("motion_color_drag", "disk"))
    xy = hit(cmd, role)
    yield from gesture(xy, (xy[0] + 58, xy[1] + 29))
    focus.create(s, "背景")
    yield from click("motion_page", "FOCUS")
    yield from click("focus_motion", "time")
    assert p.motion_focus == uid
    snap("mtfocus")
    yield from gesture(hit(("focus_motion", "reset")))
    assert not p.motion_focus
    yield from click("motion_page", "HOME")
    snap("mtlast")
    hit(("motion_tool", "vector"), role)
    yield from click("motion_page", "TOOLS")
    yield from click("motion_tool", "burst")
    yield 0.35
    print("dialog selection", model.active(s).title, flush=True)
    snap("mtdialog")
    assert model.active(s).name == uid
    yield from press("ESC", hit(("motion_tool", "burst"), role))
    yield 0.15
    assert model.active(s).name == uid
    yield from click("motion_tool", "burst")
    yield 0.24
    yield from press("RET", hit(("motion_tool", "burst"), role))
    yield 0.32
    assert model.active(s).title.startswith("放射线")
    assert not paint.errors, paint.errors
    print("DOCKUI PASS", flush=True)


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
