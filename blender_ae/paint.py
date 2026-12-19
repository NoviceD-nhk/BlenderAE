# SPDX-License-Identifier: GPL-3.0-or-later
import traceback

import bpy

from . import canvas, panels, timeline, workspace

handlers = []
errors = set()
drawers = {"TIME": timeline.draw_time, "LEFT": panels.draw_left, "RIGHT": panels.draw_right}


def draw():
    ctx = bpy.context
    if not workspace.here(ctx) or not ctx.area:
        return
    key = workspace.role(ctx.area)
    if key not in drawers:
        return
    try:
        c = canvas.Canvas(ctx, key)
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
    for editor in (bpy.types.SpaceImageEditor,):
        handlers.append((editor, editor.draw_handler_add(draw, (), "WINDOW", "POST_PIXEL")))


def unregister():
    for editor, handle in handlers:
        editor.draw_handler_remove(handle, "WINDOW")
    handlers.clear()
    errors.clear()
    canvas.shutdown()
