# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera matte and controls over the real, interactive viewport."""

from math import cos, sin, tau

import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d

from . import canvas as ui
from . import model, workspace
from .timing import clock, rate, timeline_offset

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
    from . import agent_bridge, live_mix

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
        agent_bridge.thumbnail(ctx, thumbs[key])
        workspace.later(workspace.redraw, 0.04)
    except (RuntimeError, ValueError, TypeError, BufferError) as err:
        print("项目缩略图暂不可用", err, flush=True)
        thumbs[key] = False
    finally:
        if target is not None:
            target.free()
        capturing = False


SHADING = {
    "XRAY": ("透视显示", ""),
    "WIREFRAME": ("线框", ""),
    "SOLID": ("实体", "SHADING_SOLID"),
    "MATERIAL": ("材质预览", "SHADING_TEXTURE"),
    "RENDERED": ("渲染", "SHADING_RENDERED"),
    "OPTIONS": ("视图着色设置", ""),
}


def set_shading(ctx, choice):
    sp = ctx.space_data
    if sp.type != "VIEW_3D" or choice not in SHADING:
        return
    shading = sp.shading
    if choice == "OPTIONS":
        bpy.ops.wm.call_panel(name="VIEW3D_PT_shading", keep_open=True)
    elif choice == "XRAY":
        if shading.type == "WIREFRAME":
            shading.show_xray_wireframe = not shading.show_xray_wireframe
        elif shading.type == "SOLID":
            shading.show_xray = not shading.show_xray
        else:
            # Native X-ray is meaningful in wireframe and solid only.
            shading.type = "SOLID"
            shading.show_xray = True
    else:
        shading.type = choice
    ctx.area.tag_redraw()


def shading_controls(c, ctx, edge):
    shading = ctx.space_data.shading
    left = edge - 122
    xray = (
        shading.show_xray_wireframe
        if shading.type == "WIREFRAME"
        else shading.type == "SOLID" and shading.show_xray
    )
    c.rounded(left - 1, 2, 21, 20, ui.LINE, 3)
    c.rounded(left + 23, 2, 99, 20, ui.LINE, 3)
    c.rounded(left + 24, 2.7, 97, 18.6, "1b1b1b", 2)
    for i, (key, (title, icon)) in enumerate(SHADING.items()):
        x = left + 9 + (5 if i else 0) + i * 19.55
        cmd = ("shading", key)
        on = shading.type == key or key == "XRAY" and xray
        hot = c.hover == cmd
        col = "f2f5fa" if hot or on else "b9b9b9"
        if on or hot:
            c.rounded(x - 9.6, 2.5, 19.2, 19, "406ca8" if on else ui.HOVER, 1.6)
        if key == "XRAY":
            c.stroke(x - 3.2, 5.7, 9.6, 9.6, col, 1.1)
            c.stroke(x - 6.4, 9, 9.6, 9.6, col, 1.1)
        elif key == "WIREFRAME":
            for radius in (6.55, 3.5):
                c.polyline(
                    [(x + radius * cos(tau * j / 28), 12 + 6.55 * sin(tau * j / 28)) for j in range(29)],
                    col,
                    1.05,
                )
            c.line(x - 6.5, 12, x + 6.5, 12, col, 1.05)
        elif key == "OPTIONS":
            c.polyline([(x - 4, 10), (x, 14), (x + 4, 10)], col, 1.25)
        else:
            c.icon(x, 12, icon, col, 15.4)
        c.hit(x - 9.77, 1, 19.54, 22, *cmd)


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
            # A POST_PIXEL composite would cover Blender's earlier native gizmo
            # pass. Edit against the native viewport in transform modes; the
            # accurate AE composite returns when the native tool is left.
            from . import gizmo

            transforming = gizmo.native_pointer(ctx) and ctx.space_data.show_gizmo
            if not transforming:
                image = live_mix.draw(ctx, c, box)
                if not editing:
                    sample(ctx)
                    capture(ctx, image)
    from . import eyedropper, viewer

    viewer.draw(c, ctx)
    if eyedropper.state:
        eyedropper.draw(c, ctx, box, image)
    if live_mix.moving(ctx) and not eyedropper.state and h > header + BOTTOM:
        from . import native_ui

        space = ctx.space_data
        stamp = (p.focus, p.tool, p.pointer, p.show_grid, editing, header, space.shading.type,
                 space.shading.show_xray, space.shading.show_xray_wireframe,
                 space.region_3d.view_perspective, space.region_3d.view_camera_zoom)
        native_ui.bars(ctx, c, header, BOTTOM, stamp,
                       lambda strip: controls(strip, ctx, box, editing, header))
    else:
        controls(c, ctx, box, editing, header)
    if w > 425 or 165 < w < 250:
        x = 274 if w > 425 else w - 8
        c.label(x, h - 11, clock(s.frame_current - timeline_offset(s), rate(s)), ui.TEXT, 10.5 if w > 425 else 10.2,
                84 if w > 425 else 82, "LEFT" if w > 425 else "RIGHT")


