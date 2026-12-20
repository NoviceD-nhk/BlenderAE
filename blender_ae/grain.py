# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthesize film grain in EEVEE, including previously saved Match Grain graphs."""

from functools import reduce

import numpy as np

from . import fill, film, grain_view, materials, references, timefx
from .basic_color import blend
from .effect_time import seconds
from .kernel import Kernel
from .keylight import brightness, bw
from .projector import describe

LEVELS = ("BA.SourceSigma", "BA.DestSigma")
CHROMA = "BA.Correlation"
GRID = 6
ZERO = (0.0, 0.0, 0.0)


def source(scene, r, at):
    if not r or not r.obj or not r.first <= at < r.end:
        return None, -1
    pic = materials.tree_for(r.obj).nodes.get("BA.Image")
    if pic and pic.image and min(pic.image.size) > 0:
        if r.obj.get("bae_exr_sequence"):
            from . import exr

            return pic.image, exr.frame_path(scene, r, at)
        return pic.image, film.frame_at(scene, r, at) if r.kind == "MOVIE" else -1
    return None, -1


def estimate(rgba, linear=True):
    """MAD of a unit-norm diagonal Haar response over 36 small windows.

    Separable gradients disappear in this band. Ignoring cut-out edges and
    the tails keeps most texture and high contrast lines out of the estimate.
    """
    h, w = rgba.shape[:2]
    if min(w, h) < 2:
        return ZERO, 0.0

    def samples(n):
        size = max(2, min(48, round(n / GRID * 0.45)))
        centers = np.arange(GRID) + 0.5
        return (
            np.arange(size)[None, :] + np.round(centers * n / GRID - size * 0.5).astype(int)[:, None]
        ).clip(0, n - 1)

    iy, ix = samples(h), samples(w)
    zones = rgba[iy[:, None, :, None], ix[None, :, None, :]]
    if rgba.dtype == np.uint8:
        zones = zones.astype(np.float32) * (1 / 255)
    if not linear:
        rgb = zones[..., :3].clip(0, 1)
        zones[..., :3] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    valid = (zones[..., 3] > 0.995).all(axis=(-1, -2))
    if not np.any(valid):
        return ZERO, 0.0
    data = zones[valid, ..., :3]
    pairs = data[:, 1:] - data[:, :-1]
    high = ((pairs[:, :, 1:] - pairs[:, :, :-1]) * 0.5).reshape(-1, 3)
    high = high[np.isfinite(high).all(axis=1)]
    if len(high) < 8:
        return ZERO, 0.0
    sig = np.median(np.abs(high), axis=0) / 0.67448975
    normalized = (high / np.maximum(sig, 1e-6)).clip(-2.0, 2.0)
    covariance = normalized.T @ normalized
    power = np.maximum(covariance.diagonal(), 0.00001) ** 0.5
    rho = covariance / (power[:, None] * power)
    return tuple(np.minimum(sig, 2.0).tolist()), float(
        np.clip((rho[0, 1] + rho[1, 2] + rho[0, 2]) / 3, 0, 1)
    )


def update(scene, row, fx):
    tree = fx.node_tree
    uid = references.uid(fx, 0)
    src = row if uid == references.LOCAL else scene.bae.layers.get(uid)
    sources = (source(scene, src, row.first), source(scene, row, row.first))
    key = repr(
        [
            (im.as_pointer(), im.filepath, im.size[:], im.colorspace_settings.name, idx) if im else None
            for im, idx in sources
        ]
    )
    if tree.get("bae_data_key") == key:
        return
    for i, (name, (im, index)) in enumerate(zip(LEVELS, sources)):
        result, rho = ZERO, 0.0
        if im:
            if isinstance(index, str):
                from . import exr

                with exr.Book(index) as book:
                    pixels = book.pack(book.beauty)
            else:
                pixels = film.pixels(im, index) if index >= 0 else fill.source_data(im)
            result, rho = estimate(
                pixels, linear=im.is_float or im.colorspace_settings.name not in {"sRGB", "sRGB - Texture"}
            )
        if n := tree.nodes.get(name):
            n.outputs[0].default_value = (*result, 1)
        if i == 0 and (n := tree.nodes.get(CHROMA)):
            n.outputs[0].default_value = rho
    tree["bae_data_key"] = key
    tree.update_tag()


