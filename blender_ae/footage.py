# SPDX-License-Identifier: GPL-3.0-or-later
"""A source viewer with its own playhead and non-destructive media marks."""

import json
import time

import bpy

from . import canvas as ui
from . import project, waveforms, workspace
from .commands import OK, UI
from .timing import clock

playing = {}


EXR_PREVIEW = "bae_preview_exr"


def unpin(sp):
    previous = sp.image
    sp.image = None
    if (
        previous
        and previous.get(EXR_PREVIEW)
        and not previous.use_fake_user
        and not bpy.data.user_map(subset=[previous]).get(previous)
    ):
        bpy.data.images.remove(previous)


def show_exr(sp, asset, frame):
    """Decode one combined pass into a reusable independent view buffer."""
    from . import exr, paintdata

    path = bpy.path.abspath(exr.filename(json.loads(asset.sequence), frame))
    im = sp.image
    if im and im.get(EXR_PREVIEW) == path and im.has_data:
        return
    with exr.Book(path) as book:
        data = book.pack(book.beauty)
        h, w = book.shape
    if not im or not im.get(EXR_PREVIEW):
        im = bpy.data.images.new("素材 · EXR 预览", width=w, height=h, alpha=True, float_buffer=True)
        im.alpha_mode = "PREMUL"
        sp.image = im
    im[EXR_PREVIEW] = path
    paintdata.store(im, data, pack=False)


def area(ctx):
    if not ctx.screen:
        return None
    return next((a for a in ctx.screen.areas if workspace.role(a) == "FOOTAGE"), None)


def stop(*, from_timer=False):
    handle = playing.get("handle")
    if handle:
        try:
            handle.stop()
        except (RuntimeError, ReferenceError):
            pass
    playing.clear()
    if not from_timer and bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)


def reset():
    stop()
    waveforms.reset()


def close(ctx):
    sp = area(ctx)
    if sp:
        stop()
        unpin(sp.spaces.active)
        workspace.view(sp)
        ctx.scene.bae.source_view = ""
        workspace.redraw(ctx)


def open_item(ctx, item):
    stop()
    a = item.asset
    if not a:
        return
    project.validate(ctx.scene, item)
    stage = area(ctx) or next((v for v in ctx.screen.areas if v.type == "VIEW_3D"), None)
    if not stage:
        raise ValueError("请先还原合成预览区域")
    p = ctx.scene.bae
    p.source_view = a.name
    project.select(ctx.scene, a.name)
    if ctx.screen.is_animation_playing:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    stage.type = "IMAGE_EDITOR"
    sp = stage.spaces.active
    sp.overlay.show_overlays = False
    sp.show_repeat = False
    sp.show_gizmo_navigate = False
    sp.show_gizmo = False
    sp.show_region_ui = False
    sp.show_region_toolbar = False
    sp.show_region_header = False
    sp.use_image_pin = True
    unpin(sp)
    sp.image = a.image
    try:
        seek(ctx, a.frame_in)
    except Exception:
        close(ctx)
        raise

    def fit():
        if area(bpy.context) == stage and stage.spaces.active.image:
            with bpy.context.temp_override(area=stage, region=workspace.region(stage)):
                bpy.ops.image.view_all(fit_view=True)

    workspace.later(fit, 0.1)
    workspace.redraw(ctx)


def seek(ctx, frame):
    p = ctx.scene.bae
    active = area(ctx)
    a = project.find(p.source_view)
    if not active or not a:
        return
    fps, n, start, end = project.range_of(a, ctx.scene)
    t = max(0, min(n - 1, int(frame)))
    sp = active.spaces.active
    if a.sequence:
        show_exr(sp, a, t)
    elif a.image and a.kind == "MOVIE":
        user = sp.image_user
        user.use_auto_refresh = False
        user.frame_duration = n
        user.frame_start = ctx.scene.frame_current - t
        user.frame_current = t + 1
    p.source_frame = t
    active.tag_redraw()


def tick():
    ctx = bpy.context
    if not playing:
        return
    if not workspace.here(ctx) or not area(ctx) or ctx.scene.bae.source_view != playing["uid"]:
        stop(from_timer=True)
        return
    t = playing["first"] + int((time.perf_counter() - playing["start"]) * playing["fps"])
    try:
        seek(ctx, min(t, playing["end"] - 1))
    except (ValueError, RuntimeError, OSError) as exc:
        ui.status["text"] = str(exc)
        stop(from_timer=True)
        return
    if t >= playing["end"]:
        stop(from_timer=True)
        return
    return 1 / min(120, 2 * playing["fps"])


def play(ctx, a):
    if playing:
        stop()
        return
    fps, n, start, end = project.range_of(a, ctx.scene)
    t = ctx.scene.bae.source_frame
    if not start <= t < end - 1:
        t = start
    seek(ctx, t)
    if a.sound:
        import aud

        try:
            source = aud.Sound.file(bpy.path.abspath(a.sound.filepath, library=a.sound.library))
            device = aud.Device()
            playing["device"] = device
            playing["handle"] = device.play(source.limit(t / fps, end / fps))
        except (aud.error, RuntimeError, ValueError):
            ui.status["text"] = "无法播放该音轨"
    playing.update(uid=a.name, first=t, start=time.perf_counter(), fps=fps, end=end)
    bpy.app.timers.register(tick, first_interval=0.0)


