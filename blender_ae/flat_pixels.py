# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, in-memory measurements of a parallel-card precomposition.

These inputs inform motion, colour and noise analysis. The actual preview
and output remain the original animated EEVEE material at full resolution.
"""

import math
from collections import OrderedDict

import numpy as np

from . import (
    animation,
    color_stats,
    compositions,
    deform,
    engine,
    fill,
    film,
    fx_mix,
    materials,
    matte_pixels,
    mixmath,
    motion_field,
    paintdata,
    tone_scope,
)

STILLS = OrderedDict()
BUDGET = 48 * 1024 * 1024


def clear():
    STILLS.clear()


def identity(row):
    if not row or not row.source or row.kind != "FLAT" or row.stage:
        return None
    tree = materials.tree_for(row.obj)
    card = tree.nodes.get("BA.Flat") if tree else None
    if not card or not card.node_tree or not card.node_tree.get("bae_flat"):
        return None
    return ("art", row.source.session_uid, card.node_tree.session_uid)


def size(scene):
    return scene.render.resolution_x, scene.render.resolution_y


def dimensions(scene, width, height=None):
    w, h = size(scene)
    scale = min(1, width / w, (height or width) / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def picture(scene, at, dims, region=None):
    """Read a reduced frame or an unscaled crop, without changing the playhead."""
    return straight(Frame(scene, at, dims, region).render())


def position(row, at):
    channels = animation.channels(row)

    def value(label, default):
        if label not in channels:
            return default
        ch = channels[label]
        return tuple(v / ch.factor for v in paintdata.values(ch, at))

    x, y = value("P", (0, 0))[:2]
    sx, sy = value("S", (1, 1))[:2]
    ax, ay = value("A", (0, 0))[:2]
    angle = value("R", (0, 0, 0))[2]
    c, s = math.cos(angle), math.sin(angle)
    # M maps centred layer coordinates to canvas metres. The inverse is
    # the same scale, rotation, position and anchor used by flat.card.
    m = np.array([[c * sx, -s * sy, x], [s * sx, c * sy, y], [0, 0, 1]], dtype=np.float64)
    m[:2, 2] -= m[:2, :2] @ (ax, ay)
    return m, value("T", (1,))[0]


def plane(m, x, y):
    return tuple(np.float32(a) * x + np.float32(b) * y + np.float32(c) for a, b, c in m[:2])


def linear(data, image):
    if not image.is_float and image.colorspace_settings.name in {"sRGB", "sRGB - Texture"}:
        a = data[..., :3].clip(0, 1)
        data[..., :3] = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    if not (image.is_float and image.alpha_mode == "PREMUL"):
        data[..., :3] *= data[..., 3:4]
    return data


def still(im, limit):
    key = (im.session_uid, tuple(im.size), im.colorspace_settings.name, im.alpha_mode, im.filepath, limit)
    if key in STILLS and not im.is_dirty:
        STILLS.move_to_end(key)
        return STILLS[key]
    data = fill.source_data(im)
    h, w = data.shape[:2]
    stride = max(1, math.ceil(max(w, h) / limit))
    if stride > 1:
        data = (
            data[stride // 2 :: stride, stride // 2 :: stride].copy()
            if min(h, w) >= stride
            else data[::stride, ::stride].copy()
        )
    linear(data, im)
    if not im.is_dirty and data.nbytes <= BUDGET:
        STILLS[key] = data
        while sum(d.nbytes for d in STILLS.values()) > BUDGET:
            STILLS.popitem(last=False)
    return data


def rgba(row, at, limit):
    tree = materials.tree_for(row.obj)
    tex = tree.nodes.get("BA.Image")
    if not tex:
        ch = animation.Channel(row.obj, "color", "", (0, 1, 2), indexed=True)
        return np.array([[(*paintdata.values(ch, at), 1)]], np.float32)
    if not tex.image or min(tex.image.size) < 1:
        raise ValueError("图层素材离线")
    im = tex.image
    if row.kind == "MOVIE":
        index = film.frame_at(row.id_data, row, at)
        scale = min(1, limit / max(im.size))
        dims = tuple(max(1, round(v * scale)) for v in im.size)
        pixels = film.pixels(im, index, dims).astype(np.float32) * (1 / 255)
        return linear(pixels, im)
    return still(im, limit)


def sample(data, u, v):
    h, w = data.shape[:2]
    x = u * w - 0.5
    y = v * h - 0.5
    if (w, h) == (1, 1):
        return np.broadcast_to(data, (*x.shape, 4)).copy()
    # Compute the bilinear indices once for all four premultiplied channels.
    x = x.clip(0, w - 1)
    y = y.clip(0, h - 1)
    i, j = x.astype(np.int32), y.astype(np.int32)
    i1, j1 = np.minimum(i + 1, w - 1), np.minimum(j + 1, h - 1)
    fx = (x - i.astype(np.float32))[..., None]
    fy = (y - j.astype(np.float32))[..., None]
    a, b = data[j, i], data[j1, i]
    a += (data[j, i1] - a) * fx
    b += (data[j1, i1] - b) * fx
    return a + (b - a) * fy


def straight(data):
    result = data.copy()
    result[..., :3] /= np.where(data[..., 3:4] > 1e-7, data[..., 3:4], 1)
    return result


class Operations:
    funcs = {
        "ADD": np.add,
        "MULTIPLY": np.multiply,
        "SUBTRACT": np.subtract,
        "DIVIDE": np.divide,
        "MINIMUM": np.minimum,
        "MAXIMUM": np.maximum,
        "ABSOLUTE": np.abs,
        "SQRT": np.sqrt,
        "LESS_THAN": np.less,
        "GREATER_THAN": np.greater,
        "FLOOR": np.floor,
    }

    @classmethod
    def op(cls, name, *args):
        if name == "FRACT":
            return np.mod(args[0], 1.0)
        val = cls.funcs[name](*args)
        return val.astype(np.float32, copy=False)


def process(data, obj, at, coverage, exclude=None):
    """Apply closed masks and supported point operations at source pixels."""
    tree = materials.tree_for(obj)
    if not tree:
        return data
    read = color_stats.reader(tree, at)
    mask = matte_pixels.capture(obj, read)
    if mask:
        data *= coverage(mask)[..., None]
    values = None
    for fx in materials.effects(obj):
        if fx.mute:
            continue
        if exclude and exclude(fx):
            break
        if values is None:
            values = straight(data).reshape(-1, 4)
        weight = None
        if refs := fx_mix.refs(fx):
            local = matte_pixels.capture(obj, read, only=refs)
            weight = coverage(local) if local else np.ones(data.shape[:2], np.float32)
        tone_scope.process(values, fx, read, weight)
    if values is not None:
        values[:, :3] *= values[:, 3:4]
        return values.reshape(data.shape)
    return data


def mask_region(mask, dims, u, v):
    """Only rasterize the part of a local matte touched by the region."""
    w, h = dims
    x, y = (u * w - 0.5).clip(0, w - 1), (v * h - 0.5).clip(0, h - 1)
    l, r = int(x.min()), min(w, int(x.max()) + 2)
    a, b = int(y.min()), min(h, int(y.max()) + 2)
    weights = matte_pixels.alpha(mask, w, h, a, b, l, r)
    return motion_field.sample(weights, x - l, y - a)


class Frame:
    def __init__(self, scene, at, dims, region=None):
        self.scene, self.at = scene, at
        w, h = self.dims = dims
        left, bottom, right, top = region or (0, 0, w, h)
        self.w, self.h = right - left, top - bottom
        self.width = scene.bae.width
        self.height = self.width * engine.aspect(scene)
        self.px = (np.arange(left, right, dtype=np.float32)[None, :] + 0.5) / w
        self.py = (np.arange(bottom, top, dtype=np.float32)[:, None] + 0.5) / h
        self.x = (self.px - 0.5) * self.width
        self.y = (self.py - 0.5) * self.height
        self.cache = {}
        self.visiting = set()
        self.mattes = {r.matte_id for r in scene.bae.layers if r.matte_id}
        self.zero = np.zeros((self.h, self.w, 4), np.float32)

    def source(self, r):
        m, opacity = position(r, self.at)
        if opacity <= 0 or abs(np.linalg.det(m)) < 1e-9:
            return self.zero.copy()
        w, h = deform.bounds(r.obj)
        x, y = plane(np.linalg.inv(m), self.x, self.y)
        u, v = x / w + 0.5, y / h + 0.5
        inside = (u >= 0) & (v >= 0) & (u <= 1) & (v <= 1)
        if not inside.any():
            return self.zero.copy()
        tex = rgba(r, self.at, 2 * max(self.dims))
        data = sample(tex, u, v)
        data[~inside] = 0
        data = process(data, r.obj, self.at, lambda mask: mask_region(mask, self.dims, u, v))
        data[~inside] = 0
        data *= opacity
        return data

    def card(self, r):
        if r.name in self.cache:
            return self.cache[r.name]
        if r.name in self.visiting:
            raise ValueError("循环轨道遮罩")
        self.visiting.add(r.name)
        if r.first <= self.at < r.end:
            data = self.source(r)
            if matte := self.scene.bae.layers.get(r.matte_id):
                rgba = self.card(matte)
                weight = rgba[..., 3]
                if r.matte_mode.startswith("LUMA"):
                    weight = np.einsum(
                        "ijk,k->ij", rgba[..., :3], np.array((0.2126, 0.7152, 0.0722), np.float32)
                    )
                data *= (1 - weight if r.matte_mode.endswith("INV") else weight)[..., None]
        else:
            data = self.zero
        self.visiting.remove(r.name)
        if r.name in self.mattes:
            self.cache[r.name] = data
        return data

    def over(self, base, front, r, atop=False):
        if r.blend == "NORMAL":
            out = base * (1 - front[..., 3:4])
            if atop:
                out[..., :3] += front[..., :3] * base[..., 3:4]
                out[..., 3] = base[..., 3]
            else:
                out += front
            return out
        pos = (self.px * self.scene.render.resolution_x, self.py * self.scene.render.resolution_y, self.at)
        channels = mixmath.emit(
            r.blend, Operations, np.moveaxis(base, -1, 0), np.moveaxis(front, -1, 0), pos, atop=atop
        )
        return np.stack(channels, axis=2)

    def visible(self, row):
        return row.first <= self.at < row.end and compositions.permitted(self.scene, row)

    def render(self):
        data = self.zero
        for r, *children in mixmath.clusters(reversed(list(self.scene.bae.layers))):
            if not self.visible(r):
                continue
            group = self.card(r)
            for child in children:
                if self.visible(child):
                    group = self.over(group, self.card(child), child, True)
            data = self.over(data, group, r, r.preserve_alpha)
        return data


def vectors(a, b, t):
    """Map a destination pixel back to both endpoints, using the native
    layer transforms. For moving artwork also cover the old and new footprint
    so the ghost edges cannot linger at the two original positions."""
    rows = []
    for r in reversed(list(a.scene.bae.layers)):
        if r.kind in {"CAMERA", "SOUND", "NULL", "LIGHT", "FIELD"} or not (a.visible(r) or b.visible(r)):
            continue
        if not (a.visible(r) and b.visible(r)) or r.kind == "MOVIE" or r.matte_id or r.blend in mixmath.CUT:
            return None
        if any(not n.mute for n in materials.effects(r.obj)):
            return None
        mask = deform.mask_node(r.obj)
        if mask and animation.bag(mask.id_data):
            return None
        before, _ = position(r, a.at)
        after, _ = position(r, b.at)
        mid = before + (after - before) * t
        if abs(np.linalg.det(mid)) < 1e-8:
            return None
        rows.append((r, (after - before) @ np.linalg.inv(mid)))
    if not rows:
        return None
    out = np.ones((a.h, a.w, 4), np.float32)
    out[:, :, :2] = 0
    for r, d in rows:
        u, v = plane(d, a.x, a.y)
        u /= a.width
        v /= a.height
        if len(rows) == 1:
            out[..., 0], out[..., 1] = u, v
            continue
        first, last = a.card(r)[..., 3], b.card(r)[..., 3]
        x = (a.px - t * u) * a.w - 0.5
        y = (a.py - t * v) * a.h - 0.5
        inside = motion_field.sample(first, x, y)
        weight = np.maximum(np.maximum(first, last), inside)
        # Anti-aliasing needs the same warp in a one-pixel neighbourhood.
        pad = np.pad(weight, 1)
        for j in range(3):
            for i in range(3):
                np.maximum(weight, pad[j : j + a.h, i : i + a.w], out=weight)
        weight = np.clip(weight * 16, 0, 1)
        for target, value in zip((out[..., 0], out[..., 1]), (u, v)):
            target += weight * (value - target)
    return out


def luma(frame, weights):
    img = frame.render()
    # Include silhouette information, including black-on-transparent artwork.
    return (
        0.85 * np.einsum("ijk,k->ij", img[..., :3], np.array(weights, np.float32) / max(1, sum(weights)))
        + 0.15 * img[..., 3]
    )
