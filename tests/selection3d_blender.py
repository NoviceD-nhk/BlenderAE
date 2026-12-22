# SPDX-License-Identifier: GPL-3.0-or-later
"""Create a camera inside a normal precomp following a shot. Drag all six controls."""
import runpy
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.argv += ["--", "--beacon"]
runpy.run_path(str(ROOT / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press
from blender_ae import animation, engine, gizmo, model, paint, sequences, workspace
from blender_ae.timing import Span

C = bpy.context


def run():
    for _ in range(200):
        if workspace._ready:
            break
        yield .1
    yield .5
    s = C.scene
    p = s.bae
    shot = sequences.shots(s)[0]
    engine.change_span(s, shot, Span.read(shot).trim("out", 30))
    s.frame_set(30)
    card = engine.create(s, "RECT", first=30, duration=33).obj
    uid = card["bae_id"]
    group = sequences.nest(s, "02")
    sequences.navigate(s, group)
    assert bpy.ops.bae.create(form="CAMERA") == {"FINISHED"}
    cam = model.active(s).obj
    assert s.camera == cam
    s.frame_set(42)
    model.select(s, p.layers[uid])
    workspace.redraw()
    yield .85
    assert not paint.errors, paint.errors
    hit(("camera_channels",))
    bpy.ops.screen.screenshot(filepath=str(WORK / "handles.png"))

    def control(index, rotation=False):
        reg, c = panel("PREVIEW")
        key, center, dirs, axes, arcs, movable = c.transform_gizmo
        assert key == uid and len(dirs) == 3 and movable and set(arcs) == {0, 1, 2}
        def xy(v):
            q = center + v * c.scale
            return round(reg.x + q.x), round(reg.y + q.y)
        if rotation:
            angle = arcs[index][0]
            return tuple(xy(gizmo.direction(a)*gizmo.RADIUS) for a in (angle, angle+.32))
        return tuple(xy(dirs[index]*d) for d in (c.axis_length-6, c.axis_length+22))

    start = card.location.copy()
    yield from gesture(*control(2), escape=True)
    assert (card.location-start).length < .0001
    for rotation in (False, True):
        for i in range(3):
            value = card.rotation_euler if rotation else card.location
            before = list(value)
            yield from gesture(*control(i, rotation))
            delta = [abs(x-y) for x, y in zip(before, value)]
            print("ROTATE" if rotation else "MOVE", i, delta, flush=True)
            assert delta[i] > .05 and sum(delta)-delta[i] < .001
    bpy.ops.screen.screenshot(filepath=str(WORK / "transformed.png"))
    yield from gesture(hit(("camera_move", "DOLLY"), "PREVIEW"))
    reg, _ = panel("PREVIEW")
    xy = reg.x+reg.width//2, reg.y+reg.height//2
    yield from gesture(xy, (xy[0], xy[1]+70))
    assert cam.location.z < 10
    assert animation.channels(model.active(s))["P"].times() == [30,42]
    assert not s.bae.base_camera.animation_data
    for t in (29, 30, 62, 63, 42):
        s.frame_set(t)
        assert s.camera == (sequences.shots(s)[0].shot_camera if t < 30 else cam if t < 63 else p.base_camera)
    yield from press("V",xy)
    assert not paint.errors, paint.errors
    print("SELECTION3D PASS", flush=True)


steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=.25)
