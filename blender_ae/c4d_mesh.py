# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert polygon caches and common parametric primitives to Blender geometry."""

import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

from .c4d_reader import number, vector

UNIT = 0.01
BASIS = np.array([1.0, 1.0, -1.0])


def convert(points):
    return np.multiply(points, BASIS) * UNIT


def polygons(name, geom, angle):
    xyz, indices, uv = geom
    if indices is None:
        return None
    # +Z in C4D points into the picture. Reflect Z, reverse winding and
    # flip each UV vertically. A triangle repeats its last index in C4D.
    n = len(indices)
    tri = indices[:, 2] == indices[:, 3]
    order = np.broadcast_to([0, 3, 2, 1], (n, 4)).copy()
    order[tri] = [0, 2, 1, 3]
    mask = np.ones((n, 4), bool)
    mask[tri, 3] = False
    row, col = np.where(mask)
    idx = order[row, col]
    loops = indices[row, idx].astype(np.int32)
    starts = np.cumsum(np.r_[0, 4 - tri[:-1].astype(np.int32)]).astype(np.int32)
    mesh = bpy.data.meshes.new(name)
    try:
        mesh.vertices.add(len(xyz))
        mesh.vertices.foreach_set("co", convert(xyz).astype(np.float32).ravel())
        mesh.loops.add(len(loops))
        mesh.loops.foreach_set("vertex_index", loops)
        mesh.polygons.add(n)
        mesh.polygons.foreach_set("loop_start", starts)
        if uv is not None:
            channel = mesh.uv_layers.new(name="UVMap")
            tex = uv[row, idx].astype(np.float32)
            tex[:, 1] = 1.0 - tex[:, 1]
            channel.uv.foreach_set("vector", tex.ravel())
        mesh.update(calc_edges=True)
        mesh.validate()
        mesh.polygons.foreach_set("use_smooth", np.full(len(mesh.polygons), angle > 0.0, bool))
        if angle > 0:
            mesh.set_sharp_from_angle(angle=min(math.pi, angle))
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
    return mesh


def axis_transform(value):
    turn = {0: (-1.0, "Z"), 1: (1.0, "Z"), 2: (0.0, "X"), 3: (2.0, "X"), 4: (-1.0, "X"), 5: (1.0, "X")}
    angle, axis = turn.get(value, turn[2])
    return Matrix.Rotation(math.pi * 0.5 * angle, 4, axis)


def revolve(name, profile, count, close=False):
    vertices, faces, rings = [], [], []
    for radius, y in profile:
        ring = []
        for j in range(count if radius > 0.00001 else 1):
            theta = 2.0 * math.pi * j / count
            ring.append(len(vertices))
            vertices.append((radius * math.cos(theta) * UNIT, y * UNIT, radius * math.sin(theta) * UNIT))
        rings.append(ring)
    for lower, upper in zip(rings, rings[1:] + (rings[:1] if close else [])):
        for j in range(count):
            cycle = (
                lower[j % len(lower)],
                upper[j % len(upper)],
                upper[(j + 1) % len(upper)],
                lower[(j + 1) % len(lower)],
            )
            face = tuple(dict.fromkeys(cycle))
            if len(face) >= 3:
                faces.append(face)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    return mesh


