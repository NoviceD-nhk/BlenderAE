# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake a user-selected transform with Blender's own OpenColorIO and store
its samples inside the .blend. No Python or source files are needed to render.
"""

from pathlib import Path

import bpy
import numpy as np

SIZE = 64
EXTS = {"LUT": ("cube", "3dl", "look", "csp"), "AMP": ("amp",)}


def read(path, kind):
    p = Path(bpy.path.abspath(str(path)))
    if p.suffix.lower().lstrip(".") not in EXTS[kind] or not p.is_file():
        raise ValueError("请选择有效的 " + "、".join(EXTS[kind]) + " 文件")
    if kind == "AMP":
        from .curve_files import tables

        with p.open("rb") as f:
            rows = tables(f.read(1281))
        table = np.ones((4, 256, 4), np.float32)
        table[:3, :, :3] = rows[1:4, rows[0]][:, :, None] / 255
        table[3, :, :3] = rows[4, :, None] / 255
        return p.name, table
    import PyOpenColorIO as ocio

    try:
        config = ocio.Config.CreateRaw()
        transform = ocio.FileTransform(src=str(p), interpolation=ocio.INTERP_LINEAR)
        processor = config.getProcessor(transform).getDefaultCPUProcessor()
        axis = np.linspace(0, 1, SIZE, dtype=np.float32)
        # Each row is a fixed green, with blue tiles containing a red ramp.
        green, blue, red = np.meshgrid(axis, axis, axis, indexing="ij")
        values = np.ascontiguousarray(np.stack((red, green, blue), axis=-1))
        processor.applyRGB(values)
    except Exception as exc:
        raise ValueError("Blender 无法解析此颜色查找表，请检查文件格式和数据") from exc
    if not np.isfinite(values).all():
        raise ValueError("查找表中存在无效的颜色值")
    table = np.ones((SIZE, SIZE * SIZE, 4), np.float32)
    table[:, :, :3] = values.reshape(SIZE, SIZE * SIZE, 3)
    return p.name, table


def taps_for(t, slot):
    return [n for n in t.nodes if n.get("bae_table_tap") and n.get("bae_lut_slot", "") == slot]


def apply(fx, name, table, slot=""):
    t = fx.node_tree
    taps = taps_for(t, slot)
    toggle = t.nodes.get("BA.UseTable" + slot)
    if not taps or not toggle:
        raise ValueError("查找表节点已被移除")
    old = taps[0].image
    h, w, _ = table.shape
    image = bpy.data.images.new(name, width=w, height=h, alpha=True, float_buffer=True)
    image["bae_table"] = True
    try:
        image.colorspace_settings.name = "Non-Color"
        image.alpha_mode = "CHANNEL_PACKED"
        image.pixels.foreach_set(table.ravel())
        image.update()
        image.pack()
    except Exception:
        bpy.data.images.remove(image)
        raise
    for n in taps:
        n.image = image
    toggle.outputs[0].default_value = 1
    fx["bae_filename" + slot] = name
    if old and not old.users and old.get("bae_table"):
        bpy.data.images.remove(old)
    t.update_tag()


def reset(fx, slot=""):
    t = fx.node_tree
    toggle = t.nodes.get("BA.UseTable" + slot)
    if not toggle:
        return
    toggle.outputs[0].default_value = 0
    unused = set()
    for n in taps_for(t, slot):
        if n.image and n.image.get("bae_table"):
            unused.add(n.image)
            n.image = None
    for image in unused:
        if not image.users:
            bpy.data.images.remove(image)
    if "bae_filename" + slot in fx:
        del fx["bae_filename" + slot]
    t.update_tag()


def encode(g, value, decode=False):
    v = g.maximum(0, value)
    if decode:
        return g.choose(
            g.op("GREATER_THAN", v, 0.04045), g.div(v, 12.92), g.pow(g.div(g.add(v, 0.055), 1.055), 2.4)
        )
    return g.choose(
        g.op("GREATER_THAN", v, 0.0031308), g.mul(v, 12.92), g.minus(g.mul(1.055, g.pow(v, 1 / 2.4)), 0.055)
    )


def read_texel(g, x, y):
    tex = g.make("TexImage", g.combine(x, y, 0))
    tex["bae_table_tap"] = True
    tex.interpolation = "Closest"
    tex.extension = "EXTEND"
    tex.label = "映射表"
    return tex.outputs[0]


def texel(g, x, n):
    return g.div(g.add(x, 0.5), n)


def mix3(g, t, a, b):
    return g.vec("ADD", a, g.scale(g.vec("SUBTRACT", b, a), t))


def cube(g, components):
    lo, hi, frac = [], [], []
    for val in components:
        x = g.mul(g.clip(val), SIZE - 1)
        i = g.op("FLOOR", x)
        lo.append(i)
        hi.append(g.minimum(SIZE - 1, g.add(i, 1)))
        frac.append(g.minus(x, i))

    def row(blue, green):
        def sample(red):
            return read_texel(
                g, texel(g, g.add(red, g.mul(blue, SIZE)), SIZE * SIZE), texel(g, green, SIZE)
            )

        return mix3(g, frac[0], sample(lo[0]), sample(hi[0]))

    def plane(blue):
        return mix3(g, frac[1], row(blue, lo[1]), row(blue, hi[1]))

    return mix3(g, frac[2], plane(lo[2]), plane(hi[2]))


def amp(g, components, enabled):
    phase = g.mul(g.parameter("相位", 0, -36000, 36000), 256 / 360)

    def channel(v, i):
        x = g.op("FLOORED_MODULO", g.minus(g.mul(g.clip(v), 255), phase), 256)
        lo = g.op("FLOOR", x)
        hi = g.op("FLOORED_MODULO", g.add(lo, 1), 256)

        def lookup(index):
            return g.parts(read_texel(g, texel(g, index, 256), (i + 0.5) / 4))[0]

        return g.choose(g.minus(x, lo), lookup(lo), lookup(hi))

    enabled = g.mul(enabled, g.checkbox("应用相位映射到 Alpha 通道"))
    g.opacity = g.choose(enabled, g.opacity, channel(g.opacity, 3))
    return g.combine(*(channel(value, i) for i, value in enumerate(components)))


def build(g):
    g.t["bae_table"] = g.kind
    toggle = g.make("Value")
    toggle.name = "BA.UseTable"
    toggle.label = "已加载"
    toggle.outputs[0].default_value = 0
    srgb = g.test(g.option("取样空间", 1, ("sRGB", "线性")), 1)
    enabled = g.mul(toggle.outputs[0], g.mul(0.01, g.parameter("强度", 100, 0, 100)))
    data = [g.choose(srgb, x, encode(g, x)) for x in g.parts(g.color)]
    transformed = cube(g, data) if g.kind == "LUT" else amp(g, data, enabled)
    decoded = g.combine(*(g.choose(srgb, x, encode(g, x, True)) for x in g.parts(transformed)))
    return g.mix(enabled, g.color, decoded)
