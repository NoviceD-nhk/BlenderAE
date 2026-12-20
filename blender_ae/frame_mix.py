# SPDX-License-Identifier: GPL-3.0-or-later
"""AE-style source frame blending, separate from the effect stack.

A linked card, an ordinary movie and each occurrence in a collapsed or flat
composition own distinct image users. Select frames on the original source
clock. EEVEE samples both original textures at their full resolution.
"""

import math

import bpy

from . import bounds, film, materials, motion_map, paintdata
from .deform import Graph, new_socket
from .shaderfx import Shader

NODE = "BA.FrameMix"
TAG = "bae_frame_mix"
LABELS = ("关闭", "帧混合", "像素运动")


def supported(row):
    return row.kind == "MOVIE" or bool(row.obj and row.obj.get("bae_exr_sequence"))


def build(row):
    t = bpy.data.node_groups.new("帧混合 · " + row.title, "ShaderNodeTree")
    t[TAG] = row.name
    new_socket(t, "Vector", "NodeSocketVector")
    new_socket(t, "Color", "NodeSocketColor", True)
    new_socket(t, "Alpha", output=True)
    g = Shader.__new__(Shader)
    Graph.__init__(g, t)
    g.start = materials.node(t, "NodeGroupInput", -850, 100)
    g.end = materials.node(t, "NodeGroupOutput", 550, 100)
    uv = g.start.outputs["Vector"]
    image = paintdata.texture("帧间运动 · " + row.title, 1, 1)
    t["bae_local_data"] = "FRAME_MIX"
    data = paintdata.read(g, image, uv)
    x, y, cut = g.parts(data)
    f = g.make("Value")
    f.name = "BA.Fraction"
    part = f.outputs[0]
    weight = g.choose(g.op("GREATER_THAN", cut, 1.5), part, g.op("ROUND", part))
    vec = g.combine(x, y)
    accum = []
    for name, offset in (("A", g.mul(part, -1)), ("B", g.inv(part))):
        coord = g.vec("ADD", uv, g.scale(vec, offset))
        tex = g.make("TexImage", coord)
        tex.name = "BA." + name
        tex.extension = "EXTEND"
        source = materials.tree_for(row.obj).nodes["BA.Image"].image
        if row.obj.get("bae_exr_sequence"):
            tex.image = source.copy()
            tex.image["bae_mix_picture"] = True
            tex.image["bae_exr_path"] = ""
        else:
            tex.image = source
        user = tex.image_user
        user.use_auto_refresh = True
        user.use_cyclic = True
        user.frame_start = 0
        user.frame_duration = 1
        accum.append((tex.outputs["Color"], tex.outputs["Alpha"]))
    (a, aa), (b, ab) = accum
    wa, wb = g.mul(aa, g.inv(weight)), g.mul(ab, weight)
    opacity = g.add(wa, wb)
    color = g.mix(g.div(wb, g.maximum(1e-7, opacity)), a, b)
    g.wire(color, g.end.inputs["Color"])
    g.wire(g.mul(opacity, bounds.clipping(t, uv)), g.end.inputs["Alpha"])
    g.align_nodes()
    return t


def copy(tree, *, internal=False):
    local = tree.copy()
    paintdata.isolate(local)
    for key in ("BA.A", "BA.B"):
        node = local.nodes[key]
        if node.image and node.image.get("bae_mix_picture"):
            node.image = node.image.copy()
            node.image["bae_exr_path"] = ""
    if internal:
        local["bae_internal"] = True
    return local


def release(tree):
    if not tree.users:
        images = [paintdata.bank(tree)]
        for key in ("BA.A", "BA.B"):
            image = tree.nodes[key].image
            if image and image.get("bae_mix_picture"):
                images.append(image)
        bpy.data.node_groups.remove(tree)
        for image in images:
            if image and not image.users:
                bpy.data.images.remove(image)


def sequence_frames(tree, row, indices, need_motion):
    import json

    import numpy as np

    from . import exr, fill
    from .motion_field import sample

    pattern = json.loads(row.obj[exr.SEQUENCE])
    lumas = []
    for slot, i in zip(("BA.A", "BA.B"), indices):
        image = tree.nodes[slot].image
        path = exr.filename(pattern, i)
        if image.get(exr.PATH) != path or not image.has_data or not image.is_dirty:
            with exr.Book(path) as book:
                color = book.pack(book.beauty)
                if tuple(image.size) != tuple(reversed(book.shape)):
                    raise ValueError("EXR 序列中途改变了画面尺寸")
                paintdata.store(image, color, pack=False)
                image[exr.PATH] = path
        elif need_motion:
            color = fill.source_data(image)
        if need_motion:
            w, h = motion_map.dimensions(image.size, 80)
            value = np.einsum("ijk,k->ij", color[:, :, :3], np.array([0.3, 0.59, 0.11], np.float32))
            if value.shape != (h, w):
                y, x = np.indices((h, w), np.float32)
                value = sample(
                    value, (x + 0.5) * value.shape[1] / w - 0.5, (y + 0.5) * value.shape[0] / h - 0.5
                )
            lumas.append(value.clip(0, 1))
    return lumas


