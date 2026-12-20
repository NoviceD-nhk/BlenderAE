# SPDX-License-Identifier: GPL-3.0-or-later
"""Particle Playground. Multiple generators, mask collisions and channel maps."""

import numpy as np

from . import (
    deform,
    dynamics,
    emit,
    materials,
    paintdata,
    particles,
    paths,
    references,
    shatter,
)
from .layerfx import pixel_size
from .simgeo import COVER, FADE, INK, TEXTURE, selector

MAPS = (0, 1, 2)
GENERATORS = ("全部", "加农炮", "网格", "图层爆炸", "粒子爆炸")
FIELDS = (
    "无",
    "红色",
    "绿色",
    "蓝色",
    "不透明度",
    "半径",
    "缩放",
    "X 速度",
    "Y 速度",
    "角度",
    "角速度",
    "动摩擦力",
    "静摩擦力",
    "质量",
    "寿命",
)
OPS = ("设置", "加", "减", "乘", "最小值", "最大值")
PREFIXES = ("持久", "临时")
XY = slice(0, 2)
VEL = slice(2, 4)
RGB = slice(4, 7)
OPACITY, RADIUS, AGE, BORN, SOURCE, ROTATION, SPIN, MASS, FRICTION, STATIC, SCALE, LIFE, NUMBER = range(
    7, 20
)
PROPS = (0, 4, 5, 6, OPACITY, RADIUS, SCALE, 2, 3, ROTATION, SPIN, FRICTION, STATIC, MASS, LIFE)
LETTER = "bae_particle_letter"


def controls(g):
    def option(label, choices, section, default=1):
        s = g.option(label, default, choices)
        g.describe(label, "", section)
        return s

    def point(label, section):
        g.point(label, 0.0, 0.0)
        g.describe(label, "m", section)

    def color(label, default, section):
        g.parameter(label, default)
        g.describe(label, "", section)

    g.fixed(g.int("随机种子", 1, 0, 1000000))
    px = g.px
    w, h = g.size
    group = "加农炮"
    point("炮口位置", group)
    g.control("炮管半径", 0, -10000, 10000, "px", group)
    g.control("每秒粒子数", 48, 0, 100000, "个/秒", group)
    g.control("方向", 0, -36000, 36000, "°", group)
    g.control("方向随机范围", 54, 0, 360, "°", group)
    g.control("速度", g.h * 0.64 / px, -100000, 100000, "px/s", group)
    g.control("速度随机范围", g.h * 0.2 / px, 0, 100000, "px/s", group)
    color("炮口颜色", (1.0, 0.21, 0.03), group)
    g.control("粒子半径", max(2.0, w / 480.0), 0.0, 10000.0, "px", group)
    group = "网格"
    point("网格位置", group)
    g.control("宽度", w * 0.55, 0, 100000, "px", group)
    g.control("高度", h * 0.5, 0, 100000, "px", group)
    for label in ("水平粒子数", "垂直粒子数"):
        g.int(label, 0, 0, 160)
        g.describe(label, "", group)
    color("网格颜色", (0.04, 0.34, 0.86), group)
    g.control("网格粒子半径", 3.0, 0, 10000, "px", group)
    g.map_slot("爆炸图层")
    g.control("图层新粒子半径", 2.0, 0, 10000, "px", "图层爆炸")
    g.control("图层速度分散", 80.0, 0, 100000, "px/s", "图层爆炸")
    g.control("新粒子半径", 0.0, 0, 10000, "px", "粒子爆炸")
    g.control("爆炸速度分散", 80.0, 0, 100000, "px/s", "粒子爆炸")
    g.control("爆炸年龄", 0.6, 0, 1000, "s", "粒子爆炸")
    option("爆炸影响", GENERATORS, "粒子爆炸")
    g.control("力", g.h * 0.8 / px, -100000, 100000, "px/s²", "重力")
    g.control("力随机范围", 0.0, 0, 100000, "px/s²", "重力")
    g.control("重力方向", 180, -36000, 36000, "°", "重力")
    option("重力影响", GENERATORS, "重力")
    g.control("排斥力", 0, -100000, 100000, "px/s²", "排斥")
    g.control("作用半径", 45.0, 0, 10000, "px", "排斥")
    option("排斥源", GENERATORS, "排斥")
    option("排斥影响", GENERATORS, "排斥")
    g.fixed(g.int("边界", 1, 1, 10000))
    g.describe("边界", "", "墙壁")
    g.control("弹性", 90, 0, 150, "%", "墙壁")
    for prefix in PREFIXES:
        title = prefix + "属性映射器"
        g.map_slot(prefix + "属性图层")
        for channel in "红绿蓝":
            name = prefix + channel
            option(name + "映射到", FIELDS, title)
            g.control(name + "最小值", 0, -1.0e6, 1.0e6, "", title)
            g.control(name + "最大值", 1, -1.0e6, 1.0e6, "", title)
        if prefix == "临时":
            option("运算符", OPS, title)
        option(prefix + "影响", GENERATORS, title)
    g.map_slot("粒子贴图图层")
    g.map_slot("文字图层")
    option("贴图影响", GENERATORS, "外观")
    option("文字影响", GENERATORS[:3], "外观")
    option("文字顺序", ("从左到右", "从右到左", "随机"), "外观")
    g.boolean("循环文字", True)
    g.boolean("自动定向")
    for label in ("循环文字", "自动定向"):
        g.describe(label, "", "外观")


