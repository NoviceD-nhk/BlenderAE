# SPDX-License-Identifier: GPL-3.0-or-later
"""Real-time layer blending and camera-projected track mattes.

Transparent tint multiplies the existing framebuffer. Adding emission yields
screen (E + B*(1-E)) or additive (E + B). No scene readback or render loop.
"""

import bpy

from . import animation, deform, materials

MODES = [("NORMAL", "正常", ""), ("MULTIPLY", "正片叠底", ""), ("SCREEN", "滤色", ""), ("ADD", "相加", "")]
MATTES = [
    ("NONE", "无", ""),
    ("ALPHA", "透明度遮罩", ""),
    ("ALPHA_INV", "反转透明度", ""),
    ("LUMA", "亮度遮罩", ""),
    ("LUMA_INV", "反转亮度", ""),
]


def opacity_mix(tree):
    return tree.nodes.get("BA.Opacity") or next(
        (n for n in tree.nodes if n.bl_idname == "ShaderNodeMixShader" and not n.get("bae_blend")), None
    )


def sync_transparency(obj):
    # Screen-space dither on a flat film layer is visible at soft edges and
    # changes with the sample count. Use EEVEE alpha blending for these cards.
    mat = obj.active_material
    if not mat or not mat.get("bae") or not mat.node_tree:
        return
    tree = mat.node_tree
    shadow = bool(tree.nodes.get("BA.ShadowBlend"))
    filtered = not mat.get("lit") and any(
        n.node_tree.get("bae_filter") and not n.mute for n in materials.effects(obj)
    )
    simulation = bool(tree.nodes.get("BA.Simulation"))
    if (
        simulation
        or shadow
        or filtered
        or tree.nodes.get("BA.TextFade")
        or mat.get("bae_blend", "NORMAL") != "NORMAL"
    ):
        if "bae_old_render" not in mat:
            mat["bae_old_render"] = mat.surface_render_method
            mat["bae_old_overlap"] = mat.use_transparency_overlap
        mat.surface_render_method = "BLENDED"
        mat.use_transparency_overlap = shadow or any(
            m.type == "NODES" and m.node_group and m.node_group.get("bae_glyph_blur") for m in obj.modifiers
        )
    elif "bae_old_render" in mat:
        mat.surface_render_method = mat["bae_old_render"]
        mat.use_transparency_overlap = mat["bae_old_overlap"]
        del mat["bae_old_render"]
        del mat["bae_old_overlap"]


def set_blend(obj, mode):
    tree = materials.tree_for(obj)
    if not tree:
        raise ValueError("该原生材质需要在节点编辑器中自行调整")
    mix = opacity_mix(tree)
    base = tree.nodes.get("BA.Surface")
    mat = obj.active_material
    if not mix or not base or not base.inputs[0].links:
        raise ValueError("材质主链已改变，保留现有设置")
    for item in list(tree.nodes):
        if item.get("bae_blend"):
            tree.nodes.remove(item)
    mat["bae_blend"] = mode
    sync_transparency(obj)
    link = tree.links.new
    source = base.outputs[0]
    if mode == "NORMAL":
        link(source, mix.inputs[2])
        return

    def create(kind, x, y):
        n = materials.node(tree, kind, x, y)
        n["bae_blend"] = True
        return n

    if mat.get("lit"):
        lit = create("ShaderNodeShaderToRGB", 270, -600)
        link(source, lit.inputs[0])
        color = lit.outputs[0]
    else:
        color = base.inputs[0].links[0].from_socket
    trans = create("ShaderNodeBsdfTransparent", 740, -810)
    if mode == "MULTIPLY":
        link(color, trans.inputs[0])
        composite = trans.outputs[0]
    else:
        if mode == "SCREEN":
            invert = create("ShaderNodeInvert", 500, -790)
            link(color, invert.inputs["Color"])
            link(invert.outputs[0], trans.inputs[0])
        emit = create("ShaderNodeEmission", 740, -570)
        link(color, emit.inputs[0])
        add = create("ShaderNodeAddShader", 970, -600)
        link(trans.outputs[0], add.inputs[0])
        link(emit.outputs[0], add.inputs[1])
        composite = add.outputs[0]
    camera = create("ShaderNodeLightPath", 720, -960)
    switch = create("ShaderNodeMixShader", 1160, -570)
    link(camera.outputs["Is Camera Ray"], switch.inputs[0])
    link(source, switch.inputs[1])
    link(composite, switch.inputs[2])
    link(switch.outputs[0], mix.inputs[2])
    mix.location = (1380, 70)
    for n in tree.nodes:
        if n.bl_idname == "ShaderNodeOutputMaterial":
            n.location = (1600, 70)


