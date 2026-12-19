# SPDX-License-Identifier: GPL-3.0-or-later
"""Four-connected, non-destructive paint fill on original layer pixels."""

import math

import numpy as np

from . import channels, materials, paintdata
from .photofx import point, to_uv
from .projector import combine_over, describe, inside

SEED = "填充点"


def flood(matches, x, y):
    """Fill runs touching the seed; avoid a Python object per selected pixel."""
    h, w = matches.shape
    dst = np.zeros_like(matches)
    if not matches[y, x]:
        return dst
    if matches.all():
        return matches.copy()
    spans = {}
    stack = [(x, y)]
    while stack:
        x, y = stack.pop()
        if dst[y, x]:
            continue
        if y not in spans:
            line = matches[y]
            ends = np.flatnonzero(line[1:] != line[:-1]) + 1
            spans[y] = np.concatenate(([0], ends, [w]))
        edges = spans[y]
        j = edges.searchsorted(x, side="right")
        l, r = edges[j - 1], edges[j]
        dst[y, l:r] = True
        for yy in (y - 1, y + 1):
            if not 0 <= yy < h:
                continue
            new = matches[yy, l:r] & ~dst[yy, l:r]
            if new[0]:
                stack.append((l, yy))
            for k in np.flatnonzero(~new[:-1] & new[1:]):
                stack.append((l + k + 1, yy))
    return dst


def box_sum(mask, radius):
    if radius <= 0:
        return mask
    # Two 1-D sliding sums. Limit temporary storage to narrow strips on UHD
    # images, keeping the cumulative sums local enough for float precision.
    data = mask
    length = 2 * radius + 1
    for _ in range(2):
        h, w = data.shape
        out = np.empty((w, h), np.float32)
        for j in range(0, h, 128):
            block = np.pad(data[j : j + 128], ((0, 0), (radius + 1, radius)), mode="edge")
            run = np.cumsum(block, axis=1, dtype=np.float64)
            out[:, j : j + 128] = ((run[:, length:] - run[:, :-length]) / length).T
        data = out
    return data


def edges(inside, stroke, soft, radius, width):
    mask = inside.astype(np.float32)
    if stroke == 1:
        return mask
    if stroke == 2:
        return 0.64 * mask + 0.36 * box_sum(mask, 1)
    if stroke == 3:
        if soft < 0.01:
            return mask
        for _ in range(3):
            mask = box_sum(mask, max(1, round(soft * 0.53)))
        return mask
    k = round(width * 0.5 if stroke == 6 else radius)
    if k < 1:
        return mask
    density = box_sum(mask, k)
    outer = density > 0
    inner = density >= 1
    return (outer if stroke == 4 else inner if stroke == 5 else outer & ~inner).astype(np.float32)


def source_data(image):
    w, h = image.size
    values = np.empty((h, w, image.channels), np.float32)
    image.pixels.foreach_get(values.ravel())
    if image.channels == 4:
        return values
    out = np.ones((h, w, 4), np.float32)
    if image.channels < 3:
        out[..., :3] = values[..., :1]
        if image.channels == 2:
            out[..., 3] = values[..., 1]
    else:
        out[..., :3] = values[..., :3]
    return out


def matching(picture, x, y, mode, tol):
    a = picture[..., 3]
    if mode == 3:
        return (a <= tol) & (a[y, x] <= tol)
    if mode == 4:
        return (a >= 1 - tol) & (a[y, x] >= 1 - tol)
    if mode == 5:
        return np.abs(a - a[y, x]) <= tol
    valid = np.ones(a.shape, dtype=bool)
    for i in range(4 if mode == 1 else 3):
        v = picture[..., i]
        valid &= np.abs(v - v[y, x]) <= tol
    return valid