def build(g):
    controls(g)
    points = particles.points_source(g, "运动场粒子")
    circle = g.op2("MeshCircle", {"Vertices": 18, "Radius": 1.0}, fill_type="NGON")
    square = g.op2("MeshGrid", {"Size X": 2.0, "Size Y": 2.0, "Vertices X": 2, "Vertices Y": 2})
    square = g.uvmap(square, g.vec("MULTIPLY_ADD", g.pos, (0.5, 0.5, 0), (0.5, 0.5, 0)))
    text = g.geo("StringToCurves")
    text.name = "BA.EmitterText"
    text.inputs["Pivot Point"].default_value = "Midpoint"
    text.inputs["Align Y"].default_value = "Middle"
    text.inputs["Size"].default_value = 2.0
    letters = g.op2(
        "TranslateInstances", {"Instances": text.outputs[0], "Translation": g.scale(g.pos, -1.0)}
    )
    glyphs = g.op2("FillCurve", {"Curve": letters})
    turn = materials.node(g.t, "FunctionNodeEulerToRotation", 0)
    g.wire(g.attr(particles.EULER, "FLOAT_VECTOR"), turn.inputs[0])
    scale = g.attr(particles.SCALE, "FLOAT_VECTOR")
    texture = g.attr(TEXTURE)
    letter = g.attr(LETTER, "INT")
    use_letter = g.op("GREATER_THAN", letter, -0.5)

    def group(geo, selection, pick=False):
        return g.op2(
            "InstanceOnPoints",
            {
                "Points": points,
                "Selection": selection,
                "Instance": geo,
                "Scale": scale,
                "Rotation": turn.outputs[0],
                "Pick Instance": pick,
                "Instance Index": letter,
            },
        )

    data = g.join(
        group(circle, g.inv(g.maximum(use_letter, texture))),
        group(square, texture),
        group(glyphs, use_letter, True),
    )
    return g.op2("RealizeInstances", {"Geometry": data})


def wall(ctl):
    mask = deform.mask_node(ctl.row.obj)
    valid = [i for i in paths.indices(mask) if paths.is_closed(mask, i)]
    chosen = round(ctl.get("边界")) - 2
    if not 0 <= chosen < len(valid):
        return {}
    index = valid[chosen]
    result = {}
    for i in range(paths.count(mask, index)):
        label, scale = paths.incoming(mask, index, i)
        for key in ("蒙版点", "手柄", "入手柄"):
            tag = label if key == "入手柄" else key
            socket = paths.socket(mask, index, f"{tag} {i + 1}")
            if socket:
                ch = materials.make_control(socket, "default_value", key, "VECTOR")
                ch.indices = (0, 1)
                if key == "入手柄":
                    ch.factor = -scale
                result[i, key] = ch
    return result


def boundary(channels, t):
    if not channels:
        return []
    size = max(i for i, key in channels) + 1
    path = []

    def value(i, key):
        ch = channels.get((i % size, key))
        return np.array(paintdata.values(ch, t)) if ch else np.zeros(2)

    for i in range(size):
        p, q = value(i, "蒙版点"), value(i + 1, "蒙版点")
        a, b = value(i, "手柄"), value(i + 1, "入手柄")
        path.append(p)
        if (abs(a) + abs(b)).max() > 1.0e-6:
            for k in range(1, deform.CURVE_STEPS):
                u, v, w = deform.bezier_weights(k)
                path.append(p + (q - p) * u + a * v + b * w)
    return path


