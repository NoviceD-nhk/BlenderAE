# SPDX-License-Identifier: GPL-3.0-or-later
"""Choose a shot in an existing scene and open its native precomposition."""

import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import blender_ae
from blender_ae import compositions, engine, paint, workspace
from ui_events import WORK, press, wait_hit

C = bpy.context
C.preferences.use_preferences_save = False
C.preferences.view.show_splash = False
C.preferences.view.language = "zh_HANS"
blender_ae.register()


def run():
    s = bpy.data.scenes.new("多机位")
    C.window.scene = s
    cams = []
    for name in ("备用镜头", "主视角"):
        camera = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        s.collection.objects.link(camera)
        camera.location.z = 10
        cams.append(camera)
    s.camera = cams[1]
    coll = bpy.data.collections.new("桥梁")
    s.collection.children.link(coll)
    mesh = engine.solid_mesh("桥面", "CUBE")
    for i in range(32):
        part = bpy.data.objects.new("桥面", mesh)
        part.location.x = i
        coll.objects.link(part)
    yield 0.35
    assert bpy.ops.bae.start("INVOKE_DEFAULT", mode="CURRENT") == {"RUNNING_MODAL"}
    yield 0.4
    bpy.ops.screen.screenshot(filepath=str(WORK / "camera.png"))
    yield from press("ESC", (600, 600))
    assert not s.bae.version and s.camera == cams[1] and len(s.objects) == 34
    assert bpy.ops.bae.start(mode="CURRENT", camera=str(cams[0].session_uid)) == {"FINISHED"}
    for _ in range(150):
        if workspace._ready and workspace.here(C):
            break
        yield 0.12
    assert workspace.here(C) and not paint.errors, paint.errors
    yield 0.75
    s.frame_set(22)
    assert s.camera == cams[0] and len(s.bae.layers) == 3
    outer = next(r for r in s.bae.layers if r.kind == "COMP")
    source = outer.source
    assert not source.bae.layers
    xy = yield from wait_hit(("select", outer.name))
    yield from press("LEFTMOUSE", xy)
    yield from press("LEFTMOUSE", xy)
    yield 0.55
    assert C.scene == source and len(source.bae.layers) == 32, (C.scene.name, len(source.bae.layers))
    assert source.camera == cams[0] and source.frame_current == 22, (source.camera, source.frame_current)
    assert not paint.errors, paint.errors
    part.location.z = 2
    extra = bpy.data.objects.new("新增桥面", mesh)
    source.collection.objects.link(extra)
    assert engine.sync_layout(C)
    compositions.back(C)
    yield 0.6
    assert C.scene == s and s.camera == cams[0] and len(s.bae.layers) == 3
    assert part.location.z == 2 and extra.name in s.objects and len(outer.native_parts) == 33
    assert not engine.sync_layout(C) and not paint.errors, paint.errors
    print("NATIVEGROUPSUI PASS", flush=True)


steps = run()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.3)
