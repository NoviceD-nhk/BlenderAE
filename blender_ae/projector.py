# SPDX-License-Identifier: GPL-3.0-or-later
"""Coordinates for layer-space filters. Axis Y points up, Z towards the viewer."""

import math

from . import photofx

RAD = math.pi / 180
EYE = (0, 0, 1)


def describe(g, labels, unit=None, section=None):
    if isinstance(labels, str):
        labels = (labels,)
    for label in labels:
        socket = g.start.outputs.get(label)
        if not socket:
            continue
        if unit is not None:
            g.t["bae_unit_" + socket.identifier] = unit
        if section is not None:
            g.t["bae_section_" + socket.identifier] = section


def vector_mix(g, amount, a, b):
    return g.vec("ADD", a, g.scale(g.vec("SUBTRACT", b, a), amount))


def combine_over(g, front, af, back, ab):
    tail = g.mul(ab, g.inv(af))
    alpha = g.add(af, tail)
    color = g.vec("ADD", g.scale(front, af), g.scale(back, tail))
    return g.scale(color, g.div(1, g.maximum(alpha, 1e-7))), alpha


def centered(g, label=None, x=0, y=0):
    if label:
        uv = photofx.to_uv(g, photofx.point(g, label, x, y))
    else:
        uv = (0.5, 0.5, 0)
    return g.vec("MULTIPLY", g.vec("SUBTRACT", g.uv, uv), (*g.size, 0))


def inside(g, uv):
    x, y, _ = g.parts(g.vec("ABSOLUTE", g.vec("SUBTRACT", uv, (0.5, 0.5, 0))))
    return g.op("LESS_THAN", g.maximum(x, y), 0.5000001)


def angles(g, labels=("旋转 X", "旋转 Y", "旋转 Z"), defaults=(0, 0, 0)):
    a = g.combine(*(g.parameter(k, v, -36000, 36000) for k, v in zip(labels, defaults)))
    describe(g, labels, "°", "旋转")
    return g.scale(a, RAD)


def rotate(g, vec, rotation, inverse=False):
    n = g.make("VectorRotate")
    n.rotation_type = "EULER_XYZ"
    n.invert = inverse
    g.wire(vec, n.inputs["Vector"])
    g.wire(rotation, n.inputs["Rotation"])
    return n.outputs[0]


def lonlat(g, normal):
    x, y, z = g.parts(normal)
    return g.combine(
        g.frac(g.add(0.5, g.mul(g.angle(z, x), 1 / math.tau))),
        g.add(0.5, g.mul(g.op("ARCSINE", g.maximum(-1, g.minimum(y, 1))), 1 / math.pi)),
    )


def sphere(g, uv):
    u, v, _ = g.parts(g.vec("MULTIPLY_ADD", uv, (math.tau, math.pi, 0), (-math.pi, -math.pi / 2, 0)))
    h = g.op("COSINE", v)
    return g.combine(g.mul(h, g.sine(u)), g.sine(v), g.mul(h, g.op("COSINE", u)))


def cube_uv(g, dir, vertical=True):
    # Choose a face by largest magnitude; ties belong to X, then Y.
    x, y, z = g.parts(dir)
    ax, ay, az = g.parts(g.vec("ABSOLUTE", dir))
    xm = g.inv(g.op("LESS_THAN", ax, g.maximum(ay, az)))
    ym = g.op("GREATER_THAN", ay, az)
    sx, sy, sz = [g.op("SIGN", v) for v in (x, y, z)]
    mag = g.maximum(ax, g.maximum(ay, az))
    # Front in the centre. The back folds down for the vertical cross.
    back = g.op("LESS_THAN", z, 0)
    neg = g.minus(0, y)
    u = g.choose(xm, g.choose(ym, g.mul(x, sz), x), g.mul(-1, g.mul(z, sx)))
    v = g.choose(xm, g.choose(ym, g.mul(y, sz) if vertical else y, g.mul(-1, g.mul(z, sy))), y)
    column = g.choose(xm, 1 if vertical else g.add(1, g.mul(2, back)), g.add(1, sx))
    row = g.choose(xm, g.choose(ym, g.mul(-2, back) if vertical else 0, sy), 0)
    base = g.combine(g.add(column, 0.5), g.add(2.5 if vertical else 1.5, row))
    half = g.scale(g.combine(u, v), g.div(0.5, mag))
    return g.vec("MULTIPLY", g.vec("ADD", base, half), (1 / 3, 1 / 4, 0) if vertical else (1 / 4, 1 / 3, 0))


def rectilinear(g, fov):
    x, y = g.xy
    d = g.op("TANGENT", g.mul(fov, RAD / 2))
    v = g.combine(
        g.mul(g.minus(g.mul(x, 2), 1), d),
        g.mul(g.minus(g.mul(y, 2), 1), g.mul(d, g.size[1] / g.size[0])),
        1,
    )
    return g.vec("NORMALIZE", v)
