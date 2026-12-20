# SPDX-License-Identifier: GPL-3.0-or-later
"""Native geometry effects on a single layer. No scene passes or render handlers."""

import bpy

from . import animation, deform, materials
from .deform import Graph, new_socket
from .shaderfx import Shader

CORNERS = {"CORNER_PIN", "POWER_PIN", "BEZIER_WARP", "MESH_WARP", "LIQUIFY"}
NAMES = {
    "CORNER_PIN": "边角定位",
    "POWER_PIN": "CC Power Pin",
    "BEZIER_WARP": "贝塞尔曲线变形",
    "MESH_WARP": "网格变形",
    "LIQUIFY": "液化",
}


class LayerGraph(Shader):
    """The same math nodes work in geometry and material graphs."""

    def __init__(self, name, kind):
        t = bpy.data.node_groups.new(name, "GeometryNodeTree")
        Graph.__init__(self, t)
        t["bae_layerfx"] = kind
        new_socket(t, "几何数据", "NodeSocketGeometry")
        new_socket(t, "几何数据", "NodeSocketGeometry", True)
        self.start = materials.node(t, "NodeGroupInput", -800)
        self.end = materials.node(t, "NodeGroupOutput", 400)
        self.geometry = self.start.outputs[0]

    def geo(self, name, **attrs):
        n = materials.node(self.t, "GeometryNode" + name, 0)
        for key, val in attrs.items():
            setattr(n, key, val)
        return n

    def point(self, name, x, y):
        p = new_socket(self.t, name, "NodeSocketVector")
        p.subtype = "TRANSLATION"
        p.default_value = (x, y, 0.0)
        return self.start.outputs[name]

    def boolean(self, name, value=False):
        new_socket(self.t, name, "NodeSocketBool").default_value = value
        return self.start.outputs[name]

    def switch(self, kind, test, a, b):
        n = self.geo("Switch", input_type=kind)
        self.wire(test, n.inputs["Switch"])
        if a is not None:
            self.wire(a, n.inputs["False"])
        if b is not None:
            self.wire(b, n.inputs["True"])
        return n.outputs[0]

    def set_position(self, geo, point, offset=False):
        n = self.geo("SetPosition")
        self.wire(geo, n.inputs[0])
        self.wire(point, n.inputs["Offset" if offset else "Position"])
        return n.outputs[0]

    def put(self, obj, out):
        self.wire(out, self.end.inputs[0])
        self.align_nodes()
        materials.seal(self.t)
        m = obj.modifiers.new(self.t.name.split(".")[0], "NODES")
        m.node_group = self.t
        return m


def kind_of(m):
    return m.node_group.get("bae_layerfx") if m.type == "NODES" and m.node_group else None


def corners(obj):
    return (m for m in obj.modifiers if kind_of(m) in CORNERS)


def adjust_mesh(obj):
    # A plane needs one tessellation, even with multiple pins or corner effects.
    have_grid = False
    detail_needed = max(
        (
            m.node_group.get("bae_quality", 5)
            for m in obj.modifiers
            if m.show_viewport and m.type == "NODES" and m.node_group and m.node_group.get("bae_puppet")
        ),
        default=0,
    )
    for m in obj.modifiers:
        if m.type != "NODES" or not m.node_group:
            continue
        t = m.node_group
        if t.get("bae_pins"):
            sub = next((n for n in t.nodes if n.bl_idname == "GeometryNodeSubdivideMesh"), None)
            if sub:
                sub.inputs["Level"].default_value = 0 if have_grid else max(5, detail_needed)
            have_grid |= m.show_viewport
        elif kind_of(m) in CORNERS or t.get("bae_puppet"):
            sub = t.nodes.get("BA.Subdivide")
            if sub:
                detail = t.nodes.get("BA.GridDetail")
                if detail:
                    detail.integer = 0 if have_grid else max(detail_needed, t.get("bae_quality", 5))
                else:
                    sub.inputs["Level"].default_value = (
                        0 if have_grid else max(detail_needed, 5 if len(obj.data.vertices) <= 4 else 3)
                    )
            have_grid |= m.show_viewport


