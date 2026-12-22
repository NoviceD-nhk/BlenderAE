# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit the second camera through the actual AE timeline UI."""
import runpy
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.argv += ["--", "--orbit"]
runpy.run_path(str(ROOT / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press, wait_hit
from blender_ae import animation, commands, engine, paint, sequences, timeline, workspace

C = bpy.context


def run():
    for _ in range(200):
        if workspace._ready:
            break
        yield .1
    yield .5
    s = C.scene
    p = s.bae
    b = sequences.shots(s)[1]
    uid = next(r.name for r in p.layers if r.obj == b.shot_camera)
    commands._run(C, ("enter", b.name))
    timeline.reveal(C, uid)
    workspace.redraw()
    yield .5
    xy = yield from wait_hit(("select", uid))
    yield from gesture(xy)
    print("SELECT", p.focus, uid, p.layers[uid].locked, flush=True)
    assert p.focus == uid
    yield from press("P", xy)
    yield .35
    print("OPEN", p.layers[uid].expanded, p.scroll, paint.errors, flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK / "camera-before.png"))
    yield from gesture((yield from wait_hit(("clock", uid, "P"))))
    pos = animation.channels(p.layers[uid])["P"]
    print("KEYS", pos.times(), flush=True)
    assert pos.times() == [60]
    reg, view = panel("TIME")
    xy = (round(reg.x+view.track.x(100)*view.scale), round(reg.y+reg.height-46*view.scale))
    yield from gesture(xy)
    assert s.frame_current == 100, s.frame_current
    xy = hit(("value", uid, "P", 2))
    yield from gesture(xy, (xy[0]-110, xy[1]))
    print("Z", pos.values(), pos.times(), flush=True)
    assert pos.times() == [60,100]
    bpy.ops.screen.screenshot(filepath=str(WORK / "camera-after.png"))
    target = engine.create(s, "NULL", "推轨").name
    workspace.redraw()
    yield .4
    yield from gesture(hit(("parent_wire", uid)), hit(("select", target)))
    print("PARENT",p.layers[uid].obj.parent,flush=True)
    assert p.layers[uid].obj.parent == p.layers[target].obj
    p.layers[target].obj.location.x += 1
    s.frame_set(60)
    assert abs(p.layers[uid].obj.matrix_world.translation.x - 25) < .001
    p.layers[target].obj.location.x -= 1
    s.frame_set(100)
    yield from press("LEFTMOUSE", hit(("parent_wire", uid)), alt=True)
    print("CLEAR",p.layers[uid].obj.parent,flush=True)
    assert not p.layers[uid].obj.parent
    assert p.layers[uid].obj.data.type == "PERSP"
    assert abs(p.layers[uid].obj.matrix_world.translation.x - 24) < .001
    yield from gesture(hit(("camera_channels",)))
    assert p.layers[uid].expanded == "PRT"
    for k in "PRT":
        hit(("clock", uid, k))
    bpy.ops.screen.screenshot(filepath=str(WORK/"camera-controls.png"))
    yield from gesture(hit(("parent_wire", uid)))
    yield .5
    bpy.ops.screen.screenshot(filepath=str(WORK/"parents.png"))
    yield from press("ESC", xy)
    yield .25
    yield from gesture(hit(("back",)))
    assert not p.scope
    s.frame_set(48)
    workspace.redraw()
    yield .45
    first = sequences.shots(s)[0]
    cam = first.shot_camera
    assert not cam.parent
    camera_row = p.layers[cam["bae_id"]]
    camera_row.locked = True
    assert not animation.channels(first)
    camera_row.locked = False
    assert all(not r.obj.parent for r in p.layers if r.folder == first.name)
    reg, view = panel("PREVIEW")
    xy = (reg.x + reg.width//2, reg.y + reg.height//2)
    channel = animation.channels(first)["P"]
    assert not channel.times()
    yield from gesture(hit(("camera_move", "DOLLY"), "PREVIEW"))
    assert p.pointer == "DOLLY" and p.focus == first.name, (p.pointer, p.focus)
    yield from gesture(xy, (xy[0], xy[1]+100), escape=True)
    assert not channel.times() and abs(cam.location.z - 10) < .001
    yield from gesture(xy, (xy[0], xy[1]+100))
    assert channel.times() == [0,48] and cam.location.z < 9, (channel.times(),cam.location)
    print("DOLLY", cam.location, flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK/"dolly.png"))
    yield from gesture(hit(("camera_move", "TRUCK"), "PREVIEW"))
    yield from gesture(xy, (xy[0]+65, xy[1]+5))
    assert cam.location.x < -.1
    yield from gesture(hit(("camera_move", "PAN_TILT"), "PREVIEW"))
    yield from gesture(xy, (xy[0]+36, xy[1]))
    assert animation.channels(first)["R"].times() == [0,48] and abs(cam.rotation_euler.y) > .02
    yield from press("V",xy)
    assert p.pointer == "SELECT"
    s.frame_set(0)
    assert abs(cam.location.z - 10) < .001 and abs(cam.location.x) < .001
    s.frame_set(60)
    assert s.camera != cam
    s.camera.data.type = "ORTHO"
    s.frame_set(90)
    b = sequences.shots(s)[1]
    assert s.camera == b.shot_camera
    zoom = animation.channels(b)["T"]
    scale = s.camera.data.ortho_scale
    workspace.redraw()
    yield .45
    yield from gesture(hit(("camera_move", "DOLLY"), "PREVIEW"))
    yield from gesture(xy, (xy[0], xy[1]+70))
    from blender_ae import canvas
    print("ORTHO", p.pointer, zoom.attr, zoom.times(), scale, s.camera.data.ortho_scale, canvas.status, flush=True)
    assert zoom.times() == [60,90] and s.camera.data.ortho_scale < scale
    assert pos.times() == [60,100]
    assert commands._run(C, ("beacon_demo",)) == commands.OK
    workspace.redraw()
    yield 1.5
    assert not any(ob.parent or ob.constraints for ob in C.scene.objects)
    bpy.ops.screen.screenshot(filepath=str(WORK / "beacon-ui.png"))
    beacon = sequences.shots(C.scene)[0]
    channel = animation.channels(beacon)["P"]
    assert channel.times() == [0,70,143]
    C.scene.frame_set(70)
    before = C.scene.camera.location.copy()
    bpy.ops.ed.undo_push(message="Camera test start")
    yield from gesture(hit(("camera_move", "TRUCK"), "PREVIEW"))
    yield from gesture(xy, (xy[0]+55, xy[1]+15))
    after = C.scene.camera.location.copy()
    C.scene.frame_set(0)
    C.scene.frame_set(70)
    assert (before-after).length > .05 and (after-C.scene.camera.location).length < 1e-5
    assert channel.times() == [0,70,143]
    yield from press("Z", xy, ctrl=True)
    yield .6
    C.scene.frame_set(70)
    assert (before-C.scene.camera.location).length < 1e-5
    # Cut in the middle of the moving camera, then edit the main view independently.
    from blender_ae.timing import Span
    s = C.scene
    shot = sequences.shots(s)[0]
    camera = shot.shot_camera
    engine.change_span(s, shot, Span.read(shot).trim("out", 40))
    s.frame_set(39)
    title = engine.create(s, "RECT", "主合成素材", first=40, size=(4, 2)).obj
    assert s.camera == camera
    s.frame_set(40)
    main = s.camera
    assert main == s.bae.base_camera and main != camera and not title.hide_render
    workspace.redraw()
    yield .65
    bpy.ops.screen.screenshot(filepath=str(WORK / "main-view.png"))
    yield from gesture(hit(("camera_move", "DOLLY"), "PREVIEW"))
    assert s.bae.layers[s.bae.focus].obj == main
    yield from gesture(xy, (xy[0], xy[1]+45))
    assert main.location.z < 10
    yield from press("V", xy)
    s.frame_set(39)
    assert s.camera == camera
    s.frame_set(70)
    assert s.camera == main and (before-camera.location).length < 1e-5
    assert animation.channels(sequences.shots(s)[0])["P"].times() == [0,70,143]
    assert not paint.errors, paint.errors
    print("CAMERAUI PASS",flush=True)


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
