# SPDX-License-Identifier: GPL-3.0-or-later
"""Paint a displacement field in layer space. The saved graph needs no Python."""

import math

import numpy as np
from mathutils import Vector

from . import deform, materials, warp

SIZE = 128
TOOLS = ("向前变形", "湍流", "顺时针旋转", "逆时针旋转", "凹陷", "膨胀", "转移像素", "反射", "仿制", "重建")
REPEAT = {2, 3, 4, 5, 6, 10}


def build(g, w, h, sub, pixel):
    warp.resolution(g, sub, 7)
    g.t["bae_quality"] = 7
    g.t["bae_liquid"] = [w, h, pixel]
    data = warp.point_source(g, [(0.0, 0.0, 0.0)] * ((SIZE + 1) ** 2))
    g.option("工具", 1, TOOLS)
    g.parameter("画笔大小", min(220, max(12, min(w, h) * 0.28 / pixel)), 1, 8192)
    g.parameter("画笔压力", 60, 0, 100)
    g.parameter("湍流抖动", 50, 0, 100)
    g.option("冻结区域蒙版", 1, ("无", "当前蒙版"))
    g.boolean("查看网格")
    strength = g.mul(g.parameter("扭曲百分比", 100, -500, 500), 0.01)
    offset = g.point("扭曲网格位移", 0, 0)
    pos = g.geo("InputPosition").outputs[0]
    mapped = g.vec("MULTIPLY_ADD", g.vec("SUBTRACT", pos, offset), (1 / w, 1 / h, 0), (0.5, 0.5, 0))

    mapped.node.name = "BA.LayerCoordinates"

    def axis(v):
        x = g.mul(g.clip(v), SIZE)
        i = g.minimum(SIZE - 1, g.op("FLOOR", x))
        return i, g.minus(x, i)

    x, u = axis(g.parts(mapped)[0])
    y, v = axis(g.parts(mapped)[1])
    i = g.add(x, g.mul(y, SIZE + 1))

    def lerp(a, b, t):
        return g.vec("ADD", a, g.scale(g.vec("SUBTRACT", b, a), t))

    a, b, c, d = [warp.at(g, data, g.add(i, offset)) for offset in (0, 1, SIZE + 1, SIZE + 2)]
    delta = lerp(lerp(a, b, u), lerp(c, d, u), v)
    return g.vec("ADD", pos, g.scale(delta, strength))


def params(m):
    return {
        ch.label: ch.values() if ch.indexed else ch.values()[0] for tag, ch in materials.mod_controls(m)
    }


def read(m):
    obj = warp.data_object(m.node_group)
    if not obj or len(obj.data.vertices) != (SIZE + 1) ** 2:
        raise ValueError("找不到液化网格")
    data = np.empty((SIZE + 1, SIZE + 1, 3), dtype=np.float32)
    obj.data.vertices.foreach_get("co", data.ravel())
    return data


def write(m, data):
    mesh = warp.data_object(m.node_group).data
    mesh.vertices.foreach_set("co", np.ascontiguousarray(data, dtype=np.float32).ravel())
    mesh.update()


def source_grid(w, h):
    u = np.linspace(-0.5, 0.5, SIZE + 1, dtype=np.float32)
    return np.stack(np.meshgrid(w * u, h * u), axis=-1)


def mask_weight(obj, coords):
    node = deform.mask_node(obj)
    if not node:
        raise ValueError("请先在当前图层用钢笔绘制闭合蒙版")
    from . import point_tools

    pts, arms = point_tools.mask_geometry(node)
    incoming = point_tools.in_handles(node, arms)
    poly = []
    for i, a in enumerate(pts):
        j = (i + 1) % len(pts)
        for k in range(deform.CURVE_STEPS if arms[i].length + incoming[j].length > 1e-5 else 1):
            poly.append(warp.cubic(a, a + arms[i], pts[j] + incoming[j], pts[j], k / deform.CURVE_STEPS))
    return coverage(
        poly,
        coords,
        node.inputs["羽化"].default_value,
        node.inputs["扩张"].default_value,
        node.inputs["反转"].default_value,
    )


