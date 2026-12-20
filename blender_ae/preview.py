# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera matte and controls over the real, interactive viewport."""

import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d

from . import canvas as ui
from . import model, workspace
from .timing import clock, rate

thumbs = {}
asset_thumbs = {}
scheduled = set()
capturing = False
HEAD = 47
BOTTOM = 22


def reset():
    from . import eyedropper, live_mix

    eyedropper.reset()
    live_mix.release()
    thumbs.clear()
    asset_thumbs.clear()
    scheduled.clear()


def frame(ctx, c):
    r = ctx.region_data
    cam = ctx.scene.camera
    if not r or not cam or r.view_perspective != "CAMERA":
        return
    world = cam.matrix_world.normalized()
    box = [location_3d_to_region_2d(ctx.region, r, world @ v) for v in cam.data.view_frame(scene=ctx.scene)]
    if any(p is None for p in box):
        return
    x, y = zip(*[c.coords(*p) for p in box])
    return min(x), min(y), max(x), max(y)


def thumbnail(c, s, x, y, w, h):
    tex = thumbs.get(s.session_uid)
    if tex:
        c.image = (
            tex,
            (round(x * c.scale), round(c.px_height - (y + h) * c.scale)),
            round(w * c.scale),
            round(h * c.scale),
        )


def asset_thumbnail(c, scene, pic, x, y, w, h):
    from . import live_mix

    view = scene.view_settings
    key = (pic.session_uid, view.view_transform, view.look, view.exposure, view.gamma)
    if key not in asset_thumbs:
        try:
            while len(asset_thumbs) > 12:
                asset_thumbs.pop(next(iter(asset_thumbs)))
            width = max(2, round(2 * w))
            height = max(2, round(2 * h))
            source = gpu.texture.from_image(pic)
            asset_thumbs[key] = live_mix.poster(
                scene, source, width, height, straight=pic.alpha_mode == "STRAIGHT"
            )
        except (TypeError, ValueError, BufferError, RuntimeError):
            asset_thumbs[key] = False
    tex = asset_thumbs.get(key)
    if tex:
        c.image = (
            tex,
            (round(x * c.scale), round(c.px_height - (y + h) * c.scale)),
            max(1, round(w * c.scale)),
            max(1, round(h * c.scale)),
        )


def sample(ctx):
    # One small, memory-only poster frame per composition. Never read back playback frames.
    key = ctx.scene.session_uid
    if key in thumbs or ctx.screen.is_animation_playing or key in scheduled:
        return
    scheduled.add(key)

    def ready():
        if key not in scheduled:
            return
        scheduled.discard(key)
        if workspace.here(bpy.context) and bpy.context.scene.session_uid == key:
            thumbs[key] = None
            workspace.redraw()

    workspace.later(ready, 0.42)


def capture_scene(ctx, target, w, h, *, camera=True):
    global capturing
    old = capturing
    capturing = True
    try:
        s = ctx.scene
        if camera:
            graph = ctx.evaluated_depsgraph_get()
            cam = s.camera.evaluated_get(graph)
            view = cam.matrix_world.normalized().inverted_safe()
            projection = cam.calc_matrix_camera(
                graph, x=w, y=h, scale_x=s.render.pixel_aspect_x, scale_y=s.render.pixel_aspect_y
            )
        else:
            view = ctx.region_data.view_matrix
            projection = ctx.region_data.window_matrix
        target.draw_view3d(
            s,
            ctx.view_layer,
            ctx.space_data,
            ctx.region,
            view,
            projection,
            do_color_management=False,
            draw_background=not s.render.film_transparent,
        )
    finally:
        capturing = old


def capture(ctx, image):
    from . import live_mix

    global capturing
    s = ctx.scene
    key = s.session_uid
    if capturing or key not in thumbs or thumbs[key] is not None or ctx.screen.is_animation_playing:
        return
    w, h = s.render.resolution_x, s.render.resolution_y
    scale = min(240 / w, 154 / h)
    w, h = max(4, round(w * scale)), max(4, round(h * scale))
    capturing = True
    target = None
    try:
        if not image:
            target = gpu.types.GPUOffScreen(w, h, format="RGBA16F")
            capture_scene(ctx, target, w, h)
            image = target.texture_color
        while len(thumbs) > 6:
            thumbs.pop(next(iter(thumbs)))
        # Never retain an entire EEVEE viewport until Python shutdown. Blender
        # frees its image cache before unloading extension modules on exit.
        thumbs[key] = live_mix.poster(s, image, w, h)
        workspace.later(workspace.redraw, 0.04)
    except (RuntimeError, ValueError, TypeError, BufferError) as err:
        print("项目缩略图暂不可用", err, flush=True)
        thumbs[key] = False
    finally:
        if target is not None:
            target.free()
        capturing = False