def action(ctx, op):
    p = ctx.scene.bae
    a = project.find(p.source_view)
    if not a or op == "back":
        close(ctx)
        return UI
    fps, n, start, end = project.range_of(a, ctx.scene)
    if op == "info":
        return UI
    if op == "play":
        play(ctx, a)
        workspace.redraw(ctx)
        return UI
    stop()
    if op == "add":
        from .dialogs import finish

        project.place(ctx.scene, [a.name])
        close(ctx)
        finish(ctx)
        return OK
    if op in {"first", "last", "next", "prev"}:
        f = p.source_frame
        seek(ctx, {"first": start, "last": end - 1, "next": f + 1, "prev": f - 1}[op])
        return UI
    if op == "in":
        a.frame_in = p.source_frame
        if end <= a.frame_in:
            a.frame_out = 0
    elif op == "out":
        a.frame_out = min(n, p.source_frame + 1)
        if a.frame_out <= start:
            a.frame_in = 0
    elif op == "reset":
        a.frame_in = a.frame_out = 0
    workspace.redraw(ctx)
    return OK


def draw(c, ctx):
    p = ctx.scene.bae
    a = project.find(p.source_view)
    w, h = c.width, c.height
    if not a:
        c.rect(0, 0, w, h, ui.PANEL)
        c.btn(6, 1, 82, 22, "返回合成", "footage", "back", icon="BACK", bg=None)
        return
    fps, n, start, end = project.range_of(a, ctx.scene)
    t = min(n - 1, p.source_frame)
    timed = bool(a.seconds)
    y = h - (51 if timed else 24)
    if not a.image and not a.sequence:
        c.rect(0, 0, w, h, ui.PANEL)
        if a.kind == "SOUND":
            waveforms.draw(c, a.sound, 24, 53, w - 45, y - 80)
        elif a.kind == "SOLID":
            from . import source_panel

            ratio = min((w - 15) / a.width, (y - 40) / a.height)
            rw, rh = a.width * ratio, a.height * ratio
            c.rect((w - rw) / 2, (y - rh) / 2 + 14, rw, rh, source_panel.solid_color(a.color))

    c.rect(0, 0, w, 27, ui.PANEL)
    c.tab(10, 0, 75, "合成  " + ctx.scene.name, False, "footage", "back")
    c.tab(
        109,
        0,
        max(80, min(w - 168, ui.text_width(a.label, round(11 * c.scale)) / c.scale + 45)),
        "素材   " + a.label,
        True,
        "footage",
        "info",
    )
    c.iconbtn(w - 24, 3, 21, 19, "X", "footage", "back", col=ui.DIM, size=12)
    c.rect(0, 26, w, 0.8, ui.BORDER)
    c.rect(0, y, w, h - y, ui.PANEL)
    c.rect(0, y, w, 0.75, ui.BORDER)
    if timed:
        x = 24 if a.kind == "SOUND" else 9
        length = max(1, w - x - (21 if a.kind == "SOUND" else 9))
        c.rect(x, y + 10, length, 9, "414141")
        for j in range(1, min(n, 40)):
            c.rect(x + j * length / min(n, 40), y + 5, 0.75, 4, "737373")
        c.rect(x + length * start / n, y + 10, length * (end - start) / n, 9, "7b9caf")
        xx = x + length * t / n
        if a.kind == "SOUND":
            c.rect(xx, 34, 0.8, y - 34, ui.BLUE)
        c.rect(xx, y + 5, 1.25, 17, ui.BLUE)
        c.polygon(
            ((xx - 4, y + 3), (xx + 4, y + 3), (xx + 4, y + 10), (xx, y + 14), (xx - 4, y + 10)), ui.BLUE
        )
        c.hit(x - 3, y, length + 6, 26, "source_seek", x, length, n)
    cy = h - 12
    c.btn(5, cy - 9, 70, 18, "返回合成", "footage", "back", icon="BACK", bg=None, size=10.5)
    if timed:
        c.iconbtn(
            80, cy - 10, 20, 20, "PAUSE" if playing else "PLAY", "footage", "play", col=ui.TEXT, size=13.5
        )
        c.label(109, cy, clock(t, fps), ui.BLUE, 10.7, 76)
        for i, (label, cmd) in enumerate((("设入点", "in"), ("设出点", "out"), ("重置", "reset"))):
            x = 190 + i * 51
            if x + 51 < w - 89:
                c.btn(x, cy - 9, 49, 18, label, "footage", cmd, col=ui.DIM, bg=None)
        if w > 550:
            c.label(357, cy, f"{start} – {end - 1} 帧    {clock(end - start, fps)}", ui.DIM, 10, w - 447)
    else:
        c.label(96, cy, f"{a.width} × {a.height}", ui.DIM, 10.7, w - 192)
    c.btn(w - 85, cy - 9, 79, 18, "添加到合成", "footage", "add", bg=None, col=ui.BLUE, size=10.7)
