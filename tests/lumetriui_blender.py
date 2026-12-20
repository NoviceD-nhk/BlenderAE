# SPDX-License-Identifier: GPL-3.0-or-later
"""Grade a clip from the selective graph, including eyedropper, correction and cancellation."""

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
    from ui_events import event

    from blender_ae import catalog, eyedropper, tonality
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
    row = engine.create(s, "IMAGE", "色彩渐变", image=pic, color=(1, 1, 1, 1))
    n = catalog.apply(s, row, "E06.26")
    p.tab = "FX"
    workspace.redraw(C)
    yield 0.84

    t = n.node_tree
    uid = n["bae_fx"]

    assert not paint.errors, paint.errors

    def pick(name):
        return hit(("fold", "params:" + uid + ":" + name), "LEFT")

    yield from gesture(pick(tonality.SECTION))
    assert not paint.errors, paint.errors
    p.inspector_scroll = 128
    workspace.redraw(C)
    yield 0.45

    def graph(i=5, j=-1):
        return next(
            k for *_, k in panel("LEFT")[1].hits if k[0] == "select_plot" and k[3] == i and k[4] == j
        )

    def xy(i, u, v):
        reg, draw = panel("LEFT")
        x, y, l, h = graph(i)[-4:]
        return round(reg.x + (x + u * l) * draw.scale), round(
            reg.y + reg.height - (y + (1 - v) * h) * draw.scale
        )

    print("PLOT", graph(), flush=True)
    yield from gesture(xy(5, 0.33, 0.5), xy(5, 0.33, 0.77), True)
    assert len(cm.snapshot(t, 5)) == 2
    yield from gesture(xy(5, 0.33, 0.5), xy(5, 0.33, 0.73))
    print("DONE", cm.snapshot(t, 5), flush=True)
    assert cm.snapshot(t, 5)[1][1] > 0.68
    yield 0.2
    yield from press("LEFTMOUSE", hit(graph(5, 1), "LEFT"), alt=True)
    assert len(cm.snapshot(t, 5)) == 2
    reg = workspace.region(eyedropper.view(C))
    pos = reg.x + reg.width // 2 + 56, reg.y + reg.height // 2 + 35
    yield from gesture(hit(("sample_color", row.name, "lm:" + uid + ":5"), "LEFT"))
    assert eyedropper.state
    event("MOUSEMOVE", pos, "NOTHING")
    yield 0.82
    print("EYEDROPPER", eyedropper.state.get("rgb"), flush=True)
    yield from press("LEFTMOUSE", pos)
    yield 0.38
    print("POINTS", cm.snapshot(t, 5), flush=True)
    assert len(cm.snapshot(t, 5)) == 5
    middle = hit(graph(5, 2), "LEFT")
    yield from gesture(middle, (middle[0], middle[1] - 45))
    yield 0.2
    p.inspector_scroll = 0
    workspace.redraw(C)
    yield 0.2
    bpy.ops.screen.screenshot(filepath=str(WORK / "lumetri-ui.png"))
    yield from gesture(hit(("tone_action", uid, "select_key", 5, -1), "LEFT"))
    s.frame_set(24)
    yield 0.4
    xy1 = hit(graph(5, 2), "LEFT")
    yield from gesture(xy1, (xy1[0], xy1[1] + 55))
    assert cm.Point(t, 5, 2).times() == [0, 24], cm.Point(t, 5, 2).times()
    assert not paint.errors, paint.errors

    yield 0.5
    first = xy(6, 0.54, 0.5)
    yield from gesture(first)
    pt = hit(graph(6, 1), "LEFT")
    x0 = cm.snapshot(t, 6)[1][0]
    event("LEFTMOUSE", pt, shift=True)
    yield 0.12
    event("MOUSEMOVE", (pt[0] + 39, pt[1] - 23), "NOTHING", shift=True)
    yield 0.1
    event("LEFTMOUSE", (pt[0] + 39, pt[1] - 23), "RELEASE", shift=True)
    yield 0.32
    assert abs(cm.snapshot(t, 6)[1][0] - x0) < 0.0001 and cm.snapshot(t, 6)[1][1] < 0.42
    pt = hit(graph(6, 1), "LEFT")
    yield from press("LEFTMOUSE", pt)
    yield from press("LEFTMOUSE", pt)
    assert len(cm.snapshot(t, 6)) == 2
    assert not paint.errors, paint.errors

    print("LUMETRIUI PASS", flush=True)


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
