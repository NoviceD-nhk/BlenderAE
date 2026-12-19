# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared geometry and source-layer sampling for the simulation effects."""

from math import pi

import bpy

from . import animation, materials, references
from .deform import new_socket
from .layerfx import pixel_size
from .text_motion import Glyph
from .timing import rate

KIND = "bae_geometry_simulation"
MAPS = "bae_sim_maps"
UV = "bae_sim_uv"
GAIN = "bae_sim_shade"
INK = "bae_sim_color"
COVER = "bae_sim_ink"
FADE = "bae_sim_fade"
BACK = "bae_sim_card"
ROOT_ALPHA = "bae_sim_root_alpha"
TEXTURE = "bae_sim_texture"
PARTICLES = {"MERCURY", "PARTICLE_SYSTEM", "PARTICLE_WORLD"}
TIME = "图层时间（秒）"
RAD = pi / 180


def active(obj):
    return [
        mod for mod in obj.modifiers if mod.type == "NODES" and mod.node_group and mod.node_group.get(KIND)
    ]


def sync_material(obj):
    """Preserve the regular effect chain, source UV, mattes and layer opacity."""
    for mod in active(obj):
        n = mod.node_group.nodes.get("BA.SimMaterial")
        if n and n.inputs["Material"].default_value != obj.active_material:
            n.inputs["Material"].default_value = obj.active_material
    materials.rewire(obj, materials.effects(obj))


def create_surface():
    from .shaderfx import Shader

    tree = bpy.data.node_groups.new("模拟着色", "ShaderNodeTree")
    tree[KIND] = True
    g = Shader(tree, "EXTRACT")

    def attr(name, label):
        n = g.make("Attribute")
        n.attribute_name = name
        n.label = label
        return n

    amount = attr(COVER, "单独着色").outputs["Fac"]
    tint = attr(INK, "表面颜色").outputs["Color"]
    gain = attr(GAIN, "表面明暗").outputs["Fac"]
    fade = attr(FADE, "消隐").outputs["Fac"]
    back = attr(BACK, "卡片背面").outputs["Fac"]
    back = g.mul(back, g.make("NewGeometry").outputs["Backfacing"])
    for label, datatype in (
        ("背面颜色", "NodeSocketColor"),
        ("背面透明度", "NodeSocketFloat"),
        ("显示背面", "NodeSocketFloat"),
    ):
        sock = new_socket(tree, label, datatype)
        if label == "背面透明度":
            sock.default_value = 1
    back = g.mul(g.maximum(back, attr(TEXTURE, "粒子纹理").outputs["Fac"]), g.start.outputs["显示背面"])
    base = g.mix(back, g.color, g.start.outputs["背面颜色"])
    alpha = g.choose(back, g.opacity, g.start.outputs["背面透明度"])
    color = g.mix(amount, base, tint)
    g.opacity = g.mul(
        g.inv(fade),
        g.choose(g.mul(amount, g.inv(attr(ROOT_ALPHA, "根部透明度").outputs["Fac"])), alpha, 1.0),
    )
    g.finish(g.scale(color, g.maximum(0, g.add(1, gain))))
    return tree


def surface(tree, color, alpha, enabled):
    fx = tree.nodes.get("BA.Simulation")
    if not enabled:
        if fx:
            shader = fx.node_tree
            tree.nodes.remove(fx)
            tex = tree.nodes.get("BA.SimBack")
            if tex:
                tree.nodes.remove(tex)
            if not shader.users:
                bpy.data.node_groups.remove(shader)
        return color, alpha
    if not fx:
        shader = next(
            (t for t in bpy.data.node_groups if t.bl_idname == "ShaderNodeTree" and t.get(KIND)), None
        )
        fx = materials.node(tree, "ShaderNodeGroup", -640, -830, "Simulation")
        fx.node_tree = shader or create_surface()
        fx.label = "模拟着色"
    tree.links.new(color, fx.inputs[0])
    tree.links.new(alpha, fx.inputs[1])
    return fx.outputs[0], fx.outputs[1]


def names(t):
    labels = t.get(MAPS, "")
    return labels.split("|") if labels else []


def selector(i):
    return f"bae_sim_source_{i}"


