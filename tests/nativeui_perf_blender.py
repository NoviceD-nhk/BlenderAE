"""Regression for Blender-native UI typography, bounded batch reuse and actual redraw.

Run with Blender 5.3 GUI, tools/launch.py first. Uses a generated blank comp only.
"""
from pathlib import Path
import os
import runpy
import sys
import time
import traceback

import bpy
from gpu_extras.batch import batch_for_shader
import gpu

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if not hasattr(bpy.types.Scene, "bae"):
    runpy.run_path(str(ROOT / "tools" / "launch.py"))
from blender_ae import canvas, engine, icons, paint, timeline, workspace

C = bpy.context
WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".local" / "ui-performance-test"))
WORK.mkdir(parents=True, exist_ok=True)

# Benchmark only the geometry upload, inside Blender's real draw context.
measure = {}
handle = None


def benchmark():
    if measure:
        return
    try:
        shader = gpu.shader.from_builtin("SMOOTH_COLOR")
        vertices, colors = [], []
        for y in range(32):
            for x in range(35):
                a, b = x * 6, y * 6
                vertices.extend(((a,b),(a,b+5),(a+5,b+5),(a,b),(a+5,b+5),(a+5,b)))
                colors.extend(((0.3,0.4,0.5,1.0),)*6)
        def build():
            return batch_for_shader(shader, "TRIS", {"pos":vertices,"color":colors})
        rounds = 45
        start=time.perf_counter()
        for _ in range(rounds):
            build()
        cold=time.perf_counter()-start
        c=canvas.PanelBatches(2)
        c.get(1, vertices, colors, build)
        start=time.perf_counter()
        for _ in range(rounds):
            assert c.get(1, list(vertices), list(colors), build) is c.entries[1][2]
        reused=time.perf_counter()-start
        assert c.hits==rounds and c.misses==1
        assert reused < cold, (cold,reused)
        measure.update(cold=cold, reused=reused, vertices=len(vertices))
    except Exception:
        measure["error"]=traceback.format_exc()


def main():
    global handle
    for _ in range(120):
        if workspace._ready and workspace.here(C): break
        yield .15
    assert workspace.here(C) and not paint.errors, paint.errors
    assert canvas.FONT==0 and canvas.text_width("动画控制 · 图层时间轴",13)>80
    assert timeline.ROW==20
    for a in C.screen.areas:
        if a.type=="VIEW_3D": a.spaces.active.shading.type="SOLID"
    for n in range(8): engine.create(C.scene,"SOLID",f"图层 {n+1}")
    workspace.redraw(C)
    yield .5
    handle=bpy.types.SpaceView3D.draw_handler_add(benchmark,(),"WINDOW","POST_PIXEL")
    start_hits=canvas.panel_batches.hits
    for _ in range(12):
        workspace.redraw(C)
        yield .08
    assert not paint.errors, paint.errors
    assert "error" not in measure and measure, measure
    assert canvas.panel_batches.hits>start_hits, (canvas.panel_batches.hits,start_hits)
    assert icons._icon_batches
    assert {"TIME","LEFT","RIGHT"} <= {c.role for c in canvas.views.values()}
    print("GPU_BATCH_BENCH",measure,"cache hits",canvas.panel_batches.hits,"misses",canvas.panel_batches.misses,flush=True)
    # Theme change must affect both semantic selection and actual GPU vertices,
    # without changing document/strip colors or rebuilding hit coordinates.
    theme = C.preferences.themes[0]
    saved = tuple(theme.user_interface.wcol_regular.inner_sel)
    literal = canvas.rgba("e4a298")
    target = (.72, .24, .48, 1.)
    time_view = next(v for v in canvas.views.values() if v.role == "TIME")
    old_hits = tuple(time_view.hits)
    try:
        theme.user_interface.wcol_regular.inner_sel = target
        workspace.redraw(C)
        yield .45
        live = tuple(theme.user_interface.wcol_regular.inner_sel)
        assert canvas.rgba(canvas.FOCUS) == live
        time_view = next(v for v in canvas.views.values() if v.role == "TIME")
        assert live in canvas.panel_batches.entries[(time_view.id, "TIME")][1], "Changed theme was not drawn"
        assert canvas.rgba("e4a298") == literal
        assert tuple(time_view.hits) == old_hits, "Theme altered hit targets"
    finally:
        theme.user_interface.wcol_regular.inner_sel = saved
        workspace.redraw(C)
    yield .35
    assert canvas.rgba(canvas.FOCUS) == saved and not paint.errors
    print("NATIVE_THEME_LIVE_PASS", flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK / "native-ui.png"))
    print("NATIVE_UI_PERFORMANCE_PASS",flush=True)

steps=main()
def step():
    global handle
    try: return next(steps)
    except StopIteration: pass
    except Exception: traceback.print_exc()
    if handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(handle,"WINDOW")
        handle=None
    bpy.ops.wm.quit_blender()

bpy.app.timers.register(step,first_interval=.25)
