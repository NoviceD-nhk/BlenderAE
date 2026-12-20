# SPDX-License-Identifier: GPL-3.0-or-later
"""Borrow an exposed border from nearby source frames, entirely on this layer.

Choose a few frames on the CPU from the solve, then let EEVEE fetch the native
video textures. The grid carries subpixel offsets and availability per donor.
The source image, opacity, masks and colour effects stay editable.
"""

import bpy
import numpy as np

from . import feature_track as ft
from . import materials, shot
from .deform import Graph, new_socket
from .shaderfx import Shader

NAME = "BA.Edges"
SLOTS = 3
CROP = ("左侧", "底部", "右侧", "顶部")


def select(result, view, i, uv, radius, cut, feather):
    """Select by uncovered area. Break coverage ties in favour of nearby frames."""
    if radius < 1:
        return []
    indices = np.arange(max(0, i - radius), min(result.n, i + radius + 1))
    indices = indices[indices != i]
    if not len(indices):
        return []
    if len(indices) > 80:
        indices = np.unique(
            np.r_[
                indices[np.rint(np.linspace(0, len(indices) - 1, 72)).astype(int)],
                indices[abs(indices - i) <= 4],
            ]
        )
    # The solve may be smaller than the actual video. Crop margins here are in
    # analysis pixels, while the shader uses the source pixel dimensions.
    lo = np.asarray(cut[:2])
    hi = np.asarray(result.size) - cut[2:]
    reach = max(0.01, feather)

    def margin(x):
        return np.minimum(x - lo, hi - x).min(axis=-1)

    deficit = margin(uv)
    missing = deficit < reach
    if not np.any(missing):
        return []
    path = result.path[:, view.model]
    local = view.raw_local
    ref = uv
    if local is not None:
        ref = ref - shot.sample_field(local[i], uv, result.size)
    ref = ft.project(np.linalg.inv(path[i]), ref)
    projected = ft.project(path[indices], ref[missing])
    if local is not None:
        for j, k in enumerate(indices):
            projected[j] += shot.sample_field(local[k], projected[j], result.size)
    cover = np.clip(margin(projected) / reach, 0, 1)
    # Prefer frames that show content beyond the present boundary.
    priority = np.clip(1 - deficit[missing] / reach, 0, 2)
    near = 1 / (1 + abs(indices - i) * 0.018)
    result_frames = []
    for _ in range(SLOTS):
        scores = (cover @ priority) * near
        best = np.argmax(scores)
        if scores[best] < 0.0001:
            break
        k = indices[best]
        coords = ft.project(path[k], ref)
        if local is not None:
            coords += shot.sample_field(local[k], coords, result.size)
        result_frames.append((result.first + int(k), (coords - uv) / result.size))
        priority *= 1 - cover[best]
        near[best] = 0
    return result_frames


def attribute(i):
    return "bae_synthesis_" + str(i)


def graph(label):
    t = bpy.data.node_groups.new(label, "ShaderNodeTree")
    new_socket(t, "Vector", "NodeSocketVector")
    for output in (False, True):
        new_socket(t, "Color", "NodeSocketColor", output)
        new_socket(t, "Alpha", output=output)
    g = Shader.__new__(Shader)
    Graph.__init__(g, t)
    g.start = materials.node(t, "NodeGroupInput", -850, 100)
    g.end = materials.node(t, "NodeGroupOutput", 550, 100)
    return t, g