def warp(g, w, h, power):
    # A homography maps the entire rectangle, including interior lines. Fall
    # back to bilinear mapping for crossed edges and singular quadrilaterals.
    tl = g.point("左上", -w / 2, h / 2)
    tr = g.point("右上", w / 2, h / 2)
    bl = g.point("左下", -w / 2, -h / 2)
    br = g.point("右下", w / 2, -h / 2)
    pos = g.geo("InputPosition").outputs[0]
    uv = g.vec("MULTIPLY_ADD", pos, (1 / w, 1 / h, 0), (0.5, 0.5, 0))
    uv.node.name = "BA.LayerCoordinates"
    u, v = g.parts(uv)[:2]

    def diff(x, y):
        return g.vec("SUBTRACT", x, y)

    def sum2(x, y):
        return g.vec("ADD", x, y)

    def det(x, y):
        return g.parts(g.vec("CROSS_PRODUCT", x, y))[2]

    def lerp(x, y, t):
        return sum2(x, g.scale(diff(y, x), t))

    a, b, c, d = bl, br, tr, tl
    s, t = diff(b, c), diff(d, c)
    delta = diff(diff(a, b), diff(d, c))
    k = det(s, t)
    p = g.div(det(delta, t), k)
    q = g.div(det(s, delta), k)
    if power:
        perspective = g.parameter("透视", 1)
        top, left, right, bottom = [
            g.mul(g.parameter(name, 0, -200, 200), 0.01) for name in ("上", "左", "右", "下")
        ]
        u = g.minus(g.mul(u, g.add(1, g.add(left, right))), left)
        v = g.minus(g.mul(v, g.add(1, g.add(top, bottom))), bottom)
    valid = g.op("GREATER_THAN", g.abs(k), max(1e-12, w * h * 1e-7))
    valid.node.name = "BA.PinDet"
    for weight in (p, q, g.add(p, q)):
        valid = g.mul(valid, g.op("GREATER_THAN", weight, -0.9999))
    # Preserve exact positions at the four corners even when perspective = 0.
    x = g.mul(u, g.add(1, p))
    y = g.mul(v, g.add(1, q))
    weight = g.inv(g.add(u, v))
    z = g.add(weight, g.add(x, y))
    projective = g.scale(sum2(g.scale(a, weight), sum2(g.scale(b, x), g.scale(d, y))), g.div(1, z))
    linear = lerp(lerp(a, b, u), lerp(d, c, u), v)
    projected = g.switch("VECTOR", valid, linear, projective)
    return lerp(linear, projected, perspective) if power else projected


def add_corner(obj, kind):
    if obj.type != "MESH" or "bae_size" not in obj:
        raise ValueError(NAMES[kind] + "需要图片、视频、纯色、平面形状或独立画面预合成")
    w, h = deform.bounds(obj)
    if min(w, h) <= 1e-8:
        raise ValueError("图层尺寸为零")
    g = LayerGraph(NAMES[kind], kind)
    try:
        sub = g.geo("SubdivideMesh")
        sub.name = "BA.Subdivide"
        g.wire(g.geometry, sub.inputs[0])
        if kind == "LIQUIFY":
            from . import liquify

            dest = liquify.build(g, w, h, sub, pixel_size(obj))
        elif kind in {"BEZIER_WARP", "MESH_WARP"}:
            from . import warp as surface_warp

            dest = surface_warp.surface(g, w, h, sub, kind)
        else:
            dest = warp(g, w, h, kind == "POWER_PIN")
        mod = g.put(obj, g.set_position(sub.outputs[0], dest))
    except Exception:
        if not g.t.users:
            from . import warp as surface_warp

            auxiliary = surface_warp.data_object(g.t)
            bpy.data.node_groups.remove(g.t)
            surface_warp.release(auxiliary)
        raise
    pivot, _ = animation.anchor_info(obj)
    if pivot:
        obj.modifiers.move(obj.modifiers.find(mod.name), obj.modifiers.find(pivot.name))
    adjust_mesh(obj)
    return mod


SHADOWS = {"SHADOW", "RADIAL_SHADOW"}
NAMES.update(SHADOW="投影", RADIAL_SHADOW="径向阴影")