# Compact statistical fits, not the film kernels. Each row gives the
# channel standard deviations, 3x3 smoothing factors fitted to one-pixel
# autocorrelation, and the estimated RG, RB and GB correlations.
STOCKS = (
    ("无", (0.04, 0.04, 0.04), (0.06, 0.06, 0.06), (0.35, 0.35, 0.35)),
    ("Eastman EXR 50D (5245)", (0.0209, 0.0245, 0.0456), (0.064, 0.076, 0.141), (0.081, -0.062, 0.195)),
    (
        "Eastman Color Neg II 100T (5247)",
        (0.0408, 0.0528, 0.0675),
        (0.057, 0.083, 0.147),
        (0.078, -0.048, 0.028),
    ),
    ("Eastman EXR 100T (5248)", (0.0464, 0.0211, 0.0494), (0.059, 0.069, 0.136), (0.022, -0.018, 0.074)),
    (
        "Eastman Color Neg 100T (5254)",
        (0.0286, 0.0125, 0.0369),
        (0.338, 0.342, 0.325),
        (0.024, 0.008, 0.686),
    ),
    ("Kodak Vision 200T (5274)", (0.0235, 0.0306, 0.052), (0.075, 0.1, 0.142), (0.143, 0.026, 0.123)),
    ("Kodak SFX 200T", (0.0491, 0.0338, 0.0602), (0.058, 0.067, 0.125), (0.066, -0.054, 0.015)),
    ("Kodak Vision 250D (5246)", (0.0491, 0.0316, 0.0353), (0.045, 0.082, 0.135), (0.078, -0.001, 0.093)),
    ("Kodak Vision 320T (5277)", (0.0333, 0.0317, 0.0622), (0.062, 0.121, 0.166), (0.152, -0.149, -0.176)),
    (
        "Eastman Color High Speed Neg 400T (5294)",
        (0.0331, 0.0345, 0.0556),
        (0.054, 0.08, 0.141),
        (0.095, -0.077, 0.041),
    ),
    ("Kodak Vision 500T (5279)", (0.0538, 0.0386, 0.0867), (0.065, 0.099, 0.164), (0.106, -0.146, -0.174)),
    (
        "Kodak Expression 500T (5284)",
        (0.0288, 0.0418, 0.0746),
        (0.107, 0.141, 0.166),
        (0.298, -0.303, -0.232),
    ),
    ("Eastman EXR 500T (5296)", (0.0545, 0.057, 0.0819), (0.047, 0.06, 0.156), (0.079, -0.124, -0.001)),
    ("Kodak Vision 800T (5289)", (0.051, 0.0482, 0.0809), (0.062, 0.104, 0.196), (0.15, -0.167, -0.115)),
)

RGB = ("红色", "绿色", "蓝色")
ONE = (1.0, 1.0, 1.0)


def stock(g):
    preset = g.option("预设", 1, tuple(record[0] for record in STOCKS))
    k = Kernel(g, "胶片 · 颗粒统计", {"预设": preset})
    selected = list(STOCKS[0][1:])
    for i, entry in enumerate(STOCKS[1:], 2):
        active = k.test(k["预设"], i)
        selected = [blend(k, active, prior, new) for prior, new in zip(selected, entry[1:])]
    k.returns(强度=selected[0], 柔和度=selected[1], 相关性=selected[2])
    return k.call("胶片预设")


def matched(g, view):
    ref, a = references.reference(g, "杂色源图层", optional=True)
    compensation = g.mul(g.parameter("补偿现有杂色", 100, 0, 100), 0.01)
    describe(g, "补偿现有杂色", "%")
    src, dest, rho = view.sampling(ref, a)
    existing = g.scale(g.vec("MULTIPLY", dest, dest), compensation)
    variance = g.vec("SUBTRACT", g.vec("MULTIPLY", src, src), existing)
    std = g.combine(*(g.op("SQRT", g.maximum(0, x)) for x in g.parts(variance)))
    # A single common component models the measured channel correlation.
    return std, ZERO, bw(g, rho)


def scatter(k):
    """Separable unit-variance 3 by 3 reconstruction at one grain cell."""
    uv = k["格点"]
    seed = k["随机"]
    w = k["扩散"]

    def rand(i, j):
        p = uv if i == j == 0 else k.vec("ADD", uv, (i, j, 0))
        return k.minus(k.white(p, seed), 0.5)

    axes = reduce(k.add, (rand(i, j) for i, j in ((-1, 0), (1, 0), (0, 1), (0, -1))))
    corners = reduce(k.add, (rand(i, j) for i in (-1, 1) for j in (-1, 1)))
    wt = k.mul(w, w)
    x = k.add(rand(0, 0), k.add(k.mul(axes, w), k.mul(corners, wt)))
    k.returns(颗粒=k.div(k.mul(x, 12**0.5), k.add(1.0, k.mul(2, wt))))


def synthesize(g, radii, aspect, soft, seed, clock, fade):
    """Use independent random streams, even when two channels share a radius."""
    pixels = g.vec("MULTIPLY", g.uv, (*g.size, 0.0))
    frame = g.op("FLOOR", clock)
    amount = g.mul(fade, g.frac(clock))
    # Normalize the cross-fade so that animation does not pulse in strength.
    norm = g.op("SQRT", g.add(g.mul(amount, amount), g.mul(g.inv(amount), g.inv(amount))))
    k = Kernel(g, "胶片 · 颗粒单元", {"格点": pixels, "随机": seed, "扩散": 0.1})
    scatter(k)
    out = []
    for i, (r, weight) in enumerate(zip(g.parts(radii), g.parts(soft))):
        size = g.combine(g.maximum(0.05, g.mul(r, aspect)), g.maximum(0.05, r), 1.0)
        uv = g.vec("FLOOR", g.vec("DIVIDE", pixels, size))
        random = g.add(frame, g.add(g.mul(seed, 113.0), i * 12347.0))
        a = k.call(RGB[i] + " · 当前颗粒", 格点=uv, 随机=random, 扩散=weight)[0]
        b = k.call(RGB[i] + " · 后一帧", 格点=uv, 随机=g.add(random, 1.0), 扩散=weight)[0]
        out.append(g.div(g.choose(amount, a, b), norm))
    return out


