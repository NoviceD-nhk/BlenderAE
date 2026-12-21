# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, editable shader groups. The public float sockets are the effect controls."""

import bpy

from . import node_controls
from .animation import Channel
from .language import label as tr
from .model import unique

# id: (category, display name, compact graphical symbol)
LIBRARY = {
    "NOISE": ("生成", "分形杂色", "noise"),
    "FINE": ("生成", "分形杂色 · 细颗粒", "grain"),
    "CLOUD": ("生成", "分形杂色 · 云雾", "cloud"),
    "CHECK": ("生成", "棋盘格", "grid"),
    "BRIGHT": ("颜色校正", "亮度和对比度", "sun"),
    "HUE": ("颜色校正", "色相和饱和度", "hue"),
    "GAMMA": ("颜色校正", "伽马", "curve"),
    "INVERT": ("颜色校正", "反相", "invert"),
    "MONO": ("颜色校正", "黑白", "mono"),
    "CUSTOM": ("自制", "添加自制效果", "plus"),
    "BEVEL": ("修改器", "倒角", "bevel"),
    "SOLIDIFY": ("修改器", "实体化", "box"),
    "ARRAY": ("修改器", "阵列", "array"),
    "SUBSURF": ("修改器", "细分曲面", "ball"),
    "WIREFRAME": ("修改器", "线框", "grid"),
    "NODES": ("修改器", "几何节点", "nodes"),
    "RIGID": ("物理模拟", "主动刚体", "ball"),
    "STATIC": ("物理模拟", "固定碰撞体", "box"),
    "CLOTH": ("物理模拟", "布料", "grid"),
}
MODS = {
    "BEVEL": [("width", "宽度", 0.01, 0, 100), ("segments", "段数", 0.2, 1, 100)],
    "SOLIDIFY": [("thickness", "厚度", 0.01, -100, 100)],
    "ARRAY": [("count", "数量", 0.15, 1, 1000)],
    "SUBSURF": [("levels", "视口细分", 0.1, 0, 6), ("render_levels", "渲染细分", 0.1, 0, 6)],
    "WIREFRAME": [("thickness", "厚度", 0.005, 0, 100)],
    "NODES": [],
    "CLOTH": [],
}


def node(tree, kind, x, y=0, key=""):
    n = tree.nodes.new(kind)
    n.location = (x, y)
    if key:
        n.name = "BA." + key
    return n