def bounce(a, prior, path, elasticity):
    if not len(path) or not len(a):
        return
    travel = a[:, XY] - prior
    best = np.ones(len(a))
    normal = np.zeros_like(travel)
    for i, b in enumerate(path):
        origin = path[i - 1]
        dx, dy = b - origin
        length = np.hypot(dx, dy)
        if length < 1.0e-9:
            continue
        x, y = (origin - prior).T
        det = travel[:, 0] * dy - travel[:, 1] * dx
        ok = abs(det) > 1.0e-10
        denom = np.where(ok, det, 1.0)
        t = (x * dy - y * dx) / denom
        u = (x * travel[:, 1] - y * travel[:, 0]) / denom
        hit = ok & (t > 1.0e-8) & (t <= best) & (u >= 0) & (u <= 1)
        best[hit] = t[hit]
        normal[hit] = (-dy / length, dx / length)

    def reflect(v):
        return (1 + elasticity) * np.sum(v * normal, axis=1, keepdims=True) * normal

    a[:, XY] -= (1.0001 - best[:, None]) * reflect(travel)
    a[:, VEL] -= reflect(a[:, VEL])


def ref(ctl, i):
    t = ctl.mod.node_group
    uid = t.get(selector(i), references.NONE)
    return ctl.row if uid == references.LOCAL else ctl.scene.bae.layers.get(uid)


def signature(ctl):
    data = [(key, paintdata.signature(ch)) for key, ch in wall(ctl).items()]
    for i in MAPS:
        row = ref(ctl, i)
        if row:
            data.append((row.name, row.first, row.end, row.origin, row.stretch, row.remap))
            if row.remap:
                from .animation import Channel

                data.append(paintdata.signature(Channel(row.obj, "bae_seconds", "", custom=True)))
    text = ref(ctl, 4)
    node = ctl.mod.node_group.nodes.get("BA.EmitterText")
    body = text.obj.data.body if text and text.obj and text.obj.type == "FONT" else ""
    if node:
        if node.inputs["String"].default_value != body:
            node.inputs["String"].default_value = body
        if body and node.inputs["Font"].default_value != text.obj.data.font:
            node.inputs["Font"].default_value = text.obj.data.font
    data.extend([body, bool(ref(ctl, 3))])
    return data


def affects(a, mode):
    return np.ones(len(a), bool) if mode == 1 else a[:, SOURCE] == round(mode) - 1


def operate(old, value, mode):
    if mode == 2:
        return old + value
    if mode == 3:
        return old - value
    if mode == 4:
        return old * value
    if mode == 5:
        return np.minimum(old, value)
    if mode == 6:
        return np.maximum(old, value)
    return value


