# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep the original docks and hit regions. Submit their stable graphics once per edit."""
import gpu
from gpu_extras.presets import draw_texture_2d

from . import animation, canvas, node_controls, timeline, workspace


def advance(ctx):
    """Only request a repaint for a clock, playhead or animated property."""
    for area in ctx.screen.areas:
        if area.type != "IMAGE_EDITOR":
            continue
        c = canvas.views.get(area.as_pointer())
        if not c or c.role == "TIME" or c.motion_strip or c.fields:
            area.tag_redraw()


def inspector(c, scene):
    # Resolve by layer ID rather than holding sockets across undo or modifier edits.
    channels = {}
    for uid, tag, index, x, y, width, bg, axis in c.fields:
        row = scene.bae.layers.get(uid)
        if not row or not row.obj:
            continue
        key = uid, tag
        if key not in channels:
            channels[key] = animation.resolve(row, tag)
        ch = channels[key]
        if ch and index is None:
            timeline.color_field(c, x, y, width, row, tag, ch)
        elif ch and index in ch.indices:
            value = ch.values()[ch.indices.index(index)]
            timeline.value_field(c, x, y, width, row, tag, ch, index, value, bg, axis)


def present(ctx, role, draw):
    """One Blender GPU surface per visible dock. Never retains composition frames."""
    s = ctx.scene
    area = ctx.area.as_pointer()
    old = canvas.views.get(area)
    w, h = ctx.region.width, ctx.region.height
    p = s.bae
    signature = (ctx.window.as_pointer(), s.session_uid, role, w, h, ctx.preferences.system.ui_scale,
                 canvas.hover.get(area, ()), canvas.active_panel, workspace.revision, p.focus,
                 len(p.layers), p.tab, ctx.screen.is_animation_playing)
    if getattr(old, "surface_key", None) == signature:
        c = old
        del c.hits[c.static_hits:]
    else:
        c = canvas.Canvas(ctx, role)
        c.retained = True
        with node_controls.drawing():
            draw(c, ctx)
        surface = gpu.types.GPUTexture((w, h), format="RGBA8")
        previous = gpu.state.viewport_get()
        try:
            with gpu.types.GPUFrameBuffer(color_slots=surface).bind():
                gpu.state.viewport_set(0, 0, w, h)
                c.finish()
        finally:
            gpu.state.viewport_set(*previous)
        c.surface = surface
        c.surface_key = signature
        c.static_hits = len(c.hits)
        c.retained = False
    draw_texture_2d(c.surface, (0, 0), w, h)
    if role == "TIME":
        with node_controls.drawing():
            timeline.playback(c, s)
        c.finish()
    elif role == "LEFT" and c.fields:
        with node_controls.drawing():
            inspector(c, s)
        c.finish()
    elif c.motion_strip:
        strip, start, length = c.motion_strip
        px = 6 + (c.width - 12) * min(1, max(0, (s.frame_current - start) / length))
        c.rect(px, strip + 4, 1, 32, canvas.BLUE)
        c.finish()



def bars(ctx, c, header, footer, stamp, build):
    """Pack the two opaque control strips into one small native GPU batch."""
    from gpu_extras.batch import batch_for_shader

    previous = canvas.current(ctx)
    bars = getattr(previous, "bars", None)
    w, h = ctx.region.width, ctx.region.height
    key = (ctx.window.as_pointer(), ctx.scene.session_uid, w, h, c.scale, c.hover,
           workspace.revision, canvas.active_panel, stamp)
    if not bars or bars[0] != key:
        top = round(header*c.scale)
        bottom = round(footer*c.scale)
        size = top + bottom
        strip = canvas.Canvas(ctx, c.role)
        strip.px_height = size
        strip.bottom = strip.height = size/c.scale
        strip.retained = True
        build(strip)
        tex = gpu.types.GPUTexture((w, size), format="RGBA8")
        viewport = gpu.state.viewport_get()
        try:
            with gpu.types.GPUFrameBuffer(color_slots=tex).bind():
                # Keep the parent pixel projection. The target clips to the two strips.
                gpu.state.viewport_set(0, 0, w, h)
                strip.finish()
        finally:
            gpu.state.viewport_set(*viewport)
        delta = (h-size)/c.scale
        hits = [(x, y+delta, r, b+delta, cmd) if y >= header-0.5 else (x, y, r, b, cmd)
                for x, y, r, b, cmd in strip.hits]
        shader = gpu.shader.from_builtin("IMAGE")
        f = bottom/size
        batch = batch_for_shader(shader, "TRIS", {
            "pos": [(0,0),(w,0),(w,bottom),(0,bottom), (0,h-top),(w,h-top),(w,h),(0,h)],
            "texCoord": [(0,0),(1,0),(1,f),(0,f), (0,f),(1,f),(1,1),(0,1)],
        }, indices=[(0,1,2),(0,2,3),(4,5,6),(4,6,7)])
        bars = key, tex, shader, batch, hits
    c.bars = bars
    c.hits.extend(bars[-1])
