# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview pages, inspection by hovering and applying an animation."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, wait_hit

from blender_ae import (
    engine,
    materials,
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
    from ui_events import event

    from blender_ae import catalog, previews

    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    idx = previews.index()
    expected = (
        set(catalog.SHADER_PRESETS)
        | set(catalog.TRANSITIONS)
        | set(catalog.ANIM)
        | set(catalog.TEXT_PRESETS)
        | set(catalog.LETTER_PRESETS)
        | set(catalog.TRIM)
        | set(catalog.BEHAVIOR)
        | set(catalog.MOTION_PRESETS)
    )
    assert not expected - idx.keys(), expected - idx.keys()
    assert not idx.keys() - catalog.RECORDS.keys()
    for page_id, (_, _, rows) in enumerate(previews.header()[1]):
        data = previews.decode(page_id)
        assert data.shape == (rows, 54, 16, 96, 3)
    for page_id, cell, poster, *frames in idx.values():
        assert 0 <= poster < len(frames) <= 4 and 0 <= cell <= previews.header()[1][page_id][2] * 16 - len(
            frames
        )
    yield from gesture(hit(("library", "PRESET"), "RIGHT"))
    p.query = "背景"
    workspace.redraw()
    yield 0.4
    k = "P03.01"
    yield from wait_hit(("effect", k), "RIGHT")
    toggle = ("fold", "dock:samples")
    assert not panel("RIGHT")[1].sample_open
    yield from gesture(hit(toggle, "RIGHT"))
    yield 0.35
    reg, c = panel("RIGHT")
    print("PREVIEW", c.width, c.height, c.sample_open, flush=True)
    assert c.sample_open and not paint.errors, paint.errors
    x, y = hit(("effect", k), "RIGHT")
    initial = s.frame_current
    event("MOUSEMOVE", (x, y), "NOTHING")
    yield 0.24
    assert panel("RIGHT")[1].preview_key == k
    for ratio, num in ((0.1, 0), (0.92, 3), (0.58, 2)):
        event("MOUSEMOVE", (reg.x + round(reg.width * ratio), y), "NOTHING")
        yield 0.25
        assert panel("RIGHT")[1].preview_index == num, (ratio, panel("RIGHT")[1].preview_index)
    a, b = yield from wait_hit(("sample_seek", k), "RIGHT")
    event("MOUSEMOVE", (a - round(27 * c.scale), b), "NOTHING")
    yield 0.24
    assert panel("RIGHT")[1].preview_index == 0
    assert s.frame_current == initial and not model.active(s)
    r = engine.create(s, "SOLID", "积木")
    model.select(s, r)
    uid = r.name
    workspace.redraw()
    yield 0.35
    x, y = hit(("effect", k), "RIGHT")
    yield from gesture((x, y), hit(("bar", uid)))
    yield 0.45
    assert list(materials.effects(r.obj))
    print("PREVIEW DRAG PASS", flush=True)
    event("MOUSEMOVE", (reg.x + round(reg.width * 0.6), y), "NOTHING")
    yield 0.45
    bpy.ops.screen.screenshot(filepath=str(WORK / "presetfx.png"))
    yield from gesture(hit(toggle, "RIGHT"))
    assert not panel("RIGHT")[1].sample_open and not paint.errors, paint.errors
    assert previews.atlas.cache_info().maxsize == 8

    print("PRESETSUI PASS", flush=True)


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
