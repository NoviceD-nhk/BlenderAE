# SPDX-License-Identifier: GPL-3.0-or-later
"""Open, cancel, confirm and revisit the four Chinese light dialogs."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, panel, press, wait_hit

from blender_ae import (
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
    yield 0.24
    from ui_events import event

    from blender_ae import lighting

    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    xy = reg.x + reg.width // 2, reg.y + reg.height // 2
    for t in (None, "AREA", "POINT", "SPOT", "SUN"):
        event("MOUSEMOVE", xy, "NOTHING")
        yield 0.18
        with C.temp_override(area=area, region=reg):
            assert bpy.ops.bae.create("INVOKE_DEFAULT", form="LIGHT", light_type=t or "AREA") == {
                "RUNNING_MODAL"
            }
        yield 0.32
        if not t:
            yield from press("ESC", xy)
            assert len(p.layers) == 1
            continue
        bpy.ops.screen.screenshot(filepath=str(WORK / ("lamp-" + t + ".png")))
        yield from press("RET", xy)
        yield 0.39
        r = model.active(s)
        assert r and r.kind == "LIGHT" and r.obj.data.type == t and r.title == lighting.TYPES[t], (
            t,
            r.title,
        )
        print(t, r.title, flush=True)
    assert len(p.layers) == 5
    for kind, uid in [(r.obj.data.type, r.name) for r in p.layers if r.kind == "LIGHT"]:
        row = p.layers[uid]
        lamp = row.obj.data
        lamp.use_shadow = False
        lamp.energy = 11.83
        lamp.color = (0.4, 0.6, 0.75)
        if kind == "AREA":
            lamp.shape = "ELLIPSE"
            lamp.size_y = 6.72
        illumination = (lamp.color[:], lamp.energy, lamp.type, lamp.use_shadow)
        with C.temp_override(area=area, region=reg):
            assert bpy.ops.bae.dialog("INVOKE_DEFAULT", kind="layer_settings", uid=uid) == {"RUNNING_MODAL"}
        yield 0.35
        if kind == "AREA":
            bpy.ops.screen.screenshot(filepath=str(WORK / "lamp-settings.png"))
        yield from press("RET", xy)
        yield 0.27
        assert illumination == (lamp.color[:], lamp.energy, lamp.type, lamp.use_shadow)
        if kind == "AREA":
            assert lamp.shape == "ELLIPSE" and abs(lamp.size_y - 6.72) < 0.0001

    uid = engine.create(s, "SPHERE").name
    card = engine.create(s, "SOLID", size=(1.6, 1.6)).name
    p.layers[card].obj.location.x = -2.5
    workspace.redraw(C)
    button = ("accept_lights", uid)
    point = yield from wait_hit(button)
    assert [rec[-1] for rec in panel("TIME")[1].hits if rec[-1][0] == "accept_lights"] == [button]
    p.layers[uid].locked = True
    yield from gesture(point)
    assert materials.accepts_lights(p.layers[uid])
    p.layers[uid].locked = False
    bpy.ops.ed.undo_push(message="切换受灯光影响前")
    yield from gesture(point)
    assert not materials.accepts_lights(p.layers[uid]) and model.active(s).name == card
    bpy.ops.screen.screenshot(filepath=str(WORK / "receive-light-off.png"))
    yield from press("Z", point, ctrl=True)
    yield 0.5
    point = yield from wait_hit(button)
    assert materials.accepts_lights(C.scene.bae.layers[uid])
    yield from gesture(point)
    model.select(C.scene, C.scene.bae.layers[uid])
    yield from press("Y", point, ctrl=True, shift=True)
    yield 0.35
    bpy.ops.screen.screenshot(filepath=str(WORK / "receive-light.png"))
    yield from press("RET", point)
    yield 0.3
    assert not materials.accepts_lights(C.scene.bae.layers[uid])
    yield from gesture(point)
    assert materials.accepts_lights(C.scene.bae.layers[uid])
    bpy.ops.screen.screenshot(filepath=str(WORK / "receive-light-on.png"))
    assert not paint.errors, paint.errors
    print("LIGHTUI PASS", flush=True)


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
