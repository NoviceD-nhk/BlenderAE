# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-space pin controls and antialiased vector masks. All evaluation is native."""

import bpy

from . import materials
from .animation import Channel

SUPPORTED = {"IMAGE", "MOVIE", "PSD", "SOLID", "SHAPE", "FLAT"}


def bounds(obj):
    if obj.type != "MESH" or not obj.data.vertices:
        raise ValueError("请选择图片、视频或平面图层")
    if "bae_size" in obj:
        return obj["bae_size"]
    return [
        max(v.co[i] for v in obj.data.vertices) - min(v.co[i] for v in obj.data.vertices) for i in (0, 1)
    ]


def new_socket(t, name, kind="NodeSocketFloat", output=False):
    return t.interface.new_socket(name=name, in_out="OUTPUT" if output else "INPUT", socket_type=kind)


class Graph:
    def __init__(self, t):
        self.t = t
        self.columns = {}

    def op(self, operation, *values, vector=False, clamp=False):
        t = self.t
        x = (
            max((v.node.location.x for v in values if isinstance(v, bpy.types.NodeSocket)), default=-800)
            + 210
        )
        y = self.columns.get(x, 180)
        self.columns[x] = y - 195
        n = materials.node(t, "ShaderNodeVectorMath" if vector else "ShaderNodeMath", x, y)
        n.operation = operation
        if clamp:
            n.use_clamp = True
        for i, value in enumerate(values):
            dst = n.inputs[3] if i == 1 and operation == "SCALE" else n.inputs[i]
            if isinstance(value, bpy.types.NodeSocket):
                t.links.new(value, dst)
            else:
                dst.default_value = value
        return n.outputs[1 if operation in {"DISTANCE", "DOT_PRODUCT", "LENGTH"} else 0]

    def vec(self, op, *values):
        return self.op(op, *values, vector=True)


def pin_modifier(obj):
    return next(
        (m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get("bae_pins")),
        None,
    )


def internal(m):
    return (
        m.type == "NODES"
        and m.node_group
        and bool(m.node_group.get("bae_pins") or m.node_group.get("bae_anchor"))
    )


def pin_channels(obj):
    mod = pin_modifier(obj)
    if mod:
        ids = mod.node_group.get("bae_pin_ids", "").split("|")
        for i, key in enumerate(ids):
            v = getattr(mod.properties.inputs, key, None)
            if v:
                yield "pin:" + key, Channel(v, "value", f"图钉 {i + 1}", (0, 1), 1, 0.01, "m", indexed=True)


