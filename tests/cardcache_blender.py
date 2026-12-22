# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare cached preview pixels with full EEVEE passes in the same viewport."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
runpy.run_path(str(ROOT / "tools/launch.py"))

from film_fixture import write_video
from ui_events import WORK

from blender_ae import deform, engine, layer_stack, live_mix, materials, paint, workspace

C = bpy.context
native = live_mix.Screen.render
pending = []
checks = []


class Counter:
    def __init__(self, target):
        self.target = target
        self.calls = 0

    def __getattr__(self, name):
        return getattr(self.target, name)

    def draw_view3d(self, *args, **kwargs):
        self.calls += 1
        self.target.draw_view3d(*args, **kwargs)


def observe(screen, ctx, scene=None):
    if not pending or scene is not None:
        return native(screen, ctx, scene)
    label, maximum = pending.pop()
    if not isinstance(screen.target, Counter):
        screen.target = Counter(screen.target)
        screen.cards.limit = 8
    screen.target.calls = 0
    assert native(screen, ctx)
    # Register the reference in the same lifetime as the normal offscreen.
    key = ctx.scene.session_uid, "reference"
    if key not in live_mix._sessions:
        reference = live_mix._sessions[key] = live_mix.Screen(*screen.size)
        reference.cards.limit = 0
    reference = live_mix._sessions[key]
    assert native(reference, ctx)
    a = np.asarray(screen.color.read(), dtype=np.float32)
    b = np.asarray(reference.color.read(), dtype=np.float32)
    error = abs(a - b).max()
    calls = screen.target.calls
    print(label, "passes", calls, "max error", float(error), flush=True)
    assert np.isfinite(a).all() and error == 0, (label, error)
    assert len(screen.cards.saved) == len(screen.cards.slots) <= 8
    assert len(screen.cards.saved) == len(screen.cards.prefix) <= len(screen.cards.recipe)
    assert len(screen.colors) <= 10
    if maximum is not None:
        assert calls <= maximum, (label, calls)
    checks.append((label, calls))
    return True