def geometry_group(name, anchor=False):
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.interface.new_socket(name="几何数据", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket(name="几何数据", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    src = node(tree, "NodeGroupInput", -460)
    out = node(tree, "NodeGroupOutput", 250)
    if anchor:
        p = tree.interface.new_socket(name="锚点", in_out="INPUT", socket_type="NodeSocketVector")
        p.subtype = "TRANSLATION"
        tree["bae_anchor"] = p.identifier
        neg = node(tree, "ShaderNodeVectorMath", -260, -150)
        neg.operation = "SCALE"
        neg.inputs[3].default_value = -1
        shift = node(tree, "GeometryNodeSetPosition", 0)
        tree.links.new(src.outputs[0], shift.inputs[0])
        tree.links.new(src.outputs[1], neg.inputs[0])
        tree.links.new(neg.outputs[0], shift.inputs["Offset"])
        tree.links.new(shift.outputs[0], out.inputs[0])
    else:
        tree.links.new(src.outputs[0], out.inputs[0])
        seal(tree)
    return tree


def add_anchor(obj):
    tree = next((g for g in bpy.data.node_groups if g.get("bae_anchor") and g.library is None), None)
    if not tree:
        tree = geometry_group("BA · 锚点平移", True)
    m = obj.modifiers.new("BA · 锚点", "NODES")
    m.node_group = tree
    m.show_expanded = False
    return m


def create(obj, image=None, lit=False):
    m = bpy.data.materials.new(obj.name + " · 材质")
    if not m.node_tree:
        m.use_nodes = True
    m["bae"] = True
    m["lit"] = lit
    m.surface_render_method = "DITHERED"
    if not lit:
        m.use_transparent_shadow = False
        obj.visible_shadow = False
    t = m.node_tree
    t.nodes.clear()
    link = t.links.new
    info = node(t, "ShaderNodeObjectInfo", -920, -180, "Info")
    if image:
        src = node(t, "ShaderNodeTexImage", -920, 210, "Image")
        src.image = image
        src.extension = "CLIP"
        mult = node(t, "ShaderNodeMath", -440, -310, "Multiply")
        mult.operation = "MULTIPLY"
        link(info.outputs["Alpha"], mult.inputs[0])
        link(src.outputs["Alpha"], mult.inputs[1])
        alpha = mult.outputs[0]
    else:
        src = info
        alpha = info.outputs["Alpha"]
    out = node(t, "ShaderNodeOutputMaterial", 520, 70)
    trans = node(t, "ShaderNodeBsdfTransparent", 30, 240)
    shader = node(t, "ShaderNodeBsdfPrincipled" if lit else "ShaderNodeEmission", 0, 20, "Surface")
    if lit:
        shader.inputs["Roughness"].default_value = 0.32
    mix = node(t, "ShaderNodeMixShader", 315, 70, "Opacity")
    link(src.outputs["Color"], shader.inputs[0])
    link(alpha, mix.inputs[0])
    link(trans.outputs[0], mix.inputs[1])
    link(shader.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])
    obj.data.materials.append(m)
    if image and not lit:
        from . import blending

        blending.sync_transparency(obj)
    return m


def seal(tree):
    node_controls.seal(tree)


def group(kind):
    if kind not in LIBRARY:
        from . import catalog, shaderfx

        if kind in catalog.SPATIAL.values():
            from . import distortions

            return distortions.build(kind)

        return shaderfx.build(kind)
    name = LIBRARY[kind][1] if kind != "CUSTOM" else "自制效果"
    t = bpy.data.node_groups.new(name, "ShaderNodeTree")
    t.interface.new_socket(name="颜色", in_out="INPUT", socket_type="NodeSocketColor")
    t.interface.new_socket(name="颜色", in_out="OUTPUT", socket_type="NodeSocketColor")
    left = node(t, "NodeGroupInput", -550, 140)
    right = node(t, "NodeGroupOutput", 390, 140)
    link = t.links.new
    ref = left.outputs[0]

    def parameter(label, dest, value, low, high):
        socket = t.interface.new_socket(name=label, in_out="INPUT", socket_type="NodeSocketFloat")
        socket.min_value, socket.max_value, socket.default_value = low, high, value
        link(left.outputs.get(label), dest)

    if kind == "CHECK":
        uv = node(t, "ShaderNodeTexCoord", -550, -250)
        item = node(t, "ShaderNodeTexChecker", -265)
        link(uv.outputs["UV"], item.inputs["Vector"])
        parameter("缩放", item.inputs["Scale"], 12, 0.01, 1000)
        mix = node(t, "ShaderNodeMixRGB", 75, 140)
        link(ref, mix.inputs[1])
        link(item.outputs[0], mix.inputs[2])
        parameter("混合", mix.inputs[0], 1, 0, 1)
        ref = mix.outputs[0]
    elif kind != "CUSTOM":
        ntype, params = {
            "BRIGHT": (
                "ShaderNodeBrightContrast",
                [("亮度", "Brightness", 0.1, -2, 2), ("对比度", "Contrast", 0.1, -1, 2)],
            ),
            "HUE": (
                "ShaderNodeHueSaturation",
                [
                    ("色相", "Hue", 0.58, 0, 1),
                    ("饱和度", "Saturation", 1, 0, 2),
                    ("明度", "Value", 1, 0, 2),
                ],
            ),
            "GAMMA": ("ShaderNodeGamma", [("伽马", "Gamma", 1.4, 0.01, 10)]),
            "INVERT": ("ShaderNodeInvert", [("强度", "Factor", 1, 0, 1)]),
            "MONO": ("ShaderNodeHueSaturation", [("饱和度", "Saturation", 0, 0, 2)]),
        }[kind]
        fx = node(t, ntype, -15, 120)
        link(ref, fx.inputs["Color"])
        for label, socket, value, low, high in params:
            parameter(label, fx.inputs[socket], value, low, high)
        ref = fx.outputs[0]
    link(ref, right.inputs[0])
    seal(t)
    for n in t.nodes:
        n.select = False
    return t


def tree_for(obj):
    if obj and obj.get("bae_adjust_tree"):
        from . import adjustment

        return adjustment.tree(obj)
    return surface_tree(obj)


def surface_tree(obj):
    m = obj.active_material if obj else None
    return m.node_tree if m and m.get("bae") else None


def accepts_lights(row):
    """Only expose the switch on Blender AE's own lit 3D materials."""
    if not row or row.is_2d or row.kind not in {"MESH", "GEOMETRY"} or not row.managed or not row.obj:
        return None
    obj = row.obj
    tree = surface_tree(obj)
    if not tree or not obj.active_material.get("lit") or not tree.is_editable:
        return None
    surface = tree.nodes.get("BA.Surface")
    opacity = tree.nodes.get("BA.Opacity")
    if not surface or surface.type != "BSDF_PRINCIPLED" or not opacity or opacity.type != "MIX_SHADER":
        return None
    return not (tree.nodes.get("BA.Lighting") and obj.get("bae_unlit", False))


def link_surface_color(tree, color):
    tree.links.new(color, tree.nodes["BA.Surface"].inputs[0])
    if tree.nodes.get("BA.Lighting") and (unlit := tree.nodes.get("BA.Unlit")):
        tree.links.new(color, unlit.inputs[0])


def set_accepts_lights(row, enabled):
    current = accepts_lights(row)
    if current is None or enabled == current:
        return
    if row.locked:
        raise ValueError("图层已锁定")
    obj = row.obj
    tree = surface_tree(obj)
    surface = tree.nodes["BA.Surface"]
    target = tree.nodes["BA.Opacity"].inputs[2]
    switch = tree.nodes.get("BA.Lighting")
    if not target.links or target.links[0].from_node != (switch or surface):
        raise ValueError("材质主链已更改，保留原有接线")
    if not switch:
        if not surface.inputs[0].links or tree.nodes.get("BA.Unlit"):
            raise ValueError("材质主链已更改，保留原有接线")
        # A missing object attribute is zero. Shared materials and older scenes stay lit.
        flag = node(tree, "ShaderNodeAttribute", 270, -410, "UnlitFlag")
        flag.attribute_type = "OBJECT"
        flag.attribute_name = "bae_unlit"
        # Keep the original shader for indirect rays so the object never becomes a lamp in Cycles.
        path = node(tree, "ShaderNodeLightPath", 270, -670, "LightPath")
        mask = node(tree, "ShaderNodeMath", 480, -380, "UnlitMask")
        mask.operation = "MULTIPLY"
        unlit = node(tree, "ShaderNodeEmission", 480, -660, "Unlit")
        switch = node(tree, "ShaderNodeMixShader", 680, -230, "Lighting")
        switch.label = "受灯光影响"
        tree.links.new(surface.inputs[0].links[0].from_socket, unlit.inputs[0])
        tree.links.new(flag.outputs["Fac"], mask.inputs[0])
        tree.links.new(path.outputs["Is Camera Ray"], mask.inputs[1])
        tree.links.new(mask.outputs[0], switch.inputs[0])
        tree.links.new(surface.outputs[0], switch.inputs[1])
        tree.links.new(unlit.outputs[0], switch.inputs[2])
        tree.links.new(switch.outputs[0], target)
    obj["bae_unlit"] = float(not enabled)
    obj.update_tag()


def effects(obj):
    t = tree_for(obj)
    if not t:
        return []
    return sorted(
        (n for n in t.nodes if n.get("bae_fx") and getattr(n, "node_tree", None)),
        key=lambda n: n.get("order", 0),
    )


def rewire(obj, stack):
    if any(n.node_tree.get("bae_curves") or n.node_tree.get("bae_lumetri") for n in stack):
        obj["bae_tone_curves"] = True
    elif "bae_tone_curves" in obj:
        del obj["bae_tone_curves"]
    if obj.get("bae_adjust_tree"):
        from . import adjustment

        return adjustment.rewire(obj, stack)
    t = tree_for(obj)
    src = (
        t.nodes.get("BA.Flat")
        or t.nodes.get("BA.FrameMix")
        or t.nodes.get("BA.Image")
        or t.nodes.get("BA.Info")
    )
    dest = t.nodes.get("BA.Surface")
    if not src or not dest:
        raise ValueError("材质主链已更改，保留原有接线")
    visible = src
    if src.name in {"BA.Image", "BA.FrameMix"} and (edge := t.nodes.get("BA.Edges")):
        for key in ("Color", "Alpha"):
            t.links.new(src.outputs[key], edge.inputs[key])
        t.links.new(edge.outputs["Alpha"], t.nodes["BA.Multiply"].inputs[1])
        visible = edge
    color = src.outputs[0] if src.name == "BA.Flat" else visible.outputs["Color"]
    if t.nodes.get("BA.ArtSource"):
        color = t.nodes["BA.ArtSource"].outputs[0]
    alpha = None
    simulation = bool(obj.get("bae_sim"))
    if t.get("bae_alpha_chain") or simulation or any(n.node_tree.get("bae_alpha") for n in stack):
        # Use the mask as a source for neighbourhood samples. Matte and
        # transform opacity belong after the whole layer, including its shadow.
        alpha_dest = t.nodes["BA.Opacity"].inputs[0]
        for _ in range(5):
            if not alpha_dest.links:
                break
            upstream = alpha_dest.links[0].from_node
            if upstream.name == "BA.MaskBlend":
                t.links.new(upstream.inputs[0].links[0].from_socket, alpha_dest)
                continue
            if upstream.name not in {"BA.Matte", "BA.ShadowBlend", "BA.TextFade"}:
                break
            alpha_dest = upstream.inputs[0]
        mult = t.nodes.get("BA.Multiply")
        alpha = mult.outputs[0] if mult else t.nodes["BA.Info"].outputs["Alpha"]
        post = t.nodes.get("BA.LayerOpacity")
        neutral = t.nodes.get("BA.SourceAlpha")
        if simulation or any(n.node_tree.get("bae_alpha") for n in stack):
            if not post:
                post = node(t, "ShaderNodeMath", 32, -270, "LayerOpacity")
                post.operation = "MULTIPLY"
                t.links.new(t.nodes["BA.Info"].outputs["Alpha"], post.inputs[1])
            if src.name == "BA.Flat":
                alpha = src.outputs[1]
            elif src.name in {"BA.Image", "BA.FrameMix"}:
                alpha = visible.outputs["Alpha"]
            else:
                if not neutral:
                    neutral = node(t, "ShaderNodeValue", -930, -450, "SourceAlpha")
                    neutral.outputs[0].default_value = 1
                alpha = neutral.outputs[0]
        else:
            if post:
                t.nodes.remove(post)
                post = None
            if neutral:
                t.nodes.remove(neutral)
        from . import bounds

        alpha = bounds.sync(obj, stack, alpha)
        mask = t.nodes.get("BA.MaskBlend")
        if mask:
            t.links.new(alpha, mask.inputs[0])
            alpha = mask.outputs[0]
        if simulation or t.nodes.get("BA.Simulation"):
            from . import simgeo

            color, alpha = simgeo.surface(t, color, alpha, simulation)
        t["bae_alpha_chain"] = simulation or any(n.node_tree.get("bae_alpha") for n in stack)
    src.location.x = -920 - len(stack) * 230
    from . import distortions

    distortions.route(t, src, stack)
    from . import fx_mix

    master = t.nodes.get("BA.Mask")
    mapped = t.nodes.get(fx_mix.LAYER_MASK) or master
    for i, n in enumerate(stack):
        fx_mix.connect(t, n, master if n.node_tree.get("bae_mapping") else mapped)
        n["order"] = i
        if n.node_tree.get("bae_paths"):
            from . import paths

            paths.bind(t, n, mapped)
        if n.node_tree.get("bae_mapping"):
            continue
        n.location = (-210 - (len(stack) - i - 1) * 230, 40)
        t.links.new(color, n.inputs[0])
        color = n.outputs[0]
        if n.node_tree.get("bae_alpha"):
            t.links.new(alpha, n.inputs[1])
            if not n.mute:
                alpha = n.outputs[1]
    if alpha is not None:
        if post:
            t.links.new(alpha, post.inputs[0])
            alpha = post.outputs[0]
        t.links.new(alpha, alpha_dest)
    from . import sampling, spill

    spill.route(t, stack)
    sampling.route(t, stack)
    for n in stack:
        if n.node_tree.get("bae_temporal"):
            from . import temporal

            temporal.sync(obj, n)
    link_surface_color(t, color)
    if t.nodes.get("BA.ShadowBlend"):
        from . import layerfx

        layerfx.shadow_material(obj)
    mode = obj.active_material.get("bae_blend", "NORMAL")
    from . import blending

    if mode != "NORMAL":
        blending.restore_surface(obj)
    else:
        blending.sync_transparency(obj)


def add(obj, kind, *, defer=False):
    if obj and obj.get("bae_adjust_tree"):
        from . import adjustment

        return adjustment.add(obj, kind)
    if not obj or obj.type not in {"MESH", "CURVE", "FONT"}:
        raise ValueError("请先选择画面图层")
    from . import catalog, layerfx

    if kind in catalog.TRACK.values():
        from . import tracking

        return tracking.add(obj, kind)
    if kind in catalog.SIMULATION.values():
        from . import simgeo

        return simgeo.add(obj, kind)
    if kind in layerfx.CORNERS:
        return layerfx.add_corner(obj, kind)
    if kind in layerfx.SHADOWS:
        from . import bounds

        if not bounds.rectangular(obj):
            return layerfx.add_shadow(obj, kind)
    if kind in {"RIGID", "STATIC", "CLOTH"}:
        from . import physics

        return physics.cloth(obj) if kind == "CLOTH" else physics.rigid(obj, kind)
    if kind in MODS:
        m = obj.modifiers.new(LIBRARY[kind][1], kind)
        if kind == "NODES":
            m.node_group = geometry_group("几何节点 · " + obj.name)
        if kind == "BEVEL":
            m.width, m.segments = 0.08, 3
        return m
    t = tree_for(obj)
    if not t:
        if obj.active_material or len(obj.material_slots):
            raise ValueError("原生材质保留原始接线，请用编辑材质，或添加修改器")
        t = create(obj, lit=True).node_tree
    if not t.nodes.get("BA.Surface") or not (t.nodes.get("BA.Image") or t.nodes.get("BA.Info")):
        raise ValueError("原生材质已改动，请在材质编辑器中添加")
    stack = effects(obj)
    from . import catalog

    if kind in catalog.SPATIAL.values():
        pic = t.nodes.get("BA.Image")
        if pic and pic.inputs[0].is_linked and not t.nodes.get("BA.UV"):
            raise ValueError("贴图已有自定义坐标，请在材质里编辑")
    from . import filters, photofx

    if kind in {"SPECTRUM", "WAVEFORM"}:
        from . import sound_view

        built = sound_view.build(obj, kind)
    elif kind in {"NOISE", "CLOUD", "FINE"}:
        from . import fractal

        built = fractal.build(obj, kind)
    else:
        built = (
            filters.build(obj, kind)
            if kind in filters.KINDS or kind in photofx.KINDS or kind in catalog.FILTER_MODULE
            else group(kind)
        )
    n = node(t, "ShaderNodeGroup", -220, 0)
    n.node_tree = built
    n.label = n.node_tree.name.split(".")[0]
    n["bae_fx"] = unique()
    n["kind"] = kind
    n.width = 190
    if built.get("bae_clock"):
        from . import effect_time

        effect_time.initialize(obj, n)
    if built.get("bae_inputs"):
        from . import references

        references.refresh(references.scene_of(obj), obj, n)
    if built.get("bae_paths"):
        from . import paths

        paths.migrate(obj, t.nodes.get("BA.Mask"))
        if built.get("bae_guide"):
            paths.ensure_guide(obj, t.nodes.get("BA.Mask"))
    if defer:
        n["order"] = len(stack)
    else:
        rewire(obj, stack + [n])
    if built.get("bae_local_data"):
        from . import paintdata, references

        obj["bae_local_data"] = True
        scene = references.scene_of(obj)
        try:
            if scene:
                paintdata.refresh(scene, scene.bae.layers[obj["bae_id"]])
        except Exception:
            change(obj, n["bae_fx"], "delete")
            raise
    if built.get("bae_signal"):
        from . import sound_view

        scene = next(s for s in obj.users_scene if any(r.obj == obj for r in s.bae.layers))
        try:
            sound_view.update(scene, next(r for r in scene.bae.layers if r.obj == obj), n)
        except Exception:
            change(obj, n["bae_fx"], "delete")
            raise
    return n


def edited(n):
    return node_controls.changed(n.node_tree)


def make_control(socket, attr, name, kind, interface=None):
    if not hasattr(socket, attr) or socket.is_property_readonly(attr):
        return None
    if kind in {"RGBA", "VECTOR"}:
        count = len(getattr(socket, attr))
        if 2 <= count <= 4:
            return Channel(
                socket,
                attr,
                name,
                tuple(range(count)),
                indexed=True,
                step=0.005 if kind == "RGBA" else 0.01,
                lower=0 if kind == "RGBA" else -1e6,
                is_color=kind == "RGBA",
            )
    if kind in {"INT", "BOOLEAN", "VALUE"}:
        low, high = getattr(interface, "min_value", -1e5), getattr(interface, "max_value", 1e5)
        if kind == "BOOLEAN":
            low, high = 0, 1
        options = interface.id_data.get("bae_options_" + interface.identifier, "") if interface else ""
        step = 0.005 if high <= 10 else (0.05 if interface else 0.01)
        return Channel(
            socket,
            attr,
            name,
            step=step if kind == "VALUE" else 0.15,
            lower=low,
            upper=high,
            integer=kind != "VALUE",
            boolean=kind == "BOOLEAN",
            choices=tuple(options.split("|")) if options else (),
        )


def fx_controls(n, *, shown=False):
    uid = n["bae_fx"]
    ports = {s.identifier: s for s in n.node_tree.interface.items_tree if s.item_type == "SOCKET"}
    for socket in n.inputs:
        if socket.is_linked or not socket.enabled or socket.hide_value or socket.hide:
            continue
        ch = make_control(
            socket, "default_value", tr(socket.name), socket.type, ports.get(socket.identifier)
        )
        if ch:
            if n.node_tree.get("bae_basic_color"):
                from . import basic_color

                if n.node_tree.get("bae_keyer") and (
                    ch.choices or ch.label in {"锁定两种偏差", "边缘颜色阿尔法"}
                ):
                    ch.keyable = False
                if n.get("kind") in {"HARD_MATTE", "SOFT_MATTE"}:
                    from . import refine

                    if ch.label in refine.SWITCHES:
                        ch.keyable = False
                if n.get("kind") == "SPILL":
                    from . import spill

                    if shown and not spill.shown(n, ch.label):
                        continue
                    if ch.label in {"方法", spill.LINK}:
                        ch.keyable = False
                if not basic_color.decorate(n, socket, ch, shown):
                    continue
            elif n.node_tree.get("bae_signal"):
                from . import sound_view

                sound_view.decorate(ch)
            elif n.node_tree.get("bae_fractal"):
                from . import fractal

                fractal.decorate(ch)
            elif n.node_tree.get("bae_filter") or n.node_tree.get("bae_lumetri"):
                if ch.indexed and not ch.is_color:
                    ch.indices = (0, 1)
                    ch.unit = "m"
                if ch.label in {
                    "不透明度",
                    "投影距离",
                    "与原始图像混合",
                    "发光阈值",
                    "屏幕增益",
                    "屏幕平衡",
                    "剪切黑色",
                    "剪切白色",
                    "匹配容差",
                    "匹配柔和度",
                    "第二个图层不透明度",
                    "强度",
                    "随机闪光概率",
                }:
                    ch.unit, ch.step = "%", 0.5
                elif ch.label in {"闪光持续时间", "闪光间隔时间"}:
                    ch.unit, ch.step = "s", 0.01
                elif (
                    ch.label in {"方向", "描边角度", "旋转", "相位", "演化", "灯光方向"} and not ch.choices
                ):
                    ch.unit, ch.step = "°", 0.5
                elif ch.label in {
                    "距离",
                    "模糊度",
                    "发光半径",
                    "模糊半径",
                    "半径",
                    "柔和度",
                    "模糊长度",
                    "羽化",
                    "宽度",
                    "像素",
                    "边界",
                    "采样半径",
                    "最大水平置换",
                    "最大垂直置换",
                    "最大模糊",
                    "差值前模糊",
                    "半径 X",
                    "半径 Y",
                }:
                    ch.unit, ch.step = "px", 0.5
                props = n.node_tree
                if (unit := props.get("bae_unit_" + socket.identifier)) is not None:
                    ch.unit = unit
                    ch.step = {"px": 0.5, "%": 0.5, "°": 0.5, "m": 0.005}.get(unit, ch.step)
                ch.section = props.get("bae_section_" + socket.identifier, ch.section)
            if n.node_tree.get("bae_grain_view") and shown:
                from . import grain_view

                if not grain_view.shown(n, ch.label):
                    continue
            if n.node_tree.get("bae_temporal"):
                from . import temporal

                temporal.control(n, ch)
                if shown and not temporal.shown(n, ch.label):
                    continue
            if n.node_tree.get("bae_lumetri"):
                if (
                    shown
                    and ch.label in {"辅助阴影色彩", "辅助高光色彩", "辅助阴影亮度", "辅助高光亮度"}
                    and "校正色轮" in n.inputs
                    and n.inputs["校正色轮"].default_value == 1
                ):
                    continue
                if ch.label in {
                    "最小饱和度",
                    "最大饱和度",
                    "饱和度柔和度",
                    "最小明度",
                    "最大明度",
                    "明度柔和度",
                    "曲线强度",
                }:
                    ch.step = 0.005
            if n.node_tree.get("bae_lumetri") and socket.name in {"通道", "校正色轮", "选区视图"}:
                ch.keyable = False
            yield f"fx:{uid}:{socket.identifier}", ch
            if n.node_tree.get("bae_lumetri") and socket.name in {"通道", "启用色相饱和度曲线"}:
                from . import curve_motion

                for tag, point in curve_motion.controls(n, shown):
                    if (socket.name == "通道") == (point.index < 5):
                        yield tag, point
    if n.node_tree.get("bae_curves"):
        from . import curve_motion

        yield from curve_motion.controls(n, shown)
    yield from node_controls.extra(n.node_tree, f"fx:{uid}")
    from . import fx_mix

    if control := fx_mix.channel(n):
        yield control


def modifiers(obj):
    if obj:
        for m in obj.modifiers:
            if (
                m.type == "NODES"
                and m.node_group
                and (
                    m.node_group.get("bae_anchor")
                    or m.node_group.get("bae_pins")
                    or m.node_group.get("bae_padding")
                    or m.node_group.get("bae_coord_pass")
                    or m.node_group.get("bae_camera_plane")
                    or m.node_group.get("bae_text_source")
                    or m.node_group.get("bae_text_finish")
                )
            ):
                continue
            if m.type in MODS:
                yield m


def mod_controls(m):
    if m.type == "NODES" and m.node_group:
        if m.node_group.get("bae_geometry_simulation"):
            from . import simgeo

            yield from simgeo.sources(m)
        kinds = {
            "NodeSocketFloat": "VALUE",
            "NodeSocketInt": "INT",
            "NodeSocketBool": "BOOLEAN",
            "NodeSocketColor": "RGBA",
            "NodeSocketVector": "VECTOR",
        }
        for s in m.node_group.interface.items_tree:
            if s.item_type != "SOCKET" or s.in_out != "INPUT" or s.hide_in_modifier:
                continue
            if (
                m.node_group.get("bae_layerfx") == "TRIM_PATHS" or m.node_group.get("bae_time_motion")
            ) and s.name in {"距入点", "距出点"}:
                continue
            if m.node_group.get("bae_lettering") and s.name == "文字图层时间":
                continue
            kind = kinds.get(s.socket_type)
            holder = getattr(m.properties.inputs, s.identifier, None)
            if kind and holder:
                ch = make_control(holder, "value", tr(s.name), kind, s)
                if ch:
                    if m.node_group.get("bae_layerfx") and kind == "VECTOR":
                        ch.indices = (0, 1)
                        ch.unit = "m"
                    if m.node_group.get("bae_puppet"):
                        from . import puppet

                        puppet.decorate(m.node_group, s, ch)
                    if m.node_group.get("bae_lettering"):
                        if s.name in {"不透明度", "起始边距"}:
                            ch.unit, ch.step = "%", 0.5
                        elif s.name in {"文字大小", "半径", "描边宽度"}:
                            ch.unit, ch.step = "m", 0.005
                        elif s.name == "时间单位":
                            ch.unit, ch.step = "帧/秒", 0.01
                        elif s.name == "数值":
                            ch.step = 0.1
                    if m.node_group.get("bae_layerfx") == "TRIM_PATHS":
                        if s.name in {"入场时长", "离场时长"}:
                            ch.unit, ch.step = "s", 0.01
                        elif s.name == "描边宽度":
                            ch.unit, ch.step = "m", 0.002
                    if m.node_group.get("bae_time_motion"):
                        from . import time_motion

                        time_motion.units(ch)
                    if m.node_group.get("bae_layerfx") == "LIQUIFY":
                        if s.name in {"画笔压力", "扭曲百分比", "湍流抖动"}:
                            ch.unit, ch.step = "%", 0.5
                        if s.name == "画笔大小":
                            ch.unit, ch.step = "px", 1.0
                        if s.name in {
                            "画笔大小",
                            "画笔压力",
                            "工具",
                            "湍流抖动",
                            "冻结区域蒙版",
                            "查看网格",
                        }:
                            ch.keyable = False
                    if m.node_group.get("bae_layerfx") == "VECTOR_ART":
                        if s.name in {"进度", "大小"} or s.name.startswith("数据 "):
                            ch.unit, ch.step = "%", 0.5
                        elif s.name == "旋转":
                            ch.unit, ch.step = "°", 0.5
                        elif s.name == "时间（秒）":
                            ch.unit, ch.step = "s", 1
                    if m.node_group.get("bae_layerfx") == "TEXT_MOTION":
                        if s.name in {"水平模糊量", "垂直模糊量"}:
                            ch.unit, ch.step = "px", 0.5
                        elif s.name in {
                            "路径宽度",
                            "路径高度",
                            "字距比例",
                            "路径影响",
                            "干扰范围",
                            "干扰不透明度",
                            "问号大小",
                            "最小宽度",
                            "最大高度",
                            "不透明度",
                        }:
                            ch.unit, ch.step = "%", 0.5
                        elif s.name in {
                            "飘落距离",
                            "起始边距",
                            "字符间距",
                            "后缀间距",
                            "跳跃高度",
                            "插入高度",
                            "垂直幅度",
                            "水平幅度",
                            "颠簸高度",
                            "锚点 X",
                            "锚点 Y",
                            "抬升高度",
                            "基线高度",
                        }:
                            ch.unit, ch.step = "m", 0.01
                        elif s.name in {"图形比例", "图形不透明度"}:
                            ch.unit, ch.step = "%", 0.5
                        elif s.name in {"描边宽度", "阴影 X", "阴影 Y"}:
                            ch.unit, ch.step = "m", 0.002
                        elif s.name in {"进度", "放大幅度", "暗部不透明度"} or "缩放" in s.name:
                            ch.unit, ch.step = "%", 0.5
                        elif "旋转" in s.name:
                            ch.unit, ch.step = "°", 0.5
                        elif "偏移" in s.name or s.name == "半径":
                            ch.unit, ch.step = "m", 0.01
                    if m.node_group.get("bae_layerfx") in {"SHADOW", "RADIAL_SHADOW"}:
                        ch.unit = {
                            "不透明度": "%",
                            "方向": "°",
                            "距离": "px",
                            "柔和度": "px",
                            "投影距离": "%",
                        }.get(s.name, ch.unit)
                        if kind == "VALUE":
                            ch.step = 0.5
                    if m.node_group.get("bae_geometry_simulation"):
                        simgeo.decorate(m.node_group, s, ch)
                    if m.node_group.get("bae_tracking"):
                        from . import tracking

                        tracking.decorate(m.node_group, s, ch)
                    yield f"mod:{m.name}:{s.identifier}", ch
                    if (
                        m.node_group.get("bae_layerfx") == "STABILIZE"
                        and s.name == "目标"
                        and ch.values()[0] >= 4
                    ):
                        from . import stabilize_motion

                        yield f"mod:{m.name}:target", stabilize_motion.target_control(m)
        if m.node_group.get("bae_grid"):
            from . import warp

            yield from warp.controls(m)
        yield from node_controls.extra(m.node_group, f"mod:{m.name}")
    if m.type == "CLOTH":
        yield (
            f"mod:{m.name}:mass",
            Channel(m.settings, "mass", "顶点质量", step=0.01, unit="kg", lower=0.001),
        )
        yield (
            f"mod:{m.name}:air",
            Channel(m.settings, "air_damping", "空气阻力", step=0.01, lower=0, upper=10),
        )
        yield (
            f"mod:{m.name}:time",
            Channel(m.settings, "time_scale", "模拟速度", step=0.01, lower=0, upper=10),
        )
    for attr, name, step, low, high in MODS[m.type]:
        yield (
            f"mod:{m.name}:{attr}",
            Channel(
                m, attr, name, step=step, lower=low, upper=high, integer=isinstance(getattr(m, attr), int)
            ),
        )


def controls(obj, *, shown=False):
    from .physics import rig_controls

    if obj and obj.get("bae_controllers"):
        from . import expressions

        yield from expressions.controls(obj)
    if obj and obj.get("bae_audio_stack"):
        from . import audiofx

        yield from audiofx.controls(obj)
    yield from rig_controls(obj)
    for m in modifiers(obj):
        yield from mod_controls(m)
    for n in effects(obj):
        if n.node_tree.get("bae_inputs"):
            from . import references

            yield from references.controls(obj, n)
        if n.node_tree.get("bae_paths"):
            from . import paths

            yield from paths.controls(obj, n)
        yield from fx_controls(n, shown=shown)


def clone_graph(source):
    """Copy a single effect, keeping repeated uses of its own kernels in sync."""
    from . import animation

    tree = source.copy()
    tree.use_fake_user = False
    animation.isolate(tree)
    kernels = {}

    def localize(parent):
        for inner in parent.nodes:
            src_group = getattr(inner, "node_tree", None)
            if src_group and src_group.get("bae_iteration"):
                if src_group not in kernels:
                    child = kernels[src_group] = src_group.copy()
                    animation.isolate(child)
                    localize(child)
                inner.node_tree = kernels[src_group]

    localize(tree)
    if tree.get("bae_local_data"):
        from . import paintdata

        paintdata.isolate(tree)
    return tree


def release_graph(old_tree):
    """Wait for downstream samplers to release this effect before dropping it."""
    if not old_tree or old_tree.users:
        return
    from . import sampling

    if old_tree.get("bae_local_data") == "WAVES":
        from . import waveworld

        waveworld.discard(old_tree)
    unused = list(sampling.samplers(old_tree, nested=False))
    kernels = {
        n.node_tree
        for n in old_tree.nodes
        if getattr(n, "node_tree", None) and n.node_tree.get("bae_iteration")
    }
    data_image = None
    if old_tree.get("bae_local_data"):
        from . import paintdata

        data_image = paintdata.bank(old_tree)
    bank = old_tree.nodes.get("BA.Measurements") if old_tree.get("bae_signal") else None
    img = bank.image if bank else None
    tables = {n.image for n in old_tree.nodes if n.get("bae_table_tap") and n.image}
    bpy.data.node_groups.remove(old_tree)
    for group in kernels:
        release_graph(group)
    sampling.cleanup(unused)
    if data_image and not data_image.users and data_image.get("bae_local_data"):
        bpy.data.images.remove(data_image)
    for table in tables:
        if not table.users and table.get("bae_table"):
            bpy.data.images.remove(table)
    if img and not img.users and img.get("bae_samples"):
        bpy.data.images.remove(img)


def change(obj, uid, action):
    from .animation import bag, isolate

    if uid == "rig" and obj.rigid_body:
        if action == "delete":
            from .physics import rigid

            rigid(obj, "REMOVE")
        elif action == "toggle":
            obj.rigid_body.enabled = not obj.rigid_body.enabled
        return
    mods = list(modifiers(obj))
    is_mod = uid.startswith("m:")
    stack = mods if is_mod else effects(obj)
    i = next((i for i, n in enumerate(stack) if (n.name == uid[2:] if is_mod else n["bae_fx"] == uid)), -1)
    if i < 0:
        return
    n = stack[i]
    if action == "toggle":
        if is_mod:
            n.show_viewport = n.show_render = not n.show_viewport
            if n.type == "NODES":
                from . import layerfx

                layerfx.adjust_mesh(obj)
                if layerfx.kind_of(n) == "STABILIZE" and not n.show_viewport:
                    from . import stabilize_edges, stabilize_motion

                    stabilize_edges.sync(obj, False)
                    stabilize_motion.pair(obj, False)
        else:
            n.mute = not n.mute
            if (
                n.node_tree.get("bae_alpha")
                or n.node_tree.get("bae_mapping")
                or any(f.node_tree.get("bae_filter") for f in stack)
            ):
                rewire(obj, stack)
        return
    if action == "delete":
        owner, prefix = n.id_data, n.path_from_id() + "."
        isolate(owner)
        b = bag(owner)
        if b:
            for fc in list(b.fcurves):
                if fc.data_path.startswith(prefix):
                    b.fcurves.remove(fc)
        if owner.animation_data:
            for fc in list(owner.animation_data.drivers):
                if fc.data_path.startswith(prefix):
                    owner.animation_data.drivers.remove(fc)
        if is_mod:
            from . import layerfx

            group = n.node_group if n.type == "NODES" else None
            shadow = layerfx.kind_of(n) in layerfx.SHADOWS
            text = layerfx.kind_of(n) == "TEXT_MOTION"
            art = layerfx.kind_of(n) == "VECTOR_ART"
            obj.modifiers.remove(n)
            if group and group.get("bae_layerfx") == "STABILIZE":
                from . import stabilize_edges, stabilize_motion

                stabilize_edges.sync(obj, False)
                stabilize_motion.pair(obj, False)
            if group and group.get("bae_geometry_simulation"):
                from . import references, simgeo

                scene = references.scene_of(obj)
                if scene:
                    simgeo.refresh(scene, scene.bae.layers.get(obj.get("bae_id", "")))
                simgeo.sync_material(obj)
            if shadow:
                layerfx.shadow_material(obj)
            elif art:
                from . import vector_art

                vector_art.sync_material(obj)
            elif text:
                from . import text_motion

                text_motion.cleanup(obj)
            if group and group.get("bae_layerfx") and not group.users:
                from . import warp

                helper = warp.data_object(group)
                bpy.data.node_groups.remove(group)
                warp.release(helper)
            layerfx.adjust_mesh(obj)
            return
        from . import deform, fx_mix

        referenced = bool(fx_mix.refs(n))
        stack.remove(n)
        old_tree = n.node_tree
        if old_tree.get("bae_temporal"):
            from . import temporal

            temporal.clean(obj.active_material, n)
        tree_for(obj).nodes.remove(n)
        if referenced and (mask := deform.mask_node(obj)):
            from . import paths

            paths.rebuild(obj, mask)
        else:
            rewire(obj, stack)
        release_graph(old_tree)
        return
    else:
        j = i + (1 if action == "down" else -1)
        if not 0 <= j < len(stack):
            return
        if is_mod:
            from . import layerfx

            if bool(layerfx.kind_of(n)) != bool(layerfx.kind_of(stack[j])) or (
                layerfx.kind_of(n) in layerfx.SHADOWS
            ) != (layerfx.kind_of(stack[j]) in layerfx.SHADOWS):
                return
            obj.modifiers.move(obj.modifiers.find(n.name), obj.modifiers.find(stack[j].name))
            layerfx.adjust_mesh(obj)
            return
        stack[i], stack[j] = stack[j], stack[i]
    rewire(obj, stack)
