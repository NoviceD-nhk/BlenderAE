# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample straight scene color under the pointer before the display transform."""

import time

import bpy
import gpu
from bpy.props import StringProperty

from . import animation, workspace
from . import canvas as ui

state = {}


def free_image():
    target = state.pop("target", None)
    if target:
        try:
            target.free()
        except (ReferenceError, RuntimeError):
            pass


def reset():
    free_image()
    wm, timer, window = [state.get(k) for k in ("wm", "timer", "window")]
    state.clear()
    if timer and wm:
        try:
            wm.event_timer_remove(timer)
        except (ReferenceError, RuntimeError):
            pass
    if window:
        try:
            window.cursor_modal_restore()
        except (ReferenceError, RuntimeError):
            pass


def channel(ctx, uid, tag):
    if uid:
        row = ctx.scene.bae.layers.get(uid)
        if tag.startswith("lm:") and row and row.obj and not row.locked:
            from . import materials

            return next(
                (
                    n
                    for n in materials.effects(row.obj)
                    if n.get("bae_fx") == tag.split(":")[1] and n.node_tree.get("bae_lumetri")
                ),
                None,
            )
        ch = animation.resolve(row, tag) if row and row.obj and not row.locked else None
    else:
        from . import toolbar

        ch = toolbar.setting(ctx.scene.bae, tag)
    if ch and ch.is_color and not ch.drivers():
        return ch
    return None


def view(ctx):
    return next((a for a in ctx.screen.areas if a.type == "VIEW_3D" and workspace.region(a)), None)


def sample(texture, u, v, average):
    import numpy as np

    w, h = texture.width, texture.height
    x, y = max(0, min(w - 1, int(u * w))), max(0, min(h - 1, int(v * h)))
    radius = 2 if average else 0
    left, bottom = max(0, x - radius), max(0, y - radius)
    right, top = min(w, x + radius + 1), min(h, y + radius + 1)
    previous = gpu.state.viewport_get()
    try:
        fb = gpu.types.GPUFrameBuffer(color_slots=texture)
        with fb.bind():
            pixels = fb.read_color(left, bottom, right - left, top - bottom, 4, 0, "FLOAT")
            values = np.asarray(pixels, dtype=np.float32).reshape(-1, 4)
    finally:
        gpu.state.viewport_set(*previous)
    values = values[(values[:, 3] > 0.00001) & np.isfinite(values).all(axis=1)]
    if not len(values):
        return None
    rgb = values[:, :3] / values[:, 3, None]
    return tuple(float(x) for x in rgb.mean(axis=0))


def draw(c, ctx, box, texture):
    from . import preview, timeline

    if not state or ctx.window != state["window"] or c.id != state["area"] or state.get("error"):
        return
    x, y, average = where = state["where"]
    x, y = c.coords(x - ctx.region.x, y - ctx.region.y)
    header = preview.HEAD if c.width >= 325 and not workspace.node_area(ctx) else 26
    l, t, r, b = box if box else (0, 0, c.width, c.height)
    if (
        x < max(l, 0)
        or x >= min(r, c.width)
        or y < max(t, header)
        or y >= min(b, c.height - preview.BOTTOM)
    ):
        state.update(sampled=None, rgb=None)
        return
    try:
        if not texture:
            key = (ctx.scene.frame_current_final, tuple(box or ()), ctx.region.width, ctx.region.height)
            if state.get("stamp") != key:
                free_image()
                if box:
                    w, h = ctx.scene.render.resolution_x, ctx.scene.render.resolution_y
                    scale = min(1, 2560 / max(w, h))
                    w, h = max(2, round(w * scale)), max(2, round(h * scale))
                else:
                    w, h = ctx.region.width, ctx.region.height
                state["target"] = target = gpu.types.GPUOffScreen(w, h, format="RGBA16F")
                preview.capture_scene(ctx, target, w, h, camera=bool(box))
                state["stamp"] = key
                # Blender can discard the pixel overlay on the first offscreen draw.
                workspace.later(workspace.redraw, 0.02)
            texture = state["target"].texture_color
        rgb = sample(texture, (x - l) / (r - l), (b - y) / (b - t), average)
        state.update(sampled=where, rgb=rgb)
    except (ValueError, TypeError, IndexError, BufferError, ReferenceError, RuntimeError) as exc:
        print("吸管取色失败", str(exc), flush=True)
        state["error"] = "取色失败，请切换到摄像机视图重试"
        return
    # The overlay is excluded from the GPU sample, as are the checkerboard,
    # selection handles, black side bars and all interface text.
    width = 112 if average else 86
    ox = x + 14 if x + width + 16 < c.width else x - width - 14
    oy = y + 11 if y + 39 < c.height - preview.BOTTOM else y - 34
    c.rect(ox, oy, width, 21, "111111")
    c.stroke(ox, oy, width, 21, "464646")
    if rgb is None:
        c.label(ox + 7, oy + 10, "透明区域", ui.DIM, 10)
        return
    color = timeline.display_hex(rgb)
    c.rect(ox + 4, oy + 4, 13, 13, color)
    c.stroke(ox + 4, oy + 4, 13, 13, ui.DIM, 0.7)
    c.label(ox + 22, oy + 10, "#" + color.upper(), ui.TEXT, 10.2, width - 23)
    if average:
        c.label(ox + 84, oy + 10, "5×5", ui.DIM, 9.6)