def validate(scene, row, src, mode):
    if mode == "NONE":
        return
    if not scene.camera or scene.camera.data.type != "PERSP":
        raise ValueError("投影遮罩需要透视摄像机")
    if not src or not src.obj or src == row:
        raise ValueError("请选择同一合成内的另一个图层作为遮罩")
    if (
        src.kind not in {"IMAGE", "PSD", "SOLID", "SHAPE"}
        or src.obj.type != "MESH"
        or not materials.tree_for(src.obj)
    ):
        raise ValueError("遮罩来源支持图片、PSD、纯色和基本平面形状")
    if src.kind == "SHAPE" and len(src.obj.data.vertices) not in (4, 96):
        raise ValueError("形状遮罩目前支持矩形和椭圆")
    if deform.pin_modifier(src.obj) or deform.mask_node(src.obj):
        raise ValueError("当前遮罩来源需要未变形的平面")
    if not materials.tree_for(row.obj):
        raise ValueError("目标图层需要使用插件创建的材质")
    seen = {row.name}
    layer = src
    while layer:
        if layer.name in seen:
            raise ValueError("轨道遮罩不能循环引用")
        seen.add(layer.name)
        layer = scene.bae.layers.get(layer.matte_id)


def remove_matte(row):
    tree = materials.tree_for(row.obj)
    node = tree.nodes.get("BA.Matte") if tree else None
    if node:
        if node.inputs[0].links and node.outputs[0].links:
            tree.links.new(node.inputs[0].links[0].from_socket, node.outputs[0].links[0].to_socket)
        group = node.node_tree
        tree.nodes.remove(node)
        if group and not group.users:
            bpy.data.node_groups.remove(group)
    row.matte_id = ""
    row.matte_mode = "NONE"


def bind_transform(socket, target, prefix):
    for i, axis in enumerate("XYZ"):
        driver = socket.driver_add("default_value", i).driver
        var = driver.variables.new()
        var.name = "coord"
        var.type = "TRANSFORMS"
        t = var.targets[0]
        t.id = target
        t.transform_type = prefix + "_" + axis
        t.transform_space = "WORLD_SPACE"
        if prefix == "ROT":
            t.rotation_mode = "XYZ"
        driver.expression = "coord"


def bind_value(socket, target, path, index=None):
    fc = socket.driver_add("default_value") if index is None else socket.driver_add("default_value", index)
    v = fc.driver.variables.new()
    v.name = "val"
    v.type = "SINGLE_PROP"
    v.targets[0].id = target
    v.targets[0].data_path = path
    fc.driver.expression = "val"


