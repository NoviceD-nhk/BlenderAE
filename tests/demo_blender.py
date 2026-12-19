import runpy
import sys
import traceback
from os import environ
from pathlib import Path

import bpy

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

root = Path(__file__).resolve().parents[1]
sys.argv += ["--", "--demo"]
runpy.run_path(str(root / "tools/launch.py"))
from blender_ae import canvas, paint, workspace

ticks = 0


def verify_reopened():
    try:
        ctx = bpy.context
        assert workspace.here(ctx)
        roles = set(workspace.role(a) for a in ctx.screen.areas)
        assert {"LEFT", "RIGHT", "TIME"}.issubset(roles)
        assert len(canvas.views) >= 3 and not paint.errors, paint.errors
        assert ctx.scene.name == "引力之间" and ctx.scene.bae.layers
        ctx.scene.frame_set(42)
        print("DEMO PASS", flush=True)
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


def verify():
    global ticks
    ticks += 1
    if not workspace._ready and ticks < 75:
        return 0.15
    try:
        assert workspace._ready
        assert not paint.errors, paint.errors
        ctx = bpy.context
        print(
            "语言",
            ctx.preferences.view.language,
            ctx.workspace.name,
            "工作区",
            len(canvas.views),
            flush=True,
        )
        assert ctx.preferences.view.language == "zh_HANS"
        assert len(canvas.views) >= 3
        bpy.ops.screen.screenshot(filepath=str(WORK / "demo.png"))
        path = str(WORK / "重开工作区.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.app.timers.register(verify_reopened, first_interval=1.5, persistent=True)
        bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
        return None
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


def wait_ready():
    if workspace._ready or ticks >= 75:
        bpy.app.timers.register(verify, first_interval=2.3)
        return None
    return verify()


bpy.app.timers.register(wait_ready, first_interval=0.4)
