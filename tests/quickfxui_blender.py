# SPDX-License-Identifier: GPL-3.0-or-later
"""Open Blender's native effect picker with the real Screen keymap."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, event, gesture, panel, press, type_text, wait_hit

from blender_ae import adjustment, canvas, catalog, engine, fx_apply, materials, model, paint, workspace

C = bpy.context


def center(role):
    reg, _ = panel(role)
    return int(reg.x + reg.width * 0.42), int(reg.y + reg.height * 0.58)


def search(point, text, *, key="SPACE", **mods):
    event("MOUSEMOVE", point, "NOTHING")
    yield 0.07
    yield from press(key, point, **(mods or {"ctrl": True}))
    assert not C.screen.show_fullscreen and not C.screen.is_animation_playing
    yield from type_text(point, text)
    yield 0.1


def stack(uid):
    return [fx["kind"] for fx in materials.effects(C.scene.bae.layers[uid].obj)]


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.12
    assert workspace._ready and not paint.errors, paint.errors
    yield 0.5
    choices = {x[0] for x in fx_apply.quick_items(False)}
    assert {r.code for r in catalog.search("EFFECT")} <= choices
    assert not any(k.startswith("P") for k in choices)
    assert {catalog.FX.get(x[0], x[0]) for x in fx_apply.quick_items(True)} == set(adjustment.PRESETS)
    scene = C.scene
    p = scene.bae
    a, b, locked = [engine.create(scene, "SOLID", title).name for title in ("主色", "反光", "底色")]
    model.select_ids(scene, [a, b, locked])
    p.layers[locked].locked = True
    p.library_tab, p.query, p.library_filter = "PRESET", "打字机", "近似"
    workspace.redraw()
    pt = yield from wait_hit(("bar", a))
    bpy.ops.ed.undo_push(message="选择两个图层")
    yield from search(pt, "高斯")
    assert not stack(a) and not stack(b)
    bpy.ops.screen.screenshot(filepath=str(WORK / "quick-effect.png"))
    yield from press("RET", pt)
    yield 0.32
    assert stack(a) == stack(b) == ["BLUR"] and not stack(locked), (stack(a), stack(b), stack(locked))
    assert fx_apply.recent["E"] == "E02.11" and p.tab == "FX"
    assert (p.library_tab, p.query, p.library_filter) == ("PRESET", "打字机", "近似")
    yield from press("Z", pt, ctrl=True)
    yield 0.42
    assert not stack(a) and not stack(b)
    print("OK two layers, lock, panel state, single undo", flush=True)

    pt = yield from wait_hit(("bar", a))
    model.select_ids(C.scene, [a])
    view = center("PREVIEW")
    yield from search(view, "glow")
    yield from press("ESC", view)
    assert not stack(a) and model.active(C.scene).name == a
    yield from search(view, "gauss")
    yield from press("DOWN_ARROW", view)
    yield from press("RET", view)
    yield 0.35
    assert stack(a) == ["LEGACY_BLUR"] and not stack(b), stack(a)
    print("OK preview cancel and arrows", flush=True)

    model.select_ids(C.scene, [b])
    side = center("RIGHT")
    alt_key = {"oskey": True} if sys.platform == "darwin" else {"ctrl": True}
    yield from search(side, "gAmMa", key="RET", **alt_key)
    yield from press("RET", side)
    yield 0.3
    assert stack(b) == ["GAMMA"], stack(b)
    adj = engine.create(C.scene, "ADJUST", "调整").name
    model.select_ids(C.scene, [adj])
    workspace.redraw()
    yield from wait_hit(("bar", adj))
    left = center("LEFT")
    yield from search(left, "gaussian blur")
    yield from press("RET", left)
    yield 0.4
    assert stack(adj) == ["BLUR"], stack(adj)
    print("OK alternate shortcuts and adjustment", flush=True)
    # Put the pointer far enough from either edge that the native search
    # field opens at the pointer, with the first result immediately below.
    model.select_ids(C.scene, [b])
    x, y = C.window.width // 2, C.window.height - int(105 * C.preferences.system.ui_scale)
    yield from search((x, y), "反转")
    scale = C.preferences.system.ui_scale
    yield from gesture((x + int(50 * scale), y - int(42 * scale)))
    yield 0.22
    assert stack(b) == ["GAMMA", catalog.FX["E04.06"]], stack(b)
    print("OK single click", flush=True)
    model.select(C.scene, None)
    before = len(C.scene.bae.layers)
    yield from search(pt, "投影")
    yield from press("RET", pt)
    assert not model.selection(C.scene) and len(C.scene.bae.layers) == before
    assert "选择" in canvas.status.get("text", ""), canvas.status
    yield from press("SPACE", pt)
    assert C.screen.is_animation_playing
    yield from press("SPACE", pt)
    assert not C.screen.is_animation_playing
    native = next(ws for ws in bpy.data.workspaces if ws.name in {"布局", "Layout"})
    C.window.workspace = native
    for _ in range(30):
        yield 0.1
        if C.workspace == native:
            break
    assert not workspace.here(C)
    region = workspace.region(next(a for a in C.screen.areas if a.type == "VIEW_3D"))
    point = (region.x + region.width // 2, region.y + region.height // 2)
    for maximized in (True, False):
        yield from press("SPACE", point, ctrl=True)
        yield 0.23
        assert C.screen.show_fullscreen == maximized
    print("OK space playback and native layout maximize", flush=True)
    assert not paint.errors, paint.errors
    print("QUICKFXUI PASS", flush=True)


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
