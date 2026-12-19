# SPDX-License-Identifier: GPL-3.0-or-later
"""Projected 3D point handles in the real rendered viewport."""

import bpy
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_origin_3d,
    region_2d_to_vector_3d,
)
from mathutils import Vector

from . import animation, canvas, deform, model, workspace
from .dialogs import finish

state = {}
handler = None
bindings = []


def stop(scene):
    scene.bae.tool = ""
    state.clear()
    canvas.status.clear()
    workspace.redraw()


def activate(scene, tool):
    r = model.active(scene)
    if scene.bae.tool == tool:
        stop(scene)
        return
    if not r or not r.obj or r.locked or r.kind not in deform.SUPPORTED or r.obj.type != "MESH":
        raise ValueError("请先选择未锁定的图片、视频、纯色或平面形状图层")
    state.clear()
    state.update(uid=r.name, points=[])
    scene.bae.tool = tool
    r.expanded = "I" if tool == "PIN" else "V"
    scene.bae.scroll = scene.bae.layers.find(r.name) * 22
    canvas.status["text"] = (
        "单击添加，拖动变形，Esc 退出" if tool == "PIN" else "单击绘制，回车闭合，Esc 退出"
    )
    workspace.redraw()


def current(ctx):
    if not workspace.here(ctx) or not ctx.scene.bae.tool or not ctx.area or ctx.area.type != "VIEW_3D":
        return None
    r = model.active(ctx.scene)
    if r and r.obj and r.name == state.get("uid") and not r.locked:
        return r
    return None


def anchor(obj):
    mod, key = animation.anchor_info(obj)
    return getattr(mod.properties.inputs, key).value.copy() if mod else Vector((0, 0, 0))


def project(ctx, obj, p):
    world = obj.matrix_world @ (Vector((p[0], p[1], 0)) - anchor(obj))
    return location_3d_to_region_2d(ctx.region, ctx.region_data, world)


def unproject(ctx, obj, x, y):
    xy = (x - ctx.region.x, y - ctx.region.y)
    origin = region_2d_to_origin_3d(ctx.region, ctx.region_data, xy)
    direction = region_2d_to_vector_3d(ctx.region, ctx.region_data, xy)
    inv = obj.matrix_world.inverted_safe()
    local = inv @ origin + anchor(obj)
    ray = inv.to_3x3() @ direction
    if abs(ray.z) < 1e-7:
        return None
    t = -local.z / ray.z
    p = local + t * ray
    return p.x, p.y


def handles(ctx, r):
    if ctx.scene.bae.tool == "PIN":
        yield from deform.pin_channels(r.obj)
    else:
        for name, ch in deform.mask_channels(r.obj):
            if name[5:].isdecimal():
                yield name, ch


def projected(ctx, r):
    pts = [(k, ch.values()) for k, ch in handles(ctx, r)]
    if ctx.scene.bae.tool == "PEN" and not pts:
        pts = [(None, p) for p in state.get("points", [])]
    for key, p in pts:
        result = project(ctx, r.obj, p)
        if result is not None:
            yield key, result


def draw():
    ctx = bpy.context
    r = current(ctx)
    if not r or not ctx.region_data:
        return
    pen = ctx.scene.bae.tool == "PEN"
    c = canvas.Canvas(ctx, "POINTS")
    points = [c.coords(*xy) for _, xy in projected(ctx, r)]
    if pen:
        ends = points[1:] + (points[:1] if deform.mask_node(r.obj) else [])
        for a, b in zip(points, ends):
            c.line(*a, *b, "102a45", 3)
            c.line(*a, *b, "7bc8ff", 1.25)
    for i, (x, y) in enumerate(points):
        if pen:
            c.rect(x - 4, y - 4, 8, 8, "122334")
            c.rect(x - 3, y - 3, 6, 6, "ffcb68" if i == 0 else "8fd5ff")
        else:
            c.dot(x, y, 6.2, "332518")
            c.dot(x, y, 5.1, "ffbd45")
            c.dot(x, y, 2, "6d4421")
    if pen:
        message = (
            "拖动顶点  ·  Esc 退出" if deform.mask_node(r.obj) else "单击添加顶点  ·  回车闭合  ·  退格撤回"
        )
    else:
        message = "单击放置图钉  ·  拖动自动打帧  ·  Esc 退出"
    c.rect(12, 12, 254, 24, "15191eea")
    c.label(22, 24, message, canvas.TEXT, 10.8, 236)
    c.finish()


