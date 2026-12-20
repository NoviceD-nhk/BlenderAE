# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer artwork operations for the animation dock."""

import re
import unicodedata

import bmesh
import bpy
from mathutils import Matrix, Vector

from . import (
    animation,
    blending,
    catalog,
    engine,
    materials,
    model,
    motion_curves,
    motion_layers,
)
from .timing import rate


def vignette(s):
    row = engine.create(s, "SOLID", "暗角", first=s.frame_start, duration=s.frame_end + 1 - s.frame_start)
    try:
        materials.add(row.obj, "MOTION_VIGNETTE")
    except Exception:
        engine.delete(s, row)
        raise
    row.expanded = "E"
    s.bae.tab = "FX"
    return row


def warp(s, amount=0.13, frequency=1.0):
    chosen = motion_layers.rows(s)
    if not all(
        blending.visual(r) and r.obj.active_material and r.obj.active_material.get("bae") for r in chosen
    ):
        raise ValueError("请选择有图层材质的画面图层")
    for r in chosen:
        node = catalog.apply(s, r, "E07.32")
        node.inputs["数量"].default_value = amount
        ch = animation.Channel(node.inputs["演化"], "default_value", "演化")
        frame = r.first
        for f, v in ((frame, 0.0), (frame + rate(s), frequency)):
            ch.set(0, v)
            ch.insert(f)
        fc = ch.fcurves()[0]
        fc.extrapolation = "LINEAR"
        fc.update()
        r.expanded = "E"
    s.bae.tab = "FX"


def texture(s, filepath="", mode="MULTIPLY", opacity=65, shake=0.0, freq=1.0, hold=False):
    items = motion_layers.rows(s)
    if len(items) > 2:
        raise ValueError("先选底图，再选纹理图层")
    base = items[0]
    if not blending.visual(base):
        raise ValueError("先选底图，再选纹理图层")
    uid = base.name
    created = False
    if len(items) == 1:
        if not filepath:
            raise ValueError("请再选一层作纹理，或选择一张图片")
        from pathlib import Path

        if Path(filepath).suffix.lower() not in engine.STILLS:
            raise ValueError("请选择 PNG、JPEG 等静态图片作为纹理")
        tex = engine.load(s, filepath, first=base.first)
        base = s.bae.layers[uid]
        created = True
        tex.end = base.end
    else:
        tex = items[1]
    try:
        if not blending.visual(tex) or tex.kind == "COMP":
            raise ValueError("第二层需要是图片或纹理图层")
        if tex.matte_id and tex.matte_id != uid:
            raise ValueError("纹理图层已有轨道遮罩，请先复制图层")
        blending.validate(s, tex, base, "ALPHA")
        bpy.context.view_layer.update()
        engine.set_parent(tex, base)
        tid = tex.name
        visible = base.enabled
        blending.set_matte(s, tex, base, "ALPHA")
        base.enabled = visible
        tex.blend = mode
        ch = animation.channels(tex).get("T")
        if ch and ch.label == "不透明度" and not ch.drivers():
            ch.set(3, opacity)
            ch.auto(s.frame_current_final, 3)
        layers = s.bae.layers
        i, j = layers.find(tid), layers.find(uid)
        layers.move(i, j - 1 if i < j else j)
        model.select(s, layers[tid])
        if shake > 0:
            motion_curves.dynamics(s, "P", shake, freq, hold=hold)
        s.bae.column_parent = True
        engine.refresh(s)
        return layers[tid]
    except Exception:
        if created:
            engine.delete(s, s.bae.layers[tid] if "tid" in locals() else tex)
        raise


def ranges(text, mode):
    pattern = r"\S+" if mode == "WORD" else r"[^\r\n]+" if mode == "LINE" else r"\S"
    parts = []
    for m in re.finditer(pattern, text):
        a, b = m.span()
        if (
            mode == "CHAR"
            and parts
            and (
                unicodedata.combining(text[a]) or text[a] in "\ufe0e\ufe0f\u200d" or text[a - 1] == "\u200d"
            )
        ):
            parts[-1] = (parts[-1][0], b)
        else:
            parts.append((a, b))
    return parts


def metrics(obj):
    bpy.context.view_layer.update()
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    bounds = {}
    try:
        for f in mesh.polygons:
            mins = bounds.setdefault(f.material_index, [1e10, 1e10])
            for idx in f.vertices:
                x, y, z = mesh.vertices[idx].co
                mins[0] = min(mins[0], x)
                mins[1] = min(mins[1], y)
    finally:
        evaluated.to_mesh_clear()
    return bounds


def offsets(s, obj, parts):
    """Measure the real font outline, including kerning and line wrapping."""
    data = obj.data.copy()
    tmp = bpy.data.objects.new("BA · 字形测量", data)
    engine.container(s).objects.link(tmp)
    try:
        data.animation_data_clear()
        for i, (a, b) in enumerate(parts):
            data.materials.append(None)
            for j in range(a, b):
                data.body_format[j].material_index = i
        metrics_by_token = metrics(tmp)
        chunks = {}
        for i, (a, b) in enumerate(parts):
            if i not in metrics_by_token:
                continue
            assign_text(obj.data, data, a, b)
            box = metrics(tmp).get(0)
            if box:
                xy = metrics_by_token[i]
                chunks[(a, b)] = (xy[0] - box[0], xy[1] - box[1], 0.0)
        return chunks
    finally:
        bpy.data.objects.remove(tmp, do_unlink=True)
        if not data.users:
            bpy.data.curves.remove(data)


