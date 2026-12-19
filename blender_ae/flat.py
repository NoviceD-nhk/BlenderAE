# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile supported artwork precomps into a real-time material, evaluated by EEVEE.

For parallel unlit cards the camera projection is an inverse mapping of texture
coordinates. This gives a single deformable surface without rendering an image
sequence or installing a frame handler. Unsupported geometry stays fully 3D.
"""

import bpy

from . import animation, deform, materials
from .deform import Graph, new_socket


def eligible(rows):
    rows = list(rows)
    if not any(r.kind != "SOUND" for r in rows):
        return False
    for r in rows:
        if r.kind == "SOUND":
            continue
        o = r.obj
        if (
            not o
            or r.kind not in {"PSD", "IMAGE", "SOLID", "SHAPE"}
            or o.type != "MESH"
            or len(o.data.vertices) != 4
            or o.parent
            or o.constraints
            or not materials.tree_for(o)
            or any(
                not m.type == "NODES" or not m.node_group or not m.node_group.get("bae_anchor")
                for m in o.modifiers
            )
            or abs(o.rotation_euler.x) + abs(o.rotation_euler.y) + abs(o.location.z) > 0.00001
        ):
            return False
        for f in animation.curves(o):
            if (
                (f.data_path == "rotation_euler" and f.array_index < 2)
                or (f.data_path == "location" and f.array_index == 2)
            ) and any(abs(k.co.y) > 0.00001 for k in f.keyframe_points):
                return False
        if (
            r.matte_id
            or r.blend != "NORMAL"
            or not r.managed
            or any(materials.edited(n) for n in materials.effects(o))
        ):
            return False
    return True


def copy_curve(src, dst, idx=None):
    """Copy a source curve onto a shader socket, keeping its handles and interpolation."""
    owner = dst.id_data
    path = dst.path_from_id("default_value")
    if not src.keyframe_points:
        return
    owner.keyframe_insert(
        data_path=path, frame=src.keyframe_points[0].co.x, index=-1 if idx is None else idx
    )
    fc = animation.bag(owner).fcurves.find(path, index=0 if idx is None else idx)
    fc.extrapolation = src.extrapolation
    pts = fc.keyframe_points
    pts.clear()
    pts.add(len(src.keyframe_points))
    for a, b in zip(src.keyframe_points, pts):
        b.co = a.co
        b.interpolation = a.interpolation
        b.handle_left_type = a.handle_left_type
        b.handle_right_type = a.handle_right_type
        b.handle_left = a.handle_left
        b.handle_right = a.handle_right
    fc.update()


def transfer(channel, sock, vector=True):
    for fc in channel.fcurves():
        copy_curve(fc, sock, fc.array_index if vector else None)


def map_group(t, source, uv, color, x, y, alpha=None):
    """Adapt a layer-local preset to the UVs of this card."""
    n = materials.node(t, "ShaderNodeGroup", x, y)
    nt = source.node_tree
    coord_nodes = [k for k in nt.nodes if k.bl_idname == "ShaderNodeTexCoord" and k.outputs["UV"].is_linked]
    if coord_nodes:
        nt = nt.copy()
        nt["bae_internal"] = True
        new_socket(nt, "原始坐标", "NodeSocketVector")
        inp = next(n for n in nt.nodes if n.bl_idname == "NodeGroupInput")
        for coord in list(nt.nodes):
            if coord.bl_idname != "ShaderNodeTexCoord":
                continue
            for link in list(coord.outputs["UV"].links):
                nt.links.new(inp.outputs["原始坐标"], link.to_socket)
    n.node_tree = nt
    for i, s in enumerate(source.inputs):
        if hasattr(s, "default_value") and not s.is_linked:
            n.inputs[i].default_value = s.default_value
            if s.type in {"VALUE", "VECTOR", "RGBA"}:
                transfer(
                    animation.Channel(
                        s,
                        "default_value",
                        "",
                        indices=tuple(range(len(s.default_value))) if s.type != "VALUE" else (0,),
                    ),
                    n.inputs[i],
                    s.type != "VALUE",
                )
    if coord_nodes:
        t.links.new(uv, n.inputs["原始坐标"])
    if nt.get("bae_signal") and nt.nodes.get("BA.SampleFrame"):
        # Carry the analysis clock along the same time map as the card.
        if nt == source.node_tree:
            nt = nt.copy()
            nt["bae_internal"] = True
            n.node_tree = nt
        new_socket(nt, "音频位置")
        entry = next(k for k in nt.nodes if k.bl_idname == "NodeGroupInput")
        for ln in list(nt.nodes["BA.SampleFrame"].outputs[0].links):
            nt.links.new(entry.outputs["音频位置"], ln.to_socket)
        src = source.node_tree.nodes["BA.SampleFrame"].outputs[0]
        transfer(animation.Channel(src, "default_value", ""), n.inputs["音频位置"], False)
    if nt.get("bae_uv") and n.inputs.get("效果坐标"):
        t.links.new(uv, n.inputs["效果坐标"])
    if color is not None:
        t.links.new(color, n.inputs[0])
    if alpha is not None:
        if source.node_tree.get("bae_alpha"):
            t.links.new(alpha, n.inputs[1])
            alpha = n.outputs[1]
        return n.outputs[0], alpha
    return n.outputs[0]


def card(t, g, r, canvas, i, all_rows):
    obj = r.obj
    ch = animation.channels(r)
    y = -i * 420
    link = t.links.new
    m = materials.node(t, "ShaderNodeMapping", -660, y)
    m.vector_type = "TEXTURE"
    link(canvas, m.inputs[0])
    for key, value, sock in [("P", obj.location, 1), ("R", obj.rotation_euler, 2), ("S", obj.scale, 3)]:
        m.inputs[sock].default_value = value
        if key in ch:
            transfer(ch[key], m.inputs[sock])
    pos = m.outputs[0]
    if "A" in ch:
        pos = g.vec("ADD", pos, tuple(ch["A"].values()))
        transfer(ch["A"], pos.node.inputs[1])
    w, h = deform.bounds(obj)
    uv = g.vec("MULTIPLY_ADD", pos, (1 / w, 1 / h, 0.0), (0.5, 0.5, 0.0))
    original = materials.tree_for(obj)
    stack = materials.effects(obj)
    coords = {}
    source_uv = uv
    for j, n in enumerate(reversed(stack)):
        if n.mute:
            continue
        if n.node_tree.get("bae_mapping"):
            source_uv = map_group(t, n, source_uv, source_uv, -560 + j * 220, y + 220)
        else:
            coords[n["bae_fx"]] = source_uv
    image = original.nodes.get("BA.Image")
    scalar = materials.node(t, "ShaderNodeValue", -130, y - 270)
    amount = scalar.outputs[0]
    amount.default_value = obj.color[3]
    transfer(ch["T"], amount, False)
    if image:
        texture = materials.node(t, "ShaderNodeTexImage", -80, y)
        texture.image = image.image
        texture.extension = "CLIP"
        link(source_uv, texture.inputs["Vector"])
        color = texture.outputs["Color"]
        alpha = g.op("MULTIPLY", texture.outputs["Alpha"], amount)
    else:
        solid = materials.node(t, "ShaderNodeRGB", -120, y)
        solid.outputs[0].default_value = (*obj.color[:3], 1)
        color = solid.outputs[0]
        for fc in animation.Channel(obj, "color", "", (0, 1, 2)).fcurves():
            copy_curve(fc, color, fc.array_index)
        sep = materials.node(t, "ShaderNodeSeparateXYZ", 110, y)
        link(uv, sep.inputs[0])
        alpha = amount
        for axis in sep.outputs[:2]:
            valid = g.op("LESS_THAN", g.op("ABSOLUTE", g.op("SUBTRACT", axis, 0.5)), 0.500001)
            alpha = g.op("MULTIPLY", alpha, valid)
    if not r.enabled or (any(item.solo for item in all_rows) and not r.solo):
        alpha = g.op("MULTIPLY", alpha, 0)
    elif r.first > 0 or r.end < r.id_data.frame_end + 1:
        v = materials.node(t, "ShaderNodeValue", -100, y - 365).outputs[0]
        for frame, value in [(r.first - 1, 0), (r.first, 1), (r.end, 0)]:
            v.default_value = value
            v.keyframe_insert("default_value", frame=frame)
        for k in animation.bag(t).fcurves.find(v.path_from_id("default_value")).keyframe_points:
            k.interpolation = "CONSTANT"
        alpha = g.op("MULTIPLY", alpha, v)
    for j, n in enumerate(stack):
        if not n.mute and not n.node_tree.get("bae_mapping"):
            color, alpha = map_group(t, n, coords[n["bae_fx"]], color, 420 + j * 230, y, alpha)
    mask = deform.mask_node(obj)
    if mask:
        alpha = g.op("MULTIPLY", alpha, map_group(t, mask, uv, None, 410, y - 210))
    return color, alpha


def compile_tree(scene, row):
    from . import compositions, engine

    source = row.source
    t = bpy.data.node_groups.new(source.name + " · 独立画面", "ShaderNodeTree")
    t["bae_flat"] = True
    new_socket(t, "颜色", "NodeSocketColor", True)
    new_socket(t, "透明度", output=True)
    g = Graph(t)
    tex = materials.node(t, "ShaderNodeTexCoord", -1210, 0)
    w = source.bae.width
    h = w * engine.aspect(source)
    pos = g.vec("MULTIPLY_ADD", tex.outputs["UV"], (w, h, 0.0), (-w / 2, -h / 2, 0.0))
    base = alpha = None
    items = list(reversed(list(source.bae.layers)))
    for i, child in enumerate(items):
        if child.kind == "SOUND":
            continue
        color, a = card(t, g, child, pos, i, items)
        if not base:
            base, alpha = color, a
            continue
        alpha = g.op("ADD", a, g.op("MULTIPLY", alpha, g.op("SUBTRACT", 1, a)))
        factor = g.op("DIVIDE", a, g.op("MAXIMUM", alpha, 0.0000001))
        n = materials.node(t, "ShaderNodeMixRGB", 1350 + i * 245, -i * 90)
        t.links.new(factor, n.inputs[0])
        t.links.new(base, n.inputs[1])
        t.links.new(color, n.inputs[2])
        base = n.outputs[0]
    output = materials.node(t, "NodeGroupOutput", 1850 + len(items) * 245, 0)
    t.links.new(base, output.inputs[0])
    t.links.new(alpha, output.inputs[1])
    compositions.native_time_curve(t, [(scene, row)])
    return t


def rebuild(scene, row):
    from . import compositions

    old_tree = materials.tree_for(row.obj)
    if not old_tree or not row.source:
        raise ValueError("该预合成无法合成为独立画面")
    source = compile_tree(scene, row)
    compositions.flat_audio(scene, row)
    n = old_tree.nodes.get("BA.Flat")
    if n:
        previous = n.node_tree
        n.node_tree = source
        if old_tree.nodes.get("BA.UV"):
            materials.rewire(row.obj, materials.effects(row.obj))
        if previous and previous.users == 0:
            extras = [
                g.node_tree
                for g in previous.nodes
                if getattr(g, "node_tree", None) and g.node_tree.get("bae_internal")
            ]
            bpy.data.node_groups.remove(previous)
            for nt in extras:
                if not nt.users:
                    bpy.data.node_groups.remove(nt)
        return
    n = materials.node(old_tree, "ShaderNodeGroup", -690, 90, "Flat")
    n.node_tree = source
    n.label = "预合成画面"
    link = old_tree.links.new
    mult = materials.node(old_tree, "ShaderNodeMath", -440, -330, "Multiply")
    mult.operation = "MULTIPLY"
    link(n.outputs[1], mult.inputs[0])
    link(old_tree.nodes["BA.Info"].outputs["Alpha"], mult.inputs[1])
    mix = next(nn for nn in old_tree.nodes if nn.bl_idname == "ShaderNodeMixShader")
    link(mult.outputs[0], mix.inputs[0])
    materials.rewire(row.obj, materials.effects(row.obj))


def retime(scene, row):
    from . import compositions

    tree = materials.tree_for(row.obj)
    n = tree.nodes.get("BA.Flat") if tree else None
    if not n:
        rebuild(scene, row)
        return
    ad = n.node_tree.animation_data
    if ad and ad.nla_tracks:
        compositions.write_time(ad.nla_tracks[0].strips[0], [(scene, row)])
        from . import temporal

        temporal.refresh(row.obj, scene, flat_only=True)


def toggle(scene, row):
    from . import compositions, engine

    if not row.source or not row.obj:
        return
    if row.kind == "FLAT":
        row.kind = "COMP"
        row.expanded = ""
        compositions.rebuild(scene, row)
    else:
        if row.obj.type != "MESH" or not eligible(row.source.bae.layers):
            raise ValueError("含立体模型或复杂变形时，当前版本只支持共享三维空间")
        compositions.remove_proxies(scene, row.name)
        row.kind = "FLAT"
        rebuild(scene, row)
    engine.refresh(scene)
