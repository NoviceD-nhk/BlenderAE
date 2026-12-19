# SPDX-License-Identifier: GPL-3.0-or-later
"""Source pixels for the sample-image expression control; no render callback."""

import math

import numpy as np

from . import animation, expressions, materials

PRESET = "P07.13"
FLAG = "bae_has_sampling"


class SamplePoint(animation.Channel):
    def set(self, index, shown):
        super().set(index, shown)
        refresh(self.owner, None)


def fields(obj, ident):
    key = expressions.PREFIX + ident
    yield (
        f"ctrl:{ident}:point",
        SamplePoint(obj, key + "_point", "中心点", (0, 1), indexed=True, custom=True, unit="m"),
    )
    yield (
        f"ctrl:{ident}:radius",
        SamplePoint(obj, key + "_radius", "半径", custom=True, lower=0.5, step=0.5, unit="px"),
    )


def area(image, u, v, radius):
    w, h = image.size
    cx, cy = u * w, v * h
    left, right = max(0, math.floor(cx - radius)), min(w, math.ceil(cx + radius))
    bottom, top = max(0, math.floor(cy - radius)), min(h, math.ceil(cy + radius))
    if right <= left or top <= bottom:
        return [0.0, 0.0, 0.0, 0.0]
    # Weight partially covered pixels, average alpha first, and unpremultiply
    # at the end. Slice only the requested rows. Avoid reading an entire 8K
    # image when the user only needs the colour under one point.
    dx = np.arange(left, right, dtype=float)
    wx = np.minimum(dx + 1, cx + radius) - np.maximum(dx, cx - radius)
    total = np.zeros(4, float)
    pixels = image.pixels
    nc = image.channels
    for y in range(bottom, top):
        start = (y * w + left) * nc
        raw = np.asarray(pixels[start : start + (right - left) * nc]).reshape((-1, nc))
        rgba = np.ones((right - left, 4))
        if nc < 3:
            rgba[:, :3] = raw[:, :1]
            if nc == 2:
                rgba[:, 3] = raw[:, 1]
        else:
            rgba[:, :nc] = raw
        if image.alpha_mode != "PREMUL" or not image.is_float:
            rgba[:, :3] *= rgba[:, 3:4]
        dy = min(y + 1, cy + radius) - max(y, cy - radius)
        total += dy * (wx @ rgba)
    total[:3] /= max(total[3], 1e-12)
    total[3] /= (2 * radius) ** 2
    return total.tolist()


def value(ch, frame):
    values = ch.values()
    if frame is not None:
        for curve in ch.fcurves():
            values[curve.array_index] = curve.evaluate(frame)
    return values


def refresh(obj, frame):
    tree = materials.tree_for(obj)
    node = tree.nodes.get("BA.Image") if tree else None
    image = node.image if node else None
    w, h = obj.get("bae_size", (1, 1))
    if w <= 0 or h <= 0:
        return
    for entry in expressions.stack(obj):
        if entry.get("preset") != PRESET:
            continue
        ident = entry["id"]
        key = expressions.PREFIX + ident
        (_, pos), (_, size) = fields(obj, ident)
        x, y = value(pos, frame)
        if image and image.size[0] and image.size[1]:
            r = max(0.5, value(size, frame)[0])
            color = area(image, x / w + 0.5, y / h + 0.5, r)
        elif abs(x) < w * 0.5 and abs(y) < h * 0.5:
            color = value(
                animation.Channel(obj, "color", "颜色", indices=(0, 1, 2, 3), indexed=True), frame
            )
        else:
            color = [0.0, 0.0, 0.0, 0.0]
        if max(abs(v - obj[key][i]) for i, v in enumerate(color)) > 1e-6:
            obj[key][:] = color
            obj.update_tag()


def create(scene, row):
    if not row or not row.obj or row.kind not in {"IMAGE", "PSD", "SOLID"}:
        raise ValueError("样本图像表达式支持图片、PSD 和纯色层，读取原始图像")
    obj = row.obj
    item = expressions.create(scene, row, "E08.03", "样本图像表达式")
    item.pop("rename", None)
    item["preset"] = PRESET
    ident = item["id"]
    key = expressions.PREFIX + ident
    obj[key + "_point"] = [0.0, 0.0]
    obj[key + "_radius"] = 0.5
    obj[FLAG] = True
    expressions.save(obj, [*expressions.stack(obj)[:-1], item])
    refresh(obj, None)
    return item
