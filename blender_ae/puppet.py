# SPDX-License-Identifier: GPL-3.0-or-later
"""Planar two-link IK. The preview handles and the native modifier solve the same triangle."""

import math

import bpy
from mathutils import Vector

from . import animation, deform, layerfx, materials

JOINTS = {
    "ARM": ("肩膀", "手肘", "手腕"),
    "LEG": ("大腿根", "膝盖", "脚踝"),
    "BODY": ("胯部", "腰部", "脖颈"),
}
NAMES = {"ARM": "手臂 IK", "LEG": "腿脚 IK", "BODY": "身体 IK"}
TWIST = {"ARM": "手腕旋转", "LEG": "脚掌旋转", "BODY": "上身旋转"}
KINDS = set(JOINTS) | {"SWAY", "STRAND", "CLOTH", "PIN_LINK"}
EPS = 1.0e-6


def check(row):
    if (
        not row
        or row.locked
        or not row.obj
        or row.kind not in deform.SUPPORTED
        or row.obj.type != "MESH"
        or "bae_size" not in row.obj
    ):
        raise ValueError("请先选择一张图片、分层插画、平面形状或预合成")
    return row.obj


def controls(m):
    return {ch.label: (tag, ch) for tag, ch in materials.mod_controls(m)}


def connectors(m):
    return {name: control for name, (_, control) in controls(m).items()}


def prepare(g, obj, level):
    g.t["bae_puppet"] = True
    g.t["bae_quality"] = level
    mesh = g.geo("SubdivideMesh")
    mesh.name = "BA.Subdivide"
    g.wire(g.geometry, mesh.inputs[0])
    return mesh.outputs[0], g.geo("InputPosition").outputs[0]


def install(scene, row, g, mesh, xyz):
    obj = row.obj
    mod = g.put(obj, g.set_position(mesh, xyz))
    pivot, _ = animation.anchor_info(obj)
    if pivot:
        obj.modifiers.move(obj.modifiers.find(mod.name), obj.modifiers.find(pivot.name))
    layerfx.adjust_mesh(obj)
    if g.t.get("bae_time_motion"):
        from . import trim

        obj["bae_behavior"] = True
        trim.sync(scene, row, mod)
    obj.update_tag()
    return mod


def smooth(g, u):
    v = g.clip(u)
    return g.mul(g.mul(v, v), g.minus(3, g.mul(2, v)))


def turn(g, xyz, origin, angle, axis="Z"):
    rot = g.make("VectorRotate")
    rot.rotation_type = axis + "_AXIS"
    g.wire(xyz, rot.inputs["Vector"])
    g.wire(origin, rot.inputs["Center"])
    g.wire(angle, rot.inputs["Angle"])
    return rot.outputs["Vector"]


def planar(v):
    return Vector((float(v[0]), float(v[1])))


def point3(p):
    return (p[0], p[1], 0.0)


def sense(ab, ac):
    return 1 if ab.x * ac.y - ab.y * ac.x >= 0 else -1


def lengths(a, b, c):
    x, y = (b - a).length, (c - b).length
    if min(x, y, (a - c).length) < 0.0001:
        raise ValueError("关节太近，请把三个点分开")
    return x, y


def triangle(start, goal, l1, l2, side, extend):
    """Return solved positions also for unreachable and coincident targets."""
    a, v = planar(start), planar(goal) - planar(start)
    d = v.length
    u = v / d if d > EPS else Vector((0, 1))
    s = max(1, d / (l1 + l2)) if extend else 1.0
    r = min(max(d, abs(l1 - l2), EPS), (l1 + l2) * s)
    along = (r * r + (l1 * l1 - l2 * l2) * s * s) / (2 * r)
    rise = math.sqrt(max(0, (l1 * s) ** 2 - along**2))
    return a, a + along * u + side * rise * Vector((-u.y, u.x)), a + u * r


def pose(m):
    t = m.node_group
    kind = t["bae_layerfx"]
    first, _, last = JOINTS[kind]
    ch = connectors(m)
    sign = t["bae_side"] * (-1 if ch["反向弯曲"].values()[0] else 1)
    return triangle(
        ch[first].values(), ch[last].values(), *t["bae_lengths"], sign, bool(ch["允许拉伸"].values()[0])
    )


def native_triangle(g, a, target, l1, l2, side, extend):
    v = g.vec("SUBTRACT", target, a)
    d = g.vec("LENGTH", v)
    u = g.switch("VECTOR", g.op("GREATER_THAN", d, EPS), (0, 1, 0), g.vec("NORMALIZE", v))
    s = g.choose(extend, 1, g.maximum(1, g.div(d, l1 + l2)))
    r = g.minimum(g.maximum(max(abs(l1 - l2), EPS), d), g.mul(l1 + l2, s))
    along = g.div(g.add(g.mul(r, r), g.mul(l1 * l1 - l2 * l2, g.mul(s, s))), g.mul(2, r))
    rise = g.op("SQRT", g.maximum(0, g.minus(g.mul(l1 * l1, g.mul(s, s)), g.mul(along, along))))
    axis = g.vec("CROSS_PRODUCT", (0, 0, 1), u)
    b = g.vec("ADD", g.vec("ADD", a, g.scale(u, along)), g.scale(axis, g.mul(side, rise)))
    return b, g.vec("ADD", a, g.scale(u, r)), s


