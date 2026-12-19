# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure noise once on the layer's in-frame. Synthesize it in EEVEE."""

import numpy as np

from . import fill, film, materials, references
from .effect_time import seconds
from .photofx import point, to_uv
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


def build(g):
    g.t["bae_local_data"] = "GRAIN"
    ref, alpha = references.reference(g, "杂色源图层", optional=True)
    viewing = g.option("查看模式", 5, ("杂色样本", "补偿样本", "预览", "混合遮罩", "最终输出"))
    compensation = g.mul(g.parameter("补偿现有杂色", 100, 0, 100), 0.01)
    intensity = g.mul(g.parameter("强度", 100, 0, 500), 0.01)
    size = g.parameter("大小", 1, 0.1, 100)
    aspect = g.parameter("纵横比", 1, 0.01, 50)
    saturation = g.mul(g.parameter("饱和度", 100, 0, 400), 0.01)
    mono = g.checkbox("单色")
    speed = g.parameter("动画速度", 1, 0, 100)
    seed = g.parameter("随机种子", 0, -32768, 32768)
    center = to_uv(g, point(g, "预览中心"))
    length = g.parameter("预览大小", 200, 2, 8192)
    mix = g.inv(g.mul(g.parameter("与原始图像混合", 0, 0, 100), 0.01))
    describe(g, ("强度", "补偿现有杂色", "饱和度", "与原始图像混合"), "%")
    describe(g, ("预览中心", "预览大小"), section="预览区域")
    describe(g, "预览大小", "px")
    levels = []
    for key, label in zip(LEVELS, ("源杂色", "已有杂色")):
        n = g.make("RGB")
        n.name = key
        n.label = label
        n.outputs[0].default_value = (0, 0, 0, 1)
        levels.append(g.vec("MULTIPLY", n.outputs[0], n.outputs[0]))
    a = g.make("Value")
    a.name = CHROMA
    a.label = "通道相关度"
    rho = a.outputs[0]
    variance = g.vec("SUBTRACT", levels[0], g.scale(levels[1], compensation))
    std = g.combine(*(g.op("SQRT", g.maximum(0, x)) for x in g.parts(variance)))
    pix = g.vec("MULTIPLY", g.uv, (*g.size, 0))
    tile = g.vec("FLOOR", g.vec("DIVIDE", pix, g.combine(g.mul(size, aspect), size, 1)))
    time = g.add(seed, g.op("FLOOR", g.mul(g.mul(seconds(g), g.fps), speed)))

    # Average two independent uniform variates for a symmetric triangular
    # distribution with unit variance; match shared and per-channel noise.
    def random(s):
        return g.white(tile, g.add(time, s), True)

    white = g.scale(g.vec("SUBTRACT", g.vec("ADD", random(19), random(57)), (1, 1, 1)), 6**0.5)
    gray = g.mul(g.minus(g.add(g.white(tile, time), g.white(tile, g.add(time, 93))), 1), 6**0.5)
    noise = g.vec(
        "ADD",
        g.scale(white, g.op("SQRT", g.inv(rho))),
        g.scale(g.combine(gray, gray, gray), g.op("SQRT", rho)),
    )
    noise = g.vec("MULTIPLY", noise, std)
    luminance = g.make("RGBToBW", noise).outputs[0]
    color = g.mix(g.mul(saturation, g.inv(mono)), luminance, noise)
    xy = g.vec("SUBTRACT", g.uv, center)
    u, v = g.parts(g.vec("ABSOLUTE", g.vec("MULTIPLY", xy, (*g.size, 0))))[:2]
    preview = g.op("LESS_THAN", g.maximum(u, v), g.mul(length, 0.5))
    amount = g.mul(mix, g.choose(g.test(viewing, 3), 1, preview))
    result = g.vec("ADD", g.color, g.scale(color, g.mul(amount, intensity)))
    result = g.mix(g.test(viewing, 4), result, amount)
    x, y = g.parts(g.vec("FRACTION", g.scale(g.uv, GRID)))[:2]
    dist = g.maximum(g.abs(g.minus(x, 0.5)), g.abs(g.minus(y, 0.5)))
    edge = g.op("LESS_THAN", g.abs(g.minus(dist, 0.225)), 0.025)
    show_source = g.test(viewing, 1)
    samples = g.mix(edge, g.mix(show_source, g.color, ref), (1, 0.24, 0.02))
    g.opacity = g.choose(show_source, g.opacity, alpha)
    return g.mix(g.op("LESS_THAN", viewing, 2.5), result, samples)