def draw(c, ctx):
    from . import live_mix

    if capturing or live_mix.running:
        return
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    box = frame(ctx, c)
    editing = bool(workspace.node_area(ctx))
    header = 26 if editing or w < 325 else HEAD
    image = None
    if box:
        x, y, r, b = box
        c.rect(0, 0, w, y, ui.PANEL)
        c.rect(0, b, w, h - b, ui.PANEL)
        c.rect(0, y, x, b - y, ui.PANEL)
        c.rect(r, y, w - r, b - y, ui.PANEL)
        empty = not any(
            a.kind not in {"CAMERA", "LIGHT", "NULL", "FIELD", "SOUND", "ADJUST"} for a in p.layers
        )
        if (
            not p.show_grid
            and s.render.film_transparent
            and ctx.space_data.shading.type == "RENDERED"
            and not ctx.space_data.overlay.show_overlays
        ):
            live_mix.clear_grid()
        if not empty:
            image = live_mix.draw(ctx, c, box)
            if not editing:
                sample(ctx)
                capture(ctx, image)
    from . import eyedropper, viewer

    viewer.draw(c, ctx)
    if eyedropper.state:
        eyedropper.draw(c, ctx, box, image)
    c.rect(0, 0, w, header, ui.PANEL)
    c.rect(0, header - 0.65, w, 0.65, ui.BORDER)
    c.rect(12, 8, 9, 9, "ac9b7d")
    n = min(w - 61, max(79, min(w * 0.42, ui.text_width(s.name, round(11.5 * c.scale)) / c.scale + 44)))
    c.label(27, 12, "合成", ui.TEXT, 11.4)
    c.label(57, 12, s.name, ui.BLUE, 11.4, n - 40)
    c.rect(9, 22.5, n + 22, 1.55, ui.TEXT)
    c.hit(7, 0, n + 8, 24, "settings")
    c.menu(n + 23, 12, "settings")
    tools = any(workspace.role(a) == "TOOLS" for a in ctx.screen.areas)
    if w > 380:
        obj = model.active(s)
        c.label(n + 65, 12, "图层" + ("    " + obj.title if obj else "（无）"), ui.QUIET, 11.3, w - n - 152)
        if obj:
            c.hit(n + 61, 0, w - n - 145, 24, "layer_settings", obj.name)
        if editing or not tools:
            c.btn(
                w - 76, 1, 71, 22, "编辑材质", "material", col=ui.DIM, bg=None, size=10.7, icon="MATERIAL"
            )
    if header > 26:
        tx = 12
        if p.nav_parent:
            c.btn(tx, 27, 67, 17, "上级合成", "back", icon="BACK", bg=None, size=10.1)
            tx += 75
        cw = min(150, max(59, n - 24))
        c.rounded(tx, 28, cw, 16, ui.FIELD, 1.4)
        c.label(tx + 8, 36, s.name, ui.BLUE, 10.8, cw - 16)
        c.hit(tx, 27, cw, 18, "settings")
        for k, (glyph, cmd) in enumerate(
            ()
            if tools
            else (
                ("ADD", ("create_menu",)),
                ("GREASEPENCIL", ("tool", "PEN")),
                ("PINNED", ("tool", "PIN")),
                ("ZOOM_SELECTED", ("camera_view",)),
            )
        ):
            c.iconbtn(
                w - 96 + k * 22,
                26,
                21,
                19,
                glyph,
                *cmd,
                col=ui.BLUE if len(cmd) > 1 and cmd[1] == p.tool else ui.DIM,
                size=13,
            )
    c.rect(0, h - BOTTOM, w, BOTTOM, ui.PANEL)
    c.rect(0, h - BOTTOM, w, 0.65, ui.BORDER)
    y = h - 11
    label = (
        f"({100 * (box[2] - box[0]) * c.scale / max(1, s.render.resolution_x):.1f}%)" if box else "自由视图"
    )
    c.rect(6, h - 19, 66, 16, "1b1b1b")
    c.label(11, y, label, ui.DIM, 10.1, 52)
    c.arrow(64, y, True, ui.DIM)
    c.hit(6, h - 20, 67, 19, "camera_view")
    if w > 250:
        camera = bool(box)
        c.btn(
            79,
            h - 20,
            82,
            18,
            "摄像机视图" if camera else "回到摄像机",
            "camera_view",
            bg=None,
            icon="VIEW_CAMERA",
            col=ui.DIM if camera else ui.BLUE,
            size=10.2,
        )
        c.iconbtn(166, h - 20, 18, 18, "SETTINGS", "settings", size=13, col=ui.DIM)
    if w > 335:
        c.iconbtn(
            187,
            h - 20,
            18,
            18,
            "UI_CHECKER",
            "preview_grid",
            size=13,
            col=ui.BLUE if s.render.film_transparent and p.show_grid else ui.DIM,
        )
        c.iconbtn(209, h - 20, 18, 18, "UI_FULL", "full", size=13, col=ui.DIM)
    if w > 425:
        c.rect(238, h - 17, 0.7, 12, ui.LINE)
        c.iconbtn(244, h - 20, 19, 18, "RENDER_RESULT", "snapshot", size=13, col=ui.DIM)
        c.label(274, y, clock(s.frame_current, rate(s)), ui.TEXT, 10.5, 84)
        c.hit(270, h - 20, 83, 18, "goto")
    elif w > 165 and w < 250:
        c.label(w - 8, y, clock(s.frame_current, rate(s)), ui.TEXT, 10.2, 82, "RIGHT")
        c.hit(w - 89, h - 20, 85, 18, "goto")
    if w > 490:
        c.label(
            w - 12,
            y,
            "EEVEE" if s.render.engine == "BLENDER_EEVEE" else "Cycles",
            ui.QUIET,
            9.6,
            66,
            "RIGHT",
        )
