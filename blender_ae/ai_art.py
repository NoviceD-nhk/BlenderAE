# SPDX-License-Identifier: GPL-3.0-or-later
"""Split PDF-compatible Illustrator art into ordinary editable Blender curves."""

from pathlib import Path

import bpy

from . import ai_paths, canvas, engine, materials, model


def build_curve(geo, part, scale, x0, y0):
    def local(x, y):
        return ((x - x0) * scale, (y - y0) * scale, 0.0)

    geo.resolution_u = 12
    if part.width:
        geo.dimensions = "3D"
        geo.twist_mode = "Z_UP"
    else:
        geo.dimensions = "2D"
        geo.fill_mode = "BOTH"
    for segments in part.paths:
        closes = segments[-1][-2:] == segments[0]
        n = len(segments) - int(closes)
        if n < 2:
            continue
        spline = geo.splines.new("BEZIER")
        spline.bezier_points.add(n - 1)
        spline.use_cyclic_u = closes or not part.width
        points = spline.bezier_points
        for i, seg in enumerate(segments[:n]):
            p = points[i]
            p.co = local(*seg[-2:])
            p.handle_left_type = p.handle_right_type = "VECTOR"
        for i, seg in enumerate(segments[1:], 1):
            if len(seg) != 6:
                continue
            u, v = points[i - 1], points[i % n]
            u.handle_right_type = v.handle_left_type = "FREE"
            u.handle_right = local(*seg[:2])
            v.handle_left = local(*seg[2:4])


def add_stroke(obj, width):
    # Keep the editable centerline until all path operations (notably Trim)
    # have run. A round bevel here would expose only its end caps to Trim.
    from .motion_paths import Pen

    g = Pen("路径描边", "AI_STROKE")
    weight = g.parameter("描边宽度", width, 0.0, 1000)
    line = g.stroke(g.geometry, weight)
    out = g.node("SetMaterial", Geometry=line, Material=obj.active_material)
    out.node.name = "BA.TrimMaterial"
    return g.put(obj, out)


def load(s, filepath, first):
    page = ai_paths.read(filepath)
    l, b, r, t = page.box
    if r - l <= 0.00001 or t - b <= 0.00001:
        raise ValueError("画板没有有效的尺寸")
    scale = min(s.bae.width / (r - l), s.bae.width * engine.aspect(s) / (t - b))
    stem = Path(filepath).stem
    created = []
    try:
        for i, part in enumerate(page.paths, 1):
            pts = [v[-2:] for path in part.paths for v in path]
            xs, ys = zip(*pts)
            x0 = (min(xs) + max(xs)) * 0.5
            y0 = (min(ys) + max(ys)) * 0.5
            name = stem + (" · 描边 " if part.width else " · 路径 ") + f"{i:02}"
            geo = bpy.data.curves.new(name, "CURVE")
            try:
                build_curve(geo, part, scale, x0, y0)
            except Exception:
                bpy.data.curves.remove(geo)
                raise
            if not geo.splines:
                bpy.data.curves.remove(geo)
                continue
            obj = bpy.data.objects.new(name, geo)
            engine.container(s).objects.link(obj)
            row = engine.add_row(s, obj, "SHAPE", first=first)
            created.append(row.name)
            row.path = str(filepath)
            obj["bae_shape"] = "AI"
            obj["bae_size"] = (
                max(0.00001, (max(xs) - min(xs) + part.width) * scale),
                max(0.00001, (max(ys) - min(ys) + part.width) * scale),
            )
            obj.location = ((x0 - 0.5 * (l + r)) * scale, (y0 - 0.5 * (b + t)) * scale, 0.0)
            obj.color = (*part.rgb, part.alpha)
            materials.create(obj)
            if part.width:
                add_stroke(obj, part.width * scale)
            materials.add_anchor(obj)
    except Exception:
        for uid in reversed(created):
            engine.delete(s, s.bae.layers[uid])
        raise
    if not created:
        raise ValueError("没有可用的路径")
    engine.refresh(s)
    model.select_ids(s, created[::-1])
    desc = f"已拆分 {len(created)} 个矢量图层"
    if page.warnings:
        desc += "。未完整还原的内容包括" + "、".join(sorted(page.warnings))
    canvas.status["text"] = desc
    return s.bae.layers[created[-1]]
