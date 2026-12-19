# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic layer-space emission. Sample controls at birth, not at display time."""

from math import ceil

import numpy as np

from . import materials, paintdata
from .timing import rate

SYSTEMS = ("爆炸", "分形爆炸", "旋涡", "随机旋涡", "涡流", "火焰", "定向", "定向等速", "侧向喷射")
WORLD = (
    "爆炸",
    "方向轴",
    "圆锥轴",
    "黏性",
    "旋涡",
    "随机旋涡",
    "涡流",
    "火焰",
    "侧向喷射",
    "全方向分形",
    "单方向分形",
)
MERCURY = (*SYSTEMS[:-1], "双向", "双向等速", "喷射", "侧向喷射")
MOVEMENT = {"PARTICLE_SYSTEM": SYSTEMS, "PARTICLE_WORLD": WORLD, "MERCURY": MERCURY}
MODES = (
    "爆炸",
    "分形爆炸",
    "旋涡",
    "随机旋涡",
    "涡流",
    "火焰",
    "定向",
    "定向等速",
    "侧向喷射",
    "双向",
    "双向等速",
    "喷射",
    "方向轴",
    "圆锥轴",
    "黏性",
    "全方向分形",
    "单方向分形",
)


def random(ids, seed, offset=0):
    """Cohort-independent uniform samples. Rewinding never reseeds the others."""
    x = ids.astype(np.uint64) + np.uint64((int(seed) % 1000003) * 4099 + offset * 2753 + 1)
    mask = np.uint64(0xFFFFFFFF)
    x = ((x ^ (x >> 16)) * 0x7FEB352D) & mask
    x = ((x ^ (x >> 15)) * 0x846CA68B) & mask
    return ((x ^ (x >> 16)) & mask).astype(np.float64) / 4294967296.0


def vec(x, y, z=0):
    return np.stack(np.broadcast_arrays(x, y, z), axis=-1)


def normalized(v):
    return v / np.maximum(1.0e-10, np.linalg.norm(v, axis=-1, keepdims=True))


def unit(a, el=0):
    return vec(np.sin(a) * np.cos(el), np.cos(a) * np.cos(el), np.sin(el))


def spread(u, v):
    z = v * 2 - 1
    r = np.sqrt(np.maximum(0, 1 - z * z))
    return vec(r * np.sin(u * np.pi * 2), r * np.cos(u * np.pi * 2), z)


def lerp(a, b, q):
    return a + (b - a) * q[..., None]


def drag(age, resistance):
    damp = resistance > 1.0e-6
    k = np.maximum(1.0e-6, resistance)
    travel = np.where(damp, -np.expm1(-age * k) / k, age)
    fall = np.where(damp, (age - travel) / k, 0.5 * age * age)
    return travel, fall


class Controls:
    def __init__(self, scene, row, m):
        self.scene, self.row, self.mod = scene, row, m
        self.kind = m.node_group.get("bae_layerfx")
        self.channels = {ch.label: ch for _, ch in materials.mod_controls(m)}
        self.scale = rate(scene) * row.stretch * 0.01
        self.first = row.origin
        self.time = (scene.frame_current_final - self.first) / self.scale
        self.extent = tuple(row.obj["bae_size"])
        self.frame = scene.frame_current_final

    def get(self, name, default=0.0, at=None):
        if name not in self.channels:
            return default
        values = paintdata.values(
            self.channels[name], self.frame if at is None else self.first + at * self.scale
        )
        return tuple(values) if len(values) > 1 else values[0]

    def sample(self, name, when, default=0.0):
        """Evaluate exact Bezier, hold and linear keys at subframe birth times."""
        ch = self.channels.get(name)
        if ch is None:
            return np.full(len(when), default, dtype=np.float64)
        raw = ch.values()
        data = np.tile(np.asarray(raw, dtype=np.float64), (len(when), 1))
        for f in ch.fcurves():
            if f.array_index in ch.indices:
                data[:, ch.indices.index(f.array_index)] = (
                    np.fromiter((f.evaluate(t) for t in self.first + when * self.scale), float, len(when))
                    * ch.factor
                )
        return data[:, 0] if len(raw) == 1 else data

    def choices(self, name, when):
        ch = self.channels[name]
        return np.rint(self.sample(name, when)).astype(np.int32).clip(1, len(ch.choices)) - 1

    def signature(self):
        return [paintdata.signature(ch) for ch in self.channels.values()]

    def births(self, limit, life):
        """Integrate a stepped emission curve in local frames with bounded allocation."""
        now = max(0, self.time)
        fps = rate(self.scene)
        rate_ch = self.channels["出生率"]
        if not rate_ch.fcurves():
            amount = max(0, self.get("出生率"))
            if not amount:
                return np.empty(0, dtype=int), np.empty(0)
            upper = round(now * amount)
            lower = max(upper - limit, 0, round((now - life) * amount))
            ids = np.arange(lower, upper, dtype=np.int64)
            return ids, (ids + 0.5) / amount
        if now <= 0:
            return np.empty(0, dtype=int), np.empty(0)
        frames = min(120000, ceil(now * fps))
        steps = np.arange(frames + 1) / fps if frames < 120000 else np.linspace(0, now, frames + 1)
        steps[-1] = now
        rates = self.sample("出生率", steps[:-1]).clip(0, 100000.0)
        events = np.r_[0.0, np.cumsum(np.diff(steps) * rates)]
        end = int(events[-1] + 0.5)
        first = max(0, end - limit, int(np.interp(now - life, steps, events) + 0.5))
        ids = np.arange(first, end, dtype=np.int64)
        locations = np.searchsorted(events, ids + 0.5, side="left").clip(1, len(events) - 1) - 1
        return ids, steps[locations] + (ids + 0.5 - events[locations]) / np.maximum(
            rates[locations], 1.0e-10
        )


