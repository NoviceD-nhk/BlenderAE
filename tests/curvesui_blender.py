# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit keyed curve points and pencil strokes with real pointer events."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press

from blender_ae import (
    animation,
    commands,
    engine,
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

    import numpy as np

    from blender_ae import catalog
    from blender_ae import curve_motion as cm

    w, h = 384, 216
    y, x = np.mgrid[:h, :w]
    pic = bpy.data.images.new("渐变色", width=w, height=h, alpha=True, float_buffer=True)
    raw = np.stack(
        [(x / (w - 1)) ** 2, ((h - y) / h) ** 0.65, np.sin(x * 3 / w) * 0.36 + 0.12, np.ones_like(x)],
        axis=-1,
    ).astype(np.float32)
    pic.colorspace_settings.name = "Linear Rec.709"
    pic.alpha_mode = "PREMUL"
    pic.pixels.foreach_set(raw.ravel())
    pic.update()
    pic.pack()
    row = engine.create(s, "IMAGE", "曲线测试", image=pic, color=(1, 1, 1, 1))
    n = catalog.apply(s, row, "E06.18")
    p.tab = "FX"
    workspace.redraw(C)
    yield 0.84

    t = n.node_tree
    uid = n["bae_fx"]

    def btn(op):
        return hit(("tone_action", uid, op), "LEFT")

    def graph(j=-1):
        return next(k for *_, k in panel("LEFT")[1].hits if k[0] == "tone_plot" and k[4] == j)

    def xy(u, v):
        reg, c = panel("LEFT")
        left, top, side = graph()[-3:]
        return (
            round(reg.x + (left + side * u) * c.scale),
            round(reg.y + reg.height - (top + side * (1 - v)) * c.scale),
        )

    assert not paint.errors, paint.errors
    print("PLOT", graph(), flush=True)
    yield from gesture(btn("key"))
    s.frame_set(24)
    yield 0.2
    yield from gesture(xy(0.26, 0.26), xy(0.245, 0.145), True)
    assert len(cm.snapshot(t, 0)) == 2
    yield from gesture(xy(0.26, 0.26), xy(0.245, 0.145))
    print("POINT1", cm.snapshot(t, 0), flush=True)
    assert len(cm.snapshot(t, 0)) == 3
    yield from gesture(xy(0.73, 0.74), xy(0.71, 0.846))
    assert len(cm.snapshot(t, 0)) == 4
    ch = animation.resolve(row, cm.tag(n, 0, 2))
    print("POINT2", ch.values(), ch.times(), flush=True)
    assert ch.times() == [0, 24] and abs(ch.values()[1] - 215) < 3
    s.frame_set(0)
    yield 0.2
    assert abs(cm.response(t, 0)[64] - 64 / 255) < 0.006
    s.frame_set(24)
    yield 0.45
    row.expanded = "U"
    workspace.redraw(C)
    yield 0.46
    bpy.ops.screen.screenshot(filepath=str(WORK / "curves.png"))
    pos = hit(("value", row.name, cm.tag(n, 0, 2), 1), "LEFT")
    yield from gesture(pos, (pos[0] + 15, pos[1]))
    assert ch.values()[1] > 220
    yield from gesture(hit(graph(1), "LEFT"), xy(0.24, 0.3), True)
    assert abs(cm.snapshot(t, 0)[1][1] - 0.145) < 0.008
    yield from press("RIGHTMOUSE", hit(graph(1), "LEFT"))
    assert len(cm.snapshot(t, 0)) == 3
    yield from gesture(btn(0))
    assert graph()[-1] <= 124
    yield from gesture(btn(2))
    yield from gesture(btn("pencil"))
    yield from gesture(xy(0.24, 0.32), xy(0.66, 0.81))
    assert len(cm.snapshot(t, 0)) == 256
    print("DRAW", cm.snapshot(t, 0)[80], flush=True)
    untouched = cm.snapshot(t, 0)
    yield from gesture(xy(0.4, 0.2), xy(0.7, 0.4), True)
    assert untouched == cm.snapshot(t, 0)
    yield from gesture(btn("smooth"))
    yield from gesture(btn("key"))
    yield from gesture(btn("points"))
    assert 2 < len(cm.snapshot(t, 0)) <= 19
    yield from gesture(btn("reset"))
    assert len(cm.snapshot(t, 0)) == 2
    yield from gesture(btn("auto"))
    assert not paint.errors, paint.errors

    commands._run(C, ("set_value", row.name, "fx:" + uid + ":" + n.inputs["通道"].identifier + "|2"))
    yield 0.3
    yield from gesture(xy(0.5, 0.25))
    assert len(cm.snapshot(t, 1)) == 3
    commands._run(C, ("set_value", row.name, "fx:" + uid + ":" + n.inputs["通道"].identifier + "|3"))
    yield 0.3
    yield from gesture(xy(0.5, 0.25), xy(0.5, 0.37))
    assert n.inputs["通道"].default_value == 2
    assert abs(cm.snapshot(t, 1)[1][1] - 0.37) < 0.008
    p.inspector_scroll = 250
    workspace.redraw(C)
    yield 0.25
    data = panel("LEFT")[1]
    assert all(top >= data.top and b <= data.bottom for _, top, _, b, k in data.hits if k[0] == "tone_plot")
    assert not paint.errors, paint.errors
    print("CURVESUI PASS", flush=True)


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
