# SPDX-License-Identifier: GPL-3.0-or-later
"""Real launcher with a normal desktop event loop, then reopen a saved multilayer comp."""

import os
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from blender_ae import canvas, engine, layer_stack, live_mix, paint, workspace

C = bpy.context
WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
project = WORK / "测试重开.blend"


def main():
    for _ in range(140):
        if workspace._ready and workspace.here(C):
            break
        yield 0.15
    assert workspace.here(C) and not paint.errors, paint.errors
    assert C.preferences.view.language == "zh_HANS"
    assert len(C.scene.objects) == 1 and C.scene.camera
    assert C.scene.bae.layers[0].kind == "CAMERA"
    assert not any(a.type in {"OUTLINER", "PROPERTIES", "DOPESHEET_EDITOR"} for a in C.screen.areas)
    roles = {workspace.role(a) for a in C.screen.areas}
    assert {"TOOLS", "TIME", "LEFT", "RIGHT"} <= roles, roles
    timeline = next(a for a in C.screen.areas if workspace.role(a) == "TIME")
    # On Retina, areas are measured in backing pixels but Window.height
    # is measured in logical points. Compare dimensions in one space.
    layout_height = max(a.y + a.height for a in C.screen.areas) - min(a.y for a in C.screen.areas)
    assert 0.29 < timeline.height / layout_height < 0.44, (timeline.height, layout_height)
    print("Desktop launch", roles, flush=True)
    yield 0.65
    bpy.ops.screen.screenshot(filepath=str(WORK / "desktop-launch.png"))
    s = C.scene
    engine.create(s, "SOLID", "底色")
    card = engine.create(s, "RECT", "叠加")
    card.blend = "MULTIPLY"
    engine.refresh(s)
    layer_stack.sync(s)
    workspace.redraw(C)
    yield 0.7
    assert layer_stack.current(s) and not paint.errors
    assert bpy.ops.wm.save_as_mainfile(filepath=str(project), copy=True, relative_remap=False) == {
        "FINISHED"
    }
    assert bpy.ops.wm.open_mainfile(filepath=str(project), use_scripts=False) == {"FINISHED"}
    yield 0.24
    for _ in range(90):
        if C.window and C.screen and workspace.here(C) and live_mix._sessions:
            break
        yield 0.15
    assert workspace._ready and workspace.here(C) and not paint.errors
    assert any(a.type == "VIEW_3D" and a.spaces.active.shading.type == "RENDERED" for a in C.screen.areas)
    assert live_mix._sessions and live_mix.ready(C)
    assert canvas.text_width("图层", 16) > 15
    assert C.scene.bae.layers[0].title == "叠加"
    C.scene.frame_set(21)
    workspace.redraw(C)
    yield 0.5
    bpy.ops.screen.screenshot(filepath=str(WORK / "desktop-reload.png"))
    assert not paint.errors
    print("ENTRY PASS", flush=True)


steps = main()


def step():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.3, persistent=True)
