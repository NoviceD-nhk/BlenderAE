# SPDX-License-Identifier: GPL-3.0-or-later
"""Real-time layer compositing, material transparency and track mattes from rendered layers."""

import bpy

from . import materials, mixmath

MODES = mixmath.MODES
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
        or mat.get("bae_pass_surface")
        or (
            not mat.get("lit")
            and (tree.nodes.get("BA.Flat") or tree.nodes.get("BA.Image") or tree.nodes.get("BA.Matte"))
        )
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


def restore_surface(obj):
    """Remove shader-only factors made by earlier versions, without replacing custom shaders."""
    mat = obj.active_material
    if not mat or not mat.get("bae_blend"):
        return
    tree = materials.tree_for(obj)
    if not tree:
        return
    mix = opacity_mix(tree)
    base = tree.nodes.get("BA.Lighting") or tree.nodes.get("BA.Surface")
    if mix and base:
        for item in list(tree.nodes):
            if item.get("bae_blend"):
                tree.nodes.remove(item)
        tree.links.new(base.outputs[0], mix.inputs[2])
        del mat["bae_blend"]
        sync_transparency(obj)


def set_blend(obj, mode):
    from . import layer_stack

    if mode not in mixmath.NAMES:
        raise ValueError("未知混合模式")
    scene = bpy.context.scene
    if not scene or not any(r.obj == obj for r in scene.bae.layers):
        scene = next((s for s in obj.users_scene if any(r.obj == obj for r in s.bae.layers)), None)
    if not scene:
        return
    row = next(r for r in scene.bae.layers if r.obj == obj)
    restore_surface(obj)
    before = row.blend
    row.blend = mode
    try:
        layer_stack.sync(scene)
    except Exception:
        row.blend = before
        layer_stack.sync(scene)
        raise


def visual(row):
    return bool(row and row.obj and row.kind not in {"CAMERA", "FIELD", "LIGHT", "NULL", "SOUND", "ADJUST"})


def validate(scene, row, src, mode):
    if mode == "NONE":
        return
    if mode not in {item[0] for item in MATTES}:
        raise ValueError("未知轨道遮罩类型")
    if not visual(row):
        raise ValueError("请先选择要显示的画面图层")
    if not visual(src) or src == row or src.id_data != scene or row.id_data != scene:
        raise ValueError("请选择同一合成中的另一个画面图层作为遮罩")
    seen = {row.name}
    layer = src
    while layer:
        if layer.name in seen:
            raise ValueError("轨道遮罩不能循环引用")
        seen.add(layer.name)
        layer = scene.bae.layers.get(layer.matte_id)


def release_projection(row):
    """Unwire the legacy planar projector without touching the rest of the material."""
    tree = materials.tree_for(row.obj)
    node = tree.nodes.get("BA.Matte") if tree else None
    if node:
        if node.inputs[0].links and node.outputs[0].links:
            tree.links.new(node.inputs[0].links[0].from_socket, node.outputs[0].links[0].to_socket)
        group = node.node_tree
        tree.nodes.remove(node)
        if group and not group.users:
            bpy.data.node_groups.remove(group)
        sync_transparency(row.obj)


def remove_matte(row, *, refresh=True):
    from . import engine

    release_projection(row)
    row.matte_id = ""
    row.matte_mode = "NONE"
    if refresh:
        engine.refresh(row.id_data)


def set_matte(scene, row, src, mode):
    from . import engine

    validate(scene, row, src, mode)
    if mode == "NONE":
        remove_matte(row)
        return
    # The first assignment hides the source. Reusing it and toggling the
    # channel must preserve any subsequent change to its eye switch.
    if not any(r.matte_id == src.name for r in scene.bae.layers):
        src.enabled = False
    release_projection(row)
    row.matte_id = src.name
    row.matte_mode = mode
    engine.refresh(scene)


def sync_mattes(scene):
    sources = {row.matte_id for row in scene.bae.layers if row.matte_id}
    for r in scene.bae.layers:
        if r.is_matte != (r.name in sources):
            r.is_matte = r.name in sources
        if r.matte_id:
            release_projection(r)
