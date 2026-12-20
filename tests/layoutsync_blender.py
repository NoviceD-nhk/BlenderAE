# SPDX-License-Identifier: GPL-3.0-or-later
"""Switch workspaces and reconcile new, renamed and removed native objects."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import press, wait_hit

from blender_ae import (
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
    root_workspace = C.workspace
    native = next(w for w in bpy.data.workspaces if w.name in {"布局", "Layout"})
    base = set(s.objects)

    def enter(ws):
        C.window.workspace = ws
        for _ in range(28):
            yield 0.1
            if C.workspace == ws:
                break
        assert C.workspace == ws and C.scene == s, (C.workspace.name, C.scene.name)
        yield 0.4

    def find(obj):
        return next((r for r in p.layers if r.obj == obj), None)

    def check():
        print(
            C.workspace.name,
            [(r.title, r.kind, r.selected, r.managed) for r in p.layers],
            [(o.name, o.type) for o in C.scene.objects],
            flush=True,
        )
        assert not paint.errors, paint.errors

    yield from enter(native)
    check()
    assert bpy.ops.mesh.primitive_cube_add(size=0.75, location=(1, 0.25, 1)) == {"FINISHED"}
    cube = C.active_object
    cube.name = "布局新建"
    cube.modifiers.new("圆角", "BEVEL").width = 0.055
    cube.data.materials.append(bpy.data.materials.new("保留原材质"))
    original_links = tuple(cube.users_collection)
    original_location = cube.location.copy()
    assert bpy.ops.object.light_add(type="POINT", location=(1, 2, 3)) == {"FINISHED"}
    lamp = C.active_object
    lamp.data.energy = 1234
    lamp.parent = cube
    lamp.hide_render = True
    helper = bpy.data.objects.new("辅助测试", None)
    helper["bae_helper"] = True
    s.collection.objects.link(helper)
    yield 0.2
    yield from enter(root_workspace)
    check()
    for _ in range(15):
        if find(cube) and find(lamp):
            break
        yield 0.1
    assert find(cube) and find(lamp) and not find(helper)
    assert model.active(s).obj == lamp
    assert (
        lamp.parent == cube and lamp.data.type == "POINT" and lamp.data.energy == 1234 and lamp.hide_render
    )
    assert not find(cube).managed and tuple(cube.users_collection) == original_links
    assert (
        cube.location == original_location
        and cube.active_material.name == "保留原材质"
        and cube.modifiers[0].name == "圆角"
    )
    assert not cube.animation_data and not lamp.animation_data
    assert find(cube).kind == "MESH" and find(lamp).kind == "LIGHT"
    assert len(p.layers) == 3
    yield from enter(native)
    cube.name = "新名称"
    bpy.data.objects.remove(lamp, do_unlink=True)
    C.view_layer.objects.active = cube
    cube.select_set(True)
    # Give the scripted native edits the undo step a Layout operation would create.
    bpy.ops.ed.undo_push(message="布局添加与重命名")
    yield from enter(root_workspace)
    check()
    assert len(p.layers) == 2 and find(cube).title == "新名称" and model.active(s).obj == cube
    uid, name = find(cube).name, cube.name
    xy = yield from wait_hit(("select", uid))
    yield from press("DEL", xy)
    assert uid not in p.layers and name not in s.objects and name not in bpy.data.objects
    assert not p.detached_objects[:]
    yield from enter(native)
    assert name not in C.scene.objects
    yield from enter(root_workspace)
    check()
    assert len(p.layers) == 1 and set(s.objects) == base | {helper}
    yield from press("Z", xy, ctrl=True)
    yield 0.7
    s = C.scene
    p = s.bae
    restored = s.objects[name]
    assert find(restored).layout_added and restored.modifiers[0].name == "圆角"
    assert restored.active_material.name == "保留原材质"
    assert not paint.errors, paint.errors
    print("LAYOUTSYNC PASS", flush=True)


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