class System(dynamics.Simulation):
    width = 20
    checkpoints = 3

    def __init__(self, ctl, sources):
        super().__init__(ctl, sources)
        self.px = pixel_size(ctl.row.obj)
        self.maps = []
        self.data_by_frame = {}
        for source in sources:
            if source is None:
                self.maps.append(None)
            elif not isinstance(source, tuple) and source.source == "MOVIE":
                self.maps.append(source)
            else:
                self.maps.append(shatter.grid(source, 768))

    def bind(self, ctl):
        self.ctl = ctl
        self.boundary = wall(ctl)

    def current(self):
        return self.ctl.first + self.tick * self.ctl.scale / self.hz

    def picture(self, i):
        image = self.maps[i]
        if image is None:
            return None
        row = ref(self.ctl, i)
        time = self.current()
        if not row or not row.first <= time < row.end:
            return None
        if isinstance(image, np.ndarray):
            return image
        from . import film

        index = film.frame_at(self.ctl.scene, row, time)
        if self.data_by_frame.get(i, (None,))[0] != index:
            raw = film.pixels(image, index).astype(np.float32) / 255.0
            self.data_by_frame[i] = (index, raw)
        return self.data_by_frame[i][1]

    def append(self, part):
        self.data = np.vstack((self.data, part))[-10000:]

    def initial(self, source, count, radius, color, numbers):
        a = np.zeros((count, self.width), float)
        a[:, BORN] = self.tick
        a[:, SOURCE] = source
        a[:, OPACITY] = 1.0
        a[:, RADIUS] = radius
        a[:, RGB] = color[:3]
        a[:, MASS] = 1.0
        a[:, SCALE] = 100.0
        a[:, LIFE] = 1.0e6
        a[:, NUMBER] = numbers
        return a

    def spawn(self, p, dt):
        first = int(self.total)
        self.total += max(0.0, p["每秒粒子数"]) * dt
        count = min(10000, int(self.total) - first)
        if count > 0 and p["粒子半径"] > 0:
            ids = np.arange(first, first + count)
            q = lambda i: emit.random(ids, self.seed, i)
            a = self.initial(1, count, p["粒子半径"], p["炮口颜色"], ids)
            r = p["炮管半径"]
            offsets = (
                np.c_[2 * q(0) - 1, 2 * q(1) - 1]
                if r >= 0
                else emit.unit(q(0) * 2 * np.pi)[:, :2] * np.sqrt(q(1))[:, None]
            )
            a[:, XY] = p["炮口位置"] + offsets * abs(r) * self.px
            angle = np.deg2rad(p["方向"] + (q(2) - 0.5) * p["方向随机范围"])
            speed = p["速度"] + (q(3) - 0.5) * p["速度随机范围"]
            a[:, VEL] = emit.unit(angle)[:, :2] * speed[:, None]
            self.append(a)
        w, h = round(p["水平粒子数"]), round(p["垂直粒子数"])
        if w > 0 and h > 0 and p["网格粒子半径"] > 0:
            count = min(10000, w * h)
            idx = np.arange(count)
            a = self.initial(2, count, p["网格粒子半径"], p["网格颜色"], idx)
            u = (idx % w) / max(1, w - 1) - 0.5 if w > 1 else idx * 0.0
            v = 0.5 - (idx // w) / max(1, h - 1) if h > 1 else idx * 0.0
            a[:, XY] = p["网格位置"] + self.px * np.c_[u * p["宽度"], v * p["高度"]]
            self.append(a)
        r = p["图层新粒子半径"]
        if r <= 0.0001:
            return
        image = self.picture(0)
        if image is None:
            return
        wh = self.extent / self.px
        step = max(2 * r, np.sqrt(wh.prod() / 2500), 1.0)
        w, h = np.maximum(1, np.round(wh / step).astype(int))
        ids = np.arange(min(w * h, 2800))
        uv = np.c_[(ids % w + 0.5) / w, (ids // w + 0.5) / h]
        rgba = dynamics.sample(image, uv)
        keep = rgba[:, 3] > 0.0001
        if not keep.any():
            return
        idx = ids[keep] + self.tick * 2800
        a = self.initial(3, len(idx), r, (1.0, 1.0, 1.0), idx)
        a[:, XY] = (uv[keep] - 0.5) * self.extent
        a[:, RGB] = rgba[keep, :3]
        a[:, OPACITY] = rgba[keep, 3]
        speed = emit.random(idx, self.seed, 9) * p["图层速度分散"]
        a[:, VEL] = emit.unit(emit.random(idx, self.seed, 7) * 2 * np.pi)[:, :2] * speed[:, None]
        self.append(a)

    def explode(self, p):
        r = p["新粒子半径"]
        if r <= 0 or not len(self.data):
            return
        a = self.data
        hit = (
            (a[:, RADIUS] > r)
            & (a[:, AGE] >= p["爆炸年龄"])
            & (a[:, SOURCE] != 4)
            & affects(a, p["爆炸影响"])
        )
        if not hit.any():
            return
        old = a[hit]
        self.data = a[~hit]
        copies = np.clip(np.floor((old[:, RADIUS] / max(0.01, r)) ** 2), 2, 32).astype(int)
        spawned = np.repeat(old, copies, axis=0)[:10000]
        ids = self.tick * 10000 + np.arange(len(spawned))
        speed = emit.random(ids, self.seed, 17) * p["爆炸速度分散"]
        spawned[:, VEL] += emit.unit(emit.random(ids, self.seed, 16) * 2 * np.pi)[:, :2] * speed[:, None]
        spawned[:, AGE] = 0.0
        spawned[:, BORN] = self.tick
        spawned[:, RADIUS] = r
        spawned[:, NUMBER] = ids
        spawned[:, SOURCE] = 4
        self.append(spawned)

    def map(self, p, a, i):
        if not len(a):
            return
        prefix = PREFIXES[i]
        pic = self.picture(i + 1)
        if pic is None:
            return
        uv = a[:, XY] / self.extent + 0.5
        enabled = affects(a, p[prefix + "影响"]) & np.all((uv >= 0) & (uv < 1), axis=1)
        if not enabled.any():
            return
        rgba = dynamics.sample(pic, uv[enabled])
        for j, name in enumerate("红绿蓝"):
            key = prefix + name
            code = round(p[key + "映射到"]) - 1
            if not 0 < code < len(PROPS):
                continue
            col = PROPS[code]
            x = p[key + "最小值"]
            value = x + (p[key + "最大值"] - x) * rgba[:, j]
            prior = a[enabled, col]
            changed = operate(prior, value, p["运算符"]) if i else value
            a[enabled, col] = prior + (changed - prior) * rgba[:, 3].clip(0, 1)

    def repel(self, p, a, dt):
        k = p["排斥力"]
        radius = p["作用半径"]
        if k == 0.0 or radius <= 0:
            return
        pairs = dynamics.pairs(a[:, XY], radius * self.px)
        if not pairs:
            return
        i, j, axis, d = pairs
        impulse = axis * (k * dt * (1.0 - d / (radius * self.px)))[:, None]
        source = affects(a, p["排斥源"])
        target = affects(a, p["排斥影响"])
        dynamics.action(a[:, VEL], j, impulse * (source[i] & target[j])[:, None])
        dynamics.action(a[:, VEL], i, -impulse * (source[j] & target[i])[:, None])

    def advance(self, p, dt):
        a = self.data
        if len(a):
            self.map(p, a, 0)
            old = a[:, XY].copy()
            temporary = a.copy()
            self.map(p, temporary, 1)
            offset = temporary[:, VEL] - a[:, VEL]
            accel = p["力"] + (emit.random(a[:, NUMBER], self.seed, 9) - 0.5) * p["力随机范围"]
            accel *= affects(a, p["重力影响"])
            held = (np.linalg.norm(temporary[:, VEL], axis=1) < 0.00001) & (
                abs(accel) < temporary[:, STATIC]
            )
            accel[held] = 0.0
            accel /= np.maximum(0.0001, temporary[:, MASS])
            dv = emit.unit(np.deg2rad(p["重力方向"]))[:2] * accel[:, None] * dt
            a[:, VEL] += dv
            self.repel(p, a, dt)
            a[:, VEL] *= np.power(1 - temporary[:, FRICTION, None].clip(0, 1), dt * 30)
            a[:, XY] += (a[:, VEL] - 0.5 * dv + offset) * dt * self.px
            bounce(a, old, boundary(self.boundary, self.current()), p["弹性"] * 0.01)
            a[:, AGE] += dt
            a[:, ROTATION] += temporary[:, SPIN] * dt
            self.data = a[
                (a[:, AGE] <= temporary[:, LIFE]) & np.all(abs(a[:, XY]) < self.extent * 8, axis=1)
            ]
        self.spawn(p, dt)
        self.explode(p)

    def write(self, mesh, data, p):
        if not len(data):
            mesh.clear_geometry()
            return
        a = data.copy()
        self.map(p, a, 1)
        ctl = self.ctl
        text = ref(ctl, 4)
        n = len(text.obj.data.body) if text and text.obj and text.obj.type == "FONT" else 0
        letters = np.full(len(a), -1, np.int32)
        use_text = affects(a, p["文字影响"]) & (a[:, SOURCE] <= 2) & (n > 0)
        if n > 0:
            ix = a[:, NUMBER].astype(int)
            if not p["循环文字"]:
                a[use_text & (ix >= n), OPACITY] = 0.0
            ix = ix % n
            if p["文字顺序"] == 2:
                ix = n - 1 - ix
            if p["文字顺序"] == 3:
                ix = (n * emit.random(a[:, NUMBER], self.seed, 51)).astype(int)
            letters[use_text] = ix[use_text]
        tex = affects(a, p["贴图影响"]) & (~use_text) & bool(ref(ctl, 3))
        particle_size = self.px * np.maximum(0.0001, a[:, RADIUS]) * np.maximum(0.0, a[:, SCALE]) * 0.01
        positions = np.c_[a[:, XY], np.zeros(len(a))]
        particles.write(mesh, positions)
        angle = np.deg2rad(a[:, ROTATION])
        if p["自动定向"]:
            angle += np.arctan2(-a[:, 2], a[:, 3])
        shatter.attr(
            mesh, particles.SCALE, "FLOAT_VECTOR", emit.vec(particle_size, particle_size, particle_size)
        )
        shatter.attr(mesh, particles.EULER, "FLOAT_VECTOR", emit.vec(0, 0, angle))
        shatter.attr(mesh, INK, "FLOAT_COLOR", np.c_[np.maximum(0.0, a[:, RGB]), np.ones(len(a))])
        shatter.attr(mesh, FADE, "FLOAT", 1.0 - a[:, OPACITY].clip(0, 1))
        shatter.attr(mesh, TEXTURE, "FLOAT", tex)
        shatter.attr(mesh, COVER, "FLOAT", ~tex)
        shatter.attr(mesh, LETTER, "INT", letters)
