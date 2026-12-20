# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-space pin controls and antialiased vector masks. All evaluation is native."""

import bpy

from . import materials
from .animation import Channel

SUPPORTED = {"IMAGE", "MOVIE", "PSD", "SOLID", "SHAPE", "FLAT", "COMP"}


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
        and bool(
            m.node_group.get("bae_pins")
            or m.node_group.get("bae_anchor")
            or m.node_group.get("bae_coord_pass")
            or m.node_group.get("bae_camera_plane")
        )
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
    rest += list(position)
    _rebuild_pins(obj, t, keys, rest)
    added = dict(pin_channels(obj))["pin:" + keys[-1]]
    added.holder.value = position
    added.insert(frame)
    from . import layerfx

    layerfx.adjust_mesh(obj)
    row.expanded = "I"
    return "pin:" + keys[-1]


def _rebuild_pins(obj, t, keys, rest):
    t["bae_pin_ids"] = "|".join(keys)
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


def remove_pins(row, tags):
    """Remove selected sockets without rebuilding the surviving animation paths."""
    obj = row.obj
    mod = pin_modifier(obj)
    if not mod:
        return False
    t = mod.node_group
    channels = dict(pin_channels(obj))
    targets = set(tags).intersection(channels)
    if not targets:
        return False
    keys = t["bae_pin_ids"].split("|")
    rest = list(t["bae_rest"])
    sockets = {
        s.identifier: s for s in t.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "INPUT"
    }
    if len(rest) != len(keys) * 3 or not all(key in sockets for key in keys):
        raise ValueError("图钉节点的输入已修改，无法安全删除")
    for tag in targets:
        ch = channels[tag]
        for fc in ch.drivers():
            obj.driver_remove(ch.path, fc.array_index)
        ch.disable()
    remaining = [(i, k) for i, k in enumerate(keys) if "pin:" + k not in targets]
    if remaining:
        for tag in targets:
            t.interface.remove(sockets[tag[4:]])
        for number, (i, key) in enumerate(remaining, 1):
            sockets[key].name = f"图钉 {number}"
        _rebuild_pins(
            obj, t, [k for _, k in remaining], [v for i, _ in remaining for v in rest[3 * i : 3 * i + 3]]
        )
    else:
        obj.modifiers.remove(mod)
        if t.users == 0:
            bpy.data.node_groups.remove(t)
        row.expanded = row.expanded.replace("I", "")
    from . import layerfx

    layerfx.adjust_mesh(obj)
    obj.update_tag()
    return True


def mask_node(obj):
    tree = materials.surface_tree(obj)
    return tree.nodes.get("BA.Mask") if tree else None


def mask_channels(obj):
    from .paths import channels

    yield from channels(obj)


def edge_group():
    found = next((g for g in bpy.data.node_groups if g.get("bae_edge") == 2), None)
    if found:
        return found
    t = bpy.data.node_groups.new("BA · 蒙版边缘", "ShaderNodeTree")
    t["bae_edge"] = 2
    for name in ("像素", "起点", "终点"):
        new_socket(t, name, "NodeSocketVector")
    new_socket(t, "相交", output=True)
    new_socket(t, "距离", output=True)
    new_socket(t, "弧长", output=True)
    new_socket(t, "总长", output=True)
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
    length = g.vec("LENGTH", ab)
    t.links.new(g.op("MULTIPLY", factor, length), out.inputs[2])
    t.links.new(length, out.inputs[3])
    return t


CURVE_STEPS = 48
CURVE_BINS = 8


def bezier_weights(step, steps=CURVE_STEPS):
    """Cubic with relative, symmetric handles at the two corners."""
    u = step / steps
    return u * u * (3 - 2 * u), 3 * u * (1 - u) ** 2, -3 * u * u * (1 - u)