def build(label):
    t, g = graph("人工合成边缘 · " + label)
    t["bae_synthesis"] = True
    uv = g.start.outputs["Vector"]

    def uniform(key):
        node = g.make("Value")
        node.name = "BA." + key
        node.label = key
        return node.outputs[0]

    w, h, feather = uniform("宽度"), uniform("高度"), uniform("羽化")
    left, bottom, right, top = (uniform(k) for k in CROP)
    # Use unassociated RGB and normalise feather weights. If a donor does
    # not cover a particular pixel the valid original must stay opaque.
    opacity = total = 0
    color = (0, 0, 0)
    remain = 1

    def sample(coord, rgb, a, active):
        nonlocal opacity, total, color, remain
        x, y, _ = g.parts(coord)
        dx = g.minimum(g.minus(g.mul(x, w), left), g.minus(g.mul(g.inv(x), w), right))
        dy = g.minimum(g.minus(g.mul(y, h), bottom), g.minus(g.mul(g.inv(y), h), top))
        distance = g.minimum(dx, dy)
        inside = g.mul(g.op("GREATER_THAN", distance, 0), active)
        valid = g.mul(inside, a)
        amount = g.mul(valid, g.clip(g.div(distance, feather)))
        weight = g.mul(remain, amount)
        color = g.vec("ADD", color, g.scale(rgb, weight))
        total = g.add(total, weight)
        opacity = g.maximum(opacity, valid)
        remain = g.mul(remain, g.inv(amount))

    sample(uv, g.start.outputs["Color"], g.start.outputs["Alpha"], 1)
    for i in range(SLOTS):
        attr = g.make("Attribute")
        attr.attribute_name = attribute(i)
        delta = attr.outputs["Vector"]
        coord = g.vec("ADD", uv, delta)
        tex = g.make("TexImage", coord)
        tex.name = "BA.Fill." + str(i)
        tex.extension = "EXTEND"
        sample(coord, tex.outputs["Color"], tex.outputs["Alpha"], g.parts(delta)[2])
    g.wire(g.scale(color, g.div(1, g.maximum(1e-7, total))), g.end.inputs["Color"])
    g.wire(opacity, g.end.inputs["Alpha"])
    g.align_nodes()
    return t


def release(group):
    if group and not group.users:
        from . import sampling

        taps = [n.node_tree for n in group.nodes if "bae_remote" in n]
        bpy.data.node_groups.remove(group)
        sampling.cleanup(taps)


def sync(obj, enabled, role=0):
    mat = materials.tree_for(obj)
    if not mat or not (src := mat.nodes.get("BA.Image")):
        return
    edge = mat.nodes.get(NAME)
    old = edge.node_tree if edge else None
    if enabled:
        if old and old.get("bae_objective", 0) == role:
            return old
        from . import stabilize_motion

        group = build(obj.name) if not role else stabilize_motion.build(obj.name, role)
        if not edge:
            edge = materials.node(mat, "ShaderNodeGroup", -820, 320, "Edges")
        # The node survives a role change, its new sampler has no source yet.
        if "bae_ref_sig_0" in edge:
            del edge["bae_ref_sig_0"]
        edge.node_tree = group
        edge.label = stabilize_motion.OBJECTIVES[role - 1] if role else "稳定、人工合成边缘"
        materials.rewire(obj, materials.effects(obj))
        release(old)
        return group
    if edge:
        mat.nodes.remove(edge)
        origin = mat.nodes.get("BA.FrameMix") or src
        mat.links.new(origin.outputs["Alpha"], mat.nodes["BA.Multiply"].inputs[1])
        materials.rewire(obj, materials.effects(obj))
        release(old)


def update(row, mesh, uv, result, view, i, settings):
    t = sync(row.obj, True)
    image = materials.tree_for(row.obj).nodes["BA.Image"].image
    if not image or min(image.size) < 1:
        return
    radius, feather, *crop = settings
    scale = result.size[0] / image.size[0]
    donors = select(
        result, view, i, uv, round(radius * row.media_fps), np.array(crop) * scale, feather * scale
    )
    for key, value in zip(("宽度", "高度", "羽化", *CROP), (*image.size, max(0.001, feather), *crop)):
        node = t.nodes["BA." + key].outputs[0]
        if abs(node.default_value - value) > 1e-6:
            node.default_value = value
    for slot in range(SLOTS):
        name = attribute(slot)
        if not mesh.attributes.get(name):
            mesh.attributes.new(name, "FLOAT_VECTOR", "POINT")
        data = np.zeros((len(uv), 3), np.float32)
        if slot < len(donors):
            index, offset = donors[slot]
            data[:, :2] = offset
            data[:, 2] = 1
        else:
            index = result.first + i
        mesh.attributes[name].data.foreach_set("vector", data.ravel())
        tex = t.nodes["BA.Fill." + str(slot)]
        if tex.image != image:
            tex.image = image
            user = tex.image_user
            user.use_auto_refresh = True
            user.use_cyclic = True
            user.frame_start = 0
            user.frame_duration = 1
        if tex.image_user.frame_offset != index:
            tex.image_user.frame_offset = index
    return len(donors)
