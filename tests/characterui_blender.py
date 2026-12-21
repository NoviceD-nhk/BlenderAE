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
    from blender_ae import animation, catalog, fonts, text_motion

    row = engine.create(s, "TEXT", "字幕", text="ABC")
    uid = row.name
    model.select(s, row)
    catalog.apply(s, row, "P16.27")
    s.frame_set(45)
    workspace.redraw()
    xy = yield from wait_hit(("font_menu", uid), "RIGHT")
    original = row.obj.data.font
    yield from gesture(xy)
    assert p.font_picker == uid and canvas.typing["cmd"] == ("font_search",)
    for _ in range(300):
        if fonts._reading is None:
            break
        yield 0.06
    assert fonts._reading is None
    faces = [(Path(k).name.casefold(), v) for k, v in fonts._items.items() if not k.startswith("id:")]
    assert len(faces) == len(set(faces))
    query = next((q for q in ("微软雅黑", "苹方", "Arial", "DejaVu", "黑体") if fonts.matches(q)), "")
    assert query, "需要安装一种测试字体"
    yield from type_text(xy, query)
    assert p.font_filter == query
    items = fonts.matches(query)
    yield from press("DOWN_ARROW", xy)
    choice = items[min(1, len(items) - 1)]
    yield from press("RET", xy)
    data = row.obj.data
    source = text_motion.part(row.obj, text_motion.SOURCE).node_group.nodes["BA.Text"]
    assert not p.font_picker and not canvas.typing
    assert data.font != original and source.inputs["Font"].default_value == data.font
    print("OK font search", choice, flush=True)
    xy = hit(("font_menu", uid), "RIGHT")
    yield from gesture(xy)
    key = fonts.matches("")[0]
    yield from gesture(hit(("font_choice", uid, key), "RIGHT"))
    assert not p.font_picker and not canvas.typing and source.inputs["Font"].default_value == data.font
    if not key.startswith("id:"):
        assert Path(bpy.path.abspath(data.font.filepath)).samefile(key)
    if not choice.startswith("id:"):
        assert bpy.ops.bae.load_font(uid=uid, filepath=choice) == {"FINISHED"}
        assert Path(bpy.path.abspath(data.font.filepath)).samefile(choice)
        assert source.inputs["Font"].default_value == data.font
    yield from gesture(hit(("type_align", uid, "LEFT"), "RIGHT"))
    assert data.align_x == "LEFT" and source.inputs["Align X"].default_value == "Left"
    yield from gesture(hit(("clock", uid, "text:size"), "RIGHT"))
    ch = animation.resolve(row, "text:size")
    assert ch.times() == [45], ch.times()
    before = ch.values()[0]
    xy = hit(("value", uid, "text:size", 0), "RIGHT")
    yield from gesture(xy, (xy[0] + 20, xy[1]))
    assert ch.values()[0] > before, ch.values()
    xy = hit(("value", uid, "text:width", 0), "RIGHT")
    yield from gesture(xy, (xy[0] + 80, xy[1]))
    assert data.text_boxes[0].width > 0
    print("OK size and paragraph width", flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK / "character.png"))
    xy = hit(("type_text", uid), "RIGHT")
    yield from gesture(xy)
    assert C.mode == "EDIT_TEXT"
    yield from type_text(xy, "XYZ")
    yield from press("RET", xy, ctrl=True)
    assert data.body == "XYZ" == source.inputs["String"].default_value
    s.frame_set(48)
    C.view_layer.update()
    evaluated = row.obj.evaluated_get(C.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        assert mesh and len(mesh.vertices) > 0
        assert all(fc.driver.is_valid for fc in source.id_data.animation_data.drivers)
    finally:
        evaluated.to_mesh_clear()
    assert not paint.errors, paint.errors
    print("CHARACTERUI PASS", flush=True)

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
