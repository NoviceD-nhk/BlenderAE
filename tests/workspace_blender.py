"""UI smoke test with the real Blender GPU context and optional event simulation."""

import sys
import traceback
from os import environ
from pathlib import Path

import bpy

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import blender_ae as ba
from blender_ae import animation, engine, materials, workspace

ctx = bpy.context
ba.register()
ctx.preferences.view.language = "zh_HANS"
ctx.preferences.view.use_translate_interface = True
ctx.preferences.view.use_translate_tooltips = True
ctx.preferences.view.use_translate_reports = True
ctx.preferences.view.use_translate_new_dataname = True
for ws in bpy.data.workspaces:
    ws.name = {
        "Layout": "布局",
        "Modeling": "建模",
        "Sculpting": "雕刻",
        "UV Editing": "UV 编辑",
        "Texture Paint": "纹理绘制",
        "Shading": "着色",
        "Animation": "动画",
        "Rendering": "渲染",
        "Compositing": "合成",
        "Geometry Nodes": "几何节点",
        "Scripting": "脚本",
    }.get(ws.name, ws.name)
s = engine.new_scene()
ctx.window.scene = s
engine.create(s, "SOLID", "底色", color=(0.035, 0.045, 0.10, 1)).obj.location.z = -2
engine.create(s, "LIGHT")
r = engine.create(s, "CUBE", "产品")
materials.add(r.obj, "BEVEL")
s.frame_set(0)
uid = r.name
r.expanded = "PR"
ch = animation.channels(r)["P"]
ch.insert(0)
ch.set(0, 2)
ch.insert(90)
s.frame_set(30)


def process():
    workspace.start(ctx)
    for i in range(85):
        if workspace._ready:
            break
        yield 0.16
    assert workspace._ready
    yield 1
    print("VIEW", [(a.type, workspace.role(a), a.width, a.height) for a in ctx.screen.areas], flush=True)
    print(
        "REGIONS",
        [
            [(r.type, r.width, r.height) for r in a.regions if r.width * r.height > 30]
            for a in ctx.screen.areas
        ],
        flush=True,
    )
    bpy.ops.screen.screenshot(filepath=str(WORK / "workspace.png"))
    yield 0.15
    from ui_events import exercise

    yield from exercise(uid)
    print("WORKSPACE PASS", flush=True)


data = process()


def step():
    try:
        return next(data)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(step, first_interval=0.25)