def assign_text(src, dst, a, b):
    dst.body = src.body[a:b]
    dst.offset_x = dst.offset_y = 0.0
    dst.align_x = dst.align_y = "CENTER"
    for i, fmt in enumerate(dst.body_format):
        for attr in ("use_bold", "use_italic", "use_underline", "use_small_caps", "kerning"):
            setattr(fmt, attr, getattr(src.body_format[i + a], attr))
        fmt.material_index = 0


def child_layer(s, uid, title):
    source = s.bae.layers[uid].obj
    r = engine.duplicate(s, s.bae.layers[uid])
    r.label = title
    obj = r.obj
    obj.constraints.clear()
    for tag in ("P", "S", "R"):
        ch = animation.channels(r).get(tag)
        if ch:
            ch.disable()
            for f in ch.drivers():
                obj.driver_remove(f.data_path, f.array_index)
    obj.parent = source
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.delta_location = (0, 0, 0)
    obj.delta_scale = (1, 1, 1)
    obj.matrix_basis = Matrix.Identity(4)
    obj["bae_broken_from"] = uid
    return r


def split_text(s, mode="CHAR"):
    ids = [r.name for r in motion_layers.rows(s) if r.obj.type == "FONT"]
    if not ids:
        raise ValueError("请先选中文字图层")
    plan = []
    for uid in ids:
        obj = s.bae.layers[uid].obj
        parts = ranges(obj.data.body, mode)
        if len(parts) > 512:
            raise ValueError("单层文字超过 512 份，请先按行拆分")
        if len(parts) > 1:
            chunks = offsets(s, obj, parts)
            if len(chunks) > 1:
                plan.append((uid, obj, chunks))
    if not plan:
        raise ValueError("所选文字没有可分离的字符、单词或行")
    added = []
    try:
        for uid, obj, chunks in plan:
            for (a, b), pos in chunks.items():
                r = child_layer(s, uid, obj.data.body[a:b])
                added.append(r.name)
                assign_text(obj.data, r.obj.data, a, b)
                r.obj.location = pos
    except Exception:
        for ident in reversed(added):
            engine.delete(s, s.bae.layers[ident])
        raise
    for uid, _, _ in plan:
        s.bae.layers[uid].enabled = False
    engine.refresh(s)
    model.select_ids(s, added)
    return added


def components(mesh):
    neighbors = [[] for _ in mesh.vertices]
    for e in mesh.edges:
        a, b = e.vertices
        neighbors[a].append(b)
        neighbors[b].append(a)
    seen = set()
    parts = []
    for v in range(len(neighbors)):
        if v in seen:
            continue
        group = {v}
        todo = [v]
        while todo:
            point = todo.pop()
            for idx in neighbors[point]:
                if idx not in group:
                    group.add(idx)
                    todo.append(idx)
        seen.update(group)
        if len(group) > 1:
            parts.append(group)
    return parts


def piece_mesh(src, part):
    m = src.copy()
    bm = bmesh.new()
    try:
        bm.from_mesh(m)
        delete = [v for v in bm.verts if v.index not in part]
        bmesh.ops.delete(bm, geom=delete, context="VERTS")
        bm.to_mesh(m)
    finally:
        bm.free()
    lo, hi = [Vector(fn(p.co[i] for p in m.vertices) for i in range(3)) for fn in (min, max)]
    center = (lo + hi) * 0.5
    m.transform(Matrix.Translation(-center))
    m.update()
    return m, center, hi - lo


def split_shape(s):
    items = motion_layers.rows(s)
    ids = [r.name for r in items if r.obj.type in {"MESH", "CURVE"}]
    if not ids:
        raise ValueError("请选中包含多块路径的形状图层，或导入 AI 文件")
    added = []
    done = []
    try:
        for uid in ids:
            item = s.bae.layers[uid]
            title = item.title
            dep = bpy.context.evaluated_depsgraph_get()
            obj = item.obj.evaluated_get(dep)
            mesh = bpy.data.meshes.new_from_object(obj, preserve_all_data_layers=True, depsgraph=dep)
            try:
                parts = components(mesh)
                if len(parts) < 2:
                    continue
                if len(parts) > 512:
                    raise ValueError("路径超过 512 块，请先在源文件中分组")
                for i, group in enumerate(parts, 1):
                    m, center, wh = piece_mesh(mesh, group)
                    w, h = max(0.0001, wh.x), max(0.0001, wh.y)
                    r = engine.create(s, "RECT", f"{title} {i:02}", size=(w, h))
                    added.append(r.name)
                    src = s.bae.layers[uid]
                    r.first, r.end, r.origin, r.stretch = src.first, src.end, src.origin, src.stretch
                    r.obj.parent = src.obj
                    r.obj.location = center
                    r.obj.color = src.obj.color
                    r.obj["bae_broken_from"] = uid
                    old = r.obj.data
                    mats = [x.copy() if x else old.materials[0] for x in m.materials]
                    m.materials.clear()
                    for mat in mats or [old.materials[0]]:
                        m.materials.append(mat)
                    r.obj.data = m
                    if not old.users:
                        bpy.data.meshes.remove(old)
                done.append(uid)
            finally:
                if not mesh.users:
                    bpy.data.meshes.remove(mesh)
    except Exception:
        for k in reversed(added):
            engine.delete(s, s.bae.layers[k])
        raise
    if not added:
        raise ValueError("当前形状只有一个连通部分，请选择多路径形状")
    for uid in done:
        s.bae.layers[uid].enabled = False
    engine.refresh(s)
    model.select_ids(s, added)
    return added
