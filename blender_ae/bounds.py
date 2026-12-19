# SPDX-License-Identifier: GPL-3.0-or-later
"""Let a card's material draw beyond the source rectangle, keeping its UVs fixed."""

import bpy

from . import layerfx, materials
from .deform import new_socket
from .shaderfx import Shader


def rectangular(obj):
    return (
        obj.type == "MESH"
        and "bae_size" in obj
        and len(obj.data.vertices) == 4
        and bool(obj.data.uv_layers.active)
        and not any(layerfx.kind_of(m) == "VECTOR_ART" for m in obj.modifiers)
    )


def make(obj):
    w, h = obj["bae_size"]
    g = layerfx.LayerGraph("BA · 扩展边缘", "PADDING")
    del g.t["bae_layerfx"]
    g.t["bae_padding"] = True
    radius = g.parameter("边界", 0, 0, 1e6)
    pos = g.geo("InputPosition").outputs[0]
    d = g.vec("MULTIPLY", pos, (2 / w, 2 / h, 0))
    expanded = g.set_position(g.geometry, g.scale(d, radius), True)
    # Position is a field. On the expanded geometry it returns the new
    # position, so the original corners still map exactly to UV (0,0)..(1,1).
    uv = g.vec("MULTIPLY_ADD", pos, (1 / w, 1 / h, 0), (0.5, 0.5, 0))
    store = g.geo("StoreNamedAttribute", domain="CORNER", data_type="FLOAT2")
    g.wire(expanded, store.inputs["Geometry"])
    store.inputs["Name"].default_value = obj.data.uv_layers.active.name
    g.wire(uv, store.inputs["Value"])
    mod = g.put(obj, store.outputs[0])
    obj.modifiers.move(obj.modifiers.find(mod.name), 0)
    return mod


def get_mod(obj):
    return next(
        (
            m
            for m in obj.modifiers
            if m.type == "NODES" and m.node_group and m.node_group.get("bae_padding")
        ),
        None,
    )


def control(mod):
    p = next(p for p in mod.node_group.interface.items_tree if p.name == "边界")
    return getattr(mod.properties.inputs, p.identifier)


def install(obj, parts):
    mod = get_mod(obj)
    if not parts:
        if mod:
            control(mod).driver_remove("value")
            tree = mod.node_group
            obj.modifiers.remove(mod)
            if not tree.users:
                bpy.data.node_groups.remove(tree)
        return
    mod = mod or make(obj)
    d = control(mod).driver_add("value").driver
    for var in list(d.variables):
        d.variables.remove(var)
    values = []

    def variable(socket):
        i = len(d.variables)
        v = d.variables.new()
        v.name = "a" + str(i)
        v.type = "SINGLE_PROP"
        v.targets[0].id_type = "MATERIAL"
        v.targets[0].id = obj.active_material
        v.targets[0].data_path = "node_tree." + socket.path_from_id("default_value")
        return v.name

    for socket, factor, *switch in parts:
        var = variable(socket)
        if socket.node.get("kind") in {"UPSCALE", "MARK_SCALE"}:
            # Also scale existing padding (for instance a shadow under the cut-out).
            scale = f"max(1,{var}*.01)"
            base = f"{factor:.10g}"
            term = f"({'+'.join(values) or '0'}+{base})*{scale}-{base}"
            values = [term]
            continue
        term = f"abs({var})*{factor:.10g}"
        if switch:
            term += "*" + variable(switch[0])
        values.append(term)
    d.expression = "+".join(values)


def clipping(tree, uv):
    g = Shader.__new__(Shader)
    from .deform import Graph

    Graph.__init__(g, tree)
    x, y = g.parts(uv)[:2]
    peak = g.maximum(g.abs(g.minus(x, 0.5)), g.abs(g.minus(y, 0.5)))
    return g.op("LESS_THAN", peak, 0.500001)


def limit_group():
    t = bpy.data.node_groups.new("图层原始范围", "ShaderNodeTree")
    t["bae_limit"] = True
    new_socket(t, "透明度")
    new_socket(t, "坐标", "NodeSocketVector")
    new_socket(t, "透明度", output=True)
    left = materials.node(t, "NodeGroupInput", -1200)
    right = materials.node(t, "NodeGroupOutput", 600)
    inside = clipping(t, left.outputs[1])
    from .deform import Graph

    alpha = Graph(t).op("MULTIPLY", inside, left.outputs[0])
    t.links.new(alpha, right.inputs[0])
    return t


def requirements(obj, stack):
    pixel = layerfx.pixel_size(obj)
    padding = []
    if rectangular(obj):
        for i, n in enumerate(stack):
            if n.mute:
                continue
            kind = n.get("kind")
            if kind == "GROW_BOUNDS" and any(not fx.mute for fx in stack[i + 1 :]):
                padding.append((n.inputs["像素"], pixel))
            elif kind == "DISPLACE" and n.inputs.get("扩展输出"):
                toggle = n.inputs["扩展输出"]
                padding.extend(
                    [(n.inputs["最大水平置换"], pixel, toggle), (n.inputs["最大垂直置换"], pixel, toggle)]
                )
            elif kind == "MARK_SCALE":
                padding.append((n.inputs["目标缩放"], max(obj["bae_size"]) * 0.5))
            elif kind == "WIGGLE_SHEAR":
                padding.append((n.inputs["摆动幅度"], max(obj["bae_size"]) * 0.025))
            elif kind == "UPSCALE":
                padding.append((n.inputs["缩放"], max(obj["bae_size"]) * 0.5))
            elif kind == "SHADOW":
                padding.extend([(n.inputs["距离"], pixel), (n.inputs["柔和度"], pixel * 0.7)])
            elif kind == "RADIAL_SHADOW":
                padding.extend(
                    [(n.inputs["投影距离"], max(obj["bae_size"]) / 100), (n.inputs["柔和度"], pixel * 0.7)]
                )
            elif kind == "SHADOW_STACK":
                padding.extend((n.inputs[f"距离 {i}"], pixel) for i in range(1, 4))
            elif kind == "HALO_SHADOW":
                padding.append((n.inputs["柔和度"], pixel * 1.3))
            elif kind == "GLOW":
                padding.append((n.inputs["发光半径"], pixel * 0.7))
    return padding


def sync(obj, stack, alpha):
    t = materials.tree_for(obj)
    limit = t.nodes.get("BA.Bounds")
    padding = requirements(obj, stack)
    install(obj, padding)
    if not padding:
        if limit:
            nt = limit.node_tree
            t.nodes.remove(limit)
            if nt and not nt.users:
                bpy.data.node_groups.remove(nt)
        return alpha
    if not limit:
        limit = materials.node(t, "ShaderNodeGroup", -740, -530, "Bounds")
        limit.node_tree = limit_group()
    uv = t.nodes.get("BA.UV") or materials.node(t, "ShaderNodeTexCoord", -1650, 480, "UV")
    t.links.new(alpha, limit.inputs[0])
    t.links.new(uv.outputs["UV"], limit.inputs[1])
    return limit.outputs[0]