def couple(g, x, y, z, correlation):
    """Factor a unit diagonal covariance for the three random streams."""
    rg, rb, gb = g.parts(correlation)
    length = g.op("SQRT", g.maximum(0.0, g.inv(g.mul(rg, rg))))
    projection = g.div(g.minus(gb, g.mul(rg, rb)), g.maximum(0.00001, length))
    remain = g.inv(g.add(g.mul(rb, rb), g.mul(projection, projection)))
    v = g.add(g.mul(x, rg), g.mul(y, length))
    w = g.add(g.add(g.mul(x, rb), g.mul(y, projection)), g.mul(z, g.op("SQRT", g.maximum(0.0, remain))))
    return g.combine(x, v, w)


def apply(g, color):
    mode = g.option("混合模式", 1, ("胶片", "相乘", "相加", "滤色", "叠加"))
    describe(g, "混合模式", section="应用")
    tones = ("阴影", "中间调", "高光")
    common = [g.parameter(key, 1, 0, 10) for key in tones]
    pivot = g.parameter("中点", 0.5, 0.001, 0.999)
    describe(g, (*tones, "中点"), section="应用")
    balance = {}
    for channel in RGB:
        for i, region in enumerate(tones):
            name = channel + region
            balance[channel, region] = g.mul(common[i], g.parameter(name, 1, 0, 10))
            describe(g, name, section="通道平衡")
    result = []
    for channel, x, variation in zip(RGB, g.parts(g.color), g.parts(color)):
        value = g.clip(x)
        shadow = g.clip(g.inv(g.div(value, pivot)))
        light = g.clip(g.div(g.minus(value, pivot), g.inv(pivot)))
        middle = g.inv(g.add(shadow, light))
        response = reduce(
            g.add,
            (
                g.mul(balance[channel, label], weight)
                for label, weight in zip(tones, (shadow, middle, light))
            ),
        )
        d = g.mul(variation, response)
        film = g.mul(d, g.minus(1.5, value))
        multiply = g.mul(d, g.mul(2, value))
        screen = g.mul(g.inv(value), g.abs(d))
        overlay = g.mul(d, g.mul(4, g.mul(value, g.inv(value))))
        for i, variant in enumerate((multiply, d, screen, overlay), 2):
            film = g.choose(g.test(mode, i), film, variant)
        result.append(g.add(x, film))
    return g.combine(*result)


def build(g):
    view = grain_view.View(g)
    sigma, kernel, corr = matched(g, view) if g.kind == "MATCH_GRAIN" else stock(g)
    intensity = g.parameter("强度", 1, 0, 100)
    size = g.parameter("大小", 1, 0.1, 100)
    aspect = g.parameter("长宽比", 1, 0.01, 50)
    soft = g.parameter("柔和度", 0, 0, 1)
    describe(g, ("强度", "大小", "长宽比", "柔和度"), section="微调")

    def channel_values(label):
        names = [k + label for k in RGB]
        result = g.combine(*(g.parameter(key, 1, 0, 10) for key in names))
        describe(g, names, section="通道" + label)
        return result

    levels = channel_values("强度")
    radii = g.scale(channel_values("大小"), size)
    saturation = g.parameter("饱和度", 1, 0, 10)
    mono = g.checkbox("单色")
    tint = g.parameter("色调颜色", ONE)
    amount = g.mul(0.01, g.parameter("色调量", 0, 0, 100))
    describe(g, ("饱和度", "单色", "色调颜色", "色调量"), section="颜色")
    describe(g, "色调量", "%")
    seed = timefx.integer(g, "随机种子", 0, 0, 99)
    speed = g.parameter("动画速度", 1, 0, 100)
    smooth = g.checkbox("动画流畅")
    describe(g, ("随机种子", "动画速度", "动画流畅"), section="动画")
    weights = blend(g, soft, kernel, (0.85, 0.85, 0.85))
    clock = g.mul(g.mul(seconds(g), g.fps), speed)
    streams = synthesize(g, radii, aspect, weights, seed, clock, smooth)
    raw = couple(g, *streams, corr)
    grain = g.vec("MULTIPLY", raw, sigma)
    tinted = blend(g, saturation, bw(g, brightness(g, grain)), grain)
    varied = g.vec("MULTIPLY", tinted, levels)
    gray = bw(g, g.mul(streams[0], brightness(g, sigma)))
    combined = blend(g, mono, varied, gray)
    tone = blend(g, amount, ONE, tint)
    color = g.scale(g.vec("MULTIPLY", tone, combined), intensity)
    return view.output(apply(g, color))
