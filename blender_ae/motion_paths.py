# SPDX-License-Identifier: GPL-3.0-or-later
"""Burst, connected vectors and path traces in the composition plane."""

import itertools
import math

from mathutils import Vector

from . import animation, engine, layerfx, model, motion_layers, trim
from .timing import rate

PALE = (0.94, 0.96, 1.0, 1.0)


class Pen(layerfx.LayerGraph):
    def node(self, kind, **inputs):
        n = self.geo(kind)
        for key, value in inputs.items():
            self.wire(value, n.inputs[key])
        return n.outputs[0]

    def time(self):
        self.t["bae_time_motion"] = True
        return self.parameter(trim.IN_CLOCK, 0, -1.0e7, 1.0e7)

    def stroke(self, path, width):
        half = self.mul(0.5, width)
        profile = self.node(
            "CurvePrimitiveLine", Start=self.combine(half, 0, 0), End=self.combine(self.mul(half, -1), 0, 0)
        )
        return self.node("CurveToMesh", Curve=path, **{"Profile Curve": profile})

    def finish_layer(self, s, r, result):
        material = self.node("SetMaterial", Geometry=result, Material=r.obj.active_material)
        material.node.name = "BA.TrimMaterial"
        m = self.put(r.obj, material)
        if self.t.get("bae_time_motion"):
            r.obj["bae_behavior"] = True
            trim.sync(s, r, m)
        r.expanded = "E"
        s.bae.tab = "FX"
        return m


def burst(s, count=12, radius=1.0, lifetime=0.65, stroke=0.04, color=PALE, name="放射线"):
    start = s.frame_current
    source = model.active(s)
    center = (
        source.obj.matrix_world.translation.copy()
        if source and source.obj and source.kind not in {"CAMERA", "LIGHT", "SOUND"}
        else Vector((0, 0, 0))
    )
    r = engine.create(s, "RECT", name, color=color, first=start, duration=max(1, s.frame_end + 1 - start))
    if source and source.obj and source.kind not in {"CAMERA", "LIGHT", "SOUND"}:
        r.obj.location = center
    g = Pen("放射线", "MOTION_BURST")
    p = g.parameter
    dt = g.time()
    duration = p("动画时长", lifetime, 0.01, 3600)
    total = g.op("ROUND", p("射线数量", count, 1, 256))
    width = p("线宽", stroke, 0.0001, 100)
    inside = p("内半径", 0.06, 0, 1000)
    outside = p("外半径", radius, 0, 1000)
    turn = p("旋转角度", 0, -36000, 36000)
    step = p("依次延迟", 0, 0, 5)
    sweep = g.mul(math.pi / 180, p("分布角度", 360, -360, 360))
    idx = g.geo("InputIndex").outputs[0]
    line = g.node("MeshLine", Count=g.mul(2, total), Offset=(0.0, 0.0, 0.0))
    index = g.op("FLOOR", g.mul(0.5, idx))
    rot = g.add(g.mul(math.pi / 180, turn), g.mul(sweep, g.div(index, total)))
    time = g.div(g.minus(dt, g.mul(step, index)), duration)
    z = g.clip(time)
    # The two ends of each ray advance at different rates.
    tail = g.mul(z, z)
    head = g.inv(g.pow(g.inv(z), 3))
    d = g.choose(g.op("MODULO", idx, 2), tail, head)
    dist = g.choose(d, inside, outside)
    point = g.combine(g.mul(dist, g.op("COSINE", rot)), g.mul(dist, g.sine(rot)), 0)
    mesh = g.set_position(line, point)
    boundary = g.node("MeshToCurve", Mesh=mesh, Selection=g.test(g.op("MODULO", idx, 2), 0))
    result = g.stroke(boundary, width)
    visible = g.op("LESS_THAN", dt, g.add(duration, g.mul(step, total)))
    result = g.switch("GEOMETRY", visible, None, result)
    g.finish_layer(s, r, result)
    s.frame_set(start)
    return r