def pixel_size(obj):
    # Work in the source's pixel grid before object transforms.
    mat = materials.tree_for(obj)
    tex = mat.nodes.get("BA.Image") if mat else None
    if tex and tex.image and tex.image.size[0] and "bae_size" in obj:
        return obj["bae_size"][0] / tex.image.size[0]
    scene = next((s for s in obj.users_scene if s.bae.layers.get(obj.get("bae_id", ""))), bpy.context.scene)
    return scene.bae.width / max(1, scene.render.resolution_x)


def write_attribute(g, geo, key, val, dtype="FLOAT"):
    n = g.geo("StoreNamedAttribute", domain="POINT", data_type=dtype)
    g.wire(geo, n.inputs["Geometry"])
    n.inputs["Name"].default_value = key
    g.wire(val, n.inputs["Value"])
    return n.outputs[0]


def silhouette(g, obj, kind):
    # The source and its offset copy share UVs and the entire live mask chain.
    # Realize one geometry branch only. No visible helper layers or scene passes.
    pixel = pixel_size(obj)
    color = g.parameter("阴影颜色", (0, 0, 0))
    alpha = g.mul(g.parameter("不透明度", 50, 0, 100), 0.01)
    source = g.geometry
    if obj.type in {"FONT", "CURVE"}:
        fill = g.geo("FillCurve")
        g.wire(source, fill.inputs[0])
        mesh = g.geo("SeparateComponents")
        g.wire(source, mesh.inputs[0])
        joined = g.geo("JoinGeometry")
        g.wire(mesh.outputs["Mesh"], joined.inputs[0])
        g.wire(fill.outputs[0], joined.inputs[0])
        source = joined.outputs[0]
    # Multiple soft shadows must not recursively replicate the 64-sample
    # geometry of the previous shadows. Keep those in the source branch.
    attr = g.geo("InputNamedAttribute", data_type="FLOAT")
    attr.inputs["Name"].default_value = "bae_shadow"
    parts = g.geo("SeparateGeometry", domain="FACE")
    g.wire(source, parts.inputs[0])
    g.wire(attr.outputs[0], parts.inputs["Selection"])
    shape = parts.outputs["Inverted"]
    if kind == "SHADOW":
        angle = g.mul(g.parameter("方向", 135, -36000, 36000), 0.017453292519943295)
        dist = g.mul(g.parameter("距离", 5, 0, 4000), pixel)
        dist.node.name = "BA.ShadowDistance"
        dx = g.mul(dist, g.sine(angle))
        dy = g.mul(dist, g.op("COSINE", angle))
        cast = g.set_position(shape, g.combine(dx, dy, -0.000009), True)
    else:
        w, h = obj.get("bae_size", (1, 1))
        light = g.point("光源", -w / 4, h / 4)
        dist = g.mul(g.parameter("投影距离", 10, 0, 100), 0.01)
        position = g.geo("InputPosition").outputs[0]
        offset = g.scale(g.vec("SUBTRACT", position, light), dist)
        cast = g.set_position(shape, g.vec("ADD", offset, (0, 0, -0.000009)), True)
    soft = g.parameter("柔和度", 0, 0, 30000 if kind == "SHADOW" else 100)
    only = g.boolean("仅阴影")
    # A single, exact silhouette for sharp shadows. For a soft edge use
    # equal-area Gaussian samples over a disk, rendered back to front.
    smooth = g.op("GREATER_THAN", soft, 0.001)
    samples = g.add(1, g.mul(smooth, 63))
    fade = g.inv(g.pow(g.maximum(0.0001, g.inv(alpha)), g.div(1, samples)))
    opacity = g.switch("FLOAT", smooth, alpha, fade)
    cast = write_attribute(g, cast, "bae_shadow", 1)
    cast = write_attribute(g, cast, "bae_shadow_fade", opacity)
    cast = write_attribute(g, cast, "bae_shadow_rgb", color, "FLOAT_COLOR")
    line = g.geo("MeshLine")
    g.wire(samples, line.inputs["Count"])
    idx = g.geo("InputIndex").outputs[0]
    phi = g.mul(idx, 2.399963229728653)
    frac = g.div(g.add(idx, 0.5), samples)
    base = g.mul(soft, pixel * 0.215)
    base.node.name = "BA.ShadowRadius"
    radius = g.mul(base, g.op("SQRT", g.mul(-1, g.op("LOGARITHM", g.inv(frac), 2.71828183))))
    points = g.set_position(
        line.outputs[0], g.combine(g.mul(radius, g.sine(phi)), g.mul(radius, g.op("COSINE", phi)), 0)
    )
    scatter = g.geo("InstanceOnPoints")
    g.wire(points, scatter.inputs["Points"])
    g.wire(cast, scatter.inputs["Instance"])
    realize = g.geo("RealizeInstances")
    g.wire(scatter.outputs[0], realize.inputs[0])
    geo = g.switch("GEOMETRY", smooth, cast, realize.outputs[0])
    foreground = g.switch("GEOMETRY", only, source, None)
    join = g.geo("JoinGeometry")
    g.wire(foreground, join.inputs[0])
    g.wire(geo, join.inputs[0])
    return join.outputs[0]


