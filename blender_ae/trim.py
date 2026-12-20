# SPDX-License-Identifier: GPL-3.0-or-later
"""Time-dependent Trim Paths on the boundary curves of a shape layer."""

from . import animation, layerfx, materials
from .timing import rate

KIND = "TRIM_PATHS"
IN_CLOCK = "距入点"
OUT_CLOCK = "距出点"
IN = "入场时长"
OUT = "离场时长"


def make(obj, centerline=False):
    g = layerfx.LayerGraph("修剪路径", KIND)

    def geometry(kind, **inputs):
        node = g.geo(kind)
        for key, value in inputs.items():
            if key == "Material":
                node.inputs[key].default_value = value
            else:
                g.wire(value, node.inputs[key])
        return node.outputs[0]

    def progress(clock, duration):
        seconds = g.parameter(clock, 0, -1.0e7, 1.0e7)
        width = g.parameter(duration, 0, 0, 36000)
        u = g.clip(g.div(seconds, g.maximum(0.00001, width)))
        active = g.mul(g.mul(u, u), g.minus(3, g.mul(2, u)))
        return g.choose(g.op("GREATER_THAN", width, 0.00001), 1, active)

    a = progress(IN_CLOCK, IN)
    ra = g.boolean("入场反向")
    b = progress(OUT_CLOCK, OUT)
    rb = g.boolean("离场反向")
    begin = g.maximum(g.mul(ra, g.inv(a)), g.mul(rb, g.inv(b)))
    end = g.minimum(g.choose(ra, a, 1), g.choose(rb, b, 1))
    if centerline:
        piece = geometry("TrimCurve", Curve=g.geometry, Start=begin, End=end)
        return g.put(obj, g.switch("GEOMETRY", g.op("GREATER_THAN", end, begin), None, piece))
    mode = g.option("绘制方式", 1, ("仅描边", "保留填充", "填充和描边"))
    w, h = obj.get("bae_size", (2, 2))
    width = g.parameter("描边宽度", min(w, h) * 0.025, 0.0001, 100)
    real = geometry("RealizeInstances", Geometry=g.geometry)
    count = g.geo("InputMeshEdgeNeighbors").outputs[0]
    edge = geometry("MeshToCurve", Mesh=real, Selection=g.op("LESS_THAN", count, 1.5))
    piece = geometry("TrimCurve", Curve=edge, Start=begin, End=end)
    half = g.mul(0.5, width)
    profile = geometry(
        "CurvePrimitiveLine", Start=g.combine(half, 0, 0), End=g.combine(g.mul(half, -1), 0, 0)
    )
    stroke = geometry("CurveToMesh", **{"Curve": piece, "Profile Curve": profile})
    fill = geometry("FillCurve", Curve=geometry("SetSplineCyclic", Curve=piece, Cyclic=True))
    join = g.geo("JoinGeometry")
    g.wire(g.switch("GEOMETRY", g.test(mode, 1), fill, None), join.inputs[0])
    g.wire(
        g.switch("GEOMETRY", g.test(mode, 2), g.set_position(stroke, (0, 0, 0.00001), True), None),
        join.inputs[0],
    )
    shape = g.switch("GEOMETRY", g.op("GREATER_THAN", end, begin), None, join.outputs[0])
    position = g.geo("InputPosition").outputs[0]
    uv = g.vec("MULTIPLY_ADD", position, (1 / max(w, 1e-6), 1 / max(h, 1e-6), 0), (0.5, 0.5, 0))
    uvnode = g.geo("StoreNamedAttribute", domain="CORNER", data_type="FLOAT2")
    g.wire(shape, uvnode.inputs[0])
    uvnode.inputs["Name"].default_value = "UVMap"
    g.wire(uv, uvnode.inputs["Value"])
    material = geometry("SetMaterial", Geometry=uvnode.outputs[0], Material=obj.active_material)
    material.node.name = "BA.TrimMaterial"
    return g.put(obj, material)


def sync(scene, row, mod):
    key = repr((row.first, row.end, row.stretch, row.origin, rate(scene)))
    if mod.node_group.get("bae_trim_range") == key:
        return
    for s in mod.node_group.interface.items_tree:
        if s.item_type != "SOCKET" or s.name not in {IN_CLOCK, OUT_CLOCK}:
            continue
        channel = animation.Channel(getattr(mod.properties.inputs, s.identifier), "value", s.name)
        channel.disable()
        pivot = row.first if s.name == IN_CLOCK else row.end
        for t in (pivot - 1, pivot + 1):
            channel.set(0, (t - pivot) / rate(scene) * (1 if s.name == IN_CLOCK else -1))
            channel.insert(t)
        curve = channel.fcurves()[0]
        curve.extrapolation = "LINEAR"
        curve.update()
        channel.set(0, curve.evaluate(scene.frame_current_final))
    mod.node_group["bae_trim_range"] = key


def apply(scene, row, code):
    if (
        not row
        or row.locked
        or not row.obj
        or row.kind not in {"SHAPE", "SOLID"}
        or "bae_size" not in row.obj
    ):
        raise ValueError("请选择平面形状图层")
    obj = row.obj
    mod = next((m for m in obj.modifiers if layerfx.kind_of(m) == KIND), None)
    if not mod:
        stroke = next((m for m in obj.modifiers if layerfx.kind_of(m) == "AI_STROKE"), None)
        mod = make(obj, centerline=stroke is not None)
        pivot = stroke or animation.anchor_info(obj)[0]
        if pivot:
            obj.modifiers.move(obj.modifiers.find(mod.name), obj.modifiers.find(pivot.name))
    label = IN if code == "P04.14" else OUT
    channel = next(ch for _, ch in materials.mod_controls(mod) if ch.label == label)
    channel.set(0, 1)
    obj["bae_behavior"] = True
    mod.show_viewport = mod.show_render = True
    sync(scene, row, mod)
    scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    return mod
