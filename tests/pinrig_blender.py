# SPDX-License-Identifier: GPL-3.0-or-later
"""Scaled PNG. Pin removal, undo, hand/body/leg IK from pins and manual placement."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, press, wait_hit

from blender_ae import (
    engine,
    model,
    paint,
    point_tools,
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
    import numpy as np

    from blender_ae import deform, puppet, viewer

    pic = bpy.data.images.new("手臂素材", width=780, height=420, alpha=True)
    pic.generated_color = (0.72, 0.47, 0.37, 1)
    pic.filepath_raw = str(WORK / "hand_test.png")
    pic.file_format = "PNG"
    pic.save()
    row = engine.load(s, pic.filepath_raw)
    uid = row.name
    row.obj.scale = (1.8955, 1.975, 1.0)
    model.select(s, row)
    row.expanded = "APRS"
    if not wide:
        p.dock_motion = True
    role = "MOTION" if wide else "RIGHT"
    a = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(a)

    def xy(x, y):
        with C.temp_override(area=a, region=reg):
            q = point_tools.project(C, p.layers[uid].obj, (x, y))
        return round(reg.x + q.x), round(reg.y + q.y)

    def snap(name):
        with C.temp_override(area=a, region=reg):
            row = p.layers.get(uid)
            print(
                name,
                p.tool,
                p.show_handles,
                p.focus == uid,
                row.selected if row else None,
                point_tools.state,
                len(viewer.bounds(C, row)) if row else -1,
                paint.errors,
                flush=True,
            )
        bpy.ops.screen.screenshot(filepath=str(WORK / (name + ".png")))

    s.frame_set(0)
    workspace.redraw(C)
    yield 0.5

    def pins():
        return dict(deform.pin_channels(C.scene.bae.layers[uid].obj))

    def current():
        nonlocal a, reg, s, p
        s = C.scene
        p = s.bae
        a = next(a for a in C.screen.areas if a.type == "VIEW_3D")
        reg = workspace.region(a)
        return p.layers[uid]

    def click(cmd):
        yield from gesture((yield from wait_hit(cmd, role)))

    def undo():
        yield from press("Z", xy(0.0, 0.0), ctrl=True)
        yield 0.35
        current()
        yield 0.15

    bpy.ops.ed.undo_push(message="准备图片")
    yield from gesture(hit(("viewer", "PIN"), "TOOLS"))
    points = [(1.55, 0.65), (0.1, 0.0), (-1.0, -0.5)]
    for t in points:
        yield from gesture(xy(*t))
    assert len(pins()) == 3
    first, second, third = pins()
    snap("pin-grid")
    yield from gesture((yield from wait_hit(("pin_remove", uid, second))))
    assert list(pins()) == [first, third]
    yield from undo()
    assert list(pins()) == [first, second, third]
    snap("pin-undo")
    yield from press("LEFTMOUSE", xy(*points[1]), ctrl=True)
    assert list(pins()) == [first, third], list(pins())
    yield from undo()
    assert len(pins()) == 3 and p.tool == "PIN"
    yield from gesture((yield from wait_hit(("property", uid, second))))
    yield from press("DEL", hit(("property", uid, second)))
    assert list(pins()) == [first, third]
    yield from undo()
    assert len(pins()) == 3
    yield from gesture(xy(*points[1]))
    yield from gesture((yield from wait_hit(("pin_remove",), "TOOLS")))
    assert list(pins()) == [first, third]
    yield from undo()
    assert len(pins()) == 3
    print("OK pin removal and undo", flush=True)
    yield from click(("motion_page", "BIND"))
    snap("pin-ready")
    for rig in ("ARM", "LEG", "BODY"):
        row = current()
        if p.motion_page != "BIND":
            yield from click(("motion_page", "BIND"))
        yield from click(("puppet", rig))
        assert p.tool == "PUPPET" and point_tools.state.get("modifier"), point_tools.state
        name = point_tools.state["modifier"]
        mod = row.obj.modifiers[name]
        assert mod.node_group["bae_layerfx"] == rig
        assert len(pins()) == 3
        start = puppet.pose(mod)
        assert np.allclose(start, points, atol=0.025), (start, points)
        s.frame_set(16)
        yield 0.28
        yield from gesture(xy(*points[2]), xy(-0.65, 0.43))
        end = puppet.pose(mod)
        print(rig, end, flush=True)
        assert np.allclose(end[-1], (-0.65, 0.43), atol=0.025)
        assert puppet.connectors(mod)[puppet.JOINTS[rig][-1]].times() == [0, 16]
        snap("pin-" + rig)
        yield from undo()
        row = current()
        assert p.tool == "PUPPET" and point_tools.state.get("modifier") == name, point_tools.state
        assert np.allclose(puppet.pose(row.obj.modifiers[name]), start, atol=0.025)
        yield from undo()
        assert len(pins()) == 3 and not any(
            m.type == "NODES" and m.node_group.get("bae_layerfx") == rig for m in current().obj.modifiers
        )
        s.frame_set(0)
        yield 0.15
    if p.motion_page != "BIND":
        yield from click(("motion_page", "BIND"))
    yield from press("LEFTMOUSE", hit(("puppet", "ARM"), role), shift=True)
    yield 0.12
    assert p.tool == "PUPPET" and not point_tools.state.get("modifier")
    yield from press("ESC", xy(0, 0.1))
    assert not p.tool and not paint.errors, paint.errors
    # A user starting with no pins draws all three joints on the picture.
    yield from gesture(hit(("viewer", "PIN"), "TOOLS"))
    yield from gesture(xy(*points[0]))
    yield from press("LEFTMOUSE", xy(*points[1]), shift=True)
    yield from press("LEFTMOUSE", xy(*points[2]), shift=True)
    yield from press("BACK_SPACE", xy(*points[2]))
    assert not pins() and uid in p.layers, (list(pins()), point_tools.state)
    yield from press("V", xy(0, 0))

    def vertices():
        C.view_layer.update()
        m = p.layers[uid].obj.evaluated_get(C.evaluated_depsgraph_get()).data
        out = np.empty(3 * len(m.vertices), dtype=np.float32)
        m.vertices.foreach_get("co", out)
        return out

    for rig in ("ARM", "LEG", "BODY"):
        if p.motion_page != "BIND":
            yield from click(("motion_page", "BIND"))
        yield from click(("puppet", rig))
        assert not point_tools.state.get("modifier")
        for point in points:
            yield from gesture(xy(*point))
        mod = p.layers[uid].obj.modifiers[point_tools.state["modifier"]]
        assert mod.node_group["bae_layerfx"] == rig
        assert np.allclose(puppet.pose(mod), points, atol=0.025)
        start = vertices()
        s.frame_set(12)
        yield 0.23
        yield from gesture(xy(*points[2]), xy(-0.55, 0.34))
        delta = abs(vertices() - start).max()
        print("手动三点", rig, delta, flush=True)
        assert delta > 0.25 and puppet.connectors(mod)[puppet.JOINTS[rig][-1]].times() == [0, 12]
        yield from undo()
        yield from undo()
        current()
        s.frame_set(0)
        yield 0.25
    assert not paint.errors, paint.errors
    print("PINRIG PASS", flush=True)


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
