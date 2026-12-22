"""Run this project without installing the extension or editing the user's preferences."""

import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
import blender_ae
from blender_ae import engine, workspace

ARGS = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
blender_ae.register()


def chinese():
    settings = bpy.context.preferences
    settings.use_preferences_save = False
    view = settings.view
    view.language = "zh_HANS"
    view.use_translate_interface = True
    view.use_translate_reports = True
    view.use_translate_tooltips = True
    view.use_translate_new_dataname = True
    view.show_area_handle = False
    view.show_splash = False
    translations = {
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
    }
    for ws in bpy.data.workspaces:
        if ws.name in translations:
            ws.name = translations[ws.name]


def launch_when_ready(func):
    def run():
        ctx = bpy.context
        if not ctx.window or not ctx.screen or not ctx.screen.areas:
            return 0.08
        try:
            func(ctx)
        except Exception as exc:
            workspace.startup_error(exc)

    bpy.app.timers.register(run, first_interval=0.1)


def start_workspace(ctx):
    # Reading a .blend replaces the active window and screen. The new context
    # becomes available on the next event-loop iteration.
    if ctx.scene and ctx.scene.bae.version:
        chinese()
        workspace.start(ctx)


def start(ctx):
    if ARGS and ARGS[0].lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=str(Path(ARGS[0]).resolve()), use_scripts=False)
        launch_when_ready(start_workspace)
        return
    else:
        if "--beacon" in ARGS:
            from blender_ae import beacon_demo

            scene = beacon_demo.create()
        elif "--orbit" in ARGS or "--duet" in ARGS:
            from blender_ae import shot_demo

            scene = shot_demo.duet() if "--duet" in ARGS else shot_demo.create()
        elif "--demo" not in ARGS:
            scene = engine.new_scene()
            scene.bae.folded = "dock:library"
            from blender_ae import model

            model.select(scene, None, sync=False)
        else:
            from blender_ae.example import create_example

            scene = create_example()
        ctx.window.scene = scene
    workspace.start(ctx)


chinese()
launch_when_ready(start)
