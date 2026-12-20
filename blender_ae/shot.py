# SPDX-License-Identifier: GPL-3.0-or-later
"""Track a shot forwards and backwards and derive a smooth, editable frame warp."""

import base64
import io
from collections import OrderedDict

import numpy as np

from . import feature_track as ft

GRID = (7, 5)
CACHE = OrderedDict()


def grid(shape, size):
    y, x = np.meshgrid(np.linspace(0, size[1], shape[1]), np.linspace(0, size[0], shape[0]), indexing="ij")
    return np.c_[x.ravel(), y.ravel()]


def field(step, size):
    """Fit local deviations from the dominant projective motion to a coarse grid."""
    layout = grid(GRID, size)
    if len(step.a) < 5:
        return np.zeros_like(layout)
    d = step.b - ft.project(step.h, step.a)
    sigma = max(size) / 7
    dist2 = np.sum((layout[:, None, :] - step.a) ** 2, axis=2)
    weight = np.exp(-0.5 * dist2 / sigma**2) * np.exp(-np.sum(d * d, axis=1) / 36.0)
    return weight @ d / (1.0 + weight.sum(axis=1, keepdims=True))


ROWS = 21


def row_motion(step, size):
    """Robust residual motion along scan lines, separate from the global model."""
    if len(step.a) < 10:
        return np.zeros((ROWS, 2))
    residual = step.b - ft.project(step.h, step.a)
    delta = (np.linspace(0, 1, ROWS)[:, None] - step.a[:, 1] / size[1]) * (ROWS - 1)
    spatial = np.exp(-0.5 * (delta / 0.9) ** 2)
    # Suppress moving foreground tracks and support poorly textured borders
    # with their nearest valid rows. A local linear fit reduces border bias.
    prior = 1 / (1 + np.sum(residual**2, axis=1) / 32)
    weights = spatial * prior
    for _ in range(2):
        mass = weights.sum(axis=1) + 0.025
        mean = weights @ residual / mass[:, None]
        slope = (weights * delta).sum(axis=1) / mass
        centered = delta - slope[:, None]
        gradient = (weights * centered) @ residual / ((weights * centered**2).sum(axis=1)[:, None] + 0.08)
        estimate = mean - gradient * slope[:, None]
        deviation = residual[None] - estimate[:, None] - gradient[:, None] * delta[..., None]
        weights = spatial * prior / (1 + np.sum(deviation**2, axis=-1) * 0.25)
    return estimate


def field_size(mesh):
    return GRID[0], len(mesh) // GRID[0]


def dense_local(local, rows):
    """Interpolate the small spatial mesh to the scan-line fit."""
    nx, ny = GRID
    at = np.linspace(0, ny - 1, rows)
    base = np.minimum(np.floor(at).astype(int), ny - 2)
    f = (at - base)[None, :, None, None].astype(np.float32)
    field = local.reshape(-1, ny, nx, 2)
    return field[:, base] * (1 - f) + field[:, base + 1] * f


def sample_field(mesh, xy, size):
    nx, ny = field_size(mesh)
    loc = ((xy / size) * np.array((nx - 1, ny - 1))).clip((0.0, 0.0), (nx - 1.000001, ny - 1.000001))
    cell = np.floor(loc).astype(int)
    tx, ty = (loc - cell).T
    base = cell[:, 0] + nx * cell[:, 1]
    lower = (1 - tx[:, None]) * mesh[base] + tx[:, None] * mesh[base + 1]
    upper = (1 - tx[:, None]) * mesh[base + nx] + tx[:, None] * mesh[base + nx + 1]
    return lower + (upper - lower) * ty[:, None]


