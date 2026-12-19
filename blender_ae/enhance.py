# SPDX-License-Identifier: GPL-3.0-or-later
"""Reconstruction of the layer's own pixel grid before object transforms."""

from . import bounds, engine, materials
from .projector import describe


def fit(scene, row, uid, axis):
    if axis not in (0, 1) or "bae_size" not in row.obj:
        return
    fx = next(
        (f for f in materials.effects(row.obj) if f["bae_fx"] == uid and f.get("kind") == "UPSCALE"), None
    )
    if not fx:
        return
    channel = next((ch for _, ch in materials.fx_controls(fx) if ch.holder == fx.inputs.get("缩放")), None)
    if not channel:
        return
    width = scene.bae.width
    length = width * engine.aspect(scene) if axis else width
    channel.set(0, 100 * length / max(0.000001, row.obj["bae_size"][axis]))
    channel.auto(scene.frame_current, 0)
    channel.owner.update_tag()


def weights(g, t):
    # Keys cubic kernel (a = -1/2). The coefficients sum to one.
    a = g.inv(t)
    t2 = g.mul(t, t)
    a2 = g.mul(a, a)

    def outer(x, y):
        return g.mul(-0.5, g.mul(x, y))

    def inner(x, y):
        return g.add(1, g.mul(x, g.minus(g.mul(1.5, y), 2.5)))

    return [outer(t, a2), inner(t2, t), inner(a2, a), outer(t2, a)]


def upscale(g):
    factor = g.mul(g.parameter("缩放", 100, 1, 10000), 0.01)
    reduce = g.mul(g.parameter("减少杂色", 0, 0, 100), 0.01)
    detail = g.mul(g.parameter("细节", 50, 0, 100), 0.01)
    alpha = g.option("Alpha 通道", 2, ("双线性", "双三次"))
    describe(g, ("缩放", "减少杂色", "细节"), "%")
    center = (0.5, 0.5, 0)
    uv = g.vec("ADD", center, g.scale(g.vec("SUBTRACT", g.uv, center), g.div(1, factor)))
    pos = g.vec("SUBTRACT", g.vec("MULTIPLY", uv, (*g.size, 0)), center)
    frac = g.vec("FRACTION", pos)
    x, y = g.parts(frac)[:2]
    wx, wy = weights(g, x), weights(g, y)
    base = g.vec("ADD", g.vec("FLOOR", pos), center)
    samples = []
    linear = []
    box = []
    for i in range(4):
        for j in range(4):
            coord = g.vec("MULTIPLY", g.vec("ADD", base, (i - 1, j - 1, 0)), g.texel)
            rgb, a = g.sample(coord, 1)
            samples.append((rgb, a, g.mul(wx[i], wy[j])))
            if i in (1, 2) and j in (1, 2):
                f = g.mul(x if i == 2 else g.inv(x), y if j == 2 else g.inv(y))
                linear.append((rgb, a, f))
            dx = g.minus(x, i - 1)
            dy = g.minus(y, j - 1)
            box.append((rgb, a, g.maximum(0, g.minus(3, g.add(g.mul(dx, dx), g.mul(dy, dy))))))
    cubic, opacity = g.average(samples)
    bilinear, linear_a = g.average(linear)
    low, _ = g.average(box)
    # Avoid ringing through fully transparent neighbours. Only recover high
    # frequencies as the image grows, preserving an unmodified 100% layer.
    scaled = g.clip(g.minus(factor, 1))
    sharp = g.mix(g.mul(scaled, g.clip(g.mul(detail, 2))), bilinear, cubic)
    sharpen = g.mul(scaled, g.maximum(0, g.minus(g.mul(detail, 2), 1)))
    sharp = g.vec("ADD", sharp, g.scale(g.vec("SUBTRACT", cubic, low), sharpen))
    original, original_a = g.sample(uv, 1)
    base_color = g.mix(scaled, original, sharp)
    a = g.choose(g.test(alpha, 1), g.clip(opacity), linear_a)
    g.opacity = g.mul(g.choose(scaled, original_a, a), bounds.clipping(g.t, uv))
    return g.mix(reduce, base_color, low)


def build(g):
    return upscale(g)