def add_pin(row, position, frame):
    obj = row.obj
    if row.kind not in SUPPORTED or obj.type != "MESH":
        raise ValueError("图钉可用于图像、视频和独立平面")
    mod = pin_modifier(obj)
    if not mod:
        mod = obj.modifiers.new("BA · 图钉变形", "NODES")
        t = bpy.data.node_groups.new(obj.name + " · 图钉", "GeometryNodeTree")
        t["bae_pins"] = True
        new_socket(t, "几何数据", "NodeSocketGeometry")
        new_socket(t, "几何数据", "NodeSocketGeometry", True)
        mod.node_group = t
        from . import bounds as layer_bounds

        obj.modifiers.move(len(obj.modifiers) - 1, 1 if layer_bounds.get_mod(obj) else 0)
    t = mod.node_group
    rest = list(t.get("bae_rest", []))
    position = (position[0], position[1], 0.0)
    if any(
        (x - position[0]) ** 2 + (y - position[1]) ** 2 < 0.00000025 for x, y in zip(rest[0::3], rest[1::3])
    ):
        raise ValueError("这个位置已经有图钉")
    keys = t.get("bae_pin_ids", "").split("|") if rest else []
    pin = new_socket(t, f"图钉 {len(keys) + 1}", "NodeSocketVector")
    pin.subtype = "TRANSLATION"
    pin.default_value = position
    keys.append(pin.identifier)
    t["bae_pin_ids"] = "|".join(keys)
    rest += list(position)
    t["bae_rest"] = rest
    # Keep interface identifiers stable when adding another pin so existing
    # animation paths and all keyed coordinates remain valid.
    t.nodes.clear()
    src = materials.node(t, "NodeGroupInput", -920, 0)
    pos = materials.node(t, "GeometryNodeInputPosition", -920, 380)
    mesh = materials.node(t, "GeometryNodeSubdivideMesh", -620, 440)
    mesh.inputs["Level"].default_value = 5
    link = t.links.new
    link(src.outputs[0], mesh.inputs["Mesh"])
    g = Graph(t)
    width, height = bounds(obj)
    radius = max(0.0001, max(width, height) * 0.84)
    # Smooth inverse-square interpolation. A small rest weight keeps remote
    # pixels from sliding when only one control has been placed.
    total = 1 / (radius * radius)
    numerator = None
    for i, key in enumerate(keys):
        base = tuple(rest[i * 3 : i * 3 + 3])
        socket = next(o for o in src.outputs if o.identifier == key)
        dist = g.vec("DISTANCE", pos.outputs[0], base)
        weight = g.op("DIVIDE", 1, g.op("MAXIMUM", g.op("MULTIPLY", dist, dist), 0.000001))
        total = g.op("ADD", total, weight)
        delta = g.vec("SUBTRACT", socket, base)
        vec = g.vec("SCALE", delta, weight)
        numerator = vec if numerator is None else g.vec("ADD", numerator, vec)
    offset = g.vec("SCALE", numerator, g.op("DIVIDE", 1, total))
    x = offset.node.location.x + 215
    n = materials.node(t, "GeometryNodeSetPosition", x, 440)
    out = materials.node(t, "NodeGroupOutput", x + 255, 440)
    link(mesh.outputs[0], n.inputs[0])
    link(offset, n.inputs["Offset"])
    link(n.outputs[0], out.inputs[0])
    added = dict(pin_channels(obj))["pin:" + keys[-1]]
    added.holder.value = position
    added.insert(frame)
    from . import layerfx

    layerfx.adjust_mesh(obj)
    row.expanded = "I"
    return "pin:" + keys[-1]


def mask_node(obj):
    tree = materials.tree_for(obj)
    return tree.nodes.get("BA.Mask") if tree else None


def mask_channels(obj):
    n = mask_node(obj)
    if n:
        for i in range(int(n.get("points", 0))):
            yield (
                f"mask:{i}",
                Channel(
                    n.inputs[i], "default_value", f"蒙版点 {i + 1}", (0, 1), 1, 0.01, "m", indexed=True
                ),
            )
            handle = n.inputs.get(f"手柄 {i + 1}")
            if handle:
                yield (
                    f"mask:handle:{i}",
                    Channel(handle, "default_value", f"手柄 {i + 1}", (0, 1), 1, 0.01, "m", indexed=True),
                )
        yield (
            "mask:soft",
            Channel(n.inputs["羽化"], "default_value", "蒙版羽化", step=0.005, unit="m", lower=0),
        )
        yield "mask:grow", Channel(n.inputs["扩张"], "default_value", "蒙版扩张", step=0.005, unit="m")
        yield (
            "mask:inv",
            Channel(
                n.inputs["反转"], "default_value", "反转蒙版", step=0.04, lower=0, upper=1, integer=True
            ),
        )