def matte_tree(scene, src, mode):
    """Intersect each camera ray with the source plane in source-local space."""
    t = bpy.data.node_groups.new("轨道遮罩 · " + src.title, "ShaderNodeTree")
    deform.new_socket(t, "图层透明度")
    deform.new_socket(t, "透明度", output=True)
    make = materials.node
    link = t.links.new
    incoming = make(t, "NodeGroupInput", -1450, 400)
    g = deform.Graph(t)
    coords = make(t, "ShaderNodeTexCoord", -1520, 0)
    coords.object = src.obj
    # Surface position is already in the matte object's coordinate system.
    position = coords.outputs["Object"]
    origin = make(t, "ShaderNodeMapping", -1260, -280)
    origin.name = "BA.MatteCamera"
    origin.vector_type = "TEXTURE"
    bind_transform(origin.inputs[0], scene.camera, "LOC")
    bind_transform(origin.inputs[1], src.obj, "LOC")
    bind_transform(origin.inputs[2], src.obj, "ROT")
    bind_transform(origin.inputs[3], src.obj, "SCALE")
    cam = origin.outputs[0]
    direction = g.vec("SUBTRACT", cam, position)

    def z(v, y):
        n = make(t, "ShaderNodeSeparateXYZ", -820, y)
        link(v, n.inputs[0])
        return n.outputs["Z"]

    mult = g.op("DIVIDE", z(cam, 0), z(direction, -210))
    hit = g.vec("SUBTRACT", cam, g.vec("SCALE", direction, mult))
    ch = animation.channels(src).get("A")
    if ch:
        hit = g.vec("ADD", hit, (0, 0, 0))
        for i in range(3):
            bind_value(hit.node.inputs[1], src.obj, ch.path + f"[{i}]", i)
    w, h = deform.bounds(src.obj)
    uv = g.vec("MULTIPLY_ADD", hit, (1 / w, 1 / h, 0), (0.5, 0.5, 0))
    source = materials.tree_for(src.obj)
    tex = source.nodes.get("BA.Image")
    if tex:
        img = make(t, "ShaderNodeTexImage", 780, -720)
        img.image = tex.image
        img.extension = "CLIP"
        link(uv, img.inputs[0])
        mask = img.outputs["Alpha"]
        tint = img.outputs["Color"]
    else:
        delta = g.vec("SUBTRACT", uv, (0.5, 0.5, 0))
        if len(src.obj.data.vertices) == 96:
            mask = g.op("LESS_THAN", g.vec("LENGTH", delta), 0.5)
        else:
            sep = make(t, "ShaderNodeSeparateXYZ", 1150, -660)
            link(g.vec("ABSOLUTE", delta), sep.inputs[0])
            mask = g.op("LESS_THAN", g.op("MAXIMUM", sep.outputs[0], sep.outputs[1]), 0.5)
        tint = make(t, "ShaderNodeRGB", 740, -900).outputs[0]
        for i in range(3):
            bind_value(tint, src.obj, f"color[{i}]", i)
    if mode.startswith("LUMA"):
        value = make(t, "ShaderNodeRGBToBW", 1480, -800)
        link(tint, value.inputs[0])
        mask = g.op("MULTIPLY", mask, value.outputs[0])
    strength = make(t, "ShaderNodeValue", 1490, -1050).outputs[0]
    bind_value(strength, src.obj, "color[3]")
    mask = g.op("MULTIPLY", mask, strength)
    active = make(t, "ShaderNodeValue", 1580, -1290).outputs[0]
    active.node.name = "BA.MatteRange"
    active.driver_add("default_value").driver.expression = f"frame >= {src.first} and frame < {src.end}"
    mask = g.op("MULTIPLY", mask, active)
    if mode.endswith("INV"):
        mask = g.op("SUBTRACT", 1, mask)
    # Keep the original model for non-camera rays.
    cam_ray = make(t, "ShaderNodeLightPath", 1730, -1520)
    amount = g.op(
        "SUBTRACT", 1, g.op("MULTIPLY", cam_ray.outputs["Is Camera Ray"], g.op("SUBTRACT", 1, mask))
    )
    alpha = g.op("MULTIPLY", incoming.outputs[0], amount)
    out = make(t, "NodeGroupOutput", alpha.node.location.x + 230, 0)
    link(alpha, out.inputs[0])
    return t


def sync_mattes(scene, changed=None, *, camera=False):
    """Keep the existing node group and any user edits when a matte moves."""
    rows = scene.bae.layers
    for row in rows:
        if not row.matte_id or not row.obj or (changed and row.matte_id != changed.name):
            continue
        source = rows.get(row.matte_id)
        t = materials.tree_for(row.obj)
        matte = t.nodes.get("BA.Matte") if t else None
        group = matte.node_tree if matte else None
        if not source or not group or not group.animation_data:
            continue
        drivers = group.animation_data.drivers
        gate = group.nodes.get("BA.MatteRange")
        if gate:
            fc = drivers.find(gate.outputs[0].path_from_id("default_value"))
            expr = f"frame >= {source.first} and frame < {source.end}"
            if fc and fc.driver.expression != expr:
                fc.driver.expression = expr
                group.update_tag()
        mapping = group.nodes.get("BA.MatteCamera")
        if camera and mapping and scene.camera:
            path = mapping.inputs[0].path_from_id("default_value")
            for i in range(3):
                fc = drivers.find(path, index=i)
                if fc and fc.driver.variables:
                    target = fc.driver.variables[0].targets[0]
                    if target.id != scene.camera:
                        target.id = scene.camera
                        group.update_tag()


def set_matte(scene, row, src, mode):
    from . import engine

    validate(scene, row, src, mode)
    if mode == "NONE":
        remove_matte(row)
        return
    tree = materials.tree_for(row.obj)
    dest = opacity_mix(tree)
    if not dest or not dest.inputs[0].is_linked:
        raise ValueError("材质的透明度输入已被替换")
    group = matte_tree(scene, src, mode)
    remove_matte(row)
    previous = dest.inputs[0].links[0].from_socket
    m = materials.node(tree, "ShaderNodeGroup", 100, 480, "Matte")
    m.node_tree = group
    tree.links.new(previous, m.inputs[0])
    tree.links.new(m.outputs[0], dest.inputs[0])
    row.matte_id = src.name
    row.matte_mode = mode
    src.enabled = False
    engine.refresh(scene)
