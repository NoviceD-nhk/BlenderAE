"""Check the launcher, wide layout, motion controls and the searchable offline catalog."""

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
    canvas,
    commands,
    engine,
    materials,
    model,
    paint,
    point_tools,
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
    bpy.ops.screen.screenshot(filepath=str(WORK / "start.png"))
    yield 0.24
    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    r = engine.create(s, "SOLID", "矩形", size=(4, 3))
    uid = r.name
    s.frame_set(10)
    model.select(s, r)
    workspace.redraw()
    yield 0.55
    from blender_ae import markers

    yield from press("NUMPAD_ASTERIX", hit(("bar", uid)))
    assert len(markers.marks(r)) == 1, markers.marks(r)
    cue = markers.marks(r)[0]
    assert cue["time"] == 10
    key = ("mark", uid, cue["id"])
    xy = hit(key)
    _, track = panel("TIME")
    step = round(track.track.px * track.scale * 10)
    yield from gesture(xy, (xy[0] + step, xy[1]))
    assert markers.marks(r)[0]["time"] == 20, markers.marks(r)
    xy = hit(key)
    yield from gesture(xy, (xy[0] + step, xy[1]), escape=True)
    assert markers.marks(r)[0]["time"] == 20
    yield from press("LEFTMOUSE", hit(key), ctrl=True)
    assert not markers.marks(r), markers.marks(r)
    print("OK layer marker insert, drag, cancel and remove", flush=True)
    if wide:
        yield from gesture(hit(("snap", 0), "MOTION"))
        assert abs(r.obj.location.x + 2) < 0.001, tuple(r.obj.location)
        assert abs(r.obj.location.y - 1.5) < 0.001
        yield from gesture(hit(("snap", 4), "MOTION"))
        assert r.obj.location.length < 0.0001
        print("OK anchor", flush=True)
        xy = hit(("value", "", "ease_in", 0), "MOTION")
        yield from gesture(xy)
        assert canvas.typing.get("cmd") == ("value", "", "ease_in", 0), canvas.typing
        for key in ("SIX", "FIVE", "PERIOD", "FIVE", "RET"):
            yield from press(key, xy)
        assert abs(p.ease_in - 65.5) < 0.02, p.ease_in
        xy = hit(("value", "", "ease_out", 0), "MOTION")
        yield from gesture(xy, (xy[0] + 55, xy[1]), True)
        assert abs(p.ease_out - 33) < 0.01
        yield from gesture(xy, (xy[0] - 36, xy[1]))
        assert p.ease_out < 30, p.ease_out
        for attr, sign in [("ease_in", 1), ("ease_out", -1)]:
            _, panel_m = panel("MOTION")
            cmd = next(
                z[-1]
                for z in panel_m.hits
                if z[-1][:2] == ("motion_value", attr) and z[-1][-1] == "tangent"
            )
            xy = hit(cmd, "MOTION")
            prior = getattr(p, attr)
            yield from gesture(xy, (xy[0] + sign * 24, xy[1]))
            print("TANGENT", attr, prior, getattr(p, attr), flush=True)
            assert getattr(p, attr) < prior - 4
        xy = hit(("value", "", "stagger", 0), "MOTION")
        yield from gesture(xy)
        for key in ("ONE", "TWO", "RET"):
            yield from press(key, xy)
        assert p.stagger == 12, p.stagger
        assert not paint.errors, paint.errors
        print("OK motion values and curve tangents", flush=True)
    yield from gesture(hit(("library", "PRESET"), "RIGHT"))
    assert p.library_tab == "PRESET"
    yield from gesture(hit(("effect", "P00.01"), "RIGHT"), hit(("bar", uid)))
    assert len(animation.channels(r)["T"].times()) >= 2
    assert "U" in r.expanded
    if wide:
        yield from gesture(hit(("key", uid, "T", 10.0)))
        assert canvas.key_selection
        yield from gesture(hit(("curve", "slow"), "MOTION"))
        pt = animation.channels(r)["T"].keys_at(10)[0][1]
        assert pt.interpolation == "BEZIER" and pt.handle_right_type == "FREE"
    print("OK catalog animation", flush=True)
    yield from gesture(hit(("library", "EFFECT"), "RIGHT"))
    p.query = "Fractal Noise"
    workspace.redraw()
    yield 0.28
    yield from gesture(hit(("effect", "E13.02"), "RIGHT"), hit(("bar", uid)))
    assert materials.effects(r.obj)[0]["kind"] == "NOISE"
    fx = materials.effects(r.obj)[0]
    branch = "params:" + fx["bae_fx"] + ":变换"
    tag = next(tag for tag, ch in materials.fx_controls(fx) if ch.label == "缩放")
    yield 0.4
    yield from gesture(hit(("fold", branch), "LEFT"))
    assert hit(("value", uid, tag, 0), "LEFT")
    yield from gesture(hit(("fold", branch), "LEFT"))
    assert not paint.errors, paint.errors
    print("OK noise controls", flush=True)
    p.query = "Mocha AE"
    workspace.redraw()
    yield 0.24
    assert hit(("effect", "E03.00"), "RIGHT")
    from blender_ae import catalog

    assert catalog.status("E03.00") == "部分"
    from ui_events import event

    xy = hit(("effect", "E03.00"), "RIGHT")
    event("MOUSEMOVE", xy, "NOTHING")
    yield 0.12
    yield from press("RIGHTMOUSE", xy)
    yield from press("ESC", xy)
    commands._run(C, ("catalog_filter", "部分"))
    p.query = "阴影"
    workspace.redraw()
    yield 0.25
    assert not any(item[-1] == ("effect", "E15.08") for item in panel("RIGHT")[1].hits)
    yield from gesture(hit(("catalog_filter", "全部"), "RIGHT"))
    yield from wait_hit(("effect", "E15.08"), "RIGHT")
    assert not p.library_filter and not paint.errors, paint.errors
    pending = next((r for r in catalog.RECORDS.values() if catalog.status(r.code) == "待实现"), None)
    if pending:
        p.query = pending.label
        workspace.redraw()
        yield from wait_hit(("catalog_info", pending.code), "RIGHT")
        assert not any(item[-1] == ("effect", pending.code) for item in panel("RIGHT")[1].hits)
    yield from gesture(hit(("clear", "search"), "RIGHT"))
    assert not p.query
    r2 = engine.create(s, "NULL")
    r = p.layers[uid]
    assert commands._run(C, ("set_parent", uid, r2.name)) == commands.OK
    assert r.obj.parent == r2.obj
    assert commands._run(C, ("set_parent", uid, "")) == commands.OK
    assert not r.obj.parent
    assert commands._run(C, ("set_blend", uid, "MULTIPLY")) == commands.OK
    assert r.blend == "MULTIPLY"
    s.frame_set(60)
    workspace.redraw()
    yield 0.4
    assert not paint.errors, paint.errors
    # A composited blend needs a render stack. Release it before verifying
    # that ordinary corner pin and drop shadow never create one.
    assert s.compositor_effects[:]
    assert commands._run(C, ("set_blend", uid, "NORMAL")) == commands.OK
    assert not s.compositor_effects[:]
    yield from check_layer_effects(s)
    r = engine.create(s, "TEXT", "标题", text="用设计讲故事", color=(1, 0.92, 0.78, 1))
    uid = r.name
    r.obj.location.z = 0.5
    engine.refresh(s)
    model.select(s, r)
    s.frame_set(0)
    # Selecting the text layer adds the character controls above the library.
    # Get the tab coordinates from that redraw, not the previous solid layer.
    workspace.redraw()
    yield from wait_hit(("font_menu", uid), "RIGHT")
    yield from gesture(hit(("library", "PRESET"), "RIGHT"))
    assert p.library_tab == "PRESET"
    p.query = "打字机"
    workspace.redraw()
    yield 0.35
    yield from gesture(hit(("effect", "P16.27"), "RIGHT"), hit(("bar", uid)))
    yield 0.5
    mod = next(materials.modifiers(r.obj))
    tag, ch = next(materials.mod_controls(mod))
    assert ch.label == "进度" and len(ch.times()) == 2 and "U" in r.expanded
    assert hit(("key", uid, tag, 0.0))
    assert hit(("clock", uid, tag), "LEFT")
    assert not paint.errors, paint.errors
    print("OK typewriter controls", flush=True)
    p.query = "拨号音"
    workspace.redraw()
    yield 0.35
    yield from gesture(hit(("effect", "P13.03"), "RIGHT"), hit(("bar", uid)))
    assert r.sound
    from blender_ae import audiofx

    au = audiofx.stack(r.obj)[0]
    tag, ch = next((k, v) for k, v in audiofx.controls(r.obj) if v.label == "频率 1")
    assert ch.values() == [350.0]
    xy = yield from wait_hit(("value", uid, tag, 0), "LEFT")
    yield from gesture(xy, (xy[0] + 40, xy[1]))
    assert ch.values()[0] > 350 and engine.sound_strip(s, r).sound.packed_file
    yield from gesture(hit(("fxop", "au:" + au["id"], "delete"), "LEFT"))
    assert not r.sound and not paint.errors, paint.errors
    print("OK audio controls", flush=True)
    for key in [r.name for r in p.layers if r.kind != "CAMERA"]:
        engine.delete(s, p.layers[key])
    engine.create(s, "SOLID", "背景", color=(0.014, 0.032, 0.055, 1))
    model.select(s, None, sync=False)
    p.query = "形状"
    p.library_scroll = 0
    p.scroll = 0
    workspace.redraw()
    yield 0.5
    assert hit(("effect", "P09.02"), "RIGHT")
    assert commands._run(C, ("add", "P09.02")) == commands.OK
    r = model.active(s)
    assert r.kind == "SHAPE"
    r.obj.scale = (2.31, 2.31, 1)
    r.obj.location.z = 0.02
    s.frame_set(30)
    workspace.redraw()
    yield 1.2
    assert not paint.errors, paint.errors
    bpy.ops.screen.screenshot(filepath=str(WORK / "clock.png"))
    print("OK shape previews", flush=True)
    import json

    from blender_ae import expressions

    uid = r.name
    obj = r.obj
    p.query = "表达式控制"
    assert commands._run(C, ("add", "E08.07")) == commands.OK
    item = expressions.stack(obj)[0]
    tag = "ctrl:" + item["id"]
    expressions.configure(obj, item["id"], "时钟转角")
    assert commands._run(C, ("bind", uid, json.dumps(["R", 2, uid, item["id"]]))) == commands.OK
    r.expanded = "RE"
    workspace.redraw()
    yield 0.4
    xy = hit(("value", uid, tag, 0), "LEFT")
    yield from gesture(xy, (xy[0] + 65, xy[1]))
    yield 0.25
    ch = animation.resolve(r, tag)
    assert ch.values()[0] > 0
    assert abs(animation.channels(r)["R"].values()[2] - ch.values()[0]) < 0.001
    assert hit(("parameter", uid, "R", 2), "TIME")
    yield from gesture(hit(("fxop", "ctrl:" + item["id"], "delete"), "LEFT"))
    assert not animation.channels(r)["R"].drivers()
    assert not paint.errors, paint.errors
    print("OK controller drag, rotation link and unlink", flush=True)
    yield from check_tracking(s)
    yield from check_cinema(s)
    print("STARTUP PASS", flush=True)


