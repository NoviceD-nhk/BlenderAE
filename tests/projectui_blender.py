# SPDX-License-Identifier: GPL-3.0-or-later
"""Import, reuse and trim sources with actual pointer and keyboard events."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK, gesture, hit, panel, press, wait_hit

from blender_ae import (
    animation,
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
    from ui_events import event

    from blender_ae import project

    movie = next(WORK.glob("testmovie*.mp4"))
    assert bpy.ops.bae.load(filepath=str(movie)) == {"FINISHED"}
    row = model.active(s)
    src = row.asset_id
    print("ITEM", row.title, row.name, src, flush=True)
    yield 0.45
    origin = hit(("source", src), "LEFT")
    uid = row.name
    assert len(p.layers) == 2
    reg, tl = panel("TIME")

    def drop(frame, uid):
        return (int(reg.x + tl.track.x(frame) * tl.scale), hit(("bar", uid))[1])

    print(origin, drop(43, uid), flush=True)
    yield from gesture(origin, drop(43, uid))
    print("after", [(r.title, r.first, r.end, r.selected) for r in p.layers], flush=True)
    assert len(p.layers) == 3 and model.active(s).first == 43
    s.frame_set(43)
    yield 0.25
    yield from press("DEL", hit(("bar", model.active(s).name)))
    assert len(p.layers) == 2
    yield from gesture(hit(("bar", uid)))
    yield from press("DEL", hit(("bar", uid)))
    assert len(p.layers) == 1
    yield from press("SLASH", origin, ctrl=True)
    print("shortcut", [(r.title, r.first, r.end, r.selected) for r in p.layers], flush=True)
    assert len(p.layers) == 2 and model.active(s).first == 43
    assert bpy.ops.bae.load(filepath=str(WORK / "分层.psd")) == {"FINISHED"}
    ids = [r.asset_id for r in p.layers if r.kind == "PSD"]
    assert len(ids) == 2
    yield 0.4
    print("psd", ids, project.selection(s))
    yield from gesture(
        hit(("source", ids[0]), "LEFT"),
        drop(12, uid if uid in p.layers else next(a.name for a in p.layers if a.kind == "MOVIE")),
    )
    print("multi", [(r.title, r.first, r.end, r.selected) for r in p.layers], flush=True)
    assert len(p.layers) == 6 and len(model.selection(s)) == 2
    assert all(r.first == 12 for r in model.selection(s))
    assert not paint.errors, paint.errors
    bpy.ops.screen.screenshot(filepath=str(WORK / "projectui.png"))

    import numpy as np

    from blender_ae import footage

    def openit(cmd):
        xy = yield from wait_hit(cmd, "LEFT")
        event("MOUSEMOVE", xy, "NOTHING")
        yield 0.08
        for _ in range(2):
            event("LEFTMOUSE", xy)
            yield 0.08
            event("LEFTMOUSE", xy, "RELEASE")
            yield 0.08
        yield 0.45
        assert footage.area(C), paint.errors

    yield from openit(("source", src))
    assert p.source_view == src and not paint.errors

    def seek(t):
        reg, c = panel("FOOTAGE")
        l, top, r, b, cmd = next(h for h in c.hits if h[-1][0] == "source_seek")
        xy = (
            int(reg.x + (cmd[1] + cmd[2] * t / cmd[3]) * c.scale),
            int(reg.y + reg.height - (top + b) * 0.5 * c.scale),
        )
        yield from gesture(xy)
        assert p.source_frame == t, (t, p.source_frame)
        f = str(WORK / ("footage" + str(t) + ".png"))
        bpy.ops.screen.screenshot(filepath=f)
        image = bpy.data.images.load(f, check_existing=False)
        w, h = image.size
        data = np.empty(w * h * 4, np.float32)
        image.pixels.foreach_get(data)
        bpy.data.images.remove(image)
        color = data.reshape(h, w, 4)[reg.y + reg.height // 2, reg.x + reg.width // 2]
        print("seek", t, color, flush=True)
        if t == 0:
            assert color[0] > 0.96 and color[2] < 0.05
        if t == 5:
            assert color[0] < 0.05 and color[2] > 0.96

    yield from seek(5)
    yield from seek(0)
    yield from press("SPACE", hit(("footage", "play"), "FOOTAGE"))
    yield 0.77
    print(
        "playing",
        p.source_frame,
        footage.playing,
        s.frame_current,
        C.screen.is_animation_playing,
        flush=True,
    )
    for _ in range(24):
        if not footage.playing:
            break
        yield 0.1
    assert p.source_frame == 5 and not footage.playing and s.frame_current == 43
    yield from press("LEFT_ARROW", hit(("footage", "play"), "FOOTAGE"))
    assert p.source_frame == 4 and s.frame_current == 43
    yield from seek(2)
    yield from gesture(hit(("footage", "in"), "FOOTAGE"))
    yield from seek(3)
    yield from gesture(hit(("footage", "out"), "FOOTAGE"))
    print("marked", project.range_of(project.find(src), s), flush=True)
    assert s.frame_current == 43
    yield from gesture(hit(("footage", "add"), "FOOTAGE"))
    assert not footage.area(C)
    r = model.active(s)
    assert r.kind == "MOVIE" and r.first == 43 and r.end == 48 and abs(r.origin - 38) < 0.0001, (
        r.first,
        r.end,
        r.origin,
    )
    assert bpy.ops.bae.load(filepath=str(WORK / "time-original.wav")) == {"FINISHED"}
    speaker = model.active(s).asset_id
    yield 0.4
    yield from openit(("source", speaker))
    yield 0.35
    assert not paint.errors, paint.errors
    yield from seek(25)
    from blender_ae import waveforms

    assert waveforms.request(project.find(speaker).sound)
    yield from press("ESC", hit(("footage", "in"), "FOOTAGE"))
    assert not footage.area(C)

    q = str(WORK / "运动.0003.exr")
    assert bpy.ops.bae.load(filepath=q, exr_sequence=True) == {"FINISHED"}
    r = model.active(s)
    exrid = r.asset_id
    yield 0.35
    assert project.find(exrid).sequence
    count = len(bpy.data.images)
    yield from openit(("source", exrid))
    for t in [1, 3, 2, 1]:
        yield from seek(t)
        img = footage.area(C).spaces.active.image
        print("exr", img.users, img.name, img.pixels[0], len(bpy.data.images), flush=True)
        assert abs(img.pixels[0] - 0.2 * t) < 0.0001 and len(bpy.data.images) == count + 1
    yield from gesture(hit(("footage", "back"), "FOOTAGE"))
    assert len(bpy.data.images) == count and not footage.area(C)
    assert s.frame_current == 43 and not paint.errors, paint.errors

    from blender_ae import levels

    assert bpy.ops.bae.load(filepath=str(WORK / "音频电平.wav")) == {"FINISHED"}
    uid = model.active(s).name
    yield 0.55
    xy = hit(("bar", uid))
    yield from press("L", xy)
    print("level", p.layers[uid].expanded, flush=True)
    assert p.layers[uid].expanded == "D"
    yield from press("L", xy)
    yield 0.5
    assert p.layers[uid].expanded == "W", p.layers[uid].expanded
    assert not paint.errors, paint.errors
    bpy.ops.screen.screenshot(filepath=str(WORK / "audui.png"))
    yield from gesture(hit(("flag", uid, "enabled")))
    assert not levels.enabled(p.layers[uid]) and engine.sound_strip(s, p.layers[uid]).mute
    yield from press("L", xy)
    v = yield from wait_hit(("value", uid, "D", 0))
    yield from gesture(v, (v[0] - 55, v[1]))
    ch = animation.channels(p.layers[uid])["D"]
    print("new", ch.values(), flush=True)
    assert ch.values()[0] < -2.0
    yield from gesture(hit(("clock", uid, "D")))
    assert ch.times() == [43] and not paint.errors, paint.errors

    print("PROJECTUI PASS", flush=True)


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
