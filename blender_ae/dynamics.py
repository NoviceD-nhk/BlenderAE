# SPDX-License-Identifier: GPL-3.0-or-later
"""Local, seekable particle simulations with bounded in-memory checkpoints."""

from collections import OrderedDict

import numpy as np

from . import emit, shatter, warp
from .timing import nearest, rate

_CACHE = OrderedDict()
KINDS = {"FOAM", "PLAYGROUND"}


def clear():
    _CACHE.clear()


def pairs(xy, reach, max_neighbours=12):
    """Nearby index pairs in a 2D uniform grid, without an N by N distance buffer."""
    if len(xy) < 2 or reach <= 0:
        return None
    cells = np.floor(xy / reach).astype(np.int64)
    size = int(np.ptp(cells[:, 0])) + 3
    group = cells[:, 1] * size + cells[:, 0]
    order = np.argsort(group, kind="stable")
    sorted_group = group[order]
    # Four neighbouring cells plus our own cover every unordered pair.
    keys = group[:, None] + np.array((0, 1, size - 1, size, size + 1), dtype=np.int64)
    start = np.searchsorted(sorted_group, keys)
    end = np.searchsorted(sorted_group, keys, side="right")
    here = np.empty(len(order), np.int64)
    here[order] = np.arange(len(order))
    start[:, 0] = here + 1
    counts = np.minimum(max_neighbours, end - start).ravel()
    index = np.repeat(np.arange(len(counts)), counts)
    if not len(index):
        return None
    offsets = np.cumsum(counts) - counts
    partner = start.ravel()[index] + np.arange(len(index)) - offsets[index]
    i = index // 5
    j = order[partner]
    delta = xy[j] - xy[i]
    d2 = np.einsum("ij,ij->i", delta, delta)
    mask = d2 < reach * reach
    if not mask.any():
        return None
    d = np.sqrt(d2[mask])
    delta = delta[mask]
    # Separate coincident births in a deterministic direction.
    same = d < 1.0e-8
    if same.any():
        angle = i[mask][same] * 1.78 + j[mask][same] * 0.59
        delta[same] = emit.unit(angle)[:, :2]
    return i[mask], j[mask], delta / np.where(same, 1.0, d)[:, None], d


def action(target, index, impulse):
    for j in range(2):
        target[:, j] += np.bincount(index, impulse[:, j], minlength=len(target))


def sample(image, uv):
    h, w = image.shape[:2]
    xy = uv * (w, h) - 0.5
    xy = xy.clip((0, 0), (w - 1, h - 1))
    base = np.floor(xy).astype(np.int32)
    u, v = base.T
    fx, fy = (xy - base).T
    r = np.minimum(w - 1, u + 1)
    t = np.minimum(h - 1, v + 1)
    return emit.lerp(emit.lerp(image[v, u], image[v, r], fx), emit.lerp(image[t, u], image[t, r], fx), fy)


class Values:
    """Prebind constants, evaluating only animated channels while seeking."""

    def __init__(self, ctl):
        self.first, self.scale = ctl.first, ctl.scale
        self.static = {}
        self.curves = {}
        for name, ch in ctl.channels.items():
            values = ch.values()
            self.static[name] = np.array(values, dtype=float) if len(values) > 1 else values[0]
            curves = ch.fcurves()
            if curves:
                self.curves[name] = [(f.array_index, f) for f in curves]

    def at(self, t):
        if not self.curves:
            return self.static
        out = self.static.copy()
        for name, curves in self.curves.items():
            value = out[name]
            if isinstance(value, np.ndarray):
                value = value.copy()
                for j, f in curves:
                    if j < len(value):
                        value[j] = f.evaluate(self.first + t * self.scale)
            else:
                value = curves[0][1].evaluate(self.first + t * self.scale)
            out[name] = value
        return out


class Simulation:
    stride = 30
    checkpoints = 5
    width = 12

    def __init__(self, ctl, sources):
        self.extent = np.array(ctl.extent)
        self.hz = rate(ctl.scene)
        self.tick = -1
        self.saved = OrderedDict()
        self.seed = round(ctl.get("随机种子"))
        self.total = 0.0
        self.data = np.empty((0, self.width), float)

    def reset(self, target):
        tick = max((k for k in self.saved if k <= target), default=-1)
        if tick < 0:
            self.data = np.empty((0, self.width), float)
            self.total = 0.0
        else:
            total, state = self.saved[tick]
            self.total = total
            self.data = state.copy()
        self.tick = tick

    def seek(self, target, values):
        if target < self.tick:
            self.reset(target)
        while self.tick < target:
            self.tick += 1
            self.advance(values.at(self.tick / self.hz), 1 / self.hz)
            if self.tick % self.stride == 0:
                self.saved[self.tick] = (self.total, self.data.copy())
                while len(self.saved) > self.checkpoints:
                    self.saved.popitem(last=False)
        return self.data


def update(scene, row, mod):
    t = mod.node_group
    helper = warp.data_object(t)
    if not helper:
        return
    mesh = helper.data
    ctl = emit.Controls(scene, row, mod)
    if "随机种子" not in ctl.channels:
        return
    if ctl.kind == "FOAM":
        from . import foam as impl
    else:
        from . import playground as impl
    maps = [shatter.source(scene, row, t, i) for i in impl.MAPS]
    extra = impl.signature(ctl)
    sig = shatter.digest(
        (ctl.signature(), [key for key, _ in maps], extra, ctl.first, ctl.scale, ctl.extent, rate(scene))
    )
    key = t.as_pointer()
    current = _CACHE.pop(key, None)
    if not current or current[0] != sig:
        sim = impl.System(ctl, [image for _, image in maps])
    else:
        sim = current[1]
    if hasattr(sim, "bind"):
        sim.bind(ctl)
    values = Values(ctl)
    target = nearest(ctl.time * sim.hz)
    data = sim.seek(max(-1, target), values)
    stamp = f"{sig}.{target}"
    if stamp != mesh.get("bae_steps"):
        sim.write(mesh, data, values.at(ctl.time))
        mesh["bae_steps"] = stamp
        mesh.update()
        mesh.update_tag()
        helper.update_tag()
    _CACHE[key] = (sig, sim)
    while len(_CACHE) > 6:
        _CACHE.popitem(last=False)