def angle_between(g, src, dst):
    sine = g.parts(g.vec("CROSS_PRODUCT", src, dst))[2]
    return g.angle(g.vec("DOT_PRODUCT", src, dst), sine)


def deform_ik(g, xyz, kind, rest):
    a, b, c = rest
    first, _, last = JOINTS[kind]
    l1, l2 = lengths(a, b, c)
    initial = sense(c - a, b - a)
    g.t["bae_lengths"] = [l1, l2]
    g.t["bae_side"] = initial
    g.t["bae_joint_rest"] = [v for p in rest for v in p]
    origin = g.point(first, *a)
    target = g.point(last, *c)
    inverse = g.checkbox("反向弯曲")
    extend = g.checkbox("允许拉伸")
    softness = g.parameter("关节柔和度", 30, 0, 100)
    rotate = g.mul(math.pi / 180, g.parameter(TWIST[kind], 0, -3600, 3600))
    follow = g.mul(0.01, g.parameter("跟随旋转", 0 if kind == "LEG" else 100, 0, 100))
    side = g.mul(initial, g.minus(1, g.mul(2, inverse)))
    joint, end, stretch = native_triangle(g, origin, target, l1, l2, side, extend)

    # Rotate about the common joint. Interpolating angles instead of weighted
    # endpoint positions avoids pinching the inside of a bent elbow.
    d1 = (b - a).normalized()
    d2 = (c - b).normalized()
    split = d1 + d2
    if split.length < EPS:
        split = c - a
    split.normalize()
    b0, c0 = point3(b), point3(c)
    arm = g.vec("SUBTRACT", joint, origin)
    forearm = g.vec("SUBTRACT", end, joint)
    q1 = angle_between(g, point3(d1), arm)
    q2 = angle_between(g, point3(d2), forearm)
    diff = g.minus(q2, q1)
    da = g.angle(g.op("COSINE", diff), g.sine(diff))
    rel = g.vec("SUBTRACT", xyz, b0)
    width = g.maximum(EPS, g.mul(0.02 * min(l1, l2), softness))
    weight = smooth(g, g.add(0.5, g.div(g.vec("DOT_PRODUCT", rel, point3(split)), width)))
    angle = g.add(q1, g.mul(weight, da))
    out = g.vec("ADD", joint, turn(g, g.scale(rel, stretch), (0, 0, 0), angle))
    # Keep the foot flat, or rotate a hand independently around the wrist.
    if kind == "BODY":
        weight = smooth(g, g.add(0.5, g.div(g.vec("DOT_PRODUCT", rel, point3(split)), min(l1, l2))))
    else:
        distal = g.vec("DOT_PRODUCT", g.vec("SUBTRACT", xyz, c0), point3(d2))
        weight = g.mul(weight, smooth(g, g.add(0.5, g.div(distal, l2 * 0.28))))
    extra = g.mul(weight, g.minus(rotate, g.mul(g.inv(follow), q2)))
    return turn(g, out, end, extra)


def bind(scene, row, kind, points, *, key=True):
    obj = check(row)
    if kind not in JOINTS or len(points) != 3:
        raise ValueError("请依次点三个关节")
    rest = [planar(p) for p in points]
    lengths(*rest)
    if any(layerfx.kind_of(m) in JOINTS for m in obj.modifiers):
        raise ValueError("此图层已有 IK，双击控制器调整或先移除原绑定")
    g = layerfx.LayerGraph(NAMES[kind], kind)
    try:
        mesh, p = prepare(g, obj, 6)
        mod = install(scene, row, g, mesh, deform_ik(g, p, kind, rest))
    except Exception:
        if not g.t.users:
            bpy.data.node_groups.remove(g.t)
        raise
    if key:
        ch = connectors(mod)
        for name in (*JOINTS[kind][::2], TWIST[kind]):
            ch[name].insert(scene.frame_current_final)
    return mod


def decorate(t, socket, ch):
    name = socket.name
    if name in {
        "跟随旋转",
        "关节柔和度",
        "摆动距离",
        "圆度",
        "延迟",
        "曲线校正",
        "拉直",
        "横向缩放",
        "纵向缩放",
        "风力",
        "衰减",
        "影响范围",
        "强度",
    }:
        ch.step, ch.unit = 0.5, "%"
    elif name in {*TWIST.values(), "相位偏移", "整体旋转", "扭转 Y", "扭转 Z", "旋转幅度"}:
        ch.step, ch.unit = 0.5, "°"
    elif name in {"风间隔", "循环时长", "延迟时间"}:
        ch.step, ch.unit = 0.01, "s"
    elif name == "摆动速度":
        ch.step, ch.unit = 0.01, " 次/秒"