def update(scene, row, fx):
    t = fx.node_tree
    dataset = paintdata.bank(t)
    controls = paintdata.channels(fx)
    labels = (SEED, "填充选择器", "容差", "描边", "羽化柔和度", "扩展半径", "描边宽度")
    if not dataset or any(name not in controls for name in labels):
        return
    frame = scene.frame_current_final
    xy, *rest = [paintdata.values(controls[name], frame) for name in labels]
    mode, tolerance, stroke, soft, radius, width = [v[0] for v in rest]
    mode, stroke = round(mode), round(stroke)
    src = materials.tree_for(row.obj).nodes.get("BA.Image")
    image = src.image if src else None
    w, h = image.size if image else (1, 1)
    if w < 1 or h < 1:
        return
    rect = row.obj["bae_size"]
    x, y = [math.floor(size * (0.5 + v / length)) for v, length, size in zip(xy, rect, (w, h))]
    video = image and image.source == "MOVIE"
    if video:
        from . import film

        index = film.frame_at(scene, row, frame)
    else:
        index = -1
    key = repr(
        (
            index,
            image.as_pointer() if image else 0,
            image.get("bae_exr_path", "") if image else "",
            w,
            h,
            x,
            y,
            mode,
            tolerance,
            stroke,
            soft,
            radius,
            width,
        )
    )
    if t.get("bae_data_key") == key and dataset.has_data:
        return
    out = np.zeros((h, w, 4), np.float32)
    if 0 <= x < w and 0 <= y < h:
        if video:
            buffer = film.pixels(image, index).astype(np.float32) / 255.0
            if buffer.shape[:2] != (h, w):
                raise ValueError("视频尺寸和图层不符")
        else:
            buffer = source_data(image) if image else np.ones((1, 1, 4), np.float32)
        if image and image.is_float and image.alpha_mode == "PREMUL":
            buffer[..., :3] /= np.maximum(0.000001, buffer[..., 3:4])
        match = matching(buffer, x, y, mode, tolerance / 255)
        del buffer
        data = match if mode == 5 else flood(match, x, y)
        out[..., 0] = edges(data, stroke, soft, radius, width)
        out[..., 1] = match
    out[..., 3] = 1
    paintdata.store(dataset, out, pack=not video and not row.obj.get("bae_exr_sequence"))
    t["bae_data_key"] = key


def build(g):
    src = materials.tree_for(g.obj).nodes.get("BA.Image")
    if not g.obj.get("bae_size") or (src and (not src.image or src.image.source == "SEQUENCE")) or g.flat:
        raise ValueError("油漆桶读取图片、分层 PSD、视频或纯色的原始像素")
    g.t["bae_local_data"] = "FILL"
    coord = point(g, SEED)
    mode = g.option("填充选择器", 1, ("颜色和 Alpha", "直接颜色", "透明", "不透明", "Alpha 通道"))
    g.parameter("容差", 15, 0, 255)
    threshold = g.checkbox("查看阈值")
    g.option("描边", 2, ("无", "抗锯齿", "羽化", "扩展", "收缩", "描边"))
    g.parameter("羽化柔和度", 3, 0, 512)
    g.parameter("扩展半径", 2, 0, 512)
    g.parameter("描边宽度", 2, 0, 1024)
    ink = g.parameter("填充颜色", (1, 0, 0))
    opacity = channels.opacity(g, "不透明度", 100)
    mix = g.option("混合模式", 1, tuple(label for label, _ in channels.MIXES))
    describe(g, ("羽化柔和度", "扩展半径", "描边宽度"), "px")
    describe(g, "不透明度", "%")
    bank = paintdata.texture("油漆桶 · 连通范围", 1, 1, False)
    hit, allowed, _ = g.parts(paintdata.read(g, bank, g.uv))
    valid = g.mul(inside(g, to_uv(g, coord)), inside(g, g.uv))
    fill = g.mul(valid, g.mul(hit, opacity))
    color = channels.blend(g, mix, g.color, ink)
    result, alpha = combine_over(g, color, fill, g.color, g.opacity)
    straight = g.test(mode, 2)
    result = g.mix(straight, result, g.mix(fill, g.color, color))
    g.opacity = g.choose(threshold, g.choose(straight, alpha, g.opacity), inside(g, g.uv))
    return g.mix(threshold, result, channels.rgb(g, allowed))