class Analysis:
    """Store solve data in source-frame order. The composition clock remains independent."""

    def __init__(
        self, size, first, last, reference, polygon=None, tangents=None, details=False, depth=False, model=3
    ):
        n = last - first + 1
        self.first, self.n, self.size = first, n, tuple(size)
        self.ref = reference - first
        self.depth, self.details = depth, details
        self.model = model
        self.path = np.tile(np.eye(3), (n, 4, 1, 1))
        self.local = np.zeros((n, GRID[0] * GRID[1], 2), np.float32)
        self.rows = np.zeros((n, ROWS, 2), np.float32)
        self.samples = [None] * n
        self.region = np.array(polygon) if polygon is not None else None
        self.handles = np.array(tangents) if tangents is not None else None
        self.metrics = np.zeros((n, 3))

    def start(self, image, direction):
        self.tr = ft.Tracker(image, self.model, self.region, self.details, self.depth)
        if len(self.tr.coords) < 3:
            raise ValueError("跟踪区域内的角点太少，请选纹理清晰的区域")
        self.prev = self.ref
        self.direction = direction
        self.samples[self.ref] = np.c_[self.tr.ids, self.tr.coords]
        self.metrics[self.ref] = (len(self.tr.ids), self.model, 0.0)

    def add(self, frame, image):
        index = frame - self.first
        step = self.tr.advance(image)
        # Keep both endpoints for late-arriving features. This lets a point
        # edit refit the motion without opening or decoding the movie again.
        prior = self.samples[self.prev]
        added = ~np.isin(step.ids, prior[:, 0])
        if added.any():
            self.samples[self.prev] = np.vstack((prior, np.c_[step.ids[added], step.a[added]]))
        self.record(index, step)

    def record(self, index, step):
        i = self.prev
        for model in range(4):
            if model >= step.model:
                delta = step.h
            else:
                delta = ft.fit(step.a[step.keep], step.b[step.keep], model)
            transform = delta @ self.path[i, model]
            if abs(transform[2, 2]) < 1.0e-8 or abs(np.linalg.det(transform)) < 1.0e-10:
                raise ValueError("跟踪中途退化，请缩短分析区间")
            self.path[index, model] = transform / transform[2, 2]
        self.local[index] = self.local[i] + field(step, self.size)
        self.rows[index] = self.rows[i] + row_motion(step, self.size)
        self.samples[index] = np.c_[step.ids, step.b]
        self.metrics[index] = (step.keep.sum(), step.model, step.error)
        self.prev = index

    def finish(self):
        if any(s is None for s in self.samples):
            raise ValueError("还有未分析的帧")
        data = {
            "meta": np.array((self.first, self.n, *self.size, self.ref), np.int32),
            "path": self.path,
            "local": self.local,
            "rows": self.rows,
            "quality": self.metrics,
            "points": np.concatenate(self.samples).astype(np.float32),
            "offsets": np.cumsum([0, *(len(s) for s in self.samples)]),
        }
        if self.region is not None:
            data["region"] = self.region
        if self.handles is not None:
            data["handles"] = self.handles
        return Shot(data)


class Shot:
    def __init__(self, values):
        self.data = values
        self.first, self.n, w, h, self.ref = map(int, values["meta"])
        self.size = (w, h)
        self.path = values["path"]
        self.metrics = values["quality"]
        self.views = OrderedDict()

    def encode(self):
        out = io.BytesIO()
        np.savez_compressed(out, **self.data)
        return base64.b85encode(out.getvalue()).decode("ascii")

    @classmethod
    def decode(cls, value):
        stream = io.BytesIO(base64.b85decode(value))
        with np.load(stream, allow_pickle=False) as content:
            return cls(dict(content))

    def index(self, source_frame):
        return min(self.n - 1, max(0, source_frame - self.first))

    def samples(self, i):
        start, end = self.data["offsets"][i : i + 2]
        return self.data["points"][start:end]

    def view(self, *params):
        if params not in self.views:
            if len(self.views) >= 3:
                self.views.popitem(last=False)
            self.views[params] = View(self, *params)
        return self.views[params]


def without(result, excluded, only=None):
    """Remove selected observations. Fit a fresh path before swapping stored data."""
    if result.ref != 0:
        raise ValueError("此分析的参考帧不在片头")
    frames = []
    keep_ids = np.asarray(tuple(excluded), int)
    for i in range(result.n):
        raw = result.samples(i)
        if only is None or i == only:
            raw = raw[~np.isin(raw[:, 0], keep_ids)]
        frames.append(raw)
    new = Analysis(result.size, result.first, result.first + result.n - 1, result.first)
    new.prev = 0
    new.samples[0] = frames[0]
    new.metrics[0] = (len(frames[0]), ft.PERSPECTIVE, 0)
    for i, (left, right) in enumerate(zip(frames, frames[1:]), 1):
        ids, a, b = np.intersect1d(left[:, 0], right[:, 0], return_indices=True, assume_unique=True)
        if len(ids) < 3:
            raise ValueError("删除后没有足够的连续跟踪点，请少选一些")
        x, y = left[a, 1:], right[b, 1:]
        model = ft.PERSPECTIVE
        while model >= ft.SHIFT:
            h, keep, used = ft.robust(x, y, model, threshold=1.8)
            if keep.sum() >= 2 and ft.plausible(h, result.size):
                break
            model = used - 1
        else:
            raise ValueError("删除后无法可靠估计画面运动，已保留原分析")
        new.record(i, ft.Step(h, used, x, y, ids, keep))
        new.samples[i] = right
    revised = new.finish()
    ignored = result.data.get("ignored", np.empty((0, 2), np.int32))
    if only is not None:
        ignored = np.vstack((ignored, np.c_[np.full(len(keep_ids), only), keep_ids])).astype(np.int32)
    if len(ignored):
        revised.data["ignored"] = ignored
    return revised


def smooth(points, sigma):
    if sigma < 0.05:
        return points
    width = min(len(points) - 1, round(sigma * 3))
    if width < 1:
        return points
    x = np.arange(-width, width + 1)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    # Linear extension prevents a steady pan from slowing down at both ends.
    bounds = np.pad(points, ((width, width), (0, 0), (0, 0)), mode="reflect", reflect_type="odd")
    windows = np.lib.stride_tricks.sliding_window_view(bounds, len(kernel), axis=0)
    return np.einsum("ijkl,l->ijk", windows, kernel / kernel.sum())


