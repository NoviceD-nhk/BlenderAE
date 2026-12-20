# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable shape stroke and fill targets for the color dock."""

import bpy

from . import animation, layerfx, materials, model, motion_paths, toolbar


def stroke_material():
    mat = next((m for m in bpy.data.materials if m.get("bae_motion_ink")), None)
    if mat:
        return mat
    mat = bpy.data.materials.new("描边 · 颜色")
    if not mat.node_tree:
        mat.use_nodes = True
    mat["bae_motion_ink"] = True
    mat.use_transparent_shadow = False
    tree = mat.node_tree
    tree.nodes.clear()
    link = tree.links.new
    attr = materials.node(tree, "ShaderNodeAttribute", -620, 140)
    attr.attribute_name = "BA.stroke"
    info = materials.node(tree, "ShaderNodeObjectInfo", -620, -170)
    strength = materials.node(tree, "ShaderNodeMath", -390, -110)
    strength.operation = "MULTIPLY"
    link(attr.outputs["Alpha"], strength.inputs[0])
    link(info.outputs["Alpha"], strength.inputs[1])
    trans = materials.node(tree, "ShaderNodeBsdfTransparent", -175, 30)
    emission = materials.node(tree, "ShaderNodeEmission", -180, 175)
    link(attr.outputs["Color"], emission.inputs[0])
    mix = materials.node(tree, "ShaderNodeMixShader", 60, 100)
    link(strength.outputs[0], mix.inputs[0])
    link(trans.outputs[0], mix.inputs[1])
    link(emission.outputs[0], mix.inputs[2])
    out = materials.node(tree, "ShaderNodeOutputMaterial", 290, 100)
    link(mix.outputs[0], out.inputs[0])
    return mat


def stroke(obj):
    return next((m for m in obj.modifiers if layerfx.kind_of(m) == "MOTION_STROKE"), None)


def add(r, rgba, width=0.035):
    obj = r.obj
    mod = stroke(obj)
    if mod:
        return mod
    if obj.type not in {"MESH", "FONT", "CURVE"}:
        raise ValueError("此图层不支持描边")
    g = motion_paths.Pen("描边", "MOTION_STROKE")
    color = g.parameter("描边颜色", tuple(rgba))
    weight = g.parameter("描边宽度", width, 0.0, 1000)
    src = g.geometry
    if obj.type in {"FONT", "CURVE"}:
        src = g.node("FillCurve", Curve=g.geometry)
    border = g.geo("InputMeshEdgeNeighbors").outputs[0]
    outline = g.node("MeshToCurve", Mesh=src, Selection=g.op("LESS_THAN", border, 1.5))
    geom = g.stroke(outline, weight)
    geom = g.set_position(geom, (0.0, 0.0, 0.000012), True)
    store = g.geo("StoreNamedAttribute", domain="CORNER", data_type="FLOAT_COLOR")
    g.wire(geom, store.inputs["Geometry"])
    store.inputs["Name"].default_value = "BA.stroke"
    g.wire(color, store.inputs["Value"])
    geom = g.node("SetMaterial", Geometry=store.outputs[0], Material=stroke_material())
    merge = g.geo("JoinGeometry")
    g.wire(src, merge.inputs[0])
    g.wire(g.switch("GEOMETRY", g.op("GREATER_THAN", weight, 0.0), None, geom), merge.inputs[0])
    return g.put(obj, merge.outputs[0])


def channel(row, is_stroke=False):
    if not row or not row.obj or row.locked:
        return None
    obj = row.obj
    if is_stroke:
        m = stroke(obj)
        if m:
            return next(((tag, c) for tag, c in materials.mod_controls(m) if c.is_color), None)
        return None
    fill = next((node for node in reversed(materials.effects(obj)) if node.get("kind") == "FILL"), None)
    if fill:
        ch = next(
            (
                (tag, c)
                for tag, c in materials.controls(obj)
                if c.is_color and c.holder == fill.inputs.get("填充颜色")
            ),
            None,
        )
        if ch:
            return ch
    if row.kind in {"SHAPE", "SOLID", "TEXT", "MESH", "GEOMETRY"}:
        return "motion_fill", animation.Channel(
            obj, "color", "填充颜色", (0, 1, 2, 3), lower=0, upper=1, indexed=True, is_color=True
        )
    return None


def width(row):
    if not row or not row.obj or row.locked:
        return None
    m = stroke(row.obj)
    if not m:
        return None
    for tag, c in materials.mod_controls(m):
        if c.label == "描边宽度":
            c.unit = "m"
            c.step = 0.002
            return tag, c


def active(s, which=None):
    p = s.bae
    r = model.active(s)
    stroke_on = p.motion_target == "STROKE" if which is None else which
    data = channel(r, stroke_on)
    if data:
        return r, *data
    tag = "motion_ink" if stroke_on else "fill_ink"
    return toolbar.OPTIONS, tag, toolbar.setting(p, tag)


def targets(s):
    p = s.bae
    onboard = p.motion_target == "STROKE"
    channels = [data[1] for r in model.picked(s) if (data := channel(r, onboard))]
    if not channels:
        channels = [active(s)[2]]
    if any(c.drivers() for c in channels):
        raise ValueError("颜色由控制器驱动，请先解除绑定")
    return channels


def write(ch, rgba, frame=None):
    for i in ch.indices:
        if i < len(rgba):
            ch.set(i, rgba[i])
    if frame is not None:
        for fc in list(ch.fcurves()):
            ch.insert(frame, fc.array_index)
    ch.owner.update_tag()
