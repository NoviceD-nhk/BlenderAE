# SPDX-License-Identifier: GPL-3.0-or-later
"""Small data textures for native, layer-local effects that require curve or image analysis."""

import bpy

from . import materials

TAG = "bae_paint_sample"


def texture(name, w, h, floating=True):
    image = bpy.data.images.new(name, width=w, height=h, alpha=True, float_buffer=floating)
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    image["bae_local_data"] = True
    return image


def read(g, bank, coord, interpolation="Linear"):
    n = g.make("TexImage", coord)
    n[TAG] = True
    n.interpolation = interpolation
    n.extension = "EXTEND"
    n.image = bank
    return n.outputs[0]


def store(image, values, pack=True):
    h, w, _ = values.shape
    if tuple(image.size) != (w, h):
        image.scale(w, h)
    image.pixels.foreach_set(values.ravel())
    image.update()
    if pack:
        image.pack()


def bank(tree):
    return next((n.image for n in tree.nodes if n.get(TAG) and n.image), None)


def isolate(tree):
    if not tree.get("bae_local_data"):
        return
    original = bank(tree)
    if not original:
        return
    dup = original.copy()
    for n in tree.nodes:
        if n.get(TAG):
            n.image = dup
    tree["bae_data_key"] = ""


def channels(fx):
    # These published inputs precede all custom controls, so no full graph
    # fingerprint is needed to evaluate a trajectory on every frame.
    result = {}
    for socket in fx.inputs:
        if socket.is_linked or socket.hide_value:
            continue
        ch = materials.make_control(socket, "default_value", socket.name, socket.type)
        if ch:
            if socket.type == "VECTOR":
                ch.indices = (0, 1)
            result[ch.label] = ch
    return result


def values(ch, t):
    data = ch.values()
    for curve in ch.fcurves():
        if curve.array_index in ch.indices:
            data[ch.indices.index(curve.array_index)] = curve.evaluate(t) * ch.factor
    return data


def signature(ch):
    curves = ch.fcurves()
    data = ch.values()
    for f in curves:
        if f.array_index in ch.indices:
            data[ch.indices.index(f.array_index)] = [
                (tuple(k.co), k.interpolation, tuple(k.handle_left), tuple(k.handle_right))
                for k in f.keyframe_points
            ]
    return data


def refresh(scene, row):
    if not row.obj or not row.obj.get("bae_local_data"):
        return
    if row.obj.get("bae_exr_sequence"):
        from . import exr

        exr.update_sequence(scene, row)
    for fx in materials.effects(row.obj):
        kind = fx.node_tree.get("bae_local_data")
        if not kind:
            continue
        if kind == "MOTION":
            from . import motion_map

            motion_map.update(scene, row, fx)
        elif kind == "COLOR_STATS":
            from . import color_stats

            color_stats.update(scene, row, fx)
        elif kind == "WAVES":
            from . import waveworld

            waveworld.update(scene, row, fx)
        elif kind == "EXR":
            from . import exrfx

            exrfx.update(scene, row, fx)
        elif kind == "GRAIN_STATS":
            from . import grain_samples

            grain_samples.update(scene, row, fx)
        elif kind == "GRAIN":
            from . import grain

            grain.update(scene, row, fx)
        elif kind == "INK":
            from . import ink

            ink.update(scene, row, fx)
        elif kind == "FILL":
            from . import fill

            fill.update(scene, row, fx)