class BAE_OT_sample_color(bpy.types.Operator):
    bl_idname = "bae.sample_color"
    bl_label = "从合成取色"
    bl_options = {"UNDO", "BLOCKING"}
    uid: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    tag: StringProperty(options={"SKIP_SAVE", "HIDDEN"})

    def invoke(self, ctx, event):
        area = view(ctx)
        if not area or not channel(ctx, self.uid, self.tag):
            self.report({"WARNING"}, "请先显示合成预览并解锁目标图层")
            return {"CANCELLED"}
        reset()
        if ctx.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        self.scene_id = ctx.scene.session_uid
        self.owner = ctx.window.as_pointer()
        ctx.window.cursor_modal_set("EYEDROPPER")
        state.update(
            wm=ctx.window_manager,
            window=ctx.window,
            area=area.as_pointer(),
            timer=ctx.window_manager.event_timer_add(0.055, window=ctx.window),
            where=(event.mouse_x, event.mouse_y, event.ctrl),
            sampled=None,
            rgb=None,
        )
        ctx.window_manager.modal_handler_add(self)
        ui.status["text"] = "吸管　单击画面取色　Ctrl 取 5 × 5 平均色　Esc 取消"
        workspace.redraw(ctx)
        return {"RUNNING_MODAL"}

    def cancel(self, ctx):
        reset()
        ui.status["text"] = ""
        workspace.redraw(ctx)

    def modal(self, ctx, event):
        if (
            not state
            or event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}
            or ctx.scene.session_uid != self.scene_id
            or ctx.window.as_pointer() != self.owner
            or not any(a.as_pointer() == state["area"] for a in ctx.screen.areas)
        ):
            self.cancel(ctx)
            return {"CANCELLED"}
        if state.get("error"):
            self.report({"WARNING"}, state["error"])
            self.cancel(ctx)
            return {"CANCELLED"}
        if "accept" not in state and event.type in {"MOUSEMOVE", "LEFTMOUSE", "LEFT_CTRL", "RIGHT_CTRL"}:
            state["where"] = (event.mouse_x, event.mouse_y, event.ctrl)
            if event.type == "LEFTMOUSE" and event.value == "PRESS":
                state["accept"] = time.monotonic()
            workspace.redraw(ctx)
        if "accept" in state:
            if state["sampled"] == state["where"]:
                color = state["rgb"]
                ch = channel(ctx, self.uid, self.tag)
                if not ch:
                    self.cancel(ctx)
                    return {"CANCELLED"}
                if color is None:
                    state.pop("accept")
                    ui.status["text"] = "这里完全透明，请选择有颜色的像素　Esc 取消"
                    return {"RUNNING_MODAL"}
                self.cancel(ctx)
                if self.tag.startswith("lm:"):
                    from . import lumetri_curves
                    from .dialogs import finish

                    mode = self.tag.split(":")[-1]
                    if mode == "white":
                        from . import grade_widgets

                        grade_widgets.white_balance(ch, color, ctx.scene.frame_current_final)
                    elif mode in {"set", "plus", "minus"}:
                        from . import grade_hsl

                        grade_hsl.pick(ch, mode, color, ctx.scene.frame_current_final)
                    else:
                        lumetri_curves.add_sample(ch, int(mode), color, ctx.scene.frame_current_final)
                    finish(ctx, sync=False)
                    return {"FINISHED"}
                axes = {fc.array_index for fc in ch.fcurves()}
                for i in ch.indices:
                    if i < 3:
                        ch.set(i, color[i])
                        if i in axes:
                            ch.insert(ctx.scene.frame_current + ctx.scene.frame_subframe, i)
                ch.owner.update_tag()
                from .dialogs import finish

                finish(ctx, sync=False)
                return {"FINISHED"}
            if time.monotonic() - state["accept"] > 1.0:
                self.cancel(ctx)
                return {"CANCELLED"}
        return {"RUNNING_MODAL"}
