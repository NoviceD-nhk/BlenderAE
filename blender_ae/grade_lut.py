# SPDX-License-Identifier: GPL-3.0-or-later
"""Two independent, packed lookups in the light and creative stages."""

from . import canvas as ui
from . import color_tables as ct
from . import materials
from .projector import describe, vector_mix

SLOTS = {"Input": ("输入 LUT", "基本校正"), "Look": ("外观", "创意")}


def lookup(g, c, slot):
    label, section = SLOTS[slot]
    prefix = label + (" " if slot == "Input" else "")
    space = prefix + "取样空间"
    strength = prefix + "强度"
    srgb = g.test(g.option(space, 1, ("sRGB", "线性")), 1)
    amount = g.parameter(strength, 100, 0, 200 if slot == "Look" else 100)
    describe(g, (space, strength), section=section)
    describe(g, strength, "%")
    on = g.make("Value")
    on.name = "BA.UseTable" + slot
    on.label = label + "已载入"
    on.outputs[0].default_value = 0
    mix = g.mul(g.mul(0.01, amount), on.outputs[0])
    composite = g.t.bl_idname == "CompositorNodeTree"
    size = ct.SIZE
    r, green, b = [g.mul(g.clip(g.choose(srgb, x, ct.encode(g, x))), size - 1) for x in g.parts(c)]
    low = g.op("FLOOR", b)
    high = g.minimum(size - 1, g.add(low, 1))
    if composite:
        tex = materials.node(g.t, "CompositorNodeImage", 0)
        tex.label = label
        tex["bae_table_tap"] = True
        tex["bae_lut_slot"] = slot

    def plane(z):
        # Each slice is a tile. Bilinear sampling between texel centres
        # interpolates red/green, with the last mix interpolating blue.
        x = ct.texel(g, g.add(r, g.mul(z, size)), size * size)
        y = ct.texel(g, green, size)
        coord = g.combine(x, y, 1)
        if composite:
            n = materials.node(g.t, "CompositorNodeMapUV", 0)
            g.wire(tex.outputs[0], n.inputs[0])
            g.wire(coord, n.inputs[1])
            n.inputs["Interpolation"].default_value = "Bilinear"
        else:
            n = g.make("TexImage", coord)
            n.interpolation = "Linear"
            n.extension = "EXTEND"
            n["bae_table_tap"] = True
            n["bae_lut_slot"] = slot
        n.label = label
        return n.outputs[0]

    applied = vector_mix(g, g.minus(b, low), plane(low), plane(high))
    decoded = g.combine(*(g.choose(srgb, x, ct.encode(g, x, True)) for x in g.parts(applied)))
    return vector_mix(g, mix, c, decoded)


def panel(c, row, n, y, w, slot):
    if y >= c.top - 1 and y + 18 < c.bottom:
        label = SLOTS[slot][0]
        key = n.get("bae_filename" + slot, "")
        c.label(28, y + 9, label, ui.TEXT, 10.2, w * 0.4)
        x = max(84, w * 0.39)
        c.btn(
            x,
            y,
            w - x - 35,
            18,
            key or "浏览…",
            "table",
            row.name,
            n["bae_fx"],
            slot,
            bg=ui.FIELD,
            col=ui.BLUE if key else ui.TEXT,
            size=9.9,
        )
        if key:
            c.iconbtn(
                w - 33, y, 19, 18, "X", "clear_table", row.name, n["bae_fx"], slot, col=ui.DIM, size=13
            )
    return y + 21
