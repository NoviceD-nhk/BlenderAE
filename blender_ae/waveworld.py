# SPDX-License-Identifier: GPL-3.0-or-later
"""A deterministic two-dimensional shallow-water height field for Wave World.

All cached state is per effect and contains only arrays and primitive values.
The solver steps in layer time, including preroll. Scrubbing restores a small
ring of checkpoints; a cache miss always recomputes from the same still water.
"""

from collections import OrderedDict
from math import ceil, cos, exp, pi, sin, tau

import numpy as np

from . import materials, paintdata, references
from .timing import rate

CACHE = OrderedDict()
SOURCE = ("类型", "位置", "高度或长度", "宽度", "角度", "振幅", "频率", "相位")
PHYSICS = (
    "波速",
    "阻尼",
    "反射边缘",
    "陡峭度",
    "地面高度",
    "波浪强度",
    *(f"{k} {i}" for i in (1, 2) for k in SOURCE),
)
DISPLAY = ("视图", "水平旋转", "垂直旋转", "垂直比例")


def clear():
    CACHE.clear()


def discard(tree):
    CACHE.pop(tree.as_pointer(), None)


def terrain(scene, row, fx):
    target = references.uid(fx, 0)
    if target == references.NONE:
        return None, None
    owner = row if target == references.LOCAL else scene.bae.layers.get(target)
    if not owner or not owner.obj:
        return None, None
    tree = materials.tree_for(owner.obj)
    image = tree.nodes.get("BA.Image") if tree else None
    if image and image.image:
        pic = image.image
        return (pic.as_pointer(), tuple(pic.size), pic.filepath_raw, pic.get("bae_exr_path", "")), pic
    rgba = tuple(owner.obj.color)
    return rgba, rgba


def read_ground(image, w, h):
    if image is None:
        return np.zeros((h, w), np.float32)
    weight = np.asarray([0.2126, 0.7152, 0.0722], np.float32)
    if isinstance(image, tuple):
        return np.full((h, w), np.dot(image[:3], weight) * image[3], np.float32)
    if image.source == "MOVIE":
        from . import film

        pixels = film.pixels(image, 0).astype(np.float32) / 255.0
    else:
        from . import fill

        pixels = fill.source_data(image)
    if not pixels.size:
        raise ValueError("无法读取波形环境的地面图层")
    sy, sx = pixels.shape[:2]
    yy = np.minimum(sy - 1, ((np.arange(h) + 0.5) * sy / h).astype(int))
    xx = np.minimum(sx - 1, ((np.arange(w) + 0.5) * sx / w).astype(int))
    pixels = pixels[yy[:, None], xx]
    terrain = pixels[..., :3] @ weight
    if image.alpha_mode != "PREMUL" or not image.is_float:
        terrain *= pixels[..., 3]
    return np.nan_to_num(terrain).clip(0, 1)


