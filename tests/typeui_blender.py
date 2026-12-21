# SPDX-License-Identifier: GPL-3.0-or-later
import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, event, gesture, hit, panel, press, wait_hit

from blender_ae import canvas, engine, model, paint, workspace

C = bpy.context


def run():
    for _ in range(150):
        if workspace._ready:
            break
        yield 0.12
    assert workspace._ready and not paint.errors, paint.errors
    yield 0.5
    s = C.scene
    p = s.bae

    from ui_events import type_text

    row = engine.create(s, "TEXT", "标题", text="原文")
    uid = row.name
    model.select(s, row)
    workspace.redraw()
    xy = yield from wait_hit(("select", uid))
    yield from press("LEFTMOUSE", xy)
    yield from press("LEFTMOUSE", xy)
    assert C.mode == "EDIT_TEXT" and row.obj.data.has_selection, (C.mode, canvas.typing)
    yield from type_text(xy, "你好")
    yield from press("RET", xy)
    yield from type_text(xy, "Blender")
    bpy.ops.screen.screenshot(filepath=str(WORK / "type-active.png"))
    yield from press("RET", xy, ctrl=True)
    assert C.mode == "OBJECT" and not canvas.typing, (C.mode, canvas.typing)
    assert row.obj.data.body == "你好\nBlender", row.obj.data.body
    print("OK timeline text", flush=True)
    xy = hit(("bar", uid))
    yield from press("LEFTMOUSE", xy)
    yield from press("LEFTMOUSE", xy)
    assert C.mode == "EDIT_TEXT"
    yield from type_text(xy, "abc")
    yield from press("R", xy, ctrl=True, shift=True)
    assert row.obj.data.align_x == "RIGHT"
    yield from press("ESC", xy)
    assert C.mode == "OBJECT" and row.obj.data.body == "你好\nBlender" and row.obj.data.align_x == "CENTER"
    yield from press("T", xy, ctrl=True, alt=True, shift=True)
    assert C.mode == "EDIT_TEXT" and len(p.layers) == 3, (C.mode, p.pointer)
    yield from press("ESC", xy)
    assert C.mode == "OBJECT" and len(p.layers) == 2 and p.focus == uid
    reg, c = panel("PREVIEW")
    create_at = (reg.x + reg.width // 3, reg.y + reg.height // 3)
    yield from press("T", xy, ctrl=True)
    assert p.pointer == "TEXT"
    yield from gesture(create_at)
    assert C.mode == "EDIT_TEXT"
    yield from type_text(create_at, "新文字")
    yield from press("NUMPAD_ENTER", create_at)
    assert len(p.layers) == 3 and model.active(s).obj.data.body == "新文字"
    assert model.active(s).title == "新文字"
    assert C.mode == "OBJECT"
    print("OK click and type", flush=True)
    loc = (create_at[0] + 39, create_at[1] + 9)
    yield from press("T", loc, ctrl=True)
    yield from press("LEFTMOUSE", loc)
    assert C.mode == "EDIT_TEXT" and len(p.layers) == 3 and not model.active(s).obj.data.has_selection
    yield from type_text(loc, "A")
    yield from gesture(hit(("type_done",), "PREVIEW"))
    assert C.mode == "OBJECT" and "A" in model.active(s).title
    yield from press("LEFTMOUSE", loc)
    yield from press("LEFTMOUSE", loc)
    assert C.mode == "EDIT_TEXT" and model.active(s).obj.data.has_selection, (C.mode, p.pointer, p.focus)
    yield from type_text(loc, "替换")
    yield from press("RET", loc, ctrl=True)
    assert C.mode == "OBJECT" and model.active(s).title == "替换"
    print("OK type caret and double-click in composition", flush=True)
    yield from press("T", loc, oskey=True, shift=True, alt=True)
    assert C.mode == "EDIT_TEXT"
    yield from type_text(loc, "Mac")
    yield from press("RET", loc, oskey=True)
    assert C.mode == "OBJECT" and model.active(C.scene).title == "Mac"
    added = model.active(C.scene).name
    yield from press("Z", loc, ctrl=True)
    yield 0.3
    assert added not in C.scene.bae.layers
    yield from press("Z", loc, ctrl=True, shift=True)
    yield 0.3
    assert C.scene.bae.layers[added].obj.data.body == "Mac"
    print("OK Command shortcuts and undo", flush=True)
    assert not paint.errors, paint.errors
    print("TYPEUI PASS", flush=True)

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