def time(tree, row, t):
    parent = materials.tree_for(row.obj)
    tex = parent.nodes.get("BA.Image") if parent else None
    if not tex or not tex.image:
        return
    mode = row.frame_mix if row.id_data.bae.frame_blending else 0
    from .timing import rate

    sequence = bool(row.obj.get("bae_exr_sequence"))
    length = max(
        1,
        round(row.media_length * row.media_fps / rate(row.id_data))
        if sequence
        else tex.image_user.frame_duration,
    )
    target = film.clock_at(row.id_data, row, t)
    target = max(0, min(length - 1, target))
    i = math.floor(target + 1.0e-5)
    part = max(0, target - i) if mode else 0
    j = min(length - 1, i + 1) if part > 1e-5 else i
    if not sequence:
        for key, index in (("BA.A", i), ("BA.B", j)):
            n = tree.nodes[key]
            if n.image != tex.image:
                n.image = tex.image
                n.image_user.frame_duration = 1
            if n.image_user.frame_offset != index:
                n.image_user.frame_offset = index
    value = tree.nodes["BA.Fraction"].outputs[0]
    if abs(value.default_value - part) > 1e-7:
        value.default_value = part
    bank = paintdata.bank(tree)
    if not bank:
        return
    key = (tex.image.session_uid, i, j, part) if mode == 2 and i != j else "mix"
    same = motion_map.LAST.get(bank.session_uid) == key
    if sequence:
        try:
            lumas = sequence_frames(tree, row, (i, j), not same and key != "mix")
        except (OSError, RuntimeError, ValueError):
            value.default_value = 0
            return
    if same:
        return
    data = motion_map.ZERO
    if key != "mix":
        size = motion_map.dimensions(tex.image.size, 80)
        try:
            a, b = (
                lumas
                if sequence
                else (motion_map.luma(tex.image, index, size, (30, 59, 11)) for index in (i, j))
            )
            data = motion_map.field(a, b, part, {})
        except (OSError, ValueError, RuntimeError):
            # The image users can still be decoded by Blender.
            key = "mix"
    paintdata.store(bank, data, pack=False)
    if len(motion_map.LAST) > 96:
        motion_map.LAST.pop(next(iter(motion_map.LAST)))
    motion_map.LAST[bank.session_uid] = key


def sync(row):
    if not row.obj or not supported(row):
        return
    t = materials.tree_for(row.obj)
    if not t or not t.nodes.get("BA.Image"):
        return
    n = t.nodes.get(NODE)
    if not n and not row.frame_mix:
        return
    old = None
    if row.frame_mix and n:
        n.node_tree[TAG] = row.name
        row.id_data[TAG] = True
        time(n.node_tree, row, row.id_data.frame_current_final)
        return
    if row.frame_mix:
        group = build(row)
        n = materials.node(t, "ShaderNodeGroup", -920, 192, "FrameMix")
        n.node_tree = group
        n.label = "帧混合"
        t.nodes["BA.Image"].location.y = 500
        n.node_tree[TAG] = row.name
        time(n.node_tree, row, row.id_data.frame_current_final)
        src = n
        row.id_data[TAG] = True
    else:
        old = n.node_tree
        t.nodes.remove(n)
        src = t.nodes["BA.Image"]
        src.location.y = 210
    if mult := t.nodes.get("BA.Multiply"):
        t.links.new(src.outputs["Alpha"], mult.inputs[1])
    materials.rewire(row.obj, materials.effects(row.obj))
    if old:
        release(old)


def set_mode(scene, uid):
    from . import model

    row = scene.bae.layers.get(uid)
    if not row or not supported(row) or row.locked:
        return
    mode = (row.frame_mix + 1) % 3
    for child in model.selection(scene, unlocked=True) if row.selected else [row]:
        if supported(child):
            child.frame_mix = mode
            sync(child)
    return LABELS[mode]


def update_material(tree, row, t):
    from . import compositions, flat

    if not tree:
        return
    if (node := tree.nodes.get(NODE)) and supported(row):
        time(node.node_tree, row, t)
    if row.source and (card := tree.nodes.get("BA.Flat")) and card.node_tree.get("bae_has_mix"):
        local = compositions.sample(row.id_data, row, t)
        for group in flat.owned(card.node_tree):
            if (uid := group.get(TAG)) and (src := row.source.bae.layers.get(uid)):
                time(group, src, local)


def refresh(scene):
    from . import compositions, projected

    if not scene.get(TAG):
        return
    now = scene.frame_current_final
    root = scene
    if scene.get("bae_shot"):
        owner = projected.owner(scene)
        if not owner:
            return
        root = owner.id_data
    else:
        for row in scene.bae.layers:
            if row.obj and (row.frame_mix or row.source):
                update_material(materials.tree_for(row.obj), row, now)
    for obj in scene.objects:
        uid = obj.get("bae_proxy")
        if not uid or obj.get("bae_audio_only") or not (route := obj.get("bae_route")):
            continue
        row = root.bae.layers.get(uid)
        t = now
        for name in route.split("/"):
            if not row or not row.source:
                break
            t = compositions.sample(row.id_data, row, t)
            row = row.source.bae.layers.get(name)
        else:
            if row and (row.frame_mix or row.source):
                update_material(materials.tree_for(obj), row, t)
