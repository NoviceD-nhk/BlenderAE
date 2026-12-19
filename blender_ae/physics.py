# SPDX-License-Identifier: GPL-3.0-or-later
"""Native forces and simple simulations. Keep caches in Blender's physics system."""

import bpy

from .animation import Channel

FIELDS = {"FORCE": "点力场", "WIND": "风力", "VORTEX": "涡流", "TURBULENCE": "湍流", "MAGNET": "磁力"}
RIGID = {"RIGID": "主动刚体", "STATIC": "固定碰撞体"}


def is_simulated(obj):
    return bool(obj.rigid_body or any(m.type in {"CLOTH", "SOFT_BODY", "FLUID"} for m in obj.modifiers))


def rigid(obj, form):
    if obj.type != "MESH":
        raise ValueError("刚体需要网格图层")
    ctx = bpy.context
    if obj.name not in ctx.view_layer.objects:
        # Collection links from duplicate() can still be pending at this point.
        ctx.view_layer.update()
    if obj.name not in ctx.view_layer.objects:
        raise ValueError("请在图层的可见时段设置物理效果")
    ctx.view_layer.objects.active = obj
    with ctx.temp_override(
        active_object=obj, object=obj, selected_objects=[obj], selected_editable_objects=[obj]
    ):
        if form == "REMOVE":
            if obj.rigid_body and bpy.ops.rigidbody.object_remove.poll():
                bpy.ops.rigidbody.object_remove()
            return
        kind = "ACTIVE" if form == "RIGID" else "PASSIVE"
        if not obj.rigid_body:
            if not bpy.ops.rigidbody.object_add.poll():
                raise ValueError("当前场景无法启用刚体")
            bpy.ops.rigidbody.object_add(type=kind)
        obj.rigid_body.type = kind
    return obj.rigid_body


def rig_controls(obj):
    rb = obj.rigid_body
    if rb:
        if rb.type == "ACTIVE":
            yield "rig:mass", Channel(rb, "mass", "质量", step=0.05, unit="kg", lower=0.001)
            yield "rig:drag", Channel(rb, "linear_damping", "运动阻尼", step=0.005, lower=0, upper=1)
        yield "rig:friction", Channel(rb, "friction", "摩擦", step=0.005, lower=0, upper=1)
        yield "rig:bounce", Channel(rb, "restitution", "弹性", step=0.005, lower=0, upper=1)


def cloth(obj):
    if obj.type != "MESH":
        raise ValueError("布料需要网格图层")
    if any(m.type == "CLOTH" for m in obj.modifiers):
        raise ValueError("图层已启用布料")
    if len(obj.data.vertices) <= 4:
        sub = obj.modifiers.new("布料网格", "SUBSURF")
        sub.subdivision_type = "SIMPLE"
        sub.levels = 4
        sub.render_levels = 4
    return obj.modifiers.new("布料", "CLOTH")


def field(obj, kind):
    if not obj.field:
        ctx = bpy.context
        ctx.view_layer.update()
        ctx.view_layer.objects.active = obj
        with ctx.temp_override(active_object=obj, object=obj):
            bpy.ops.object.forcefield_toggle()
    obj.field.type = kind
    obj.field.strength = 6
    if kind == "WIND":
        obj.field.strength = 120