def edge_group():
    found = next((g for g in bpy.data.node_groups if g.get("bae_edge") == 1), None)
    if found:
        return found
    t = bpy.data.node_groups.new("BA · 蒙版边缘", "ShaderNodeTree")
    t["bae_edge"] = 1
    for name in ("像素", "起点", "终点"):
        new_socket(t, name, "NodeSocketVector")
    new_socket(t, "相交", output=True)
    new_socket(t, "距离", output=True)
    src = materials.node(t, "NodeGroupInput", -1200)
    out = materials.node(t, "NodeGroupOutput", 1580)
    p, a, b = src.outputs[:3]
    g = Graph(t)

    def xy(socket, y):
        n = materials.node(t, "ShaderNodeSeparateXYZ", -990, y)
        t.links.new(socket, n.inputs[0])
        return n.outputs[0], n.outputs[1]

    px, py = xy(p, 400)
    ax, ay = xy(a, 0)
    bx, by = xy(b, -400)
    # Count ray crossings with a half-open endpoint convention.
    above_a = g.op("GREATER_THAN", ay, py)
    above_b = g.op("GREATER_THAN", by, py)
    cross = g.op("ABSOLUTE", g.op("SUBTRACT", above_b, above_a))
    x = g.op(
        "ADD",
        ax,
        g.op(
            "MULTIPLY",
            g.op("DIVIDE", g.op("SUBTRACT", py, ay), g.op("SUBTRACT", by, ay)),
            g.op("SUBTRACT", bx, ax),
        ),
    )
    hit = g.op("MULTIPLY", cross, g.op("LESS_THAN", px, x))
    ab, ap = g.vec("SUBTRACT", b, a), g.vec("SUBTRACT", p, a)
    factor = g.op("DIVIDE", g.vec("DOT_PRODUCT", ab, ap), g.vec("DOT_PRODUCT", ab, ab), clamp=True)
    distance = g.vec("LENGTH", g.vec("SUBTRACT", ap, g.vec("SCALE", ab, factor)))
    t.links.new(hit, out.inputs[0])
    t.links.new(distance, out.inputs[1])
    return t


CURVE_STEPS = 12


def bezier_weights(step):
    """Cubic with relative, symmetric handles at the two corners."""
    u = step / CURVE_STEPS
    return u * u * (3 - 2 * u), 3 * u * (1 - u) ** 2, -3 * u * u * (1 - u)


def curve_edge_group():
    found = next((g for g in bpy.data.node_groups if g.get("bae_bezier") == CURVE_STEPS), None)
    if found:
        return found
    tree = bpy.data.node_groups.new("蒙版 · 贝塞尔曲线", "ShaderNodeTree")
    tree["bae_bezier"] = CURVE_STEPS
    for name in ("像素", "起点", "终点", "起点手柄", "终点手柄"):
        new_socket(tree, name, "NodeSocketVector")
    new_socket(tree, "相交", output=True)
    new_socket(tree, "距离", output=True)
    inputs = materials.node(tree, "NodeGroupInput", -1650)
    p, a, b, ha, hb = inputs.outputs[:5]
    g = Graph(tree)
    delta = g.vec("SUBTRACT", b, a)
    start = a
    total = nearest = None
    edge = edge_group()
    # Only curved edges pay the subdivision cost. EEVEE computes the path
    # from live sockets, including animated handles and parent transforms.
    for i in range(1, CURVE_STEPS + 1):
        end = b
        if i < CURVE_STEPS:
            u, v, w = bezier_weights(i)
            end = g.vec("MULTIPLY_ADD", delta, (u,) * 3, a)
            end = g.vec("MULTIPLY_ADD", ha, (v,) * 3, end)
            end = g.vec("MULTIPLY_ADD", hb, (w,) * 3, end)
        e = materials.node(tree, "ShaderNodeGroup", -460, 200 - i * 260)
        e.node_tree = edge
        for inp, sock in zip(e.inputs, (p, start, end)):
            tree.links.new(sock, inp)
        count, d = e.outputs[:2]
        total = count if total is None else g.op("ADD", total, count)
        nearest = d if nearest is None else g.op("MINIMUM", nearest, d)
        start = end
    out = materials.node(tree, "NodeGroupOutput", nearest.node.location.x + 280, 0)
    tree.links.new(total, out.inputs[0])
    tree.links.new(nearest, out.inputs[1])
    return tree


