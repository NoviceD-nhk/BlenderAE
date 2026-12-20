# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the timeline disclosure triangles, shortcuts and scoped effect deletion."""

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
    animation,
    commands,
    engine,
    materials,
    model,
    paint,
    workspace,
)

C = bpy.context


def scale_controls(s):
    row = engine.create(s, "CUBE", "缩放测试")
    uid = row.name
    model.select(s, row)
    s.frame_set(10)
    workspace.redraw()
    yield from press("S", (yield from wait_hit(("select", uid))))
    link = yield from wait_hit(("scale_link", uid))
    ch = animation.resolve(row, "S")

    def check(*expected):
        assert all(abs(a - b) < 0.001 for a, b in zip(ch.values(), expected)), ch.values()

    def enter(axis, *digits):
        xy = hit(("value", uid, "S", axis))
        yield from gesture(xy)
        for key in (*digits, "RET"):
            yield from press(key, xy)

    assert row.scale_linked
    yield from enter(0, "ONE", "FIVE", "ZERO")
    check(150, 150, 150)
    yield from gesture(link)
    assert not row.scale_linked
    yield from enter(1, "SEVEN", "FIVE")
    check(150, 75, 150)
    yield from gesture(link)
    check(150, 75, 150)
    assert row.scale_linked and not ch.times()
    yield from gesture(hit(("axis", uid, "S", 1)))
    s.frame_set(20)
    yield from enter(2, "ONE", "ZERO", "ZERO")
    check(100, 50, 100)
    assert ch.times() == [10, 20] and [f.array_index for f in ch.fcurves()] == [1]
    yield from gesture(hit(("axis", uid, "S", 1)))
    yield from gesture(hit(("clock", uid, "S")))
    s.frame_set(30)
    xy = hit(("value", uid, "S", 1))
    end = (xy[0] + 60, xy[1])
    yield from gesture(xy, end, escape=True)
    check(100, 50, 100)
    assert ch.times() == [20]
    yield from gesture(xy, end)
    y = ch.values()[1]
    assert y > 50 and len(ch.keys_at(30)) == 3
    check(y * 2, y, y * 2)
    s.frame_set(20)
    check(100, 50, 100)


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
    from blender_ae import fx_geometry as geo
    from blender_ae import fx_stack, layerfx, timeline
    from blender_ae import property_groups as groups

    r = engine.create(s, "SOLID", "包装设计", size=(4, 2), color=(0.8, 0.4, 0.24, 1))
    uid = r.name
    model.select(s, r)
    s.frame_set(32)
    commands._run(C, ("add", "E07.16"))
    commands._run(C, ("add", "E15.08"))
    workspace.redraw()
    yield 0.8
    assert not paint.errors, paint.errors
    n = next(layerfx.corners(r.obj))
    a = geo.key(n)
    b = p.fx_focus
    assert a != b

    def visible():
        return dict(timeline.property_rows(r))

    def click():
        return hit(("bar", uid))

    print("groups", list(groups.details(r)), r.expanded, a, b, flush=True)
    r.expanded = ""
    r.open_groups = ""
    yield from press("E", click())
    print("e", r.expanded, list(visible()), flush=True)
    assert r.expanded == "E" and not visible()
    yield from gesture((yield from wait_hit(("branch", uid, a, False))))
    tag, ch = next(materials.mod_controls(n))
    assert tag in visible()
    ch.set(0, -1.2)
    ch.insert(32)
    ch.set(0, -2)
    ch.insert(95)
    s.frame_set(32)
    workspace.redraw()
    yield 0.23
    fx_stack.focus(p, r, [])
    yield 0.15
    bpy.ops.screen.screenshot(filepath=str(WORK / "branches.png"))
    yield from gesture(hit(("time_fx", uid, a)))
    assert p.fx_focus == a
    yield from press("D", hit(("time_fx", uid, a)), ctrl=True)
    print("duplicate", len(p.layers), list(groups.details(r)), flush=True)
    assert len(list(layerfx.corners(r.obj))) == 2 and len(p.layers) == 2
    yield 0.25
    yield from press("DEL", click())
    assert len(list(layerfx.corners(r.obj))) == 1 and len(p.layers) == 2
    yield from press("DEL", click())
    assert len(p.layers) == 2
    yield from gesture(hit(("time_toggle", uid, a)))
    assert not r.obj.modifiers[a[2:]].show_viewport
    yield from gesture(hit(("time_toggle", uid, a)))
    assert r.obj.modifiers[a[2:]].show_viewport
    yield from press("U", click())
    assert list(visible()) == [tag], list(visible())
    yield 0.56
    yield from press("U", click())
    yield from press("U", click())
    print("UU", r.expanded, list(visible()), flush=True)
    assert r.expanded == "Q" and tag in visible()
    yield from press("P", click(), alt=True, shift=True)
    assert animation.channels(r)["P"].times() == [32]
    yield from press("P", click(), alt=True, shift=True)
    assert not animation.channels(r)["P"].times()
    yield from press("P", click())
    yield from press("S", click(), shift=True)
    assert set(visible()) == {"P", "S"}
    yield from press("LEFTMOUSE", hit(("property", uid, "S")), alt=True, shift=True)
    assert set(visible()) == {"P"}
    yield from gesture(hit(("property", uid, "P")))
    yield from press("S", click())
    yield from press("S", click())
    assert r.expanded == "z" and set(visible()) == {"P"}, (r.expanded, set(visible()))
    yield from press("ACCENT_GRAVE", click(), ctrl=True)
    assert not r.expanded
    yield from press("ACCENT_GRAVE", click(), ctrl=True)
    assert tag in visible() and "S" in visible()
    yield from press("LEFTMOUSE", hit(("branch", uid, groups.ROOT, True)), ctrl=True)
    assert tag not in visible() and "S" in visible()
    yield from press("LEFTMOUSE", hit(("branch", uid, groups.ROOT, False)), ctrl=True)
    assert tag in visible()
    yield from press("E", click())
    yield from press("E", click())
    assert r.expanded == "X" and not visible(), list(visible())
    yield from press("R", click())
    yield from press("R", click())
    assert r.expanded == "M" and not visible()
    assert not paint.errors, paint.errors

    import json

    from blender_ae import deform, expressions

    commands._run(C, ("add", "E08.07"))
    item = expressions.stack(r.obj)[0]
    assert commands._run(C, ("bind", uid, json.dumps(["R", 2, uid, item["id"]]))) == commands.OK
    yield from press("E", click())
    yield from press("E", click())
    assert set(visible()) == {"R"}, list(visible())
    commands._run(C, ("fxop", "ctrl:" + item["id"], "delete"))
    deform.mask(r, [(-1, 0), (0, 0.8), (0.4, -0.34)])
    deform.add_pin(r, (0.0, 0.0), s.frame_current)
    workspace.redraw()
    yield 0.3
    yield from press("F", click())
    assert list(visible()) == ["mask:soft"]
    yield from press("M", click())
    assert "mask:0" in visible() and "mask:opacity" not in visible()
    yield 0.5
    yield from press("M", click())
    yield from press("M", click())
    assert {"mask:0", "mask:soft", "mask:opacity", "mask:mode"} <= set(visible())
    yield from press("T", click())
    yield from press("T", click())
    assert list(visible()) == ["mask:opacity"], list(visible())
    yield from press("P", click())
    yield from press("P", click())
    assert len(visible()) == 1 and next(iter(visible())).startswith("pin:")
    yield from press("U", click())
    yield from press("U", click())
    assert tag in visible() and not any(t.startswith("ctrl:") for t in visible())
    assert not paint.errors, paint.errors

    from blender_ae import markers, point_tools, timing

    point_tools.stop(s)
    s.frame_set(20)
    r = engine.create(s, "SOLID", "时间伸缩", first=10, duration=60)
    uid = r.name
    model.select(s, r)
    ch = animation.channels(r)["P"]
    ch.set(0, -1)
    ch.insert(21)
    ch.set(0, 1)
    ch.insert(61)
    m = markers.write(s, uid, 23, "拍点", 5)
    workspace.redraw()
    yield 0.6

    def clip():
        return hit(("stretch", uid))

    def read():
        span = timing.Span.read(r)
        print("retime", span, ch.times(), flush=True)
        return span

    initial = read()
    yield from press("R", clip(), ctrl=True, alt=True)
    assert read() == initial.reverse() and ch.times() == [18, 58]
    a = markers.lookup(s, uid, m)
    assert a["time"] == 56 and a["duration"] == 5
    yield from press("R", clip(), ctrl=True, alt=True)
    assert read() == initial and ch.times() == [21, 61]
    x, y = clip()
    yield from gesture(clip(), (x + 100, y))
    assert read().end > 105 and r.first == 10
    prior = read()
    yield from gesture(clip(), (x + 78, y), True)
    assert read() == prior
    s.frame_set(25)
    yield from press("COMMA", clip(), ctrl=True, shift=True)
    assert read().first == 25 and r.end == prior.end
    s.frame_set(100)
    yield from press("COMMA", clip(), ctrl=True, alt=True)
    assert read().first == 25 and r.end == 101
    yield from gesture(clip())
    yield 0.3

    yield from press("ESC", clip())
    yield from scale_controls(s)
    assert not paint.errors, paint.errors

    print("PROPSUI PASS", flush=True)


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
