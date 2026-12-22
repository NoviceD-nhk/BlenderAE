# SPDX-License-Identifier: GPL-3.0-or-later
import traceback

import bpy

from . import (
    canvas,
    footage,
    motion,
    native_ui,
    node_controls,
    panels,
    preview,
    timeline,
    toolbar,
    workspace,
)

handlers = []
errors = set()
drawers = {
    "TIME": timeline.draw_time,
    "LEFT": panels.draw_left,
    "RIGHT": panels.draw_right,
    "PREVIEW": preview.draw,
    "FOOTAGE": footage.draw,
    "MOTION": motion.draw,
    "TOOLS": toolbar.draw,
}


def draw():
    ctx = bpy.context
    if not workspace.here(ctx) or not ctx.area:
        return
    typing = ctx.mode == "EDIT_TEXT" and canvas.typing.get("area") == ctx.area.as_pointer()
    key = "PREVIEW" if ctx.area.type == "VIEW_3D" and (ctx.mode == "OBJECT" or typing) else workspace.role(ctx.area)
    if key not in drawers:
        return
    try:
        if (key in {"TIME", "TOOLS", "LEFT", "RIGHT", "MOTION"}
                and not canvas.typing
                and (canvas.drag.get("seek") or ctx.screen.is_animation_playing and not canvas.drag)):
            native_ui.present(ctx, key, drawers[key])
            return
        c = canvas.Canvas(ctx, key)
        if typing:
            from . import text_edit

            text_edit.header(c)
        else:
            with node_controls.drawing():
                drawers[key](c, ctx)
        c.finish()
    except Exception as exc:
        if str(exc) not in errors:
            errors.add(str(exc))
            traceback.print_exc()


def register():
    if bpy.app.background:
        return
    canvas.init_font()
    for editor in (bpy.types.SpaceImageEditor, bpy.types.SpaceView3D):
        handlers.append((editor, editor.draw_handler_add(draw, (), "WINDOW", "POST_PIXEL")))


def unregister():
    for editor, handle in handlers:
        editor.draw_handler_remove(handle, "WINDOW")
    handlers.clear()
    errors.clear()
    preview.reset()
    canvas.shutdown()