def mask(row, points, tangents=None):
    obj = row.obj
    if row.kind not in SUPPORTED or obj.type != "MESH" or len(points) < 3:
        raise ValueError("请选择平面画面图层并绘制至少三个点")
    mt = materials.tree_for(obj)
    if not mt:
        raise ValueError("当前材质暂不支持蒙版")
    mix = mt.nodes.get("BA.Opacity")
    if not mix or not mix.inputs[0].is_linked or mask_node(obj):
        raise ValueError("该图层已存在蒙版，或原材质接线已更改")
    if tangents is not None and len(tangents) != len(points):
        raise ValueError("蒙版顶点和手柄数量不匹配")
    t = bpy.data.node_groups.new(obj.name + " · 钢笔蒙版", "ShaderNodeTree")
    for i, point in enumerate(points):
        slot = new_socket(t, f"蒙版点 {i + 1}", "NodeSocketVector")
        slot.default_value = (*point[:2], 0)
    handles = {}
    for i, vector in enumerate(tangents or []):
        if abs(vector[0]) + abs(vector[1]) > 1e-6:
            slot = new_socket(t, f"手柄 {i + 1}", "NodeSocketVector")
            slot.default_value = (*vector[:2], 0)
            handles[i] = slot.name
    for title, val, low, high in [("羽化", 0.006, 0, 1000), ("扩张", 0, -1000, 1000), ("反转", 0, 0, 1)]:
        slot = new_socket(t, title)
        slot.min_value, slot.max_value, slot.default_value = low, high, val
    new_socket(t, "透明度", output=True)
    src = materials.node(t, "NodeGroupInput", -950)
    coord = materials.node(t, "ShaderNodeTexCoord", -1200, 420)
    w, h = bounds(obj)
    g = Graph(t)
    pos = g.vec("MULTIPLY_ADD", coord.outputs["UV"], (w, h, 0.0), (-w * 0.5, -h * 0.5, 0.0))
    total = nearest = None
    for i in range(len(points)):
        j = (i + 1) % len(points)
        e = materials.node(t, "ShaderNodeGroup", -590, 200 - i * 260)
        curved = i in handles or j in handles
        e.node_tree = curve_edge_group() if curved else edge_group()
        if curved:
            for socket, vertex in [(e.inputs[3], i), (e.inputs[4], j)]:
                if vertex in handles:
                    t.links.new(src.outputs[handles[vertex]], socket)
        for inp, sock in zip(e.inputs, [pos, src.outputs[i], src.outputs[j]]):
            t.links.new(sock, inp)
        count, d = e.outputs[0], e.outputs[1]
        total = count if total is None else g.op("ADD", total, count)
        nearest = d if nearest is None else g.op("MINIMUM", nearest, d)
    sign = g.op("SUBTRACT", g.op("MULTIPLY", 2, g.op("MODULO", total, 2)), 1)
    distance = g.op("ADD", g.op("MULTIPLY", nearest, sign), src.outputs["扩张"])
    value = g.op(
        "ADD", 0.5, g.op("DIVIDE", distance, g.op("MAXIMUM", 0.00001, src.outputs["羽化"])), clamp=True
    )
    result = g.op("ABSOLUTE", g.op("SUBTRACT", value, src.outputs["反转"]))
    out = materials.node(t, "NodeGroupOutput", result.node.location.x + 260, 0)
    t.links.new(result, out.inputs[0])
    old = mix.inputs[0].links[0].from_socket
    n = materials.node(mt, "ShaderNodeGroup", -250, -480, "Mask")
    n.node_tree = t
    n["points"] = len(points)
    prod = materials.node(mt, "ShaderNodeMath", 40, -380, "MaskBlend")
    prod.operation = "MULTIPLY"
    mt.links.new(old, prod.inputs[0])
    mt.links.new(n.outputs[0], prod.inputs[1])
    mt.links.new(prod.outputs[0], mix.inputs[0])
    if mt.get("bae_alpha_chain") or mt.nodes.get("BA.UV"):
        materials.rewire(obj, materials.effects(obj))
    row.expanded = "V"
    return n


def remove(row, tool):
    obj = row.obj
    for _, ch in pin_channels(obj) if tool == "PIN" else mask_channels(obj):
        ch.disable()
    if tool == "PIN":
        m = pin_modifier(obj)
        if m:
            obj.modifiers.remove(m)
            from . import layerfx

            layerfx.adjust_mesh(obj)
        row.expanded = row.expanded.replace("I", "")
    elif mask_node(obj):
        nt = materials.tree_for(obj)
        n = mask_node(obj)
        prod = nt.nodes.get("BA.MaskBlend")
        if prod and prod.inputs[0].links and prod.outputs[0].links:
            nt.links.new(prod.inputs[0].links[0].from_socket, prod.outputs[0].links[0].to_socket)
            nt.nodes.remove(prod)
            nt.nodes.remove(n)
            materials.rewire(obj, materials.effects(obj))
        row.expanded = row.expanded.replace("V", "")
