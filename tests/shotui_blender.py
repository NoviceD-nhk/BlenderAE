# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the one-scene camera track through real Blender input."""
import runpy
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
runpy.run_path(str(ROOT / "tools/launch.py"))
from ui_events import event, gesture, hit, panel

from blender_ae import engine, paint, workspace

C = bpy.context


def run():
    for _ in range(180):
        if workspace._ready:
            break
        yield 0.1
    assert workspace._ready
    yield 0.4
    from blender_ae import sequences as seq
    from ui_events import WORK, wait_hit
    import os
    scene = C.scene
    p = scene.bae
    assert not paint.errors, paint.errors
    hit(("new_shot",))
    for index in range(3):
        assert bpy.ops.bae.shot(title=f"镜头 {index+1:02}", first=index*60, duration=60) == {"FINISHED"}
        assert p.scope
        engine.create(scene,"RECT", "图形", size=(3, 2), color=(.2,.6,.8,1))
        workspace.redraw()
        yield .35
        yield from gesture((yield from wait_hit(("back",))))
        assert not p.scope, p.scope
    a, b, d = [r.name for r in seq.shots(scene)]
    assert not paint.errors, paint.errors
    xy = yield from wait_hit(("shot_cut", a, b))
    _, view = panel("TIME")
    fpx = view.track.px * view.scale
    end = (xy[0]+round(fpx*6),xy[1])
    yield from gesture(xy, end, escape=True)
    assert p.layers[a].end == p.layers[b].first == 60
    yield from gesture(xy, end)
    print("CUT",p.layers[a].end,p.layers[b].first,flush=True)
    assert p.layers[a].end == p.layers[b].first == 66
    yield from gesture(hit(("visit_shot", a, 0)))
    assert scene.camera == p.layers[a].shot_camera and scene.frame_current == 0
    assert bpy.ops.bae.ripple(duration=70) == {"FINISHED"}
    scene.frame_set(74)
    workspace.redraw()
    yield .4
    assert scene.camera == p.layers[b].shot_camera
    assert not scene.get("bae_stack_id")
    if os.environ.get("BAE_TEST_DIR"):
        bpy.ops.screen.screenshot(filepath=str(WORK / "shots.png"))
    xy = hit(("select", b))
    for _ in range(2):
        event("LEFTMOUSE", xy)
        yield .055
        event("LEFTMOUSE", xy, "RELEASE")
        yield .07
    yield .3
    assert p.scope == b, p.scope
    assert not paint.errors, paint.errors
    from blender_ae import commands
    assert commands._run(C, ("shot_demo",)) == commands.OK
    workspace.redraw()
    yield 1.
    scene = C.scene
    cameras = [r.shot_camera for r in seq.shots(scene)]
    assert len(cameras) == 3
    if os.environ.get("BAE_TEST_DIR"):
        bpy.ops.screen.screenshot(filepath=str(WORK / "orbit.png"))
    frames = {}
    def observe(s, *_):
        if s == scene:
            frames[s.frame_current] = s.camera
    bpy.app.handlers.frame_change_post.append(observe)
    try:
        bpy.ops.screen.animation_play()
        for _ in range(180):
            yield .06
            if scene.frame_current >= 125:
                break
        bpy.ops.screen.animation_cancel(restore_frame=False)
    finally:
        bpy.app.handlers.frame_change_post.remove(observe)
    assert set(frames.values()) == set(cameras), frames
    wrong = [(t, cam.name) for t, cam in frames.items() if cam != cameras[t//60]]
    assert not wrong, wrong
    # Open the second shot from the root after playback. The entire width is
    # the 60-frame shot, even if this file remembered an old project-wide zoom.
    p = scene.bae
    second = seq.shots(scene)[1]
    second["sequence_view"] = (1., 0., 0.)
    xy = yield from wait_hit(("select", second.name))
    for _ in range(2):
        event("LEFTMOUSE", xy)
        yield .055
        event("LEFTMOUSE", xy, "RELEASE")
        yield .07
    yield .5
    assert p.scope == second.name
    reg, view = panel("TIME")
    tr = view.track
    assert tr.first == 60 and abs(tr.x(120) - tr.right) < .01, tr
    assert scene.use_preview_range and (scene.frame_preview_start, scene.frame_preview_end) == (60,119)
    assert scene.frame_current == 60
    bpy.ops.screen.screenshot(filepath=str(WORK / "scope.png"))
    xy = int(reg.x+(tr.right-1)*view.scale), int(reg.y+reg.height-46*view.scale)
    yield from gesture(xy)
    assert scene.frame_current == 119, scene.frame_current
    # Blender's native player must loop back into the second shot.
    bpy.ops.screen.animation_play()
    yield .55
    bpy.ops.screen.animation_cancel(restore_frame=False)
    assert 60 <= scene.frame_current < 119, scene.frame_current
    scene.frame_set(119)
    commands.zoom(C, 2)
    commands._run(C, ("fit",))
    assert p.view_start == 60 and p.zoom == 1
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    with C.temp_override(area=area, region=workspace.region(area)):
        assert bpy.ops.bae.post_add("EXEC_DEFAULT", kind="SOLID", title="B only", color=(1,0,0)) == {"FINISHED"}
    yield .9
    node = workspace.node_area(C)
    assert node and scene.compositor_effects.active.node_group["bae_post_shot"] == p.scope
    bpy.ops.screen.screenshot(filepath=str(WORK / "scope-post.png"))
    with C.temp_override(area=node, region=workspace.region(node)):
        workspace.leave_nodes(C)
    yield .6
    yield from gesture((yield from wait_hit(("back",))))
    assert not p.scope and not scene.use_preview_range
    for frame in (119, 120):
        scene.frame_set(frame)
        workspace.redraw()
        yield .55
        bpy.ops.screen.screenshot(filepath=str(WORK / f"scope-{frame}.png"))
    assert commands._run(C, ("duet_demo",)) == commands.OK
    workspace.redraw()
    yield 1.
    if os.environ.get("BAE_TEST_DIR"):
        bpy.ops.screen.screenshot(filepath=str(WORK / "duet.png"))
    assert len([r for r in C.scene.bae.layers if r.kind == "INSTANCE"]) == 2
    p = C.scene.bae
    source_id = p.layers[p.focus]["source_group"]
    xy = hit(("select", p.focus))
    for _ in range(2):
        event("LEFTMOUSE", xy)
        yield .055
        event("LEFTMOUSE", xy, "RELEASE")
        yield .07
    yield .35
    assert p.scope == source_id, p.scope
    assert not paint.errors, paint.errors
    print("SHOTUI PASS", flush=True)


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
