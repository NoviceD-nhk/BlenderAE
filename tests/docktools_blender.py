# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise every animation tool through the real dock, including dialog confirmation."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import press, wait_hit

from blender_ae import (
    animation,
    canvas,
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
    from ui_events import event

    from blender_ae import deform, expressions, keys, layerfx, project
    from blender_ae import motion_tools as mt

    role = "MOTION" if wide else "RIGHT"
    if not wide:
        p.dock_motion = True
    p.motion_page = "TOOLS"
    done = set()
    rows = p.layers

    def tool(t, alt=False):
        p.motion_page = "TOOLS"
        workspace.redraw(C)
        yield 0.16
        cmd = ("motion_tool", t)
        xy = yield from wait_hit(cmd, role)
        event("MOUSEMOVE", xy, "NOTHING")
        yield 0.075
        yield from press("LEFTMOUSE", xy, alt=alt)
        if t in mt.DIALOGS:
            yield 0.18
            yield from press("RET", xy)
        yield 0.2
        assert not paint.errors, paint.errors
        print("CLICK", t, flush=True)
        done.add(t)

    def make(form="RECT", name="画卡", x=0):
        canvas.key_selection.clear()
        r = engine.create(s, form, name, text="AB" if form == "TEXT" else "字")
        r.obj.location.x = x
        model.select(s, r)
        return r.name

    def loc(uid):
        return animation.channels(rows[uid])["P"]

    def select(*ids):
        canvas.key_selection.clear()
        model.select_ids(s, list(ids))

    def has(uid, kind):
        return any(layerfx.kind_of(m) == kind for m in rows[uid].obj.modifiers)

    def add_motion(a):
        s.frame_set(0)
        select(a)
        loc(a).insert(0)
        loc(a).set(0, 1.25)
        loc(a).insert(20)
        s.frame_set(4)
        rows[a].expanded = "P"
        keys.property_click(s, a, "P", False)

    s.frame_set(0)
    a = make(x=-1.5)
    b = make(x=1.0)
    add_motion(a)
    yield from tool("excite")
    assert loc(a).fcurves(0)[0].modifiers
    yield from tool("jump")
    assert len(loc(a).fcurves(0)[0].modifiers) == 2
    yield from tool("dynamics")
    assert len(loc(a).fcurves(0)[0].modifiers) == 3
    yield from tool("spin")
    assert animation.channels(rows[a])["R"].fcurves(2)
    yield from tool("trash")
    assert len(loc(a).fcurves(0)[0].modifiers) == 0
    yield from tool("blend")
    assert loc(a).fcurves(0)[0].keyframe_points[0].interpolation == "BEZIER"
    s.frame_set(37)
    yield from tool("clone", True)
    assert 57 in loc(a).times()
    yield from tool("grab")
    assert rows[b].selected
    keys.property_click(s, a, "P", False)
    yield from tool("animo")
    assert loc(a).drivers() and expressions.stack(rows[a].obj)
    yield from tool("trash")
    select(a, b)
    yield from tool("delay")
    assert loc(b).drivers()
    yield from tool("trash")
    select(a)
    yield from tool("trace")
    assert has(model.active(s).name, "MOTION_TRACE")
    select(a, b)
    yield from tool("vector")
    assert has(model.active(s).name, "MOTION_VECTOR")
    yield from tool("burst")
    burst = model.active(s).name
    assert has(burst, "MOTION_BURST")
    s.frame_set(s.frame_current + 5)
    yield from tool("break")
    assert len(model.picked(s)) == 12
    select(b)
    yield from tool("fliph")
    yield from tool("flipv")
    assert rows[b].obj.scale[:2] == (-1.0, -1.0)
    select(a, b)
    yield from tool("falloff")
    assert animation.channels(rows[a])["S"].drivers()
    yield from tool("trash")
    select(a, b)
    yield from tool("stare")
    assert rows[a].obj.constraints
    yield from tool("trash")
    select(a, b)
    yield from tool("orbit")
    assert model.active(s).obj == rows[a].obj.parent
    select(b)
    yield from tool("echo")
    assert len(model.picked(s)) == 4
    yield from tool("rename")
    group = [r.name for r in model.picked(s)]
    assert rows[group[0]].title.endswith("01")
    old = [rows.find(uid) for uid in group]
    yield from tool("reverse")
    assert [rows.find(uid) for uid in group] == old[::-1]
    yield from tool("parent", True)
    assert rows[group[-1]].obj.parent == rows[group[-2]].obj
    yield from tool("null")
    assert rows[group[0]].obj.parent == model.active(s).obj
    shape = make()
    yield from tool("trim")
    assert has(shape, "TRIM_PATHS")
    art = make("SOLID")
    yield from tool("warp")
    assert materials.effects(rows[art].obj)
    tex = make()
    select(art, tex)
    yield from tool("texture")
    assert rows[tex].matte_id == art
    yield from tool("vignette")
    assert model.active(s).title.startswith("暗角")
    make("TEXT")
    yield from tool("textbreak")
    assert [r.obj.data.body for r in model.picked(s)] == ["A", "B"]
    yield from tool("sort")
    assert any(x.kind == "FOLDER" for x in project.items().values())
    for t in ("pinplus", "cloth"):
        card = make("SOLID")
        for y in (0.7, -0.7):
            deform.add_pin(rows[card], (0, y), 0)
        yield from tool(t)
        if t == "cloth":
            assert has(card, "CLOTH")
            point_tools.stop(s)
        else:
            assert len(model.picked(s)) == 2 and all(r.kind == "NULL" for r in model.picked(s))
    print("32 tools", len(done), flush=True)
    assert set(mt.TOOLS) == done and len(done) == 32
    print("DOCKTOOLS PASS", flush=True)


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
