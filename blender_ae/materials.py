# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, editable shader groups. The public float sockets are the effect controls."""

import hashlib

import bpy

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
    return m


def fingerprint(tree):
    structure = [(n.bl_idname, n.name, getattr(n, "operation", "")) for n in tree.nodes]
    structure.extend(
        (l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier)
        for l in tree.links
    )
    return hashlib.sha1(repr(structure).encode()).hexdigest()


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

    if kind in {"NOISE", "CLOUD", "FINE", "CHECK"}:
        uv = node(t, "ShaderNodeTexCoord", -550, -250)
        item = node(t, "ShaderNodeTexChecker" if kind == "CHECK" else "ShaderNodeTexNoise", -265)
        link(uv.outputs["UV"], item.inputs["Vector"])
        if kind != "CHECK":
            item.noise_dimensions = "4D"
            scale, detail = {"NOISE": (7, 4), "FINE": (85, 2), "CLOUD": (2.1, 7)}[kind]
            parameter("缩放", item.inputs["Scale"], scale, 0.01, 1000)
            parameter("细节", item.inputs["Detail"], detail, 0, 15)
            parameter("粗糙度", item.inputs["Roughness"], 0.6, 0, 1)
            parameter("演化", item.inputs["W"], 0, -10000, 10000)
            parameter("扭曲", item.inputs["Distortion"], 0, 0, 500)
        else:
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
    t["bae_original"] = fingerprint(t)
    for n in t.nodes:
        n.select = False
    return t


def tree_for(obj):
    if obj and obj.get("bae_adjust_tree"):
        from . import adjustment

        return adjustment.tree(obj)
    m = obj.active_material if obj else None
    return m.node_tree if m and m.get("bae") else None


def effects(obj):
    t = tree_for(obj)
    if not t:
        return []
    return sorted(
        (n for n in t.nodes if n.get("bae_fx") and getattr(n, "node_tree", None)),
        key=lambda n: n.get("order", 0),
    )


def rewire(obj, stack):
    if obj.get("bae_adjust_tree"):
        from . import adjustment

        return adjustment.rewire(obj, stack)
    t = tree_for(obj)
    src = t.nodes.get("BA.Flat") or t.nodes.get("BA.Image") or t.nodes.get("BA.Info")
    dest = t.nodes.get("BA.Surface")
    if not src or not dest:
        raise ValueError("材质主链已更改，保留原有接线")
    color = src.outputs[0] if src.name == "BA.Flat" else src.outputs["Color"]
    alpha = None
    if t.get("bae_alpha_chain") or any(n.node_tree.get("bae_alpha") for n in stack):
        # Insert effects before the user's mask and matte, in either order.
        alpha_dest = t.nodes["BA.Opacity"].inputs[0]
        for _ in range(2):
            if not alpha_dest.links:
                break
            upstream = alpha_dest.links[0].from_node
            if upstream.name not in {"BA.MaskBlend", "BA.Matte"}:
                break
            alpha_dest = upstream.inputs[0]
        mult = t.nodes.get("BA.Multiply")
        alpha = mult.outputs[0] if mult else t.nodes["BA.Info"].outputs["Alpha"]
        t["bae_alpha_chain"] = any(n.node_tree.get("bae_alpha") for n in stack)
    src.location.x = -920 - len(stack) * 230
    from . import distortions

    distortions.route(t, src, stack)
    for i, n in enumerate(stack):
        n["order"] = i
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
        t.links.new(alpha, alpha_dest)
    t.links.new(color, dest.inputs[0])
    mode = obj.active_material.get("bae_blend", "NORMAL")
    if mode != "NORMAL":
        from . import blending

        blending.set_blend(obj, mode)


def add(obj, kind):
    if obj and obj.get("bae_adjust_tree"):
        from . import adjustment

        return adjustment.add(obj, kind)
    if not obj or obj.type not in {"MESH", "CURVE", "FONT"}:
        raise ValueError("请先选择画面图层")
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
    built = group(kind)
    n = node(t, "ShaderNodeGroup", -220, 0)
    n.node_tree = built
    n.label = n.node_tree.name.split(".")[0]
    n["bae_fx"] = unique()
    n["kind"] = kind
    n.width = 190
    rewire(obj, stack + [n])
    return n


def edited(n):
    return fingerprint(n.node_tree) != n.node_tree.get("bae_original")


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
        )


def fx_controls(n):
    uid = n["bae_fx"]
    ports = {s.identifier: s for s in n.node_tree.interface.items_tree if s.item_type == "SOCKET"}
    for socket in n.inputs:
        if socket.is_linked or not socket.enabled or socket.hide_value or socket.hide:
            continue
        ch = make_control(
            socket, "default_value", tr(socket.name), socket.type, ports.get(socket.identifier)
        )
        if ch:
            yield f"fx:{uid}:{socket.identifier}", ch
    if not edited(n):
        return
    for inner in n.node_tree.nodes:
        if inner.bl_idname in {"NodeGroupInput", "NodeGroupOutput"}:
            continue
        output = inner.bl_idname in {
            "ShaderNodeRGB",
            "ShaderNodeValue",
            "CompositorNodeRGB",
            "CompositorNodeValue",
        }
        for s in inner.outputs if output else inner.inputs:
            if not s.enabled or (not output and (s.is_linked or s.hide_value or s.hide)):
                continue
            title = inner.label or tr(inner.bl_label)
            name = title if title == tr(s.name) else f"{title} · {tr(s.name)}"
            ch = make_control(s, "default_value", name, s.type)
            if ch:
                yield f"fx:{uid}:{inner.name}:{s.identifier}", ch


def modifiers(obj):
    if obj:
        for m in obj.modifiers:
            if (
                m.type == "NODES"
                and m.node_group
                and (m.node_group.get("bae_anchor") or m.node_group.get("bae_pins"))
            ):
                continue
            if m.type in MODS:
                yield m


def mod_controls(m):
    if m.type == "NODES" and m.node_group:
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
            kind = kinds.get(s.socket_type)
            holder = getattr(m.properties.inputs, s.identifier, None)
            if kind and holder:
                ch = make_control(holder, "value", tr(s.name), kind, s)
                if ch:
                    yield f"mod:{m.name}:{s.identifier}", ch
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


def controls(obj):
    from .physics import rig_controls

    yield from rig_controls(obj)
    for m in modifiers(obj):
        yield from mod_controls(m)
    for n in effects(obj):
        yield from fx_controls(n)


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
        else:
            n.mute = not n.mute
            if n.node_tree.get("bae_alpha") or n.node_tree.get("bae_mapping"):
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
        if is_mod:
            obj.modifiers.remove(n)
            return
        stack.remove(n)
        old_tree = n.node_tree
        tree_for(obj).nodes.remove(n)
        if not old_tree.users:
            bpy.data.node_groups.remove(old_tree)
    else:
        j = i + (1 if action == "down" else -1)
        if not 0 <= j < len(stack):
            return
        if is_mod:
            obj.modifiers.move(obj.modifiers.find(n.name), obj.modifiers.find(stack[j].name))
            return
        stack[i], stack[j] = stack[j], stack[i]
    rewire(obj, stack)
