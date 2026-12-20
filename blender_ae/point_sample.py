# SPDX-License-Identifier: GPL-3.0-or-later
"""Alpha-weighted local sampling of video, artwork and stills with layer effects."""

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


def block(image, left, bottom, right, top):
    """Read only the texels under the sample box, even on a large still."""
    from . import flat_pixels

    width = image.size[0]
    nc = image.channels
    pixels = image.pixels
    out = np.ones((top - bottom, right - left, 4), np.float32)
    for j, y in enumerate(range(bottom, top)):
        start = (y * width + left) * nc
        values = np.asarray(pixels[start : start + (right - left) * nc], np.float32).reshape(-1, nc)
        if nc < 3:
            out[j, :, :3] = values[:, :1]
            if nc == 2:
                out[j, :, 3] = values[:, 1]
        else:
            out[j, :, :nc] = values
    return flat_pixels.linear(out, image)


def area(row, frame, ident, u, v, radius):
    from . import compositions, film, flat_pixels, layerfx, matte_pixels

    obj = row.obj
    tree = materials.tree_for(obj)
    node = tree.nodes.get("BA.Image") if tree else None
    image = node.image if node else None
    movie = None
    scene = row.id_data
    if row.kind == "FLAT":
        if not flat_pixels.identity(row):
            return [0.0] * 4
        w, h = flat_pixels.size(row.source)
        at = compositions.sample(scene, row, frame)
    elif image:
        w, h = image.size
        if row.kind == "MOVIE":
            movie = film.pixels(image, film.frame_at(scene, row, frame))
            h, w = movie.shape[:2]
    elif row.kind == "SOLID":
        delta = layerfx.pixel_size(obj)
        w, h = (max(1, round(x / delta)) for x in obj.get("bae_size"))
        color = animation.Channel(obj, "color", "颜色", indices=(0, 1, 2), indexed=True)
        solid = np.array([*value(color, frame), 1], np.float32)
    else:
        return [0.0] * 4
    cx, cy = u * w, v * h
    left, right = max(0, math.floor(cx - radius)), min(w, math.ceil(cx + radius))
    bottom, top = max(0, math.floor(cy - radius)), min(h, math.ceil(cy + radius))
    if right <= left or top <= bottom:
        return [0.0] * 4

    # A colour can drive a fill on the very same layer. Stop immediately
    # before its first consumer so scrubbing cannot introduce feedback.
    blocked = (
        tuple(fc.data_path for fc in tree.animation_data.drivers if expressions.binding(fc) == (obj, ident))
        if tree.animation_data
        else ()
    )

    def excluded(n):
        return bool(blocked and any(path.startswith(n.path_from_id() + ".") for path in blocked))

    dx = np.arange(left, right, dtype=float)
    wx = np.minimum(dx + 1, cx + radius) - np.maximum(dx, cx - radius)
    total = np.zeros(4, float)
    stride = max(1, 131072 // (right - left))
    for start in range(bottom, top, stride):
        stop = min(top, start + stride)
        rect = (left, start, right, stop)
        if row.kind == "FLAT":
            data = flat_pixels.Frame(row.source, at, (w, h), rect).render()
        elif movie is not None:
            data = flat_pixels.linear(movie[start:stop, left:right].astype(np.float32) * (1 / 255), image)
        elif image:
            data = block(image, *rect)
        else:
            data = np.broadcast_to(solid, (stop - start, right - left, 4)).copy()
        data = flat_pixels.process(
            data,
            obj,
            frame,
            lambda mask: matte_pixels.alpha(mask, w, h, start, stop, left, right),
            excluded,
        )
        dy = np.arange(start, stop, dtype=float)
        wy = np.minimum(dy + 1, cy + radius) - np.maximum(dy, cy - radius)
        total += np.einsum("i,j,ijc->c", wy, wx, data, dtype=float)
    total[:3] /= max(total[3], 1e-12)
    total[3] /= (2 * radius) ** 2
    return total.tolist()


def value(ch, frame):
    values = ch.values()
    if frame is not None:
        for curve in ch.fcurves():
            values[curve.array_index] = curve.evaluate(frame)
    return values


def refresh(obj, frame, row=None):
    if not row:
        from . import references

        scene = references.scene_of(obj)
        row = scene.bae.layers.get(obj.get("bae_id", "")) if scene else None
        if not row:
            return
    at = row.id_data.frame_current_final if frame is None else frame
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
        try:
            r = max(0.5, value(size, frame)[0])
            color = area(row, at, ident, x / w + 0.5, y / h + 0.5, r)
        except (OSError, ValueError, RuntimeError, KeyError, IndexError) as error:
            if obj.get("bae_sample_error") != str(error):
                print("Blender AE · 取样失败", row.title, error)
                obj["bae_sample_error"] = str(error)
            color = [0.0] * 4
        else:
            if "bae_sample_error" in obj:
                del obj["bae_sample_error"]
        if max(abs(v - obj[key][i]) for i, v in enumerate(color)) > 1e-6:
            obj[key][:] = color
            obj.update_tag()


def create(scene, row):
    if not row or not row.obj or row.kind not in {"IMAGE", "PSD", "SOLID", "MOVIE", "FLAT"} or row.stage:
        raise ValueError("请选择图片、视频、PSD、纯色层或独立平面预合成")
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
    refresh(obj, None, row)
    return item
