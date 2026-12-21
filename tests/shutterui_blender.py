# SPDX-License-Identifier: GPL-3.0-or-later
import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, event, gesture, hit, panel, press, wait_hit

from blender_ae import canvas, engine, model, paint, workspace

C = bpy.context


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.12
    assert workspace._ready and not paint.errors, paint.errors
    yield 0.5
    s = C.scene
    p = s.bae

    import numpy as np

    from blender_ae import animation, layer_stack, live_mix

    p.show_handles = False
    s.render.resolution_x, s.render.resolution_y = 320, 180
    ids = []
    for i, y in enumerate((1.35, -1.35)):
        row = engine.create(s, "SOLID", "运动" + str(i), size=(2, 1.6), color=(1 - i, i, 0, 1))
        ids.append(row.name)
        row.obj.location.y = y
        for frame, x in ((9, -2), (11, 2), (14, 2)):
            row.obj.location.x = x
            row.obj.keyframe_insert(data_path="location", frame=frame, index=0)
        for point in animation.bag(row.obj).fcurves[0].keyframe_points:
            point.interpolation = "LINEAR"
    a, b = ids
    s.frame_set(10)
    shots = []
    original = live_mix.Screen.render

    def watch(screen, ctx, scene=None):
        ok = original(screen, ctx, scene)
        if ok and scene is None and not shots:
            w, h = screen.size
            shots.append(np.asarray(screen.color.read(), dtype=np.float32).reshape(h, w, 4))
        return ok

    def capture():
        shots.clear()
        workspace.redraw()
        for _ in range(60):
            yield 0.07
            assert not paint.errors, paint.errors
            if shots:
                break
        assert shots
        frame = shots[0]
        assert np.isfinite(frame).all()
        result = []
        for i in range(2):
            channel = frame[:, :, i]
            strip = channel[np.argmax(channel.sum(axis=1))]
            assert strip.max() > 0.9, (i, strip.max(), frame.shape)
            result.append(np.count_nonzero((strip > 0.04) & (strip < 0.96)))
        print("TEST GPU edge widths", result, flush=True)
        return result

    live_mix.Screen.render = watch
    workspace.redraw()
    xy = yield from wait_hit(("motion_blur", a))
    assert not layer_stack.current(s) and not s.render.use_motion_blur
    yield from gesture(xy)
    assert p.layers[a].motion_blur and not p.layers[b].motion_blur
    blurred, sharp = yield from capture()
    assert blurred > 22 and sharp < 5
    bpy.ops.screen.screenshot(filepath=str(WORK / "layer-blur.png"))
    s.frame_set(13)
    assert max((yield from capture())) < 5
    s.frame_set(10)
    yield from gesture(hit(("motion_blur_master",)))
    assert not p.motion_blur_master and not layer_stack.current(s) and p.layers[a].motion_blur
    yield from gesture(hit(("motion_blur_master",)))
    assert p.motion_blur_master
    blurred, sharp = yield from capture()
    assert blurred > 22 and sharp < 5
    model.select_ids(s, ids, focus=a)
    workspace.redraw()
    yield from gesture(hit(("motion_blur", b)))
    assert all(p.layers[u].motion_blur for u in ids)
    assert min((yield from capture())) > 22
    p.layers[b].locked = True
    yield from gesture(hit(("motion_blur", a)))
    assert not p.layers[a].motion_blur and p.layers[b].motion_blur
    sharp, blurred = yield from capture()
    assert sharp < 5 and blurred > 22
    p.layers[b].locked = False
    yield from gesture(hit(("motion_blur", b)))
    assert not layer_stack.current(s) and not s.render.use_motion_blur
    live_mix.Screen.render = original
    assert not paint.errors, paint.errors
    print("SHUTTERUI PASS", flush=True)

steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.25)