def shadow_material(obj):
    from . import blending

    t = materials.tree_for(obj)
    if not t:
        return
    mix = t.nodes.get("BA.Opacity")
    surface = t.nodes.get("BA.Surface")
    if not mix or not surface:
        return
    active = any(kind_of(m) in SHADOWS for m in obj.modifiers)
    blend = t.nodes.get("BA.ShadowBlend")
    tint = t.nodes.get("BA.ShadowTint")
    if not active:
        if blend and tint:
            for n, i in ((blend, 0), (tint, 1)):
                if n.inputs[i].links:
                    for link in list(n.outputs[0].links):
                        t.links.new(n.inputs[i].links[0].from_socket, link.to_socket)
            for n in list(t.nodes):
                if n.get("bae_shadow"):
                    t.nodes.remove(n)
            mat = obj.active_material
            blending.sync_transparency(obj)
            if mat.get("bae_blend", "NORMAL") != "NORMAL":
                blending.set_blend(obj, mat["bae_blend"])
        return

    def item(kind, key, x, y):
        n = materials.node(t, "ShaderNode" + kind, x, y, "Shadow" + key)
        n["bae_shadow"] = True
        return n

    if not blend:

        def attr(key, suffix, y):
            n = item("Attribute", key, -100, y)
            n.attribute_name = "bae_shadow" + suffix
            return n

        flag = attr("Flag", "", -660)
        fade = attr("Weight", "_fade", -930)
        rgb = attr("Color", "_rgb", -1200)
        weight = item("Math", "WeightMix", 130, -790)
        weight.operation = "SUBTRACT"
        t.links.new(flag.outputs["Fac"], weight.inputs[0])
        t.links.new(fade.outputs["Fac"], weight.inputs[1])
        remain = item("Math", "Opacity", 340, -750)
        remain.operation = "SUBTRACT"
        remain.inputs[0].default_value = 1
        t.links.new(weight.outputs[0], remain.inputs[1])
        blend = item("Math", "Blend", 560, -710)
        blend.operation = "MULTIPLY"
        t.links.new(mix.inputs[0].links[0].from_socket, blend.inputs[0])
        t.links.new(remain.outputs[0], blend.inputs[1])
        t.links.new(blend.outputs[0], mix.inputs[0])
        tint = item("MixRGB", "Tint", 180, -360)
        t.links.new(flag.outputs["Fac"], tint.inputs[0])
        t.links.new(rgb.outputs["Color"], tint.inputs[2])
    if surface.inputs[0].links and surface.inputs[0].links[0].from_node != tint:
        t.links.new(surface.inputs[0].links[0].from_socket, tint.inputs[1])
        materials.link_surface_color(t, tint.outputs[0])
    blending.sync_transparency(obj)


def add_shadow(obj, kind):
    tree = materials.tree_for(obj)
    if not tree or not all(
        tree.nodes.get(n) and tree.nodes[n].inputs[0].is_linked for n in ("BA.Opacity", "BA.Surface")
    ):
        raise ValueError("请使用带有透明度输入的图层材质")
    g = LayerGraph(NAMES[kind], kind)
    try:
        mod = g.put(obj, silhouette(g, obj, kind))
        shadow_material(obj)
        return mod
    except Exception:
        for m in list(obj.modifiers):
            if m.type == "NODES" and m.node_group == g.t:
                obj.modifiers.remove(m)
        if not g.t.users:
            bpy.data.node_groups.remove(g.t)
        raise
