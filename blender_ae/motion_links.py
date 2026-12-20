# SPDX-License-Identifier: GPL-3.0-or-later
"""Spatial tools for the animation dock, made of ordinary layers, drivers and constraints."""

import bpy
from mathutils import Vector

from . import animation, canvas, deform, engine, expressions, keys, model, point_tools
from . import motion_curves as curves
from . import motion_layers as layers


def check_target(items, target):
    chain = target.obj
    forbidden = {r.obj for r in items}
    while chain:
        if chain in forbidden:
            raise ValueError("目标不能是跟随图层的子级")
        chain = chain.parent


def stare(scene, axis="TRACK_X", reverse=False, influence=100):
    items = layers.rows(scene, 2)
    if reverse:
        items.reverse()
    *actors, target = items
    check_target(actors, target)
    for r in actors:
        name = curves.PREFIX + "朝向"
        c = r.obj.constraints.get(name) or r.obj.constraints.new("LOCKED_TRACK")
        c.name = name
        c.target = target.obj
        c.track_axis = axis
        c.lock_axis = "LOCK_Z"
        c.influence = influence / 100


def orbit(scene, speed=90.0, radius=1.0, reverse=False):
    items = layers.rows(scene)
    if reverse:
        items.reverse()
    target = items.pop() if len(items) > 1 else None
    if target:
        check_target(items, target)
    bpy.context.view_layer.update()
    center = (
        target.obj.matrix_world.translation.copy()
        if target
        else items[0].obj.matrix_world.translation - Vector((radius, 0.0, 0.0))
    )
    ids = [r.name for r in items]
    key = target.name if target else ""
    hub = layers.null(scene, label="环绕中心", attach=False, selection=items)
    rows = scene.bae.layers
    hub.obj.empty_display_type = "CIRCLE"
    hub.obj.empty_display_size = 0.22
    hub.obj.location = center
    bpy.context.view_layer.update()
    if key:
        engine.set_parent(hub, rows[key])
    for uid in ids:
        engine.set_parent(rows[uid], hub)
    scene.bae.column_parent = True
    curves.spin(scene, speed, 2, [hub])
    hub.expanded = "R"
    return hub


def falloff(scene, tag="S", radius=2, amount=100.0, invert=False, weights=(1.0, 1.0, 1.0)):
    # Measure against world-space rest positions (including the parent inverse for
    # imported cards). Never read a transform from its own evaluated driver.
    chosen = layers.rows(scene)
    if tag not in {"P", "R", "S", "T"}:
        raise ValueError("请选择位置、旋转、缩放或不透明度")
    plan = []
    bpy.context.view_layer.update()
    for r in chosen:
        ch = animation.channels(r).get(tag)
        if not ch or ch.drivers() or (tag == "T" and ch.label != "不透明度"):
            raise ValueError("选中图层需要有相同的可用属性")
        plan.append((r.name, r.obj, ch, ch.values()))
    hub = layers.null(scene, label="影响范围", attach=False)
    hub.obj.empty_display_type = "SPHERE"
    hub.obj.empty_display_size = max(0.01, radius)
    item = curves.control(
        scene,
        hub,
        "falloff",
        "影响半径（米）",
        radius,
        [("gain", "变化量", amount, plan[0][2].unit), ("inv", "反向", float(invert), "")],
    )
    try:
        for uid, obj, ch, values in plan:
            for j, i in enumerate(ch.indices):
                gain = weights[j] if tag != "T" else 1
                if not gain:
                    continue
                f, name = curves.link(ch, i, hub.obj, item)
                d = f.driver
                # Use the unmodified point on the composition plane as the
                # receiver. Reading the driven transform would create a cycle.
                x, y, _ = obj.matrix_world.translation
                for axis in range(2):
                    expressions.var(d, "q" + str(axis), hub.obj, f"location[{axis}]")
                dist = f"sqrt(pow(q0-({x:.7g}),2)+pow(q1-({y:.7g}),2))"
                d.expression = (
                    f"{values[j] / ch.factor:.9g}+b_gain*({gain / ch.factor:.9g})*"
                    f"abs((1 if b_inv<0.5 else 0)-min(1,{dist}/max(.00001,{name})))"
                )
    except Exception:
        engine.delete(scene, hub)
        raise
    return hub


def pinplus(scene):
    r = model.active(scene)
    if not r or r.locked or not r.obj:
        raise ValueError("请先选有图钉的图层")
    selected = (
        point_tools.pin_selection(r)
        if scene.bae.tool == "PIN" and point_tools.state.get("uid") == r.name
        else {tag for uid, tag, _ in canvas.key_selection if uid == r.name and tag.startswith("pin:")}
    )
    pins = [
        (tag, ch)
        for tag, ch in deform.pin_channels(r.obj)
        if (not selected or tag in selected) and not ch.drivers()
    ]
    if not pins:
        raise ValueError("请先添加图钉，已绑定的图钉会跳过")
    obj = r.obj
    anchor = animation.channels(r).get("A")
    uid = r.name
    ids = []
    first, span = r.first, r.end - r.first
    try:
        for tag, ch in pins:
            ctrl = engine.create(scene, "NULL", ch.label + " · 控制", first=first, duration=span)
            ids.append(ctrl.name)
            ctrl.obj.empty_display_type = "CIRCLE"
            ctrl.obj.empty_display_size = 0.12
            ctrl.obj.parent = obj
            ctrl.obj.location = (*ch.values(), 0.0)
            if anchor:
                ctrl.obj.delta_location = -Vector(anchor.values())
            item = curves.control(scene, ctrl, "pinplus", ch.label + " · 影响 (%)", 100)
            ctl = animation.channels(ctrl)["P"]
            for i, start in enumerate(ch.values()):
                original = ch.fcurves(i)
                if original and original[0].keyframe_points:
                    points = [keys.Point.read(i, pt) for pt in original[0].keyframe_points]
                    ctl.insert(points[0].t, i)
                    curves.map_points(ctl.fcurves(i)[0], points, points[0].t, 1, points[0].value)
                f, name = curves.link(ch, i, ctrl.obj, item)
                expressions.var(f.driver, "pin", ctrl.obj, f"location[{i}]")
                f.driver.expression = f"{start:.10g}+(pin-({start:.10g}))*{name}*0.01"
            ctrl.obj["bae_pin_for"] = uid
            ctrl.expanded = "P"
    except Exception:
        for ident in reversed(ids):
            engine.delete(scene, scene.bae.layers[ident])
        raise
    scene.bae.column_parent = True
    scene.bae.tool = ""
    canvas.key_selection.clear()
    model.select_ids(scene, ids)
    return ids