class Tank:
    def __init__(self, extent, n, source=None):
        width, height = extent
        w = max(8, round(n * width / max(extent)))
        h = max(8, round(n * height / max(extent)))
        self.size = (w, h)
        self.extent = tuple(extent)
        self.ground = read_ground(source, w, h)
        self.x = (np.arange(w, dtype=np.float32)[None, :] + 0.5 - w * 0.5) * (width / w)
        self.y = (np.arange(h, dtype=np.float32)[:, None] + 0.5 - h * 0.5) * (height / h)
        # Edge damping is only active with open boundaries.
        dist = np.minimum(
            (width * 0.5 - np.abs(self.x)) * w / width, (height * 0.5 - np.abs(self.y)) * h / height
        )
        self.edge = np.maximum(0.0, 1 - dist / max(3, 0.1 * min(w, h))) ** 2
        self.tick = 0
        self.height = np.zeros((h, w), np.float32)
        self.velocity = np.zeros_like(self.height)
        self.depth = None
        self.env_key = None
        self.emitters = {}
        self.frames = OrderedDict()
        self.last_published = None

    def reset_to(self, target):
        if self.tick <= target:
            return
        key = max((f for f in self.frames if f <= target), default=0)
        if key:
            u, v, d = self.frames[key]
            self.height = u.copy()
            self.velocity = v.copy()
            self.depth = d
        else:
            self.height.fill(0)
            self.velocity.fill(0)
            self.depth = None
        self.tick = key
        self.env_key = None

    def checkpoint(self):
        self.frames[self.tick] = (self.height.copy(), self.velocity.copy(), self.depth)
        while len(self.frames) > 8:
            self.frames.popitem(last=False)

    def bed(self, steepness, level, amplitude):
        key = (steepness, level)
        if self.env_key == key:
            return
        self.env_key = key
        depth = np.clip((level * 0.01 - steepness * 0.01 * self.ground) * 2, 0, 1.75)
        if self.depth is not None and amplitude:
            self.height += (self.depth - depth) * (0.005 * amplitude)
        self.depth = depth
        self.wet = depth > 1e-5
        self.height *= self.wet
        self.velocity *= self.wet

        # A dry/wet interface has zero normal flux. Shared face depths make
        # the update conservative on either side of a variable-depth shore.
        def face(a, b):
            return 2 * a * b / np.maximum(1e-6, a + b)

        self.dx = face(depth[:, :-1], depth[:, 1:])
        self.dy = face(depth[:-1], depth[1:])

    def producer(self, index, args):
        kind, (x0, y0), height, width, angle, amplitude, frequency, phase = args
        if kind < 1.5 or not amplitude:
            return None
        key = (kind, x0, y0, height, width, angle)
        old = self.emitters.get(index)
        if old and old[0] == key:
            sl, weight = old[1:]
        else:
            a = -angle * pi / 180
            sx = max(self.extent[0] / self.size[0] * 1.6, width * 0.5)
            sy = max(self.extent[1] / self.size[1] * 1.6, height * 0.5)
            if kind >= 2.5:
                sx = max(self.extent[0] / self.size[0] * 1.6, min(sx, 0.08 * sy))
            # Restrict the expensive part to the ellipse's support.
            margin = 2.0 * max(sx, sy)
            left, right = np.searchsorted(self.x[0], [x0 - margin, x0 + margin])
            bottom, top = np.searchsorted(self.y[:, 0], [y0 - margin, y0 + margin])
            sl = np.s_[bottom:top, left:right]
            x, y = self.x[:, left:right] - x0, self.y[bottom:top] - y0
            u = (cos(a) * x + sin(a) * y) / sx
            v = (-sin(a) * x + cos(a) * y) / sy
            window = np.clip(1.05 - np.abs(v), 0, 1) if kind >= 2.5 else np.exp(-2.0 * v * v)
            weight = np.exp(-2.0 * u * u) * window
            self.emitters[index] = (key, sl, weight)
        return sl, weight, 0.01 * amplitude, frequency * tau, phase * pi / 180

    def advance(self, clock, dt, values):
        speed, damping, mirror, steepness, level, amplitude = values[:6]
        self.bed(steepness, level, amplitude)
        # Choose the substep count to keep the Courant number below .48.
        # At the maximum allowed depth its upper bound stays below 1/sqrt(2).
        c = 0.01 * max(self.size) * speed
        steps = max(1, ceil(c * dt / 0.48))
        sub = dt / steps
        drag = exp(-0.08 * damping * sub)
        if not mirror:
            drag *= np.exp(-self.edge * (max(10, c) * 1.8 * sub))
        drives = []
        for i in range(2):
            row = self.producer(i, values[6 + 8 * i : 14 + 8 * i])
            if row:
                sl, weight, strength, frequency, phase = row
                drives.append((sl, 1 - np.exp(-100 * sub * weight), strength, frequency, phase))
        u, v = self.height, self.velocity
        acceleration = np.zeros_like(u)
        for step in range(steps):
            # div(depth * grad(u)), semi-implicit Euler on a staggered grid.
            flux = self.dx * (u[:, 1:] - u[:, :-1])
            acceleration.fill(0)
            acceleration[:, :-1] += flux
            acceleration[:, 1:] -= flux
            flux = self.dy * (u[1:] - u[:-1])
            acceleration[:-1] += flux
            acceleration[1:] -= flux
            v += acceleration * (c * c * sub)
            v *= drag
            u += v * sub
            time = clock + sub * (step + 1)
            for sl, weight, strength, frequency, phase in drives:
                target = cos(time * frequency + phase) * strength
                u[sl] += (target - u[sl]) * weight
                v[sl] *= 1 - weight
            u *= self.wet
            if not mirror:
                u *= drag**0.25
        np.clip(u, -4.0, 4.0, out=u)

    def sample(self, target, hz, values):
        whole = int(target)
        self.reset_to(whole)
        delta = 1 / hz
        while self.tick < whole:
            self.advance(self.tick * delta, delta, values(self.tick + 0.5))
            self.tick += 1
            if self.tick % max(1, round(hz)) == 0:
                self.checkpoint()
        if target - whole > 1e-6:
            old = (self.height, self.velocity, self.depth)
            self.height = self.height.copy()
            self.velocity = self.velocity.copy()
            self.advance(whole * delta, (target - whole) * delta, values((whole + target) * 0.5))
            result = self.height, self.depth
            self.height, self.velocity, self.depth = old
            self.env_key = None
            return result
        if self.depth is None:
            self.bed(*values(whole)[3:6])
        return self.height, self.depth


