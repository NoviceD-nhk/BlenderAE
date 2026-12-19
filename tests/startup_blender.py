"""Check the launcher, wide layout, motion controls and the searchable offline catalog."""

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
    canvas,
    commands,
    engine,
    materials,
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
    bpy.ops.screen.screenshot(filepath=str(WORK / "start.png"))
    yield 0.24
    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    r = engine.create(s, "SOLID", "矩形", size=(4, 3))
    uid = r.name
    s.frame_set(10)
    model.select(s, r)
    workspace.redraw()
    yield 0.55
    if wide:
        yield from gesture(hit(("snap", 0), "MOTION"))
        assert abs(r.obj.location.x + 2) < 0.001, tuple(r.obj.location)
        assert abs(r.obj.location.y - 1.5) < 0.001
        yield from gesture(hit(("snap", 4), "MOTION"))
        assert r.obj.location.length < 0.0001
        print("OK anchor", flush=True)
    yield from gesture(hit(("library", "PRESET"), "RIGHT"))
    assert p.library_tab == "PRESET"
    yield from gesture(hit(("effect", "P00.01"), "RIGHT"), hit(("bar", uid)))
    assert len(animation.channels(r)["T"].times()) >= 2
    assert "U" in r.expanded
    if wide:
        yield from gesture(hit(("key", uid, "T", 10.0)))
        assert canvas.key_selection
        yield from gesture(hit(("curve", "slow"), "MOTION"))
        pt = animation.channels(r)["T"].keys_at(10)[0][1]
        assert pt.interpolation == "BEZIER" and pt.handle_right_type == "FREE"
    print("OK catalog animation", flush=True)
    yield from gesture(hit(("library", "EFFECT"), "RIGHT"))
    p.query = "Fractal Noise"
    workspace.redraw()
    yield 0.28
    yield from gesture(hit(("effect", "E13.02"), "RIGHT"), hit(("bar", uid)))
    assert materials.effects(r.obj)[0]["kind"] == "NOISE"
    p.query = "Mocha AE"
    workspace.redraw()
    yield 0.24
    assert hit(("catalog_info", "E03.00"), "RIGHT")
    assert not any(item[-1] == ("effect", "E03.00") for item in panel("RIGHT")[1].hits)
    yield from gesture(hit(("clear", "search"), "RIGHT"))
    assert not p.query
    r2 = engine.create(s, "NULL")
    r = p.layers[uid]
    assert commands._run(C, ("set_parent", uid, r2.name)) == commands.OK
    assert r.obj.parent == r2.obj
    assert commands._run(C, ("set_parent", uid, "")) == commands.OK
    assert not r.obj.parent
    assert commands._run(C, ("set_blend", uid, "MULTIPLY")) == commands.OK
    assert r.blend == "MULTIPLY"
    s.frame_set(60)
    workspace.redraw()
    yield 0.4
    assert not paint.errors, paint.errors
    print("STARTUP PASS", flush=True)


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
