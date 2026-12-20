# SPDX-License-Identifier: GPL-3.0-or-later
"""Select through transparent source pixels and pen paths without rendering a frame."""

from collections import OrderedDict
from math import radians

from mathutils import Euler, Matrix, Vector
from mathutils.geometry import barycentric_transform, closest_point_on_tri

from . import animation, compositions, deform, materials, paths

pixels = OrderedDict()
MIN_ALPHA = 0.009
CACHE_LIMIT = 32 * 1024 * 1024


def pixel(image, u, v):
    # One bit per pixel. Key by session UID, so reloaded PSD layers get a fresh map.
    if image.source not in {"FILE", "GENERATED"} or image.alpha_mode == "NONE":
        return True
    w, h = image.size
    if not w or not h or image.channels != 4:
        return True
    x, y = min(w - 1, max(0, int(u * w))), min(h - 1, max(0, int(v * h)))
    key = (image.session_uid, w, h, image.alpha_mode, image.is_dirty)
    bits = pixels.get(key)
    if bits is None:
        import numpy as np

        count = w * h
        if count > 24_000_000:
            return image.pixels[(y * w + x) * 4 + 3] > MIN_ALPHA
        samples = np.empty(count * 4, dtype="float32")
        try:
            image.pixels.foreach_get(samples)
        except (ValueError, RuntimeError, TypeError):
            return True
        bits = np.packbits(samples[3::4] > MIN_ALPHA, bitorder="little")
        del samples
        pixels[key] = bits
        while sum(v.nbytes for v in pixels.values()) > CACHE_LIMIT or len(pixels) > 128:
            pixels.popitem(last=False)
    else:
        pixels.move_to_end(key)
    index = y * w + x
    return bool(int(bits[index // 8]) & (1 << (index % 8)))


def point_on_card(obj, world, mesh, face, location):
    """Use the same corner UVs as the rendered mesh, including pin and corner deformations."""
    pt = world.inverted_safe() @ location
    size = obj.get("bae_size")
    if not size or not mesh.uv_layers.active or not mesh.polygons:
        return None
    uv = mesh.uv_layers.active.uv
    vertices = mesh.vertices

    def find(tri):
        p = [vertices[i].co for i in tri.vertices]
        near = closest_point_on_tri(pt, *p)
        if (near - pt).length_squared > 1.0e-9:
            return
        q = [Vector((*uv[i].vector, 0.0)) for i in tri.loops]
        return barycentric_transform(near, *p, *q)

    # Some original-index maps report the face *before* subdivision.
    # Test its triangles first, then fall back to searching the evaluated surface.
    tris = mesh.loop_triangles
    if 0 <= face < len(mesh.polygons):
        j = mesh.polygons[face].loop_start - 2 * face
        for k in range(j, min(len(tris), j + mesh.polygons[face].loop_total - 2)):
            result = find(tris[k])
            if result is not None:
                return result
    for tri in tris:
        result = find(tri)
        if result is not None:
            return result


def mask_alpha(n, point, t=None):
    def read(i, label, default=0.0):
        slot = paths.socket(n, i, label)
        if slot is None:
            return default
        raw = slot.default_value
        value = Vector(raw[:2]) if slot.type == "VECTOR" else raw
        if bag:
            path = slot.path_from_id("default_value")
            for f in bag.fcurves:
                if f.data_path != path:
                    continue
                if slot.type == "VECTOR":
                    if f.array_index < 2:
                        value[f.array_index] = f.evaluate(t)
                else:
                    value = f.evaluate(t)
        return value

    bag = animation.bag(n.id_data) if t is not None else None
    previous = None
    for i in paths.indices(n):
        mode = round(read(i, "模式", 2))
        if mode == 1 or not paths.is_closed(n, i):
            continue
        points = [read(i, f"蒙版点 {j + 1}") for j in range(paths.count(n, i))]
        if len(points) < 3:
            continue
        tangents = [read(i, f"手柄 {j + 1}", Vector((0.0, 0.0))) for j in range(len(points))]
        polygon = []
        for j, b in enumerate(points):
            label, factor = paths.incoming(n, i, j)
            a, ha = points[j - 1], tangents[j - 1]
            hb = read(i, f"{label} {j + 1}", Vector((0.0, 0.0))) * -factor
            if ha.length_squared or hb.length_squared:
                for k in range(1, deform.CURVE_STEPS):
                    u, v, w = deform.bezier_weights(k)
                    polygon.append(a + (b - a) * u + ha * v + hb * w)
            polygon.append(b)
        inside = False
        distance = 1.0e10
        for a, b in zip(polygon, polygon[1:] + polygon[:1]):
            if (a.y > point.y) != (b.y > point.y) and point.x < a.x + (b.x - a.x) * (point.y - a.y) / (
                b.y - a.y
            ):
                inside = not inside
            d = b - a
            x = point - a
            fraction = min(1.0, max(0.0, x.dot(d) / max(1.0e-16, d.length_squared)))
            distance = min(distance, (x - d * fraction).length)
        signed = (distance if inside else -distance) + read(i, "扩张")
        value = max(0.0, min(1.0, 0.5 + signed / max(1.0e-7, read(i, "羽化"))))
        a = abs(value - read(i, "反转")) * read(i, "不透明度", 100) * 0.01
        last = previous or 0.0
        base = 1.0 if previous is None else previous
        previous = {
            2: 1 - (1 - last) * (1 - a),
            3: base * (1 - a),
            4: base * a,
            5: max(last, a),
            6: min(a, base),
            7: abs(a - last),
        }.get(mode, last)
    return 1.0 if previous is None else previous


def sample(obj, uv, t=None):
    tree = materials.tree_for(obj)
    if not tree:
        return True
    if any(n.node_tree.get("bae_mapping") and not n.mute for n in materials.effects(obj)):
        return True
    if not (0.0 <= uv[0] <= 1.0 and 0.0 <= uv[1] <= 1.0):
        return False
    mask = tree.nodes.get("BA.Mask")
    if mask and not mask.mute:
        w, h = obj["bae_size"]
        if mask_alpha(mask, Vector(((uv[0] - 0.5) * w, (uv[1] - 0.5) * h)), t) <= MIN_ALPHA:
            return False
    tex = tree.nodes.get("BA.Image")
    if tex and tex.image and not tex.mute:
        return pixel(tex.image, *uv[:2])
    return True


def flattened(scene, row, uv, t):
    source = row.source
    local = compositions.sample(scene, row, t)
    w, h = row.obj["bae_size"]
    pt = Vector(((uv[0] - 0.5) * w, (uv[1] - 0.5) * h, 0.0))
    for child in source.bae.layers:
        obj = child.obj
        if not child.enabled or not child.first <= local < child.end or not obj or child.kind == "SOUND":
            continue
        if "bae_size" not in obj:
            return True
        fields = animation.channels(child)

        def value(key):
            ch = fields[key]
            out = ch.values()
            for f in ch.fcurves():
                out[ch.indices.index(f.array_index)] = ch.factor * f.evaluate(local)
            return out

        if "T" in fields and value("T")[0] < MIN_ALPHA * 100:
            continue
        transform = Matrix.LocRotScale(
            Vector(value("P")), Euler(tuple(radians(x) for x in value("R"))), Vector(value("S")) * 0.01
        )
        pos = transform.inverted_safe() @ pt
        if "A" in fields:
            pos += Vector(value("A"))
        width, height = obj["bae_size"]
        if sample(obj, (0.5 + pos.x / width, 0.5 + pos.y / height), local):
            return True
    return False


def covers(ctx, row, graph, obj, matrix, face, position):
    if obj.type != "MESH" or not obj.get("bae_size"):
        return True
    ev = obj.evaluated_get(graph)
    if ev.color[3] <= MIN_ALPHA:
        return False
    uv = point_on_card(obj, matrix, ev.data, face, position)
    if uv is None:
        return True
    if not sample(obj, uv):
        return False
    if row.kind == "FLAT" and row.source:
        return flattened(ctx.scene, row, uv, ctx.scene.frame_current_final)
    return True