def controls(c, ctx, box, editing, header):
    s = ctx.scene
    p = s.bae
    w, h = c.width, c.height
    c.rect(0, 0, w, header, ui.PANEL)
    c.rect(0, header - 0.65, w, 0.65, ui.BORDER)
    n = min(w - 61, max(79, min(w * 0.42, ui.text_width(s.name, round(11.5 * c.scale)) / c.scale + 44)))
    c.label(27, 12, "合成", ui.TEXT, 11.4)
    c.label(57, 12, s.name, ui.BLUE, 11.4, n - 40)
    c.rounded(7, 2, n+5, 20, ui.HOVER if c.hover == ("settings",) else ui.FIELD, 3)
    c.rounded(12, 8, 9, 9, "ac9b7d",1.5)
    c.hit(7, 0, n + 8, 24, "settings")
    c.menu(n + 23, 12, "settings")
    tools = any(workspace.role(a) == "TOOLS" for a in ctx.screen.areas)
    # Blender keeps the native header reveal arrow at the upper right.
    right = w - (34 if w > 310 else 6)
    if w > 380 and (editing or not tools):
        c.btn(
            right - 71, 1, 71, 22, "编辑材质", "material", col=ui.DIM, bg=None, size=10.7, icon="MATERIAL"
        )
        right -= 78
    if right - n > 166:
        shading_controls(c, ctx, right)
        right -= 130
    if right - n > 112:
        obj = model.active(s)
        c.label(
            n + 65, 12, "图层" + ("    " + obj.title if obj else "（无）"), ui.QUIET, 11.3, right - n - 67
        )
        if obj:
            c.hit(n + 61, 0, right - n - 63, 24, "layer_settings", obj.name)
    if header > 26:
        tx = 12
        if p.scope or p.nav_parent:
            c.btn(tx, 27, 67, 17, "上级合成", "back", icon="BACK", bg=None, size=10.1)
            tx += 75
        scope = p.layers.get(p.scope)
        title = scope.title if scope else s.name
        cw = min(170, max(70, ui.text_width(title, round(10.8 * c.scale)) / c.scale + 20))
        c.rounded(tx, 28, cw, 16, ui.FIELD, 1.4)
        c.label(tx + 8, 36, title, ui.BLUE, 10.8, cw - 16)
        c.hit(tx, 27, cw, 18, "settings")
        if box and s.camera and not editing:
            from . import camera_motion

            camera_motion.buttons(c, p, tx + cw + 8, w - (10 if tools else 100))
        for k, (glyph, cmd) in enumerate(
            ()
            if tools
            else (
                ("ADD", ("create_menu",)),
                ("GREASEPENCIL", ("tool", "PEN")),
                ("PINNED", ("tool", "PIN")),
                ("VIEW_CAMERA", ("camera_view",)),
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
    camera = ctx.space_data.region_3d.view_perspective == "CAMERA"
    if camera:
        c.rounded(6, h - 19, 66, 16, ui.FIELD, 2.5)
        c.label(11, y, label, ui.DIM, 10.1, 52)
        c.arrow(64, y, True, ui.DIM)
        c.hit(6, h - 20, 67, 19, "camera_zoom_menu")
    else:
        # Keep return-to-camera in the left footer's reliably clickable
        # region while the native transform gizmo is active.
        c.btn(6, h - 20, 67, 18, "返回相机", "camera_view",
              bg=ui.FIELD, col=ui.TEXT, size=10.1)
    if w > 250:
        if camera:
            c.btn(
                79, h - 20, 82, 18, "摄像机视图", "camera_view",
                bg=ui.ACCENT, icon="VIEW_CAMERA", col=ui.SELECT_TEXT, size=10.2,
            )
        else:
            c.label(86, y, "自由视图", ui.DIM, 10.2, 70)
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
        c.hit(270, h - 20, 83, 18, "goto")
    elif w > 165 and w < 250:
        c.hit(w - 89, h - 20, 85, 18, "goto")
    if w > 550:
        from . import postprocess
        label = "镜头后期" if postprocess.current_shot(s) else "全局后期" if p.get("has_shots") else "后期合成"
        c.btn(360, h - 20, 100, 18, label, "post_open",
              bg=ui.FIELD, col=ui.TEXT, size=10.2)
    if w > 490:
        c.label(
            w - 12,
            y,
            SHADING[c.hover[1]][0]
            if c.hover[:1] == ("shading",)
            else SHADING[ctx.space_data.shading.type][0]
            if ctx.space_data.shading.type != "RENDERED"
            else "EEVEE"
            if s.render.engine == "BLENDER_EEVEE"
            else "Cycles",
            ui.QUIET,
            9.6,
            66,
            "RIGHT",
        )