class BAE_OT_points(bpy.types.Operator):
    bl_idname = "bae.points"
    bl_label = "编辑蒙版和图钉"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, ctx):
        return bool(current(ctx) and ctx.region_data)

    def invoke(self, ctx, event):
        r = current(ctx)
        pen = ctx.scene.bae.tool == "PEN"
        if event.type in {"ESC", "RIGHTMOUSE"}:
            stop(ctx.scene)
            return {"CANCELLED"}
        if event.type == "BACK_SPACE":
            if state["points"]:
                state["points"].pop()
            workspace.redraw(ctx)
            return {"CANCELLED"}
        pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
        if pos is None:
            return {"CANCELLED"}
        self.tag = ""
        closest = 12 * ctx.preferences.system.ui_scale
        close_path = event.type in {"RET", "NUMPAD_ENTER"}
        if not close_path:
            for i, (tag, xy) in enumerate(projected(ctx, r)):
                dist = (xy - Vector((event.mouse_region_x, event.mouse_region_y))).length
                if dist < closest:
                    closest = dist
                    if tag:
                        self.tag = tag
                    elif i == 0 and len(state["points"]) >= 3:
                        close_path = True
        if self.tag:
            ch = animation.resolve(r, self.tag)
            self.old = ch.values()
            self.changed = False
            self.time = ctx.scene.frame_current
            self.previous = [
                (fc.array_index, pt.co.y, pt.interpolation) for fc, pt in ch.keys_at(self.time)
            ]
            self.armed = bool(ch.fcurves())
            ctx.window_manager.modal_handler_add(self)
            return {"RUNNING_MODAL"}
        try:
            if pen:
                if deform.mask_node(r.obj):
                    if close_path:
                        stop(ctx.scene)
                    return {"CANCELLED"}
                if close_path:
                    deform.mask(r, state["points"])
                    state["points"].clear()
                else:
                    state["points"].append(pos)
                    workspace.redraw(ctx)
                    return {"CANCELLED"}
            else:
                if close_path:
                    stop(ctx.scene)
                    return {"CANCELLED"}
                w, h = deform.bounds(r.obj)
                if abs(pos[0]) > w * 0.5 or abs(pos[1]) > h * 0.5:
                    raise ValueError("请在图层边界内添加图钉")
                deform.add_pin(r, pos, ctx.scene.frame_current)
        except ValueError as ex:
            self.report({"WARNING"}, str(ex))
            return {"CANCELLED"}
        finish(ctx, sync=False)
        return {"FINISHED"}

    def modal(self, ctx, event):
        r = current(ctx)
        ch = animation.resolve(r, self.tag) if r else None
        if not ch:
            return {"CANCELLED"}
        if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
            if self.changed:
                if self.previous:
                    for i, val, _ in self.previous:
                        ch.set(i, val)
                        ch.insert(self.time, i)
                    for f, pt in ch.keys_at(self.time):
                        pt.interpolation = next(mode for i, _, mode in self.previous if i == f.array_index)
                elif self.armed:
                    ch.delete(self.time)
                for i, value in enumerate(self.old):
                    ch.set(i, value)
                finish(ctx, sync=False)
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE":
            pos = unproject(ctx, r.obj, event.mouse_x, event.mouse_y)
            if pos:
                for i, value in enumerate(pos):
                    ch.set(i, value)
                if self.armed:
                    ch.insert(self.time)
                self.changed = True
                workspace.redraw(ctx)
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            finish(ctx, sync=False)
            return {"FINISHED"} if self.changed else {"CANCELLED"}
        return {"RUNNING_MODAL"}


def register():
    global handler
    if bpy.app.background:
        return
    handler = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_PIXEL")
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D", region_type="WINDOW")
        for key in ["LEFTMOUSE", "RIGHTMOUSE", "ESC", "RET", "NUMPAD_ENTER", "BACK_SPACE"]:
            bindings.append((km, km.keymap_items.new("bae.points", key, "PRESS", head=True)))


def unregister():
    global handler
    for km, item in bindings:
        km.keymap_items.remove(item)
    bindings.clear()
    if handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(handler, "WINDOW")
        handler = None
    state.clear()