def correct_curve(g, path, step, p, a, delta, ha, hb):
    """Correct the distance and winding only at the nearest chord.

    Writing a cubic as A + Gt + Ht² + It³, a chord point Q at fraction s
    differs from the true point by s(1-s) h² [H + (3t + (1-2s)h)I].
    Projecting this small difference on the curve normal removes polygonal
    edges without replicating an entire ray and distance graph per pixel step.
    """
    crossings, distance, along, total = path
    h = 1 / CURVE_BINS
    v = g.vec

    def scale(x, s):
        return v("SCALE", x, s)

    def plus(a, b):
        return v("ADD", a, b)

    G = scale(ha, 3)
    H = scale(v("SUBTRACT", delta, plus(scale(ha, 2), hb)), 3)
    I = v("SUBTRACT", scale(plus(ha, hb), 3), scale(delta, 2))
    t = g.op("MULTIPLY", step, h)
    s = g.op("FRACT", step)
    u = g.op("SUBTRACT", 1, s)
    c = plus(a, scale(plus(G, scale(plus(H, scale(I, t)), t)), t))
    local = g.op("MULTIPLY", 3, t)
    tangent = plus(G, scale(plus(scale(H, 2), scale(I, local)), t))
    norm = v("NORMALIZE", v("CROSS_PRODUCT", (0, 0, 1), tangent))
    q = g.op("MULTIPLY_ADD", g.op("SUBTRACT", u, s), h, local)
    factor = g.op("MULTIPLY", g.op("MULTIPLY", s, u), h * h)
    error = g.op("MULTIPLY", v("DOT_PRODUCT", norm, plus(H, scale(I, q))), factor)
    offset = v("SUBTRACT", p, c)
    projected = v("DOT_PRODUCT", norm, offset)
    negative = g.op("LESS_THAN", projected, error)
    direction = g.op("MULTIPLY_ADD", -2, negative, 1)
    # The parameter estimated from a chord is slightly displaced along the
    # tangent. Project once, retaining the quadratic curvature term. Limit this
    # refinement to the local chord; an endpoint foot may belong to a corner.
    step_t = g.op("DIVIDE", v("DOT_PRODUCT", tangent, offset), v("DOT_PRODUCT", tangent, tangent))
    dt = g.op("MAXIMUM", g.op("MULTIPLY", -h, s), g.op("MINIMUM", step_t, g.op("MULTIPLY", h, u)))
    second = plus(H, scale(I, g.op("ADD", local, dt)))
    correction = g.op("MULTIPLY", v("DOT_PRODUCT", norm, second), g.op("MULTIPLY", dt, dt))
    coarse = g.op("MULTIPLY_ADD", error, direction, distance)
    change = g.op("SUBTRACT", g.op("MULTIPLY", direction, g.op("SUBTRACT", projected, correction)), coarse)
    amount = g.op(
        "DIVIDE", g.op("MULTIPLY", 2, g.op("ABSOLUTE", error)), g.op("MAXIMUM", distance, 1e-7), clamp=True
    )
    corrected = g.op("MULTIPLY_ADD", amount, change, coarse)
    flip = g.op("LESS_THAN", corrected, 0)
    return g.op("ADD", crossings, flip), g.op("ABSOLUTE", corrected), along, total


def curve_edge_group():
    found = next(
        (g for g in bpy.data.node_groups if g.get("bae_bezier") == CURVE_BINS and g.get("bae_smooth")), None
    )
    if found:
        return found
    tree = bpy.data.node_groups.new("蒙版 · 贝塞尔曲线", "ShaderNodeTree")
    tree["bae_bezier"] = CURVE_BINS
    tree["bae_smooth"] = 1
    tree["bae_arc"] = True
    for name in ("像素", "起点", "终点", "起点手柄", "终点手柄"):
        new_socket(tree, name, "NodeSocketVector")
    new_socket(tree, "相交", output=True)
    new_socket(tree, "距离", output=True)
    new_socket(tree, "弧长", output=True)
    new_socket(tree, "总长", output=True)
    inputs = materials.node(tree, "NodeGroupInput", -1650)
    p, a, b, ha, hb = inputs.outputs[:5]
    g = Graph(tree)
    delta = g.vec("SUBTRACT", b, a)
    start = a
    from .paths import merge

    path = None
    edge = edge_group()
    # Only curved edges pay the subdivision cost. EEVEE computes the path
    # from live sockets, including animated handles and parent transforms.
    step = 0
    for i in range(1, CURVE_BINS + 1):
        end = b
        if i < CURVE_BINS:
            u, v, w = bezier_weights(i, CURVE_BINS)
            end = g.vec("MULTIPLY_ADD", delta, (u,) * 3, a)
            end = g.vec("MULTIPLY_ADD", ha, (v,) * 3, end)
            end = g.vec("MULTIPLY_ADD", hb, (w,) * 3, end)
        e = materials.node(tree, "ShaderNodeGroup", -460, 200 - i * 260)
        e.node_tree = edge
        for inp, sock in zip(e.inputs, (p, start, end)):
            tree.links.new(sock, inp)
        f = g.op("DIVIDE", e.outputs[2], e.outputs[3])
        if path:
            f = g.op("ADD", i - 1, f)
            closer = g.op("LESS_THAN", e.outputs[1], path[1])
            step = g.op("MULTIPLY_ADD", closer, g.op("SUBTRACT", f, step), step)
        else:
            step = f
        path = merge(g, path, e.outputs[:4])
        start = end
    path = correct_curve(g, path, step, p, a, delta, ha, hb)
    out = materials.node(tree, "NodeGroupOutput", path[1].node.location.x + 280, 0)
    for src, inp in zip(path, out.inputs):
        tree.links.new(src, inp)
    return tree


def mask(row, points, tangents=None, closed=True):
    from .paths import append

    return append(row, points, tangents, closed)


def remove(row, tool):
    if tool != "PIN":
        from .paths import remove as remove_mask

        remove_mask(row, tool == "ALL_MASKS")
        return
    remove_pins(row, dict(pin_channels(row.obj)))