def coverage(poly, coords, feather, grow, inverse):
    x, y = coords[..., 0], coords[..., 1]
    inside = np.zeros_like(x, dtype=bool)
    nearest = np.full_like(x, 1e12)
    for j, b in enumerate(poly):
        a = poly[j - 1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        d2 = dx * dx + dy * dy
        if d2 < 1e-12:
            continue
        ax, ay = x - a[0], y - a[1]
        if abs(dy) > 1e-12:
            inside ^= ((a[1] > y) != (b[1] > y)) & (ax < dx * ay / dy)
        t = np.clip((ax * dx + ay * dy) / d2, 0, 1)
        nearest = np.minimum(nearest, (ax - t * dx) ** 2 + (ay - t * dy) ** 2)
    distance = np.where(inside, 1, -1) * np.sqrt(nearest) + grow
    weight = np.clip(0.5 + distance / max(1e-6, feather), 0, 1)
    return 1 - weight if inverse > 0.5 else weight


class Stroke:
    def __init__(self, m, point, clone=None):
        self.mod = m
        self.settings = p = params(m)
        self.old = read(m)
        self.data = self.old.copy()
        self.tool = int(p["工具"])
        self.length = np.array(m.node_group["bae_liquid"][:2], np.float32)
        self.radius = p["画笔大小"] * m.node_group["bae_liquid"][2] * 0.5
        self.strength = p["画笔压力"] * 0.01
        self.offset = np.array(p["扭曲网格位移"], np.float32)
        self.grid = source_grid(*self.length) + self.offset
        self.weight = 1
        if p["冻结区域蒙版"] == 2:
            self.weight = 1 - mask_weight(m.id_data, self.grid)
        self.start = self.prev = np.array(point, np.float32)
        self.changed = False
        if self.tool == 9:
            if clone is None:
                raise ValueError("仿制前请先按 Alt 单击源位置")
            self.clone = np.array(clone, np.float32) - self.start
        self.seq = 0

    def stamp(self, center, delta):
        tool = self.tool
        disp = self.data[:, :, :2]
        current = self.grid + disp
        vec = current - center
        d2 = (vec * vec).sum(axis=2) / (self.radius**2)
        # A compact kernel with zero slope at the edge avoids a hard ring.
        mask = (np.maximum(0, 1 - d2) ** 2 * self.weight * self.strength)[..., None]
        if not mask.any():
            return
        if tool in (1, 7):
            if not np.any(delta):
                return
            effect = delta if tool == 1 else np.array([-delta[1], delta[0]])
        elif tool in (3, 4):
            theta = (-1 if tool == 3 else 1) * 0.21
            effect = vec @ np.array(
                [[math.cos(theta) - 1, math.sin(theta)], [-math.sin(theta), math.cos(theta) - 1]]
            )
        elif tool in (5, 6):
            effect = vec * (-0.17 if tool == 5 else 0.17)
        elif tool == 2:
            self.seq += 1
            angle = self.settings["湍流抖动"] * 0.015
            xy = vec * (3 + angle * 13) / self.radius
            phase = self.seq * 0.58
            effect = (
                np.stack((np.sin(xy[..., 1] + phase), np.cos(xy[..., 0] - phase)), axis=-1)
                * self.radius
                * 0.07
                * angle
            )
        elif tool == 8:
            length = np.linalg.norm(delta)
            if length < 1e-7:
                return
            normal = np.array([-delta[1], delta[0]]) / length
            effect = -2 * (vec @ normal)[..., None] * normal
        elif tool == 9:
            sample = np.clip(
                np.rint(((self.grid - self.offset + self.clone) / self.length + 0.5) * SIZE), 0, SIZE
            ).astype(np.int32)
            effect = self.old[sample[..., 1], sample[..., 0], :2] - disp
        else:
            effect = -disp
        disp += mask * effect
        self.changed = True

    def move(self, point, hold=False):
        pt = np.array(point, np.float32)
        delta = pt - self.prev
        if not hold and not np.any(delta):
            return
        steps = max(1, min(128, math.ceil(np.linalg.norm(delta) / max(self.radius * 0.2, 1e-5))))
        for i in range(steps):
            self.stamp(self.prev + delta * (i + 0.5) / steps, delta / steps)
        self.prev = pt
        if self.changed:
            write(self.mod, self.data)

    def cancel(self):
        if self.changed:
            write(self.mod, self.old)


def draw(c, m, state, project):
    w, h, pixel = m.node_group["bae_liquid"]
    p = params(m)
    if p["查看网格"] and warp.data_object(m.node_group):
        step = 8
        pts = source_grid(w, h) + np.array(p["扭曲网格位移"]) + read(m)[:, :, :2] * (p["扭曲百分比"] * 0.01)
        for grid in (pts, pts.transpose(1, 0, 2)):
            for row in grid[::step]:
                prev = None
                for point in row[::2]:
                    q = project(Vector(point))
                    if q and prev:
                        c.line(*prev, *c.coords(*q), "7bc8ffb0", 0.8)
                    prev = c.coords(*q) if q is not None else None
    pos = state.get("cursor")
    if pos:
        radius = p["画笔大小"] * pixel * 0.5
        prev = None
        for step in range(49):
            q = step * math.tau / 48
            pt = project(Vector(pos) + Vector((math.cos(q), math.sin(q))) * radius)
            if pt is not None and prev:
                c.line(*prev, *c.coords(*pt), "000000bc", 2.6)
                c.line(*prev, *c.coords(*pt), "eeeef2", 1.1)
            prev = c.coords(*pt) if pt is not None else None
    if p["工具"] == 9 and state.get("clone"):
        pt = project(Vector(state["clone"]))
        if pt is not None:
            x, y = c.coords(*pt)
            c.rect(x - 7, y - 0.5, 14, 1, "ffffff")
            c.rect(x - 0.5, y - 7, 1, 14, "ffffff")
    return (
        "液化  ·  "
        + TOOLS[int(p["工具"]) - 1]
        + ("  ·  Alt 单击取样" if p["工具"] == 9 else "  ·  回车完成")
    )
