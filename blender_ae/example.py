# SPDX-License-Identifier: GPL-3.0-or-later
"""An unsaved, fully editable motion-graphics example. No external media."""

import math
import os
from pathlib import Path

import bpy

from . import animation, engine, materials, model


def rgb(s):
    def linear(x):
        u = x / 255
        return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4

    return tuple(linear(v) for v in bytes.fromhex(s)) + (1,)


def create_example():
    s = engine.new_scene("引力之间", duration=180)
    s.render.film_transparent = False
    s.eevee.taa_samples = 12
    s.eevee.taa_render_samples = 48
    s.world.color = (0.055, 0.072, 0.1)

    def layer(kind, name, color="ffffff", pos=(0, 0, 0), scale=1, rot=(0, 0, 0), **kw):
        r = engine.create(s, kind, name, color=rgb(color), **kw)
        o = r.obj
        o.location = pos
        o.scale = (scale,) * 3 if isinstance(scale, (float, int)) else scale
        o.rotation_euler = [math.radians(i) for i in rot]
        return r

    def metal(row, metallic=0.4, rough=0.24):
        n = materials.tree_for(row.obj).nodes["BA.Surface"]
        n.inputs["Metallic"].default_value = metallic
        n.inputs["Roughness"].default_value = rough
        n.inputs["Coat Weight"].default_value = 0.25

    def animate(row, tag, frames):
        ch = animation.channels(row)[tag]
        for t, values in frames:
            for i, v in zip(ch.indices, values):
                ch.set(i, v)
            ch.insert(t)
            ch.ease(t, "BEZIER")

    def label(name, body, pos, size, color="ffffff", bold=False, spacing=1.0):
        row = layer("TEXT", name, color, pos, text=body)
        curve = row.obj.data
        curve.align_x = "LEFT"
        curve.size = size
        curve.space_character = spacing
        if bold:
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "msyhbd.ttc"
            if font.is_file():
                curve.font = bpy.data.fonts.load(str(font), check_existing=True)
        return row

    # A radial, emissive backdrop anchored to the layer's UVs.
    bg = layer("SOLID", "海蓝渐变", "0c1830", (0, 0, -4.0), 1.43)
    nt = materials.tree_for(bg.obj)
    uv = materials.node(nt, "ShaderNodeTexCoord", -1050, 310)
    distance = materials.node(nt, "ShaderNodeVectorMath", -800, 300)
    distance.operation = "DISTANCE"
    distance.inputs[1].default_value = (0.73, 0.58, 0)
    ramp = materials.node(nt, "ShaderNodeValToRGB", -500, 310)
    for i, (k, col) in enumerate(((0, "276186"), (0.38, "102948"), (0.8, "081325"))):
        e = ramp.color_ramp.elements[i] if i < 2 else ramp.color_ramp.elements.new(k)
        e.position = k
        e.color = rgb(col)
    nt.links.new(uv.outputs["UV"], distance.inputs[0])
    nt.links.new(distance.outputs["Value"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], nt.nodes["BA.Surface"].inputs[0])

    for name, loc, tint, energy, size in (
        ("柔光", (-2, 4, 4), "fff1db", 570, 4.8),
        ("蓝色轮廓", (5, 1, -1.2), "4cdfff", 850, 3.7),
        ("暖色轮廓", (3, -4, 2), "ff946e", 370, 2.5),
    ):
        light = layer("LIGHT", name, pos=loc).obj
        light.data.color = rgb(tint)[:3]
        light.data.energy = energy
        light.data.size = size
        light.rotation_euler = (
            (light.location.__class__((1.8, 0, 0)) - light.location).to_track_quat("-Z", "Y").to_euler()
        )

    layer("RECT", "标题分隔线", "4bcac5", (-3.79, 1.05, 0.1), size=(0.59, 0.035))
    label("编号", "形态研究    /    01", (-3.27, 1.05, 0.1), 0.155, "87e0df", spacing=1.1)
    label("副标题", "空间    ·    光影    ·    运动", (-4.08, -0.82, 0.1), 0.18, "bdd7eb", spacing=1.08)
    title = label("主标题", "引力之间", (-4.16, 0.16, 0.1), 0.87, "f3f6ef", True, 1.05)
    animate(
        title,
        "P",
        [
            (0, (-4.38, 0.16, 0.1)),
            (45, (-4.16, 0.16, 0.1)),
            (135, (-4.16, 0.16, 0.1)),
            (180, (-4.38, 0.16, 0.1)),
        ],
    )
    animate(title, "T", [(0, (12,)), (30, (100,)), (150, (100,)), (180, (12,))])

    # A wire orbit around the main shape, made with the native curve system.
    path = bpy.data.curves.new("环绕路径", "CURVE")
    path.dimensions = "3D"
    spline = path.splines.new("POLY")
    spline.points.add(159)
    for i, p in enumerate(spline.points):
        a = math.tau * i / 160
        p.co = (math.cos(a) * 2.25, math.sin(a) * 2.25, 0, 1)
    spline.use_cyclic_u = True
    path.bevel_depth = 0.007
    path.bevel_resolution = 2
    orbit = bpy.data.objects.new("环绕细线", path)
    engine.container(s).objects.link(orbit)
    orbit.location = (1.80, 0.12, -0.04)
    orbit.rotation_euler = (1.1, 0, 0.57)
    orbit.color = (*rgb("99d9ed")[:3], 0.58)
    materials.create(orbit)
    engine.add_row(s, orbit, "SHAPE")

    satellite = layer("SPHERE", "珊瑚卫星", "ff684a", (3.67, 1.1, 0.6), 0.27)
    metal(satellite, 0.15, 0.26)
    animate(
        satellite,
        "P",
        [(0, (3.4, 0.8, 0.78)), (60, (3.7, 1.1, 0.6)), (120, (3.93, 1.45, 0.2)), (180, (3.4, 0.8, 0.78))],
    )
    bead = layer("SPHERE", "小卫星", "fcba68", (0.17, -1.16, 0.64), 0.13)
    metal(bead, 0.27, 0.27)
    inner = layer("SPHERE", "内核", "f6e9cb", (1.65, 0.24, 0.4), 0.76)
    metal(inner, 0.12, 0.33)
    ring = layer("TORUS", "环形体", "4fc8cf", (1.85, 0, 0.01), 1.47)
    metal(ring, 0.62, 0.22)
    animate(
        ring, "R", [(0, (42, -13, -24)), (60, (32, 24, -41)), (120, (0, 55, -100)), (180, (42, -13, -24))]
    )
    animate(ring, "P", [(0, (1.74, -0.07, 0.01)), (90, (1.85, 0.08, 0.01)), (180, (1.74, -0.07, 0.01))])
    ring.expanded = "PR"
    ring.obj.active_material.name = "青釉"
    s.bae.tab = "PROJECT"
    s.bae.scroll = 0
    engine.refresh(s)
    model.select(s, ring, sync=False)
    s.frame_set(60)
    return s