def wireframe(field, depth, angles):
    horizontal, vertical, scale = angles
    a = horizontal * pi / 180
    b = vertical * pi / 180
    h, w = field.shape
    width, height = 512, max(192, round(512 * h / w))
    result = np.zeros((height, width, 4), np.float32)
    result[..., 3] = 1.0
    # A line mesh projected in the effect itself. Avoid creating helper
    # scene objects or redirecting the user's active camera.
    rows = np.unique(np.linspace(0, h - 1, min(32, h)).round().astype(int))
    cols = np.unique(np.linspace(0, w - 1, min(50, w)).round().astype(int))
    xx, yy = np.meshgrid(cols / (w - 1) - 0.5, (rows / (h - 1) - 0.5) * h / w)
    x = cos(a) * xx - sin(a) * yy
    y = sin(a) * xx + cos(a) * yy
    zoom = 0.89 * min(
        width / max(0.05, 2 * np.max(np.abs(x))), height / (0.36 + 2 * np.max(np.abs(y)) * abs(cos(b)))
    )
    zfactor = 0.00175 * scale * sin(b)
    px = x * zoom + width * 0.5

    def lines(z, color, outline=False):
        py = height * 0.5 + zoom * (y * cos(b) + z * zfactor)
        for axes in (0, 1):
            qx, qy = (px, py) if axes == 0 else (px.T, py.T)
            if outline:
                qx, qy = qx[[0, -1]], qy[[0, -1]]
            dx, dy = np.diff(qx), np.diff(qy)
            count = min(256, ceil(max(np.abs(dx).max(), np.abs(dy).max())) + 1)
            t = np.linspace(0, 1, count)[None, None, :]
            u = np.rint(qx[:, :-1, None] + dx[..., None] * t).astype(int)
            v = np.rint(qy[:, :-1, None] + dy[..., None] * t).astype(int)
            valid = (u >= 0) & (u < width) & (v >= 0) & (v < height)
            result[v[valid], u[valid], :3] = color

    lines(-1.0, (0.56, 0.08, 0.91), True)
    lines(-depth[np.ix_(rows, cols)], (0.12, 0.55, 0.24))
    lines(field[np.ix_(rows, cols)], (0.92, 0.97, 1.0))
    lines(1.0, (0.06, 0.85, 0.95), True)
    return result


def update(scene, row, fx):
    tree = fx.node_tree
    bank = paintdata.bank(tree)
    if not bank:
        return
    controls = paintdata.channels(fx)
    if not all(k in controls for k in (*PHYSICS, *DISPLAY, "网格分辨率", "预卷时间")):
        return
    frame = scene.frame_current_final

    def current(name):
        return paintdata.values(controls[name], frame)[0]

    n = max(24, min(384, round(current("网格分辨率"))))
    if "随渲染分辨率降低网格" in controls and current("随渲染分辨率降低网格"):
        n = max(24, min(n, round(n * scene.render.resolution_percentage / 100)))
    pre = max(0.0, current("预卷时间"))
    extent = tuple(row.obj["bae_size"])
    fps = rate(scene)
    source, image = terrain(scene, row, fx)
    signature = (
        extent,
        n,
        source,
        pre,
        row.origin,
        row.stretch,
        fps,
        tuple(paintdata.signature(controls[key]) for key in PHYSICS),
    )
    key = tree.as_pointer()
    item = CACHE.get(key)
    if not item or signature != item[0]:
        tank = Tank(extent, n, image)
        CACHE[key] = signature, tank
    else:
        tank = item[1]
    CACHE.move_to_end(key)
    while len(CACHE) > 5:
        CACHE.popitem(last=False)
    ticks = max(0.0, (frame - row.origin) * 100 / max(0.01, row.stretch) + pre * fps)
    display = tuple(current(k) for k in DISPLAY)
    token = (ticks, display, bank.as_pointer())
    if tank.last_published == token and bank.has_data:
        return
    # Prepare only the animated channels for substeps. Controls at a keyframe
    # are evaluated from the F-curves even during a backward timeline seek.
    constants = []
    curves = []
    for i, label in enumerate(PHYSICS):
        channel = controls[label]
        vals = channel.values()
        constants.append(tuple(vals) if len(vals) > 1 else vals[0])
        for fc in channel.fcurves():
            if fc.array_index in channel.indices:
                curves.append((i, channel.indices.index(fc.array_index), fc))

    def params(tick):
        if not curves:
            return constants
        f = row.origin + (tick - pre * fps) * row.stretch * 0.01
        data = constants[:]
        for i, j, curve in curves:
            if isinstance(data[i], tuple):
                a = list(data[i])
                a[j] = curve.evaluate(f)
                data[i] = tuple(a)
            else:
                data[i] = curve.evaluate(f)
        return data

    field, depth = tank.sample(ticks, fps, params)
    if display[0] > 1.5:
        pixels = wireframe(field, depth, display[1:])
    else:
        pixels = np.empty((*field.shape, 4), np.float32)
        pixels[..., 0] = 0.5 + field * 0.5
        pixels[..., 1] = depth
        pixels[..., 2] = tank.ground
        pixels[..., 3] = 1.0
    paintdata.store(bank, pixels, pack=False)
    tank.last_published = token