def vector(s, mode="CHAIN", stroke=0.02, color=PALE, name="连线"):
    items = motion_layers.rows(s, 2)
    sources = [r.obj for r in items]
    if len(sources) > 24 and mode == "NETWORK":
        raise ValueError("全连接的图层过多，请改用顺序连线或分组连接")
    start, end = min(r.first for r in items), max(r.end for r in items)
    r = engine.create(s, "RECT", name, color=color, first=start, duration=end - start)
    g = Pen("连线", "MOTION_VECTOR")
    width = g.parameter("线宽", stroke, 0.0001, 100)
    begin = g.mul(0.01, g.parameter("起点 (%)", 0, 0, 100))
    end = g.mul(0.01, g.parameter("终点 (%)", 100, 0, 100))
    pts = []
    for obj in sources:
        n = g.geo("ObjectInfo", transform_space="RELATIVE")
        n.inputs["Object"].default_value = obj
        pts.append(n.outputs["Location"])
    if mode == "NETWORK":
        pairs = itertools.combinations(pts, 2)
    elif mode == "STAR":
        pairs = ((pts[0], p) for p in pts[1:])
    else:
        pairs = list(zip(pts, pts[1:]))
        if mode == "CLOSED" and len(pts) > 2:
            pairs.append((pts[-1], pts[0]))
    join = g.geo("JoinGeometry")
    for a, b in pairs:
        curve = g.node("CurvePrimitiveLine", Start=a, End=b)
        g.wire(curve, join.inputs[0])
    path = g.node("TrimCurve", Curve=join.outputs[0], Start=begin, End=end)
    g.finish_layer(s, r, g.stroke(path, width))
    return r


def trace(s, interval=1, tail=0.75, stroke=0.028, color=PALE, name="运动轨迹"):
    chosen = motion_layers.rows(s)
    saved = s.frame_current, s.frame_subframe
    paths = []
    try:
        for src in chosen:
            first = max(src.first, s.frame_start)
            last = min(src.end - 1, s.frame_end)
            fc = animation.channels(src).get("P")
            times = fc.times() if fc else []
            if (
                times
                and not src.obj.parent
                and not src.obj.constraints
                and not fc.drivers()
                and not any(f.modifiers for f in fc.fcurves())
            ):
                last = min(last, max(first + 1, math.ceil(max(times))))
            if last <= first:
                continue
            step = max(interval, math.ceil((last - first) / 2000))
            points = []
            for t in range(first, last + step, step):
                s.frame_set(min(last, t))
                points.append(tuple(src.obj.matrix_world.translation))
            if any(math.dist(p, points[0]) > 1.0e-6 for p in points):
                paths.append((src.title, first, src.end, step, points))
    finally:
        s.frame_set(saved[0], subframe=saved[1])
    if not paths:
        raise ValueError("请先选择位置发生变化的图层")
    ids = []
    for title, first, end, step, points in paths:
        r = engine.create(s, "RECT", name + " · " + title, color=color, first=first, duration=end - first, align_camera=False)
        ids.append(r.name)
        mesh = r.obj.data
        mesh.clear_geometry()
        mesh.from_pydata(points, [(i, i + 1) for i in range(len(points) - 1)], [])
        mesh.update()
        g = Pen("运动轨迹", "MOTION_TRACE")
        age = g.time()
        ttl = g.parameter("保留秒数", tail, 0, 36000)
        width = g.parameter("线宽", stroke, 0.0001, 100)
        delay = g.parameter("时间偏移", 0, -36000, 36000)
        dt = g.minus(age, delay)
        idx = g.geo("InputIndex").outputs[0]
        t = g.mul(g.add(idx, 1), step / rate(s))
        started = g.op("LESS_THAN", t, g.add(0.0001, dt))
        alive = g.maximum(g.op("LESS_THAN", ttl, 0.0001), g.op("GREATER_THAN", t, g.minus(dt, ttl)))
        path = g.node("MeshToCurve", Mesh=g.geometry, Selection=g.mul(started, alive))
        g.finish_layer(s, r, g.stroke(path, width))
    model.select_ids(s, ids)
    return ids
