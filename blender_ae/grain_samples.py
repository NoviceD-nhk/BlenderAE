# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure source-grain statistics on selected areas, once per sampling setup."""

from dataclasses import dataclass

import numpy as np

from . import animation, fill, film, grain, references

COUNT = 10
SIGMA = "BA.SourceSigma"
DEST = "BA.DestSigma"
CORR = "BA.Correlation"
AUTO = "BA.AutoSample."
COMP = "BA.MatchSample."
LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


@dataclass
class Model:
    sigma: tuple
    rho: float
    centers: list


def fallback(count=COUNT):
    return [((i % 4 + 0.5) / 4, (i // 4 + 0.5) / 3) for i in range(count)]


def centers(w, h, size):
    """Cover a frame with candidates, including compact sources."""

    def axis(n):
        number = min(12, max(4, round(n / size)))
        side = min(n * 0.5, size * 0.5 + 0.5)
        return np.linspace(side, n - side, number)

    return [(x / w, y / h) for y in axis(h) for x in axis(w)]


def bounds(w, h, xy, size):
    x, y = xy
    left = max(0, min(w - size, round(x * w - size * 0.5)))
    bottom = max(0, min(h - size, round(y * h - size * 0.5)))
    return left, bottom, min(w, left + size), min(h, bottom + size)


def region(pic, xy, size, linear):
    h, w = pic.shape[:2]
    left, bottom, right, top = bounds(w, h, xy, size)
    data = pic[bottom:top, left:right]
    if min(data.shape[:2]) < 3:
        return None
    if data.dtype == np.uint8:
        data = data.astype(np.float32) * (1 / 255)
    if not np.isfinite(data).all() or np.mean(data[..., 3] < 0.95) > 0.02:
        return None
    rgb = data[..., :3]
    if not linear:
        rgb = np.where(rgb <= 0.04045, rgb / 12.92, ((np.maximum(rgb, 0) + 0.055) / 1.055) ** 2.4)
    return rgb


def automatic(pic, count, size, linear):
    """Prefer exposed, untextured areas distributed across tone and space."""
    h, w = pic.shape[:2]
    options = []
    for xy in centers(w, h, size):
        patch = region(pic, xy, min(size, 64), linear)
        if patch is None:
            continue
        y = patch @ LUMA
        level = float(y.mean())
        clipped = float(np.mean((y < 0.001) | (y > 0.99)))
        # Coarse gradients penalize scene detail without preferring a blank
        # patch just because the noise is smaller in it.
        a, b = y.shape
        stride = max(1, min(a, b) // 4)
        local = (
            y[: a // stride * stride, : b // stride * stride]
            .reshape(a // stride, stride, b // stride, stride)
            .mean((1, 3))
        )
        score = 3 * clipped + 5 * float(np.std(local)) + 0.15 * abs(level - 0.45)
        options.append((score, xy, level))
    chosen = []
    while options and len(chosen) < count:

        def score(s):
            penalty, x, l = s
            for _, p, v in chosen:
                dx, dy = (x[0] - p[0]) * w, (x[1] - p[1]) * h
                distance = (dx * dx + dy * dy) ** 0.5 / size
                penalty += max(0, 1.05 - distance) * 0.8 + 0.007 / (0.12 + abs(v - l))
            return penalty

        chosen.append(options.pop(min(range(len(options)), key=lambda i: score(options[i]))))
    return [xy for _, xy, _ in chosen]


def measure(pic, count, size, points=None, linear=True):
    if pic is None:
        return Model((0.0, 0.0, 0.0), 0.0, [])
    sample = automatic(pic, count, size, linear) if points is None else points[:count]
    return summarize(sample, lambda xy: region(pic, xy, size, linear))


def summarize(sample, patch):
    bands = []
    picked = []
    for xy in sample:
        rgb = patch(xy)
        if rgb is None:
            continue
        # A normalized diagonal high-pass cancels constant and linear light
        # gradients. The median rejects the isolated contours which remain.
        dy = rgb[1:] - rgb[:-1]
        detail = (dy[:, 1:] - dy[:, :-1]) * 0.5
        bands.append(detail.reshape(-1, 3))
        picked.append(xy)
    if not bands:
        return Model((0.0, 0.0, 0.0), 0.0, [])
    values = np.concatenate(bands)
    sigma = np.median(np.abs(values), axis=0) / 0.67448975
    normalized = np.clip(values / np.maximum(1e-6, sigma), -2, 2)
    covariance = normalized.T @ normalized
    power = np.sqrt(np.maximum(covariance.diagonal(), 0.000001))
    corr = covariance / (power[:, None] * power)
    rho = float(np.clip((corr[0, 1] + corr[0, 2] + corr[1, 2]) / 3, 0, 1))
    return Model(tuple(float(v) for v in np.minimum(sigma, 2.0)), rho, picked)


def read(im, index):
    if not im:
        return None, True
    if isinstance(index, str):
        from . import exr

        with exr.Book(index) as book:
            return book.pack(book.beauty), True
    pixels = film.pixels(im, index) if index >= 0 else fill.source_data(im)
    return pixels, im.is_float or im.colorspace_settings.name not in {"sRGB", "sRGB - Texture"}


@dataclass
class Artwork:
    scene: object
    at: float
    key: tuple

    def measure(self, count, size, points):
        from . import flat_pixels

        dims = flat_pixels.size(self.scene)
        thumb = flat_pixels.dimensions(self.scene, 640)
        if dims == thumb:
            return measure(flat_pixels.picture(self.scene, self.at, dims), count, size, points)
        if points is None:
            # Locate smooth areas at low resolution. Measure the actual noise
            # at 1:1 since rescaling before filtering would remove high frequencies.
            pic = flat_pixels.picture(self.scene, self.at, thumb)
            points = automatic(pic, count, max(5, round(size * max(thumb) / max(dims))), True)

        def patch(xy):
            rect = bounds(*dims, xy, size)
            crop = flat_pixels.picture(self.scene, self.at, dims, rect)
            return region(crop, (0.5, 0.5), size, True)

        return summarize(points[:count], patch)


def source(scene, row, at):
    from . import compositions, flat_pixels

    if row and row.first <= at < row.end and (art := flat_pixels.identity(row)):
        return Artwork(row.source, compositions.sample(scene, row, at), art)
    return grain.source(scene, row, at)


def update(scene, row, fx):
    t = fx.node_tree
    inputs = fx.inputs
    if not all(inputs.get(k) for k in ("源帧", "样本数量", "样本大小", "样本选择")):
        return
    # Called in frame_change_pre. Blender has not yet refreshed the socket
    # defaults for this frame, so evaluate keyed sample positions explicitly.
    bag = animation.bag(fx.id_data)
    curves = {(f.data_path, f.array_index): f for f in bag.fcurves if not f.mute} if bag else {}

    def current(s, i=0):
        f = curves.get((s.path_from_id("default_value"), i)) if curves else None
        if f is not None:
            return f.evaluate(scene.frame_current_final)
        return s.default_value[i] if s.type == "VECTOR" else s.default_value

    at = max(0, round(current(inputs["源帧"]))) or row.first
    count = min(COUNT, max(1, round(current(inputs["样本数量"]))))
    size = min(256, max(16, round(current(inputs["样本大小"]))))
    manual = round(current(inputs["样本选择"])) == 2
    w, h = row.obj.get("bae_size", (1.0, 1.0))
    pts = [inputs.get(f"样本 {i + 1}") for i in range(COUNT)]
    coords = [(current(s) / w + 0.5, current(s, 1) / h + 0.5) if s else (0.5, 0.5) for s in pts]
    target = source(scene, row, at)
    src = target
    matching = fx.get("kind") == "MATCH_GRAIN"
    if matching:
        uid = references.uid(fx, 0)
        ref = row if uid == references.LOCAL else scene.bae.layers.get(uid)
        src = source(scene, ref, at)

    def stamp(data):
        if isinstance(data, Artwork):
            return data.key, data.at
        im, index = data
        return (
            (im.session_uid, im.filepath, tuple(im.size), im.colorspace_settings.name, index)
            if im
            else None
        )

    signature = repr(
        (stamp(src), stamp(target) if matching else None, count, size, coords[:count] if manual else None)
    )
    if t.get("bae_data_key") == signature:
        return

    def analyze(data, points=None):
        if isinstance(data, Artwork):
            try:
                return data.measure(count, size, points), True
            except (ValueError, RuntimeError, OSError, KeyError, IndexError):
                return measure(None, count, size), False
        pixels, linear = read(*data)
        return measure(pixels, count, size, points, linear), pixels is not None

    model, available = analyze(src, coords if manual else None)
    if n := t.nodes.get(SIGMA):
        # Procedural inputs without accessible pixels use the default strength.
        sig = (0.03,) * 3 if not matching and not available else model.sigma
        n.outputs[0].default_value = (*sig, 1)
    if n := t.nodes.get(CORR):
        n.outputs[0].default_value = model.rho

    def position(prefix, points):
        for i in range(COUNT):
            if n := t.nodes.get(prefix + str(i)):
                x, y = points[i] if i < len(points) else (-2.0, -2.0)
                n.inputs[0].default_value = x
                n.inputs[1].default_value = y

    if not manual:
        guides = model.centers if available else fallback(count)
        position(AUTO, guides)
        # Seed the editable points once. Switching back to automatic later
        # must leave manual edits and keyframes intact.
        if not fx.get("bae_grain_ready"):
            for s, (x, y) in zip(pts, guides):
                if (
                    s
                    and tuple(s.default_value) == (0.0, 0.0, 0.0)
                    and not any((s.path_from_id("default_value"), i) in curves for i in (0, 1))
                ):
                    s.default_value = ((x - 0.5) * w, (y - 0.5) * h, 0)
            if guides and available:
                fx["bae_grain_ready"] = True
    if matching:
        other = model if not manual and src == target else analyze(target)[0]
        if n := t.nodes.get(DEST):
            n.outputs[0].default_value = (*other.sigma, 1.0)
        position(COMP, other.centers)
    t["bae_data_key"] = signature
    t.update_tag()