def check_tracking(s):
    import numpy as np
    from film_fixture import write_video

    from blender_ae import tracking

    rng = np.random.default_rng(174)
    pic = rng.integers(0, 255, (36, 64, 3), np.uint8).repeat(4, 0).repeat(4, 1)
    clip = write_video(
        WORK / "tracking-ui.avi", [np.roll(pic, (i % 7 - 3, i % 5), axis=(1, 0)) for i in range(36)], fps=30
    )
    p = s.bae
    if "dock:library" in p.folded:
        yield from gesture(hit(("fold", "dock:library"), "RIGHT"))
    s.frame_set(6)
    row = engine.load(s, clip)
    uid = row.name
    model.select(s, row)
    p.scroll = p.inspector_scroll = p.library_scroll = 0
    p.library_tab = "EFFECT"
    p.query = "变形稳定器"
    p.tab = "FX"
    workspace.redraw()
    yield 0.6
    yield from gesture((yield from wait_hit(("effect", "E07.35"), "RIGHT")), hit(("bar", uid)))
    obj = p.layers[uid].obj
    m = next(m for m in obj.modifiers if m.type == "NODES" and m.node_group.get("bae_tracking"))
    for _ in range(130):
        if not tracking.JOBS:
            break
        yield 0.08
    assert not tracking.JOBS and m.node_group.get("bae_count") == 36, (
        tracking.JOBS.keys(),
        m.node_group.get("bae_note"),
    )
    yield from wait_hit(("track", m.name, "analyze"), "LEFT")
    assert not paint.errors, paint.errors
    key = m.node_group["bae_shot_id"]
    yield from gesture(hit(("track", m.name, "analyze"), "LEFT"))
    yield from press("ESC", hit(("bar", uid)))
    yield 0.14
    assert not tracking.JOBS and m.node_group["bae_shot_id"] == key
    yield from gesture(hit(("fxop", "m:" + m.name, "delete"), "LEFT"))
    assert not paint.errors, paint.errors
    p.query = "Mocha AE"
    p.library_scroll = 0
    workspace.redraw()
    yield 0.25
    yield from gesture((yield from wait_hit(("effect", "E03.00"), "RIGHT")), hit(("bar", uid)))
    m = next(m for m in obj.modifiers if m.type == "NODES" and m.node_group.get("bae_tracking"))
    yield from gesture((yield from wait_hit(("track", m.name, "analyze"), "LEFT")))
    for _ in range(130):
        if not tracking.JOBS:
            break
        yield 0.08
    assert m.node_group.get("bae_count") == 36, m.node_group.get("bae_note")
    assert not paint.errors, paint.errors
    yield from gesture((yield from wait_hit(("track", m.name, "null"), "LEFT")))
    assert model.active(s).kind == "NULL"
    print("OK native analysis, abort and planar export", flush=True)
    model.select(s, p.layers[uid])
    p.query = "3D 摄像机跟踪"
    p.library_scroll = 0
    workspace.redraw()
    yield 0.3
    yield from gesture((yield from wait_hit(("effect", "E15.00"), "RIGHT")), hit(("bar", uid)))
    from blender_ae import layerfx

    m = next(m for m in obj.modifiers if layerfx.kind_of(m) == tracking.CAMERA)
    for _ in range(160):
        if not tracking.JOBS:
            break
        yield 0.08
    assert m.node_group.get("bae_count") == 36, m.node_group.get("bae_note")
    locator = next(tag for tag, ch in materials.mod_controls(m) if ch.label == "定位点")
    assert hit(("tool", "POINT", locator), "LEFT")
    yield from gesture((yield from wait_hit(("track", m.name, "landmark"), "LEFT")))
    assert model.active(s).kind == "NULL" and s.camera.get("bae_tracked_source") == uid
    assert not paint.errors, paint.errors
    print("OK camera analysis and landmark", flush=True)


