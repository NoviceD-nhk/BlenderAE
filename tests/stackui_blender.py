# SPDX-License-Identifier: GPL-3.0-or-later
"""Reorder, select and duplicate effects using actual UI input."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, press

from blender_ae import (
    commands,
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
    from blender_ae import catalog, fx_clip, fx_stack

    a = engine.create(s, "SOLID", "色板", size=(4.0, 3.0), color=(0.2, 0.3, 0.5, 1.0))
    model.select(s, a)
    p.tab = "FX"
    f = catalog.apply(s, a, "E04.06")
    g = catalog.apply(s, a, "E06.04")
    g.inputs["亮度"].default_value = 45.0
    x, y = f["bae_fx"], g["bae_fx"]

    def entries():
        return [n["bae_fx"] for n in materials.effects(a.obj)]

    def cap(key):
        return hit(("fx_header", key), "LEFT")

    workspace.redraw()
    yield 0.55
    assert not paint.errors, paint.errors
    one, two = cap(x), cap(y)
    yield from gesture(two, (one[0], one[1] + 10), True)
    assert entries() == [x, y]
    yield from gesture(two, (one[0], one[1] + 10))
    print("drag", entries(), flush=True)
    assert entries() == [y, x]
    yield from gesture(hit(("fx_reset", y), "LEFT"))
    assert g.inputs["亮度"].default_value == 0
    yield from press("DOWN_ARROW", cap(y))
    assert p.fx_focus == x, p.fx_focus
    yield from press("D", cap(x), ctrl=True)
    print("duplicate", entries(), flush=True)
    assert len(entries()) == 3 and len(p.layers) == 2
    chosen = p.fx_focus
    assert chosen == entries()[-1]
    commands._run(C, ("fx_stack", "color", "db7673"))
    yield from gesture(hit(("stack_fold", x), "LEFT"))
    assert x in p.folded
    yield from press("C", cap(chosen), ctrl=True)
    assert fx_clip.clipboard
    yield from press("DEL", cap(chosen))
    assert entries() == [y, x]
    yield from press("V", cap(y), ctrl=True)
    # Pasting into a single instance replaces it, duplicating appends.
    assert len(entries()) == 2 and entries()[0] == y and entries()[1] != x
    x = entries()[1]
    assert materials.effects(a.obj)[-1].get("bae_label") == "db7673"
    yield from press("V", cap(y), ctrl=True)
    assert len(entries()) == 2
    x = entries()[1]
    yield from press("D", cap(x), ctrl=True)
    assert len(entries()) == 3
    bpy.ops.screen.screenshot(filepath=str(WORK / "fxstack.png"))
    yield from press("LEFTMOUSE", cap(y), ctrl=True)
    assert len(fx_stack.selected(p, a)) == 2
    yield from press("X", cap(y), ctrl=True)
    assert entries() == [x]
    b = engine.create(s, "SOLID", "目标")
    model.select(s, b)
    workspace.redraw()
    yield 0.4
    yield from press("V", hit(("bar", b.name)), ctrl=True)
    assert len(materials.effects(b.obj)) == 2
    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    p.query = "Exposure"
    workspace.redraw()
    yield 0.4
    first, last = materials.effects(b.obj)
    x, y = first["bae_fx"], last["bae_fx"]
    xx, yy = cap(y)
    yield from gesture(hit(("effect", "E06.20"), "RIGHT"), (xx, yy + 11))
    print("Stack", [n["kind"] for n in materials.effects(b.obj)], flush=True)
    assert [n["kind"] for n in materials.effects(b.obj)] == ["BRIGHT_TONE", "EXPOSURE", "CHANNEL_INVERT"]
    yield from press("RIGHTMOUSE", cap(x))
    yield 0.3
    yield from press("ESC", cap(x))
    assert not paint.errors, paint.errors
    fx_clip.clear()
    print("STACKUI PASS", flush=True)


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
