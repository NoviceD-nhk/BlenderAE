# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify GPU programs, rendered colours and visible layer order in a real viewport."""

import runpy
import sys
import traceback
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
runpy.run_path(str(root / "tools/launch.py"))
from ui_events import WORK

from blender_ae import (
    blending,
    engine,
    layer_stack,
    live_mix,
    mixmath,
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
    yield 0.5
    s = C.scene
    p = s.bae
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    a = np.array([0.21, 0.68, 0.79])
    b = np.array([0.78, 0.27, 0.53])
    lo = engine.create(s, "SOLID", "底图", size=(8, 4), color=(*a, 1.0)).obj
    hi = engine.create(s, "SOLID", "上层", size=(4, 2), color=(*b, 1.0)).obj
    p.show_handles = False
    path = str(WORK / "mixUI.png")
    programs = []

    def compile_all():
        if programs:
            return
        programs.append("busy")
        try:
            for mode in mixmath.NAMES:
                live_mix.mix_shader(mode)
                if mode not in mixmath.CUT | mixmath.DISSOLVE | {"ALPHA_ADD"}:
                    live_mix.mix_shader(mode, True)
                live_mix.mix_shader(mode, False, True)
                programs.append(mode)
        except Exception:
            traceback.print_exc()

    tag = bpy.types.SpaceView3D.draw_handler_add(compile_all, (), "WINDOW", "POST_PIXEL")
    workspace.redraw(C)
    yield 0.65
    bpy.types.SpaceView3D.draw_handler_remove(tag, "WINDOW")
    assert len(programs) == 39, programs

    def check(mode, expected, frame=3):
        blending.set_blend(hi, mode)
        engine.refresh(s)
        s.frame_set(frame)
        yield from sample(mode, expected)

    def sample(mode, expected, offset=0):
        workspace.redraw(C)
        yield 0.45
        assert not paint.errors, paint.errors
        bpy.ops.screen.screenshot(filepath=path)
        pixels = bpy.data.images.load(path, check_existing=False)
        w, h = pixels.size
        data = np.empty(w * h * 4, np.float32)
        pixels.pixels.foreach_get(data)
        bpy.data.images.remove(pixels)
        value = data.reshape(h, w, 4)[cy - 4 : cy + 5, cx + offset - 4 : cx + offset + 5, :3].mean(
            axis=(0, 1)
        )
        color = ((value + 0.055) / 1.055) ** 2.4
        print(mode, np.round(color, 3), np.round(expected, 3), flush=True)
        assert np.allclose(color, expected, atol=0.026), (mode, color, expected)

    from ui_events import gesture, hit, press

    from blender_ae import canvas, preview

    def click(cmd):
        overlay = canvas.views[area.as_pointer()]
        l, t, r, b, _ = next(hit for hit in overlay.hits if hit[-1] == (cmd,))
        yield from gesture(
            (
                int(reg.x + (l + r) * 0.5 * overlay.scale),
                int(reg.y + reg.height - (t + b) * 0.5 * overlay.scale),
            )
        )

    def background():
        bpy.ops.screen.screenshot(filepath=path)
        image = bpy.data.images.load(path, check_existing=False)
        w, h = image.size
        rgb = np.empty((w * h * 4,), np.float32)
        image.pixels.foreach_get(rgb)
        bpy.data.images.remove(image)
        return rgb.reshape(h, w, 4)[:, :, :3]

    def grid(label, on):
        tile = background()[cy - 15 : cy + 15, cx + 470 : cx + 500, :]
        print(label, np.round([tile.min(), tile.max(), tile.mean()], 3), flush=True)
        assert p.show_grid == on
        if on:
            assert tile.mean() > 0.105 and tile.std() > 0.009
        else:
            assert tile.max() < 0.01
        assert s.render.film_transparent

    grid("native black", False)
    yield from click("preview_grid")
    grid("native checker", True)
    yield from click("preview_grid")
    assert not live_mix._sessions
    yield from check("DIFFERENCE", abs(b - a))
    grid("mix black", False)
    yield from click("preview_grid")
    grid("mix checker", True)
    yield from click("preview_grid")
    yield from click("snapshot")
    yield 0.7
    assert preview.thumbs.get(s.session_uid)
    # A project poster must show the actual difference, not the opaque layer.
    left = workspace.region(next(a for a in C.screen.areas if workspace.role(a) == "LEFT"))
    x = left.x + round(58 * C.preferences.system.ui_scale)
    y = left.y + left.height - round(62 * C.preferences.system.ui_scale)
    poster = background()[y - 3 : y + 4, x - 3 : x + 4, :].mean(axis=(0, 1))
    print("poster", poster, flush=True)
    assert np.allclose(((poster + 0.055) / 1.055) ** 2.4, abs(b - a), atol=0.02)
    # Keep the live mix active when the native node editor takes the main area.
    workspace.show_nodes(C, hi.active_material.node_tree, hi)
    yield 0.85
    inset = workspace.region(next(ar for ar in C.screen.areas if ar.type == "VIEW_3D"))
    x, y = inset.x + inset.width // 2, inset.y + inset.height // 2
    value = background()[y - 5 : y + 6, x - 5 : x + 6, :].mean(axis=(0, 1))
    print("inset", value, flush=True)
    assert np.allclose(((value + 0.055) / 1.055) ** 2.4, abs(b - a), atol=0.02)
    workspace.leave_nodes(C)
    yield 0.85
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)
    yield from check("MULTIPLY", a * b)
    yield from check("SCREEN", 1 - (1 - a) * (1 - b))
    lo.location.z = 1
    lo.color[3] = 0.4
    yield from check("DIFFERENCE", 0.4 * a + 0.6 * b, 4)
    lo.location.z = 0
    lo.color[3] = 1
    hi.color[3] = 0.45
    yield from check("MULTIPLY", a * (0.55 + 0.45 * b))
    p.layers[0].clipping = True
    yield from check("SCREEN", a + 0.45 * b * (1 - a))
    p.layers[0].clipping = False
    hi.color[3] = 1
    yield from check("NORMAL", b)
    assert not live_mix._sessions and not layer_stack.current(s)

    from blender_ae import deform, live_adjust, materials

    hi.scale.x = 0.45
    h_uid = p.layers[0].name
    yield from press("Y", (cx, cy), ctrl=True, alt=True)
    yield 0.24
    assert p.layers[0].kind == "ADJUST"
    row = p.layers[0]
    uid = row.name
    n = materials.add(row.obj, "INVERT")
    s.frame_set(0)
    yield from sample("top", 1 - b)
    # Real timeline drag moves the adjustment under the foreground.
    yield from gesture(hit(("select", uid)), hit(("select", h_uid)))
    assert p.layers.find(uid) == 1
    yield from sample("middle", b)
    yield from sample("background", 1 - a, -225)
    n.inputs["强度"].default_value = 0.4
    layer_stack.interactive(C, p.layers[uid])
    yield from sample("scrub-amount", a * 0.6 + (1 - a) * 0.4, -225)
    n.inputs["强度"].default_value = 1.0
    p.layers.move(1, 0)
    r = p.layers[uid]
    r.obj.scale.x = 0.25
    layer_stack.interactive(C, r)
    yield from sample("scale-inside", 1 - b)
    yield from sample("scale-outside", a, -225)
    r.obj.scale.x = 1
    deform.mask(r, [(-4, -2), (-1, -2), (-1, 2), (-4, 2)])
    engine.refresh(s)
    s.frame_set(4)
    yield from sample("masked", 1 - a, -225)
    yield from sample("untouched", b)
    r.obj.location.x = 5
    layer_stack.interactive(C, r)
    yield from sample("mask-drag", a, -225)
    yield from sample("mask-drag", 1 - a, 225)
    engine.delete(s, r)
    s.frame_set(6)
    yield from sample("removed", b)
    assert not live_mix._sessions and not layer_stack.current(s)
    assert not any(
        live_adjust.TAG in data
        for group in (
            bpy.data.scenes,
            bpy.data.cameras,
            bpy.data.images,
            bpy.data.meshes,
            bpy.data.materials,
            bpy.data.objects,
        )
        for data in group
    )
    # Adjustment keyframes in a stretched occurrence use the parent clock.
    from blender_ae import compositions
    from blender_ae.timing import Span

    s.frame_set(0)
    adj = engine.create(s, "ADJUST")
    fx = materials.add(adj.obj, "INVERT")
    ch = next(materials.fx_controls(fx))[1]
    for f, value in ((0, 0), (10, 1)):
        ch.set(0, value)
        ch.insert(f)
    for r in p.layers:
        r.selected = r.kind != "CAMERA"
    outer = compositions.nest(s, "调整图层预合成")
    uid = outer.name
    engine.change_span(s, outer, Span.read(outer).retime(200))
    s.frame_set(10)
    yield from sample("adjust-half", np.array([0.5, 0.5, 0.5]))
    s.frame_set(20)
    yield from sample("adjust-invert", 1 - b)
    compositions.enter(C, p.layers[uid])
    yield 0.3
    compositions.back(C)
    yield 0.3
    s.frame_set(20)
    yield from sample("adjust-return", 1 - b)
    from blender_ae.dialogs import finish

    yield from gesture(hit(("collapse", uid)))
    assert p.layers[uid].stage
    yield from sample("independent-adjustment", 1 - b)
    s.frame_set(10)
    yield from sample("independent-time", np.full(3, 0.5))
    s.frame_set(20)
    outside = materials.add(p.layers[uid].obj, "INVERT")
    finish(C)
    yield from sample("independent-effect", b)
    materials.change(p.layers[uid].obj, outside["bae_fx"], "delete")
    finish(C)
    compositions.enter(C, p.layers[uid])
    yield 0.3
    compositions.back(C)
    yield 0.3
    yield from sample("independent-return", 1 - b)
    yield from gesture(hit(("collapse", uid)))
    assert p.layers[uid].kind == "COMP"
    yield from sample("shared-return", 1 - b)
    from blender_ae import model

    model.select(s, p.layers[uid], sync=False)
    nested = compositions.nest(s, "再预合成")
    engine.change_span(s, nested, Span.read(nested).retime(200))
    s.frame_set(20)
    yield from sample("nested-200", np.full(3, 0.5))
    yield from gesture(hit(("collapse", nested.name)))
    s.frame_set(40)
    yield from sample("nested-400", 1 - b)
    engine.delete(s, nested)
    assert not live_adjust.sources(s)
    # Two independent timeline switches control channel and inversion.
    s.frame_set(0)
    p.column_mode = True
    engine.create(s, "SOLID", "背景", size=(9, 5), color=(*a, 1))
    fill = engine.create(s, "SOLID", "影像", size=(8, 4), color=(*b, 1)).name
    shape = engine.create(s, "ELLIPSE", "蒙版", size=(2, 2), color=(0.35, 0.35, 0.35, 1))
    name = shape.name
    blending.set_matte(s, p.layers[fill], shape, "ALPHA")
    s.frame_set(0)
    yield from sample("matte-alpha", b)
    yield from sample("matte-outside", a, 225)
    yield from gesture(hit(("set_matte", fill, name + "|LUMA")))
    assert p.layers[fill].matte_mode == "LUMA"
    yield from sample("matte-luma", 0.35 * b + 0.65 * a)
    yield from gesture(hit(("set_matte", fill, name + "|LUMA_INV")))
    yield from sample("matte-invert", 0.65 * b + 0.35 * a)
    yield from gesture(hit(("set_matte", fill, name + "|ALPHA_INV")))
    yield from sample("matte-invert-alpha", a)
    shape = p.layers[name]
    model.select(s, shape)
    yield 0.15
    yield from gesture((cx, cy), (cx + 210, cy))
    assert shape.obj.location.x > 1.0, (shape.obj.location[:], model.active(s).title)
    yield from sample("matte-move", b)
    engine.delete(s, shape)
    assert not p.layers[fill].matte_id
    yield from sample("matte-deleted", b)

    from film_fixture import write_video

    path = write_video(
        WORK / "帧混合.avi", [np.full((64, 96, 3), b, np.uint8) for b in (40, 100, 250)], fps=s.render.fps
    )
    r = engine.load(s, path, 0)
    uid = r.name
    model.select(s, r)
    from blender_ae import timeline

    timeline.reveal(C, uid, top=True)
    workspace.redraw()
    yield 0.54
    for i in [1, 2]:
        yield from gesture(hit(("frame_mix", uid)))
        yield 0.24
        assert p.layers[uid].frame_mix == i, (p.layers[uid].frame_mix, i)
    yield from gesture(hit(("frame_blending",)))
    assert not p.frame_blending and p.layers[uid].frame_mix == 2
    yield from gesture(hit(("frame_blending",)))
    yield from gesture(hit(("frame_mix", uid)))
    assert p.frame_blending and p.layers[uid].frame_mix == 0 and not paint.errors
    print("MIXUI PASS", flush=True)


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
