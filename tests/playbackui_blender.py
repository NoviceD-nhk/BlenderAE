# SPDX-License-Identifier: GPL-3.0-or-later
"""Play and scrub an animated outer pin, including a blended auxiliary view."""
import runpy
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
runpy.run_path(str(ROOT / "tools/launch.py"))
from ui_events import event, gesture, hit, panel

from blender_ae import canvas, compositions, deform, engine, layer_stack, live_mix, model, paint, workspace

C = bpy.context


def run():
    for _ in range(180):
        if workspace._ready:
            break
        yield 0.1
    assert workspace._ready
    yield 0.4
    s = C.scene
    s.render.resolution_x, s.render.resolution_y = 512, 288
    rows = s.bae.layers
    engine.create(s, "RECT", size=(4, 3))
    model.select_ids(s, [r.name for r in rows])
    actor = compositions.nest(s, "人物")
    uid = actor.name
    assert actor.stage
    engine.create(s, "SOLID", size=(14, 9))
    rows.move(0, 1)
    actor = rows[uid]
    deform.add_pin(actor, (-1, 0), 0)
    tag = deform.add_pin(actor, (1, 0), 0)
    pin = dict(deform.pin_channels(actor.obj))[tag]
    pin.set(0, 2.0)
    pin.insert(60)
    actor.expanded = ""
    engine.refresh(s)
    s.frame_set(0)
    workspace.redraw()
    yield 1.2
    assert not paint.errors, paint.errors
    original = live_mix.draw
    observed = []

    def watch(ctx, c, box):
        texture = original(ctx, c, box)
        if ctx.screen.is_animation_playing or canvas.drag.get("seek"):
            obj = rows[uid].obj
            view = ctx.view_layer
            if texture:
                view = next(v for v in layer_stack.layers(s).values() if obj.name in v.objects)
            graph = view.depsgraph
            pose = obj.evaluated_get(graph)
            x = dict(deform.pin_channels(pose))[tag].values()[0]
            observed.append((s.frame_current, graph.scene_eval.frame_current, bool(texture),
                             x, pose.bound_box[4][0], id(panel("TIME")[1])))
        return texture

    live_mix.draw = watch
    for mode in ("NORMAL", "SCREEN"):
        rows[uid].blend = mode
        engine.refresh(s)
        s.frame_set(0)
        workspace.redraw()
        yield 0.45
        observed.clear()
        bpy.ops.screen.animation_play()
        for _ in range(45):
            yield 0.1
            if len(observed) >= 10:
                break
        bpy.ops.screen.animation_cancel(restore_frame=False)
        yield 0.35
        print(mode, observed[:12], flush=True)
        assert len(observed) >= 5 and all(f == t for f, t, *_ in observed)
        assert all(o[2] == (mode != "NORMAL") for o in observed[1:])
        assert len({o[3] for o in observed}) > 3 and len({o[4] for o in observed}) > 3
        assert len({o[5] for o in observed}) < len(observed)
        assert not live_mix._native
        assert all(v.depsgraph.scene_eval.frame_current == s.frame_current
                   for v in layer_stack.layers(s).values())
    rows[uid].blend = "NORMAL"
    engine.refresh(s)
    s.frame_set(0)
    workspace.redraw()
    yield 0.5
    reg, c = panel("TIME")

    def at(t):
        return reg.x + round(c.track.x(t) * c.scale), reg.y + reg.height - round(46 * c.scale)

    event("MOUSEMOVE", at(8), "NOTHING")
    yield 0.1
    event("LEFTMOUSE", at(8))
    yield 0.15
    for t in (32, 5, 45, 10, 26):
        event("MOUSEMOVE", at(t), "NOTHING")
    yield 0.4
    assert s.frame_current == 26, s.frame_current
    event("LEFTMOUSE", at(19), "RELEASE")
    yield 0.4
    assert s.frame_current == 19 and not canvas.drag
    yield from gesture(at(12), at(39), escape=True)
    assert s.frame_current == 19
    live_mix.draw = original
    print("OK scrub reversal, release and cancel", flush=True)
    if any(workspace.role(a) == "MOTION" for a in C.screen.areas):
        yield from gesture(hit(("motion_panel",)))
        assert C.screen.show_fullscreen and workspace.role(C.screen.areas[0]) == "MOTION"
        yield from gesture(hit(("motion_page", "MORE"), "MOTION"))
        yield from gesture(hit(("motion_panel",), "MOTION"))
        assert not C.screen.show_fullscreen
    assert not paint.errors, paint.errors
    print("PLAYBACKUI PASS", flush=True)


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