def check_cinema(s):
    from c4d_fixture import fixture

    from blender_ae import cineware

    p = s.bae
    assert bpy.ops.bae.load(filepath=str(fixture(WORK / "场景导入.c4d"))) == {"FINISHED"}
    c = model.active(s)
    uid = c.name
    assert p.tab == "FX" and cineware.enabled(c)
    p.query = "CINEWARE"
    p.library_tab = "EFFECT"
    p.library_scroll = p.inspector_scroll = p.scroll = 0
    workspace.redraw()
    yield 0.42
    yield from gesture((yield from wait_hit(("cine", "pass"), "LEFT")))
    assert c.obj.get("bae_cine_pass") == 1
    old = s.camera
    yield from gesture(hit(("cine", "camera"), "LEFT"))
    assert old != s.camera
    yield from gesture(hit(("cine", "camera"), "LEFT"))
    yield 0.3
    bpy.ops.screen.screenshot(filepath=str(WORK / "cinema.png"))
    yield 0.19
    lamp = next(r for r in c.source.bae.layers if r.kind == "LIGHT")
    yield from gesture(hit(("cine", "hide", lamp.name), "LEFT"))
    assert cineware.hidden(c, lamp)
    yield from gesture(hit(("cine", "extract", lamp.name), "LEFT"))
    assert model.active(s).kind == "LIGHT" and p.layers.get(uid)
    assert not paint.errors, paint.errors
    print("OK Cinema 4D scene, pass, camera, hide and extract", flush=True)