class View:
    """The desired camera path times the inverse of the measured path."""

    def __init__(self, shot, fps, locked, method, amount, preserve, local_weight, smoothing=100, ripple=1):
        self.size = shot.size
        self.model = (ft.SHIFT, ft.SIMILARITY, ft.PERSPECTIVE, ft.PERSPECTIVE)[method - 1]
        raw = shot.path[:, self.model]
        center = np.array(self.size) * 0.5
        if preserve and self.model != ft.SHIFT:
            factors = np.sqrt(np.maximum(1.0e-8, abs(np.linalg.det(raw[:, :2, :2]))))
            positions = ft.project(raw, center[None])[:, 0]
            undo = np.tile(np.eye(3), (shot.n, 1, 1))
            undo[:, 0, 0] = undo[:, 1, 1] = 1.0 / factors
            undo[:, :2, 2] = positions * (1.0 - 1.0 / factors)[:, None]
            raw = undo @ raw
        sigma = min(100.0, max(0.0, fps * amount * 0.0026))
        rect = ft.rectangle(self.size)
        if locked:
            desired = np.tile(np.eye(3), (shot.n, 1, 1))
        else:
            corners = smooth(ft.project(raw, rect), sigma)
            desired = np.asarray([ft.fit(rect, row, self.model) for row in corners])
        self.transform = desired @ np.linalg.inv(raw)
        self.inverse = np.linalg.inv(self.transform)
        self.offset = None
        self.raw_local = None
        if method >= 3:
            local = shot.data["local"]
            rows = shot.data.get("rows")
            if rows is None:
                rows = np.median(local.reshape(shot.n, GRID[1], GRID[0], 2), axis=2)
            strength = 1.0 if ripple == 2 else 0.55
            if method == 4:
                field = dense_local(local, rows.shape[1])
                # The mesh already contains most of the line-wise deviation.
                # Split off its row median before adding the scan-line fit.
                residual = field - np.median(field, axis=2, keepdims=True)
                measured = residual * (0.01 * local_weight) + rows[:, :, None] * strength
            else:
                measured = np.repeat(rows[:, :, None], GRID[0], axis=2) * strength
            measured = measured.astype(np.float32).reshape(shot.n, -1, 2)
            self.raw_local = measured
            self.offset = (0.0 if locked else smooth(measured, sigma)) - measured
            # Check all border samples. A bowed vertical edge can expose
            # transparent pixels even with four valid corner positions.
            rect = grid(field_size(measured[0]), self.size)
            border = ((rect == 0) | (rect == np.asarray(self.size))).any(axis=1)
            rect = rect[border]
        if smoothing < 100 and not locked:
            # Let more camera movement through to limit the amount of crop.
            strength = 0.15 + 0.85 * max(0, smoothing) * 0.01
            identity = np.eye(3)
            self.transform = identity + strength * (self.transform - identity)
            self.inverse = np.linalg.inv(self.transform)
            if self.offset is not None:
                self.offset *= strength
        # Test inverse-projected borders rather than merely comparing bounding boxes.
        low, high = 1.0, 6.0
        for _ in range(15):
            zoom = (low + high) * 0.5
            xy = center + (rect - center) / zoom
            if self.offset is not None:
                xy = xy - self.offset[:, border]
            q = ft.project(self.inverse, xy)
            if (q >= -0.0001).all() and (q <= np.array(self.size) + 0.0001).all():
                high = zoom
            else:
                low = zoom
        self.zoom = 1.0 if low == 1.0 else high

    def scale(self, maximum, margin):
        return min(maximum, max(1.0, self.zoom * (1 - 2 * margin)))

    def plane(self, coordinates, i, frame_mode, maximum, extra, margin=0):
        delta = self.offset[i] if self.offset is not None else None
        center = np.array(self.size) * 0.5
        if frame_mode == 1:
            # Stabilize only. The moving source boundary remains visible.
            xy = ft.project(self.transform[i], coordinates)
            if delta is not None:
                xy += sample_field(delta, coordinates, self.size)
            return (xy - center) * extra + center, coordinates
        zoom = (self.scale(maximum, margin) if frame_mode == 3 else 1.0) * extra
        crop = 1.0 if frame_mode == 4 else min(1.0, zoom / self.zoom)
        xy = center + (coordinates - center) * crop
        stable = center + (xy - center) / zoom
        return xy, self.original(stable, i)

    def original(self, stable, i):
        delta = self.offset[i] if self.offset is not None else None
        uv = ft.project(self.inverse[i], stable)
        if delta is not None:
            for _ in range(2):
                uv = ft.project(self.inverse[i], stable - sample_field(delta, uv, self.size))
        return uv


def save(tree, shot):
    from uuid import uuid4

    key = uuid4().hex
    tree["bae_shot"] = shot.encode()
    tree["bae_shot_id"] = key
    CACHE[key] = shot
    while len(CACHE) > 8:
        CACHE.popitem(last=False)


def get(tree):
    key = tree.get("bae_shot_id")
    if not key:
        return None
    if key not in CACHE:
        CACHE[key] = Shot.decode(tree["bae_shot"])
        while len(CACHE) > 8:
            CACHE.popitem(last=False)
    return CACHE[key]