def check(label, maximum=None):
    pending.append((label, maximum))
    workspace.redraw()
    for _ in range(120):
        yield 0.025
        assert not paint.errors, paint.errors
        if not pending:
            break
    assert checks and checks[-1][0] == label, (label, checks)


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.1
    assert workspace._ready and not paint.errors
    scene = C.scene
    scene.render.resolution_x, scene.render.resolution_y = 288, 162
    rows = scene.bae.layers
    scene.bae.show_handles = False
    base = engine.create(scene, "SOLID", size=(25, 18), color=(0.19, 0.37, 0.67, 1)).name
    mid = engine.create(scene, "RECT", size=(6, 4), color=(0.93, 0.2, 0.65, 0.54)).name
    front = engine.create(scene, "SOLID", size=(8, 4), color=(0.37, 0.83, 0.3, 0.71)).name
    top = engine.create(scene, "SOLID", size=(7, 8), color=(0.74, 0.36, 0.83, 0.47)).name
    for uid, mode in ((mid, "SCREEN"), (front, "OVERLAY"), (top, "MULTIPLY")):
        rows[uid].blend = mode
    engine.refresh(scene)
    scene.frame_set(1)
    live_mix.Screen.render = observe
    yield from check("initial")
    yield from check("identical", 0)
    scene.frame_set(22)
    yield from check("static scrub", 0)
    rows[top].motion_blur = True
    obj = rows[top].obj
    for f, value in ((20, -1), (22, 0), (24, 1)):
        obj.location.x = value
        obj.keyframe_insert(data_path="location", index=0, frame=f)
    engine.refresh(scene)
    scene.frame_set(22)
    yield from check("moving overlay")
    yield from check("same shutter", 0)
    scene.frame_set(23)
    yield from check("moving foreground on cached background", 1)
    scene.frame_set(22)
    yield from check("revisit changed shutter", 1)
    assert checks[-1][1] == 1
    scene.render.motion_blur_shutter = 0
    yield from check("same pose without blur", 6)
    scene.render.motion_blur_shutter = 0.5
    obj.animation_data.action = None
    rows[top].motion_blur = False
    engine.refresh(scene)
    scene.frame_set(22)
    yield from check("restored layers")
    for i in range(10):
        rows[top].obj.location.x += 0.25
        layer_stack.interactive(C, rows[top])
        yield from check(f"drag {i}", 1)
    rows[front].obj.color[3] = 0.19
    layer_stack.interactive(C, rows[front])
    yield from check("middle opacity")
    rows[mid].obj.location.x = 1.0
    layer_stack.interactive(C, rows[mid])
    yield from check("changed lower holdout")
    rows[base].obj.color[3] = 0.38
    scene.frame_set(24)
    yield from check("transparent backdrop")
    rows[top].obj.location.y = 0.28
    scene.frame_set(25)
    yield from check("transparent union")
    rows[front].obj.location.z = 1.0
    scene.frame_set(26)
    yield from check("3D crossing")
    rows[front].obj.location.z = 0.0
    rows[top].end = 30
    engine.refresh(scene)
    scene.frame_set(31)
    yield from check("trimmed out")
    scene.frame_set(27)
    yield from check("visible again")
    scene.camera.data.lens *= 0.89
    scene.frame_set(27)
    yield from check("camera edit")
    deform.add_pin(rows[top], (0.0, 0.0), 27)
    scene.frame_set(27)
    yield from check("pin added")
    pin = next(deform.pin_channels(rows[top].obj))[1]
    pin.set(0, 0.93)
    layer_stack.interactive(C, rows[top])
    yield from check("pin moved", 2)
    materials.add(rows[front].obj, "INVERT")
    engine.refresh(scene)
    scene.frame_set(28)
    yield from check("effect bypass")
    assert checks[-1][1] == 7
    engine.delete(scene, rows[front])
    scene.frame_set(0)
    path = write_video(
        WORK / "换帧.avi",
        [np.full((48, 64, 3), rgb, np.uint8) for rgb in (20, 215, 107, 255, 0, 50)],
        fps=scene.render.fps,
    )
    clip = engine.load(scene, path, 0)
    clip.blend = "SCREEN"
    engine.refresh(scene)
    scene.frame_set(1)
    yield from check("movie A")
    scene.frame_set(3)
    yield from check("movie B")
    scene.frame_set(1)
    yield from check("revisit movie A", 2)
    surface = clip.obj.active_material.node_tree.nodes["BA.Surface"]
    surface.inputs[1].default_value = 0.4
    layer_stack.interactive(C, clip)
    yield from check("movie shader edit")
    assert checks[-1][1] == 7
    surface.inputs[1].default_value = 1.0
    layer_stack.interactive(C, clip)
    yield from check("restore movie shader")
    yield from check("restored replay", 0)
    from blender_ae import layer_space, model

    # A 2D foreground must not disable the original blend stack cache.
    model.select(scene, clip)
    assert layer_space.toggle(scene, clip)
    engine.refresh(scene)
    scene.frame_set(1)
    yield from check("2D movie above a blend stack")
    yield from check("full stack replay", 0)
    layer_space.transform(clip).location.x += 0.5
    layer_stack.interactive(C, clip)
    yield from check("drag foreground on cached blend stack", 1)
    assert not layer_space.toggle(scene, clip)
    engine.refresh(scene)

    # A moving camera under static overlays should redraw only the 3D view.
    # The uncached control alternates two views. Pin EEVEE to one sample so
    # consecutive draws of the same 3D view cannot accumulate extra samples.
    scene.eevee.taa_samples = 1
    clip_id = clip.name
    for row in rows:
        row.blend = "NORMAL"
    engine.create(scene, "CUBE", size=(1, 1))
    ids = [engine.create(scene, "RECT", size=(3, 1), color=(0.5, 0.1, 0.8, 0.16),
                         defer_refresh=True).name for _ in range(16)]
    for i, uid in enumerate(ids):
        rows[uid].obj.location.x = (i % 5 - 2) * 1.1
        rows[uid].obj.location.y = (i // 5 - 1) * 1.2
    model.select_ids(scene, ids)
    layer_space.toggle(scene, rows[ids[0]])
    engine.refresh(scene)
    scene.frame_set(0)
    assert len(scene[layer_space.STAGE].view_layers) == 1
    yield from check("16 overlays on a 3D scene", 2)
    yield from check("unchanged overlays", 1)
    scene.camera.location.x += 0.6
    scene.frame_set(5)
    yield from check("move camera under overlays", 1)
    scene.camera.data.lens *= 1.6
    scene.frame_set(8)
    yield from check("change lens under overlays", 1)
    target = rows[ids[2]]
    layer_space.transform(target).location.x += 2.72
    layer_stack.interactive(C, target)
    yield from check("overlay move", 2)
    target.obj.color[3] = 0.91
    layer_stack.interactive(C, target)
    yield from check("overlay opacity", 2)
    rows[ids[9]].blend = "SCREEN"
    engine.refresh(scene)
    scene.frame_set(4)
    yield from check("new overlay groups", 4)
    scene.camera.location.y += 0.45
    scene.frame_set(1)
    yield from check("move under three groups", 1)
    layer_space.transform(rows[ids[-1]]).location.y -= 1.5
    layer_stack.interactive(C, rows[ids[-1]])
    yield from check("one changed overlay group", 2)
    assert rows[clip_id].kind == "MOVIE" and not paint.errors
    print("CARDCACHE PASS", len(checks), flush=True)


steps = run()


def tick():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    live_mix.Screen.render = native
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(tick, first_interval=0.25)
