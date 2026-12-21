# SPDX-License-Identifier: GPL-3.0-or-later
import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press, type_text, wait_hit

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
    p.folded = ""
    workspace.redraw()
    xy = yield from wait_hit(("search",), "RIGHT")
    yield from gesture(xy)
    assert canvas.typing.get("cmd") == ("search",), canvas.typing
    yield from type_text(xy, "Gauss")
    assert p.query == "Gauss", p.query
    yield from press("A", xy, ctrl=True)
    yield from type_text(xy, "高斯模糊")
    assert p.query == "高斯模糊", p.query
    assert panel("RIGHT")[1].library_order
    bpy.ops.screen.screenshot(filepath=str(WORK / "search-inline.png"))
    yield from press("LEFT_ARROW", xy, shift=True)
    yield from press("BACK_SPACE", xy)
    assert p.query == "高斯模"
    yield from press("Z", xy, ctrl=True)
    assert p.query == "高斯模糊"
    yield from press("RET", xy)
    assert not canvas.typing and p.query == "高斯模糊"
    yield from press("F", xy, ctrl=True)
    yield from type_text(xy, "A P")
    assert p.query == "A P" and not C.screen.is_animation_playing
    yield from press("ESC", xy)
    assert p.query == "高斯模糊" and not canvas.typing
    yield from press("F", xy, oskey=True)
    yield from type_text(xy, "Blur")
    assert p.query == "Blur"
    yield from press("A", xy, oskey=True)
    yield from type_text(xy, "高斯")
    assert p.query == "高斯"
    yield from press("ESC", xy)
    assert p.query == "高斯模糊"
    yield from gesture(xy)
    yield from gesture(hit(("clear", "search"), "RIGHT"))
    assert p.query == "" and canvas.typing
    yield from gesture(hit(("library", "PRESET"), "RIGHT"))
    assert p.library_tab == "PRESET" and not canvas.typing, p.library_tab
    yield from gesture(xy)
    yield from type_text(xy, "打字机")
    assert p.query == "打字机" and panel("RIGHT")[1].library_order
    layer = hit(("layer_search",))
    yield from gesture(layer)
    yield from type_text(layer, "摄像")
    assert p.layer_filter == "摄像", p.layer_filter
    yield from press("ESC", layer)
    assert not p.layer_filter and not canvas.typing
    project = hit(("project_search",), "LEFT")
    yield from gesture(project)
    yield from type_text(project, "动画")
    yield from press("RET", project)
    assert p.project_filter == "动画" and not canvas.typing
    row = engine.create(s, "TEXT", "标题", text="文字")
    model.select(s, row)
    workspace.redraw()
    yield from wait_hit(("font_menu", row.name), "RIGHT")
    yield from gesture(hit(("library", "EFFECT"), "RIGHT"))
    xy = hit(("search",), "RIGHT")
    yield from gesture(xy)
    yield from type_text(xy, "高斯")
    results = panel("RIGHT")[1].library_order
    assert results and hit(("effect", results[0]), "RIGHT")
    yield from press("RET", xy)
    assert not paint.errors, paint.errors
    print("INLINEUI PASS", flush=True)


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