class LayerChoice(animation.Channel):
    def values(self):
        uid = self.holder.get(self.attr, references.LOCAL)
        return [self.targets.index(uid) + 1 if uid in self.targets else 1]

    def set(self, i, shown):
        j = round(shown) - 1
        if not 0 <= j < len(self.targets):
            raise ValueError("找不到所选的图层")
        self.holder[self.attr] = self.targets[j]
        refresh(self.scene, self.row)


def sources(m):
    t = m.node_group
    scene = references.scene_of(m.id_data)
    if not scene or not t.get(MAPS):
        return
    row = scene.bae.layers.get(m.id_data.get("bae_id", ""))
    rows = [r for r in references.candidates(scene, m.id_data) if r.kind != "FLAT"]
    for i, label in enumerate(names(t)):
        if label == "-" or label.startswith("#"):
            continue
        optional = t.get("bae_sim_optional_" + str(i))
        choices = ("本图层", *(r.title for r in rows))
        targets = (references.LOCAL, *(r.name for r in rows))
        if label == "文字图层":
            letters = [r for r in scene.bae.layers if r.obj and r.obj.type == "FONT"]
            choices = tuple(r.title for r in letters)
            targets = tuple(r.name for r in letters)
        if optional:
            choices = ("无", *choices)
            targets = (references.NONE, *targets)
        ch = LayerChoice(t, selector(i), label, custom=True, integer=True, choices=choices, keyable=False)
        ch.targets, ch.scene, ch.row = targets, scene, row
        yield f"mod:{m.name}:source{i}", ch


def back_source(tree, src, image, index):
    fx = tree.nodes.get("BA.Simulation")
    if not fx:
        return
    switch = fx.inputs["显示背面"]
    show = bool(src)
    if switch.default_value != float(show):
        switch.default_value = float(show)
    tex = tree.nodes.get("BA.SimBack")
    if not image:
        if tex:
            tree.nodes.remove(tex)
        if src:
            color = fx.inputs["背面颜色"]
            if tuple(color.default_value) != tuple(src.obj.color):
                color.default_value = src.obj.color
        return
    if not tex:
        tex = materials.node(tree, "ShaderNodeTexImage", -1010, -815, "SimBack")
        tex.label = "引用图层"
        tree.links.new(tex.outputs["Color"], fx.inputs["背面颜色"])
        tree.links.new(tex.outputs["Alpha"], fx.inputs["背面透明度"])
    if tex.image != image:
        tex.image = image
    if image.source == "MOVIE":
        tex.image_user.use_auto_refresh = True
        tex.image_user.frame_duration = 1
        if tex.image_user.frame_offset != index:
            tex.image_user.frame_offset = index


def refresh(scene, row):
    if not row or not row.obj:
        return
    obj = row.obj
    state = active(obj)
    if not state:
        if "bae_sim" in obj:
            del obj["bae_sim"]
        return
    for m in state:
        t = m.node_group
        if t.get("bae_layerfx") == "SHATTER":
            from . import shatter

            shatter.update(scene, row, m)
        elif t.get("bae_layerfx") in PARTICLES:
            from . import particles

            particles.update(scene, row, m)
        elif t.get("bae_layerfx") in {"FOAM", "PLAYGROUND"}:
            from . import dynamics

            dynamics.update(scene, row, m)
        for i, name in enumerate(names(t)):
            uid = t.get(selector(int(name[1:]) if name.startswith("#") else i), references.LOCAL)
            src = row if uid == references.LOCAL else scene.bae.layers.get(uid)
            if src and not src.obj:
                src = None
            mat = materials.tree_for(src.obj) if src else None
            node = mat.nodes.get("BA.Image") if mat else None
            image = node.image if node else None
            index = 0
            if image and image.source == "MOVIE":
                from . import film

                index = film.frame_at(scene, src, scene.frame_current_final)
            if name in {"背面图层", "纹理图层", "气泡纹理图层", "粒子贴图图层"}:
                back_source(materials.tree_for(obj), src, image, index)
                continue
            ref = t.nodes.get(f"BA.Map{i}")
            use = t.nodes.get(f"BA.HasMap{i}")
            solid = t.nodes.get(f"BA.Color{i}")
            if not (ref and use and solid):
                continue
            if ref.inputs["Image"].default_value != image:
                ref.inputs["Image"].default_value = image
            if ref.inputs["Frame"].default_value != index + 1:
                ref.inputs["Frame"].default_value = index + 1
            if use.boolean != bool(image):
                use.boolean = bool(image)
            if not image:
                rgb = tuple(src.obj.color[:3]) if src else (0.5, 0.5, 0.5)
                if tuple(solid.color)[:3] != rgb:
                    solid.color = rgb