class Flight:
    def __init__(self, ctl):
        self.ctl = ctl
        self.world = ctl.kind == "PARTICLE_WORLD"
        self.metal = ctl.kind == "MERCURY"
        self.seed = round(ctl.get("随机种子"))
        life = max(0.0001, ctl.get("寿命"))
        self.ids, self.born = ctl.births(1200 if self.metal else 12000, life)
        self.age = (ctl.time - self.born).clip(0, life)
        self.age_ratio = self.age / life
        self.count = len(self.ids)
        if not self.count:
            return

        def choose(name):
            return ctl.choices(name, self.born)

        table = np.array([MODES.index(v) for v in MOVEMENT[ctl.kind]])
        self.mode = table[choose("动画")]
        self.delay = self.sample("延迟释放") * 0.01 * life
        self.clock = np.maximum(0.0, self.age - self.delay)
        self.force = self.sample("重力")
        self.drag = self.sample("阻力")
        self.extra = self.sample("附加") * 0.01
        self.angle = np.deg2rad(self.sample("方向"))
        self.start, self.inherit = self.emitter()
        self.birth_velocity = self.velocity()
        self.pos = self.location(self.clock)
        self.velocity_now = (self.pos - self.location(np.maximum(0, self.clock - 0.01))) / 0.01
        self.floor()

    def noise(self, i):
        return random(self.ids, self.seed, i)

    def sample(self, name, default=0.0):
        return self.ctl.sample(name, self.born, default)

    def emitter(self):
        def center(t):
            xy = self.ctl.sample("位置", t)
            return vec(xy[:, 0], xy[:, 1], self.ctl.sample("位置 Z", t))

        center_now = center(self.born)
        inherited = (center_now - center(self.born - 0.001)) * 1000
        radii = vec(self.sample("半径 X"), self.sample("半径 Y"), self.sample("半径 Z"))
        if self.world:
            offset = spread(self.noise(2), self.noise(3)) * np.cbrt(self.noise(4))[:, None]
        else:
            offset = unit(self.noise(2) * 2 * np.pi) * np.sqrt(self.noise(3))[:, None]
        return center_now + radii * offset, inherited

    def velocity(self):
        q = self.noise
        speed = self.sample("速度")
        signed = q(5) * 2 - 1
        phase = 2 * np.pi * q(6)
        uniform = spread(q(6), q(7)) if self.world else unit(phase)
        velocity = uniform * q(8)[:, None]

        def apply(keys, new):
            hit = np.isin(self.mode, keys)
            velocity[hit] = new[hit]

        noise = (
            np.sin(phase * 3 + self.angle) * 0.45
            + np.sin(phase * 7 - self.angle) * 0.2
            + np.sin(phase * 11) * 0.09
        )
        apply((1, 15), uniform * (0.65 + noise * 0.8)[:, None])
        apply(
            (16,),
            unit(self.angle + noise * self.extra, np.deg2rad(self.sample("倾角")) + signed * self.extra)
            * (0.65 + 0.4 * noise)[:, None],
        )
        apply((4, 5), vec(0.08 * signed, 0.36 + 0.64 * q(8), 0))
        direction = unit(self.angle + self.extra * signed * np.pi)
        sign = np.where(q(4) > 0.5, 1.0, -1.0)
        apply((6,), direction * q(8)[:, None])
        apply((7,), direction)
        apply((9,), direction * (sign * q(8))[:, None])
        apply((10,), direction * sign[:, None])
        if self.world:
            elevation = np.deg2rad(self.sample("倾角"))
            cone = np.deg2rad(self.sample("附加角度"))
            axis = unit(self.angle, elevation)
            perp = unit(self.angle + np.pi * 0.5)
            ring = perp * np.cos(phase)[:, None] + np.cross(axis, perp) * np.sin(phase)[:, None]
            angle = np.where(
                self.mode == 12, self.extra * np.pi * np.sqrt(q(8)), cone + signed * self.extra
            )
            apply((12, 13), axis * np.cos(angle)[:, None] + ring * np.sin(angle)[:, None])
            apply((14,), uniform * (q(8) / (1 + abs(self.extra) * 5))[:, None])
        apply(
            (8,),
            vec(-self.inherit[:, 1], self.inherit[:, 0]) * sign[:, None] + uniform * self.extra[:, None],
        )
        apply((11,), self.inherit + uniform * self.extra[:, None])
        return velocity * speed[:, None] + self.inherit * (self.sample("继承速度") * 0.01)[:, None]

    def location(self, age):
        q = self.noise
        t, h = drag(age, self.drag)
        accel = (
            unit(np.deg2rad(self.sample("重力方向", 180)), np.deg2rad(self.sample("重力倾角")))
            * self.force[:, None]
        )
        accel[self.mode == 5] *= -1.0
        base = self.birth_velocity * t[:, None]
        whirl = np.isin(self.mode, (2, 3, 4))
        vortex = self.mode == 4
        fire = self.mode == 5
        if whirl.any():
            spin = t * (self.angle + np.pi * 2) * np.where(self.mode == 3, 2 * q(11) - 1, 1.0)
            if self.world:
                spin += t * np.deg2rad(self.sample("附加角度"))
            x, y, z = base.T
            dx = x * np.cos(spin) - y * np.sin(spin)
            dy = y * np.cos(spin) + x * np.sin(spin)
            base[whirl, 0] = dx[whirl]
            base[whirl, 2 if self.world else 1] = dy[whirl]
            radius = (0.15 + abs(self.force) * 0.25) * t + np.linalg.norm(
                self.birth_velocity, axis=1
            ) * t * 0.3
            phase = q(7) * np.pi * 2 + spin
            rise = vec(
                radius * np.sin(phase),
                np.linalg.norm(self.birth_velocity, axis=1) * t,
                radius * np.cos(phase) if self.world else 0,
            )
            base[vortex] = rise[vortex]
            accel[vortex] = 0.0
        if fire.any():
            base[fire, 0] += ((np.sin(q(11) * 15 + t * 9) - np.sin(q(11) * 15)) * self.extra * 0.5)[fire]
        return self.start + base + accel * h[:, None]

    def floor(self):
        if not self.world:
            return
        mode = self.ctl.choices("地板", self.born)
        y = self.sample("地板高度")
        hit = (mode > 0) & (self.pos[:, 1] < y)
        if not hit.any():
            return
        # Find the first crossing even when an animated emitter starts in motion.
        lo = np.zeros_like(y)
        hi = self.clock.copy()
        for _ in range(12):
            mid = 0.5 * (lo + hi)
            below = self.location(mid)[:, 1] < y
            hi = np.where(below, mid, hi)
            lo = np.where(below, lo, mid)
        glued = hit & (mode == 2)
        self.pos[glued] = self.location(hi)[glued]
        self.pos[hit, 1] = y[hit]
        self.velocity_now[hit, 1] = 0
        self.velocity_now[glued] = 0
        bounce = hit & (mode == 3) & (self.drag < 1.0e-6)
        if bounce.any():
            g = np.maximum(0.0001, -self.force * np.cos(np.deg2rad(self.sample("重力方向", 180))))
            rebound = (
                self.sample("反弹量") * 0.01 * (1 - self.noise(27) * self.sample("反弹随机量") * 0.01)
            ).clip(0, 1)
            speed = np.maximum(0, g * hi - self.birth_velocity[:, 1]) * np.sqrt(rebound)
            age = self.clock - hi
            for _ in range(10):
                cross = (2 * speed / g < age) & bounce
                if not cross.any():
                    break
                age[cross] -= 2 * speed[cross] / g[cross]
                speed[cross] *= np.sqrt(rebound[cross])
            self.pos[bounce, 1] += np.maximum(0, (speed * age - 0.5 * g * age * age))[bounce]
            self.velocity_now[bounce, 1] = (speed - g * age)[bounce]