def check_layer_effects(s):
    p = s.bae
    bg = engine.create(s, "SOLID", "背景", color=(0.035, 0.115, 0.26, 1))
    bg.obj.location.z = 0.1
    card = engine.create(s, "SOLID", "前景", size=(5.2, 3.2), color=(0.94, 0.24, 0.025, 1))
    card.obj.location.z = 0.2
    uid = card.name
    engine.refresh(s)
    model.select(s, card)
    s.frame_set(0)
    p.query = "边角定位"
    workspace.redraw()
    yield 0.42
    yield from gesture(hit(("effect", "E07.16"), "RIGHT"), hit(("bar", uid)))
    assert p.tool == "CORNER", p.tool
    mod = next(materials.modifiers(card.obj))
    tag, ch = next(materials.mod_controls(mod))
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def view(x, y):
        with C.temp_override(area=area, region=reg):
            q = point_tools.project(C, card.obj, (x, y))
            return int(reg.x + q.x), int(reg.y + q.y)

    yield from gesture((yield from wait_hit(("clock", uid, tag), "LEFT")))
    s.frame_set(30)
    yield 0.3
    yield from gesture(view(-2.6, 1.6), view(-1.2, 1.0))
    assert abs(ch.values()[0] + 1.2) < 0.04 and abs(ch.values()[1] - 1) < 0.04, ch.values()
    assert ch.times() == [0, 30], ch.times()
    yield from gesture(view(-1.2, 1.0), view(-0.45, 0.65), escape=True)
    assert abs(ch.values()[0] + 1.2) < 0.04, ch.values()
    assert not paint.errors, paint.errors
    yield 0.3
    bpy.ops.screen.screenshot(filepath=str(WORK / "corner.png"))
    yield from press("RET", view(0, 0))
    assert p.tool == ""
    yield from gesture(hit(("tool", "CORNER", mod.name), "LEFT"))
    assert p.tool == "CORNER"
    yield from press("ESC", view(0, 0))
    assert p.tool == ""
    print("OK corner handles", flush=True)
    yield from gesture(hit(("fxop", "m:" + mod.name, "delete"), "LEFT"))
    for code, x, y, dest in [("E07.00", -2.6 / 3, 1.6, (-0.72, 0.76)), ("E07.21", 0, 0, (0.48, 0.6))]:
        from blender_ae import warp

        if code == "E07.21":
            checker = materials.add(card.obj, "CHECK")
            checker.inputs["混合"].default_value = 0.32
            checker.inputs["缩放"].default_value = 16

        p.query = "贝塞尔曲线变形" if code == "E07.00" else "网格变形"
        workspace.redraw()
        yield 0.31
        yield from gesture(hit(("effect", code), "RIGHT"), hit(("bar", uid)))
        m = next(materials.modifiers(card.obj))
        tag, ch = list(materials.mod_controls(m))[1]
        yield from gesture((yield from wait_hit(("clock", uid, tag), "LEFT")))
        s.frame_set(45)
        yield 0.24
        yield from gesture(view(x, y), view(*dest))
        assert max(abs(a - b) for a, b in zip(ch.values(), dest)) < 0.04, (code, ch.values(), dest)
        assert len(ch.times()) == 2, (code, ch.times())
        yield from gesture(view(*dest), view(-0.4, -0.7), escape=True)
        assert max(abs(a - b) for a, b in zip(ch.values(), dest)) < 0.04, (code, ch.values(), dest)
        if code == "E07.21":
            tan = warp.channel(m, 62)
            yield from gesture(view(dest[0] + 5.2 / 12, dest[1]), view(1.0, 0.1))
            assert abs(tan.values()[1] + 0.5) < 0.04, tan.values()
            yield 0.3
            bpy.ops.screen.screenshot(filepath=str(WORK / "grid.png"))
            materials.change(card.obj, checker["bae_fx"], "delete")
        assert not paint.errors, paint.errors
        yield from press("RET", view(0, 0))
        yield from gesture(hit(("fxop", "m:" + m.name, "delete"), "LEFT"))
        s.frame_set(30)
        print("OK warp overlay", code, flush=True)
    from blender_ae import liquify

    p.query = "液化"
    workspace.redraw()
    yield 0.32
    yield from gesture(hit(("effect", "E07.19"), "RIGHT"), hit(("bar", uid)))
    m = next(materials.modifiers(card.obj))
    yield from gesture(view(-2.6, 0), view(-2.17, 0.16))
    data = liquify.read(m)
    assert data.max() > 0.02, data.max()
    yield from gesture(view(0, -1.4), view(0.1, -0.9), escape=True)
    assert (liquify.read(m) == data).all()
    yield from press("RET", view(0, 0))
    yield from gesture(hit(("fxop", "m:" + m.name, "delete"), "LEFT"))
    assert not paint.errors, paint.errors
    print("OK liquify paint and cancel", flush=True)
    p.query = "路径文本"
    workspace.redraw()
    yield 0.32
    yield from gesture(hit(("effect", "E14.06"), "RIGHT"), hit(("bar", uid)))
    assert p.tool == "CORNER", p.tool
    m = next(materials.modifiers(card.obj))
    tag, ch = next((t, c) for t, c in materials.mod_controls(m) if c.label == "切点 1")
    yield from gesture((yield from wait_hit(("clock", uid, tag), "LEFT")))
    s.frame_set(53)
    yield 0.24
    yield from gesture(view(-1.3, 1.3), view(-1.75, 2.2))
    assert abs(ch.values()[0] + 1.75) < 0.04 and abs(ch.values()[1] - 2.2) < 0.04, ch.values()
    assert ch.times() == [30, 53], ch.times()
    assert not paint.errors, paint.errors
    yield from press("RET", view(0, 0))
    yield from gesture(hit(("fxop", "m:" + m.name, "delete"), "LEFT"))
    s.frame_set(30)
    print("OK text path", flush=True)
    p.query = "CC 旋涡条纹"
    workspace.redraw()
    yield 0.34
    yield from gesture(hit(("effect", "E07.12"), "RIGHT"), hit(("bar", uid)))
    fx = materials.effects(card.obj)[-1]
    tag, ch = next((t, c) for t, c in materials.fx_controls(fx) if c.label == "到")
    yield from gesture((yield from wait_hit(("clock", uid, tag), "LEFT")))
    yield from gesture(hit(("tool", "POINT", tag), "LEFT"))
    assert p.tool == "POINT", p.tool
    s.frame_set(56)
    yield 0.2
    yield from gesture(view(0.5, 0.1), view(1.25, -0.75))
    assert abs(ch.values()[0] - 1.25) < 0.04 and abs(ch.values()[1] + 0.75) < 0.04, ch.values()
    assert ch.times() == [30, 56], ch.times()
    yield from press("RET", view(0, 0))
    assert not p.tool
    yield from gesture(hit(("fxop", fx["bae_fx"], "delete"), "LEFT"))
    s.frame_set(30)
    print("OK direct shader handle", flush=True)
    p.query = "投影"
    workspace.redraw()
    yield 0.3
    yield from gesture(hit(("effect", "E15.08"), "RIGHT"), hit(("bar", uid)))
    yield 0.7
    shadow = materials.effects(card.obj)[-1]
    controls = {ch.label: (tag, ch) for tag, ch in materials.fx_controls(shadow)}
    tag, ch = controls["距离"]
    xy = hit(("value", uid, tag, 0), "LEFT")
    yield from gesture(xy, (xy[0] + 120, xy[1]))
    assert ch.values()[0] > 20, ch.values()
    tag, ch = controls["仅阴影"]
    yield from gesture(hit(("check_value", uid, tag), "LEFT"))
    assert ch.values()[0]
    yield from gesture(hit(("check_value", uid, tag), "LEFT"))
    assert not ch.values()[0]
    assert not s.compositor_effects[:] and not paint.errors, paint.errors
    yield 0.3
    bpy.ops.screen.screenshot(filepath=str(WORK / "shadow.png"))
    print("OK shadow controls", flush=True)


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