def clock(scene, row, m):
    key = m.node_group.get("bae_sim_clock")
    if not key:
        return
    port = getattr(m.properties.inputs, key)
    channel = animation.Channel(port, "value", TIME)
    for f, v in ((row.origin, 0.0), (row.origin + row.stretch * 0.01 * rate(scene), 1.0)):
        channel.set(0, v)
        channel.insert(f)
    curve = channel.fcurves()[0]
    curve.extrapolation = "LINEAR"
    curve.update()
    channel.set(0, curve.evaluate(scene.frame_current_final))


class Field(Glyph):
    def __init__(self, name, kind, obj):
        super().__init__(name, kind)
        self.t[KIND] = True
        self.kind = kind
        self.obj = obj
        self.w, self.h = obj["bae_size"]
        self.px = pixel_size(obj)
        self.size = (max(1, round(self.w / self.px)), max(1, round(self.h / self.px)))
        self.pos = self.geo("InputPosition").outputs[0]
        self.index = self.geo("InputIndex").outputs[0]

    def time(self):
        if not self.t.get("bae_sim_clock"):
            sock = new_socket(self.t, TIME)
            sock.hide_in_modifier = True
            self.t["bae_sim_clock"] = sock.identifier
        return self.start.outputs[TIME]

    def percentage(self, label, value=100, lo=0, hi=100):
        return self.mul(0.01, self.control(label, value, lo, hi, "%"))

    def control(self, label, value, lo, hi, unit="", section=""):
        port = self.parameter(label, value, lo, hi)
        self.describe(label, unit, section)
        return port

    def fixed(self, socket):
        self.t["bae_fixed_" + socket.identifier] = True
        return socket

    def describe(self, label, unit="", section=""):
        sock = self.start.outputs[label]
        if unit:
            self.t["bae_unit_" + sock.identifier] = unit
        if section:
            self.t["bae_section_" + sock.identifier] = section

    def int(self, label, value, lo, hi):
        from .timefx import integer

        return integer(self, label, value, lo, hi)

    def op2(self, kind, values, **attrs):
        n = self.geo(kind, **attrs)
        for k, v in values.items():
            self.wire(v, n.inputs[k])
        return n.outputs[0]

    def pick(self, index, values, dtype="FLOAT"):
        """One-based pop-up to a geometry field without cascaded branches."""
        n = self.geo("IndexSwitch", data_type=dtype)
        while len(n.index_switch_items) < len(values):
            n.index_switch_items.new()
        for i, value in enumerate(values, 1):
            self.wire(value, n.inputs[i])
        self.wire(self.minus(index, 1), n.inputs[0])
        return n.outputs[0]

    def store(self, data, name, v, dtype="FLOAT", domain="POINT"):
        return self.op2(
            "StoreNamedAttribute",
            {"Name": name, "Geometry": data, "Value": v},
            data_type=dtype,
            domain=domain,
        )

    def attr(self, name, dtype="FLOAT"):
        n = self.geo("InputNamedAttribute", data_type=dtype)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def uv_at(self, position):
        return self.vec("MULTIPLY_ADD", position, (1 / self.w, 1 / self.h, 0), (0.5, 0.5, 0))

    def uvmap(self, data, v=None):
        return self.store(
            data, "UVMap", self.attr(UV, "FLOAT_VECTOR") if v is None else v, "FLOAT2", "CORNER"
        )

    def map_slot(self, label, optional=True):
        keys = names(self.t)
        index = len(keys)
        self.t[MAPS] = "|".join([*keys, label])
        if optional:
            self.t[f"bae_sim_optional_{index}"] = True
        self.t[selector(index)] = references.NONE if optional else references.LOCAL
        return index

    def sample(self, label, uv, optional=False):
        title = names(self.t)[label] if isinstance(label, int) else label
        if isinstance(label, int):
            label = "#" + str(label)
        index = self.map_slot(label, optional)
        if label == "背面图层":
            return None
        node = self.geo("ImageTexture")
        node.name = f"BA.Map{index}"
        node.label = "原始图像" if title == "-" else title
        node.extension = "EXTEND"
        self.wire(uv, node.inputs["Vector"])
        active = materials.node(self.t, "FunctionNodeInputBool", 0)
        active.name = f"BA.HasMap{index}"
        flat = materials.node(self.t, "FunctionNodeInputColor", 0)
        flat.name = f"BA.Color{index}"
        return (
            self.switch("RGBA", active.outputs[0], flat.outputs[0], node.outputs["Color"]),
            self.switch("FLOAT", active.outputs[0], 1.0, node.outputs["Alpha"]),
        )

    def join(self, *geometries):
        n = self.geo("JoinGeometry")
        for geo in geometries:
            self.wire(geo, n.inputs[0])
        return n.outputs[0]

    def tube(self, curves, radius, sides=4):
        circle = self.op2("CurvePrimitiveCircle", {"Resolution": sides, "Radius": radius}, mode="RADIUS")
        return self.op2("CurveToMesh", {"Curve": curves, "Profile Curve": circle, "Fill Caps": True})

    def euler(self, x=0, y=0, z=0):
        n = materials.node(self.t, "FunctionNodeEulerToRotation", 0)
        self.wire(self.combine(x, y, z), n.inputs[0])
        return n.outputs[0]

    def spin(self, vector, angles):
        n = self.make("VectorRotate")
        n.rotation_type = "EULER_XYZ"
        self.wire(vector, n.inputs["Vector"])
        self.wire(angles, n.inputs["Rotation"])
        return n.outputs[0]

    def grid(self, nx, ny):
        return self.op2(
            "MeshGrid",
            {
                "Size X": self.w,
                "Size Y": self.h,
                "Vertices X": self.add(nx, 1),
                "Vertices Y": self.add(ny, 1),
            },
        )

    def cells(self, spacing, maximum=56000):
        spacing = self.maximum(
            self.px * max(1, (self.size[0] * self.size[1] / maximum) ** 0.5), self.mul(spacing, self.px)
        )
        nx = self.maximum(1, self.op("ROUND", self.div(self.w, spacing)))
        ny = self.maximum(1, self.op("ROUND", self.div(self.h, spacing)))
        return self.grid(nx, ny), spacing

    def finish_mesh(self, geo):
        mat = self.geo("SetMaterial")
        self.wire(geo, mat.inputs["Geometry"])
        mat.inputs["Material"].default_value = self.obj.active_material
        mat.name = "BA.SimMaterial"
        return mat.outputs[0]