def primitive(item):
    name = item.name
    p = item.properties
    k = item.kind

    def val(i, default):
        return max(0.0, number(p.get(i), default))

    def segments(i, n=36):
        return int(max(3, min(256, val(i, n))))

    def dims(i):
        v = vector(p.get(i), (200.0,) * 3)
        return tuple(max(0.00001, x * UNIT) for x in v)

    data = None
    if k == 5159:
        b = bmesh.new()
        bmesh.ops.create_cube(b, size=1.0)
        bmesh.ops.scale(b, vec=dims(1100), verts=b.verts[:])
        if val(1107, 0):
            bmesh.ops.bevel(
                b,
                geom=b.edges[:],
                offset=val(1105, 10.0) * UNIT,
                segments=min(16, segments(1106, 4)),
                affect="EDGES",
                clamp_overlap=True,
            )
        data = bpy.data.meshes.new(name)
        b.to_mesh(data)
        b.free()
    elif k == 5161:
        b = bmesh.new()
        bmesh.ops.create_icosphere(
            b, subdivisions=min(5, max(1, int(val(1121, 1)))), radius=val(1120, 100) * UNIT
        )
        data = bpy.data.meshes.new(name)
        b.to_mesh(data)
        b.free()
    elif k in {5160, 5171}:
        r = val(1110 if k == 5160 else 5200, 100.0)
        cnt = segments(1111 if k == 5160 else 5204, 32)
        dy = max(0.0, val(5201, 300.0) * 0.5 - r) if k == 5171 else 0.0
        profile = []
        for theta in np.linspace(-math.pi * 0.5, math.pi * 0.5, max(2, cnt // 4) * 2 + 1):
            y = r * math.sin(theta)
            if dy and abs(y) < 0.000001:
                profile.extend([(r, -dy), (r, dy)])
            else:
                profile.append((r * math.cos(theta), y + math.copysign(dy, y)))
        data = revolve(name, profile, cnt)
    elif k in {5162, 5170}:
        if k == 5170:
            bottom = top = val(5000, 50.0)
            h = val(5005, 200.0) * 0.5
            n = segments(5008)
        else:
            bottom = val(1131, 100.0)
            top = val(1130, 0.0)
            h = val(1132, 200.0) * 0.5
            n = segments(1135)
        data = revolve(name, [(0.0, -h), (bottom, -h), (top, h), (0.0, h)], n)
    elif k == 5163:
        outer, inner = val(1150, 100.0), val(1151, 20.0)
        profile = [
            (outer + inner * math.cos(t), inner * math.sin(t))
            for t in np.linspace(0, math.tau, segments(1152, 18), endpoint=False)
        ]
        data = revolve(name, profile, segments(1153, 48), True)
    elif k == 5164:
        data = revolve(name, [(val(1161, 100.0), 0.0), (val(1160, 0.0), 0.0)], segments(1163))
    elif k == 5165:
        r, t = val(1170, 100.0), val(1171, 50.0)
        h = val(1172, 200.0) * 0.5
        data = revolve(name, [(r, -h), (r, h), (t, h), (t, -h)], segments(1176), True)
    elif k == 5167:
        x, y, z = [u * 0.5 for u in dims(1220)]
        data = bpy.data.meshes.new(name)
        data.from_pydata(
            [(-x, -y, z), (x, -y, z), (x, -y, -z), (-x, -y, -z), (0.0, y, 0.0)],
            [],
            [(3, 2, 1, 0), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)],
        )
    elif k in (5168, 5104):
        x, z = (
            (val(1230, 400.0) * 0.5 * UNIT, val(1231, 400.0) * 0.5 * UNIT)
            if k == 5168
            else (1000.0, 1000.0)
        )
        data = bpy.data.meshes.new(name)
        data.from_pydata([(-x, 0.0, z), (x, 0.0, z), (x, 0.0, -z), (-x, 0.0, -z)], [], [(0, 1, 2, 3)])
    if data:
        data.transform(axis_transform(number(p.get(1300), 2)))
        if k in {5160, 5163, 5171}:
            data.polygons.foreach_set("use_smooth", np.ones(len(data.polygons), bool))
        data.update()
        data.validate()
    return data


def shape(item):
    if item.mesh:
        if item.mesh[1] is not None:
            return polygons(item.name, item.mesh, item.smooth)
        if item.kind == 5101:
            points = convert(item.mesh[0])
            if len(points) < 2:
                return None
            curve = bpy.data.curves.new(item.name, "CURVE")
            curve.dimensions = "3D"
            poly = curve.splines.new("POLY")
            poly.points.add(len(points) - 1)
            poly.points.foreach_set("co", np.c_[points, np.ones(len(points))].astype(np.float32).ravel())
            return curve
    return primitive(item)