def decorate(t, s, ch):
    unit = t.get("bae_unit_" + s.identifier)
    if unit:
        ch.unit = unit
        ch.step = {"°": 0.5, "px": 0.5, "%": 0.5, "m": 0.01, "s": 0.01}.get(unit, ch.step)
    ch.section = t.get("bae_section_" + s.identifier, ch.section)
    if t.get("bae_layerfx") == "PLAYGROUND" and s.name == "边界":
        from . import deform, paths

        n = deform.mask_node(ch.owner)
        ch.choices = ("无", *(paths.title(i) for i in paths.indices(n) if paths.is_closed(n, i)))
    if t.get("bae_fixed_" + s.identifier):
        ch.keyable = False


def add(obj, kind):
    from . import catalog

    scene = references.scene_of(obj)
    row = scene.bae.layers.get(obj.get("bae_id", "")) if scene else None
    if (
        not row
        or row.locked
        or obj.type != "MESH"
        or not obj.get("bae_size")
        or not materials.tree_for(obj)
    ):
        raise ValueError("请选择未锁定的纯色、图像、视频或平面形状图层")
    code = next(k for k, v in catalog.SIMULATION.items() if v == kind)
    g = Field(catalog.RECORDS[code].label, kind, obj)
    mod = None
    try:
        if kind == "SHATTER":
            from .shatter import build
        elif kind == "HAIR":
            from .hair import build
        elif kind in PARTICLES:
            from .particles import build
        elif kind == "PLAYGROUND":
            from .playground import build
        elif kind == "FOAM":
            from .foam import build
        else:
            from .fragments import build
        geo = build(g)
        mod = g.put(obj, g.finish_mesh(geo))
        obj.modifiers.move(obj.modifiers.find(mod.name), 0)
        obj["bae_sim"] = True
        sync_material(obj)
        clock(scene, row, mod)
        refresh(scene, row)
        return mod
    except Exception:
        if mod:
            materials.change(obj, "m:" + mod.name, "delete")
        elif not g.t.users:
            from . import warp

            helper = warp.data_object(g.t)
            bpy.data.node_groups.remove(g.t)
            warp.release(helper)
        raise
