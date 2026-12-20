# SPDX-License-Identifier: GPL-3.0-or-later
"""In-process tracking of local footage with cancellable analysis and editable output."""

import os
import time
from pathlib import Path

import bpy
import numpy as np
from bpy.props import StringProperty
from mathutils import Vector

from . import (
    animation,
    canvas,
    deform,
    engine,
    film,
    layerfx,
    materials,
    paintdata,
    paths,
    shot,
    stabilize_edges,
    stabilize_motion,
    warp,
    workspace,
)
from . import feature_track as ft

STABILIZE = "STABILIZE"
PLANAR = "PLANAR"
SHAPE = "MOCHA_SHAPE"
CAMERA = "CAMERA_TRACK"
KINDS = {STABILIZE, PLANAR, SHAPE, CAMERA}
METHOD = ("位置", "位置、缩放和旋转", "仿射", "透视")
GRID = (33, 21)
JOBS = {}


def controls(m):
    return {ch.label: ch for _, ch in materials.mod_controls(m)}


def values(m, f):
    out = {}
    for name, ch in controls(m).items():
        data = paintdata.values(ch, f)
        out[name] = data[0] if len(data) == 1 else np.array(data)
    return out


def masks(obj):
    n = deform.mask_node(obj)
    return [i for i in paths.indices(n) if paths.is_closed(n, i)]


def decorate(t, s, ch):
    if s.name == "跟踪区域":
        ch.choices = ("整个图层", *(paths.title(i) for i in masks(ch.owner)))
    if s.name in {"平滑度", "最大缩放", "附加缩放", "局部变形", "羽化", "跟踪点大小", "水平视角"}:
        ch.unit = {"水平视角": "°", "羽化": "px", "跟踪点大小": "px"}.get(s.name, "%")
        ch.step = 0.25
    if s.name in {"动作安全边距", "更少的裁剪 ↔ 平滑更多"}:
        ch.unit = "%"
        ch.step = 0.25
    if s.name in stabilize_edges.CROP:
        ch.section = "合成边缘裁剪"
        ch.unit = "px"
        ch.step = 1
    if s.name == "合成输入范围":
        ch.unit = "秒"
        ch.step = 0.02
    if s.name == "合成边缘羽化":
        ch.unit = "px"
        ch.step = 1
    ch.keyable = s.name in {"附加缩放", "羽化", "跟踪点大小"}


def visible(controls):
    """Keep conditional options out of the panel, preserving their values and keys."""
    opts = {ch.label: ch.values()[0] for _, ch in controls}
    if "取景" not in opts:
        return controls
    disabled = set()
    goal = opts.get("目标", 1)
    if goal != 1:
        disabled.update(("取景", "附加缩放", "最大缩放", "动作安全边距", "更少的裁剪 ↔ 平滑更多"))
    if goal < 4:
        disabled.add("目标图层")
    if opts["取景"] != 4 or goal != 1:
        disabled.update((*stabilize_edges.CROP, "合成输入范围", "合成边缘羽化"))
    if opts["取景"] != 3:
        disabled.update(("最大缩放", "动作安全边距"))
    if opts["取景"] not in {2, 3} or opts["结果"] == 2:
        disabled.add("更少的裁剪 ↔ 平滑更多")
    if opts["方法"] < 3:
        disabled.add("果冻效应波纹")
    if opts["方法"] != 4:
        disabled.add("局部变形")
    if opts["结果"] == 2:
        disabled.add("平滑度")
    if opts["方法"] == 1:
        disabled.add("保留缩放")
    return [(k, ch) for k, ch in controls if ch.label not in disabled]


def helper(g, obj):
    xy = shot.grid(GRID, obj["bae_size"]) - np.array(obj["bae_size"]) * 0.5
    u, v = GRID
    mesh = warp.point_source(g, [])
    mesh.node.label = "稳定画面"
    ref = mesh.node.inputs["Object"].default_value
    ref.name = ref.data.name = "稳定画面网格"
    faces = [(i, i + 1, i + u + 1, i + u) for j in range(v - 1) for i in range(j * u, j * u + u - 1)]
    ref.data.from_pydata(np.c_[xy, np.zeros(len(xy))].tolist(), [], faces)
    ref.data.update()
    uv = ref.data.uv_layers.new(name="UVMap")
    loop = np.array(faces).ravel()
    coords = shot.grid(GRID, (1.0, 1.0))
    uv.uv.foreach_set("vector", coords[loop].astype(np.float32).ravel())
    mat = g.geo("SetMaterial")
    mat.name = "BA.TrackMaterial"
    mat.inputs["Material"].default_value = obj.active_material
    g.wire(mesh, mat.inputs["Geometry"])
    return mat.outputs[0]


def add(obj, kind):
    from . import catalog, references

    scene = references.scene_of(obj)
    row = scene.bae.layers.get(obj.get("bae_id", "")) if scene else None
    if not row or row.locked or row.kind != "MOVIE" or not obj.get("bae_size"):
        raise ValueError("请选择未锁定的视频图层")
    src = materials.tree_for(obj)
    if not src or not src.nodes.get("BA.Image"):
        raise ValueError("视频源不可用")
    code = next(code for code, key in catalog.TRACK.items() if key == kind)
    g = layerfx.LayerGraph(catalog.RECORDS[code].label, kind)
    g.t["bae_tracking"] = True
    try:
        data = g.geometry
        if kind == STABILIZE:
            g.option("目标", 1, stabilize_motion.OBJECTIVES)
            g.option("结果", 1, ("平滑运动", "无运动"))
            g.parameter("平滑度", 50, 0, 1000)
            g.option("方法", 4, ("位置", "位置、缩放和旋转", "透视", "子空间变形"))
            g.boolean("保留缩放")
            g.option("取景", 3, ("仅稳定", "稳定并裁剪", "稳定、裁剪和自动缩放", "稳定、人工合成边缘"))
            g.parameter("最大缩放", 150, 100, 600)
            g.parameter("动作安全边距", 0, 0, 45)
            g.parameter("附加缩放", 100, 10, 600)
            g.option("果冻效应波纹", 1, ("自动减小", "增强减小"))
            g.parameter("更少的裁剪 ↔ 平滑更多", 100, 0, 100)
            g.parameter("局部变形", 70, 0, 150)
            g.parameter("合成输入范围", 0.5, 0, 10)
            g.parameter("合成边缘羽化", 10, 0, 1024)
            for side in ("左侧", "顶部", "右侧", "底部"):
                g.parameter(side, 0, 0, 65536)
            data = helper(g, obj)
        elif kind in {PLANAR, SHAPE}:
            ids = masks(obj)
            active = paths.selected(deform.mask_node(obj))
            default = ids.index(active) + 2 if active in ids else 1
            from .timefx import integer

            integer(g, "跟踪区域", default, 1, 10001)
            g.option("运动模型", 4, METHOD)
            g.boolean("显示跟踪点", True)
            if kind == SHAPE:
                g.parameter("羽化", 0, 0, 4096)
                g.boolean("反转蒙版")
        else:
            g.option("解算方法", 1, ("自动检测", "常规场景", "大致平坦", "三脚架摇摄"))
            g.option("镜头类型", 3, ("固定视角", "变焦", "指定视角"))
            g.parameter("水平视角", 53.13, 5, 160)
            g.boolean("显示跟踪点", True)
            g.option("跟踪点类型", 1, ("已解算的三维点", "原始二维点"))
            g.parameter("跟踪点大小", 2.0, 1, 10)
            g.point("定位点", 0.0, 0.0)
        g.boolean("详细分析")
        m = g.put(obj, data)
    except Exception:
        auxiliary = warp.data_object(g.t)
        if not g.t.users:
            bpy.data.node_groups.remove(g.t)
        warp.release(auxiliary)
        raise
    if kind == STABILIZE:
        at = max(
            (j + 1 for j, v in enumerate(obj.modifiers) if v != m and layerfx.kind_of(v) == STABILIZE),
            default=0,
        )
        obj.modifiers.move(obj.modifiers.find(m.name), at)
    obj["bae_tracker"] = True
    return m


def solved(scene, row, m):
    t = m.node_group
    result = shot.get(t)
    aux = warp.data_object(t)
    if not result or not aux:
        return
    pts = aux.data
    if len(pts.vertices) != GRID[0] * GRID[1] or not pts.uv_layers:
        return
    opts = values(m, scene.frame_current_final)
    if "方法" not in opts:
        return
    goal = int(opts.get("目标", 1))
    i = result.index(film.frame_at(scene, row, scene.frame_current_final))
    settings = (
        row.media_fps,
        opts["结果"] == 2,
        int(opts["方法"]),
        opts["平滑度"],
        bool(opts["保留缩放"]),
        opts["局部变形"],
        opts.get("更少的裁剪 ↔ 平滑更多", 100) if goal == 1 and opts["取景"] in {2, 3} else 100,
        opts.get("果冻效应波纹", 1),
    )
    return t, result, aux, opts, goal, i, settings


def refresh(scene, row):
    """Update the last enabled stabilizer. A paired inverse restores footage UVs
    while effects and masks see the steady coordinates of the first instance.
    """
    sm = stabilize_motion
    obj = row.obj
    trackers = [
        m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get("bae_tracking")
    ]
    if not trackers and "bae_tracker" in obj:
        del obj["bae_tracker"]
    stack = [
        data
        for m in trackers
        if layerfx.kind_of(m) == STABILIZE
        and (m.show_viewport or m.show_render)
        and (data := solved(scene, row, m))
    ]
    if not stack:
        sm.pair(obj, False)
        stabilize_edges.sync(obj, False)
        return
    t, result, aux, opts, goal, i, settings = stack[-1]
    pts = aux.data
    view = result.view(*settings)
    # Reversible objectives never crop or rescale the footage.
    output = (
        (
            int(opts["取景"]),
            opts["最大缩放"] * 0.01,
            opts["附加缩放"] * 0.01,
            opts.get("动作安全边距", 0) * 0.01,
        )
        if goal == sm.STABLE
        else (1, 1.0, 1.0, 0.0)
    )
    synthesis = output[0] == 4
    forward = (
        next((x for x in reversed(stack[:-1]) if x[4] == sm.REVERSIBLE), None)
        if goal == sm.INVERSE
        else None
    )
    paired = (forward[0].get("bae_shot_id"), forward[5], forward[6]) if forward else None
    config = (
        tuple(opts.get(k, 0) for k in ("合成输入范围", "合成边缘羽化", *stabilize_edges.CROP))
        if synthesis
        else ()
    )
    mat = materials.tree_for(obj)
    tex = mat.nodes.get("BA.Image")
    media = tex.image.session_uid if synthesis and tex and tex.image else 0
    stamp = repr(
        (t.get("bae_shot_id"), i, settings, output, config, media, goal, paired, tuple(obj["bae_size"]))
    )
    if goal in {sm.TARGET, sm.OVER}:
        sm.reference(scene, row, t, goal)
    elif not synthesis:
        stabilize_edges.sync(obj, False)
    sm.pair(obj, forward is not None)
    installed = mat.nodes.get(stabilize_edges.NAME)
    if pts.get("bae_track_stamp") == stamp and (
        not synthesis or installed and installed.node_tree.get("bae_synthesis")
    ):
        return
    coords = shot.grid(GRID, result.size)
    xy, uv = view.plane(coords, i, *output)
    if goal == sm.INVERSE:
        xy, uv = coords, xy
        if forward:
            first = forward[1]
            restored = first.view(*forward[6]).original(uv / result.size * first.size, forward[5])
            sm.offsets(pts, restored / first.size - uv / result.size)
    elif goal in {sm.TARGET, sm.OVER}:
        sm.offsets(pts, (xy - coords) / result.size)
        xy = uv = coords
    xy = (xy / result.size - 0.5) * obj["bae_size"]
    positions = np.c_[xy, np.zeros(len(xy))].astype(np.float32)
    pts.vertices.foreach_set("co", positions.ravel())
    idx = np.empty(len(pts.loops), np.int32)
    pts.loops.foreach_get("vertex_index", idx)
    pts.uv_layers[0].uv.foreach_set("vector", (uv / result.size)[idx].astype(np.float32).ravel())
    if synthesis:
        t["bae_donors"] = stabilize_edges.update(row, pts, uv, result, view, i, config) or 0
    elif "bae_donors" in t:
        del t["bae_donors"]
    pts["bae_track_stamp"] = stamp
    pts.update()
    pts.update_tag()
    aux.update_tag()
    zoom = view.scale(output[1], output[3]) if output[0] == 3 else 1.0
    if t.get("bae_auto_scale") != zoom:
        t["bae_auto_scale"] = zoom


def region_data(row, config, reference, size):
    choice = round(config.get("跟踪区域", 1)) - 2
    if choice < 0:
        return None, None
    ids = masks(row.obj)
    if choice >= len(ids):
        raise ValueError("选中的蒙版已被删除，请重新选择跟踪区域")
    n = deform.mask_node(row.obj)
    i = ids[choice]

    def read(name, j):
        sock = paths.socket(n, i, f"{name} {j + 1}")
        if not sock:
            return (0.0, 0.0)
        ch = materials.make_control(sock, "default_value", name, "VECTOR")
        return paintdata.values(ch, reference)[:2]

    points = np.array([read("蒙版点", j) for j in range(paths.count(n, i))])
    outgoing = np.array([read("手柄", j) for j in range(len(points))])
    incoming = []
    for j in range(len(points)):
        label, factor = paths.incoming(n, i, j)
        incoming.append(np.array(read(label, j)) * factor)
    handles = np.stack((outgoing, incoming))
    if len(points) < 3:
        raise ValueError("需要闭合的跟踪区域")
    return (points / row.obj["bae_size"] + 0.5) * size, handles / row.obj["bae_size"] * size


def analyze_frames(path, analysis):
    """Walk forwards first. Decode backwards in bounded blocks, never to disk."""
    start = analysis.first + analysis.ref
    end = analysis.first + analysis.n
    with film.Decoder(path, gray=True, size=analysis.size) as decoder:
        ref = decoder.read(start)
        analysis.start(ref, 1)
        yield 1, analysis.n
        for i in range(start + 1, end):
            analysis.add(i, decoder.read(i))
            yield i - start + 1, analysis.n
    if start > analysis.first:
        analysis.start(ref, -1)
        count = max(1, (64 * 1024**2) // int(np.prod(analysis.size)))
        right = start
        while right > analysis.first:
            left = max(analysis.first, right - count)
            frames = []
            with film.Decoder(path, gray=True, size=analysis.size) as decoder:
                for i in range(left, right):
                    frames.append(decoder.read(i))
                    if (i - left) % 20 == 19:
                        yield end - right, analysis.n
            for i in range(right - 1, left - 1, -1):
                analysis.add(i, frames.pop())
                yield end - i, analysis.n
            right = left


def prepare(scene, row, m):
    if not row or not row.obj or row.kind != "MOVIE":
        raise ValueError("跟踪需要视频图层")
    source = materials.tree_for(row.obj).nodes.get("BA.Image")
    if not source or not source.image:
        raise ValueError("视频已离线")
    path = Path(bpy.path.abspath(source.image.filepath, library=source.image.library))
    if not path.is_file():
        raise ValueError("找不到原始视频，请先重新链接素材")
    opts = values(m, scene.frame_current_final)
    kind = layerfx.kind_of(m)
    detail = bool(opts["详细分析"])
    size = tuple(source.image.size)
    if min(size) <= 0:
        raise ValueError("不能读取视频尺寸")
    limit = 1056 if detail else 640
    ratio = min(1.0, limit / max(size))
    frame_size = tuple(max(1, round(n * ratio)) for n in size)
    if min(frame_size) < 15:
        raise ValueError("视频尺寸太小，缺少可跟踪区域")
    source_index = lambda frame: film.frame_at(scene, row, frame)
    first, last = sorted((source_index(row.first), source_index(row.end - 1)))
    if row.remap:
        samples = [source_index(f) for f in range(row.first, row.end)]
        first, last = min(samples), max(samples)
    if last <= first:
        raise ValueError("分析至少需要两个不同的视频帧")
    reference = max(row.first, min(row.end - 1, scene.frame_current))
    ref = source_index(reference) if kind in {PLANAR, SHAPE} else first
    region, handles = region_data(row, opts, reference, frame_size)
    job = shot.Analysis(
        frame_size,
        first,
        last,
        ref,
        region,
        handles,
        detail,
        kind == CAMERA,
        round(opts.get("运动模型", 4)) - 1,
    )
    return path, job


def complete(scene, row, m, path, analysis):
    result = analysis.finish()
    if layerfx.kind_of(m) == CAMERA:
        from . import camera_solve

        camera_solve.solve(result, values(m, scene.frame_current_final))
    if not m.node_group.get("bae_tracking"):
        raise ValueError("效果已变化")
    t = m.node_group
    shot.save(t, result)
    t["bae_analysis"] = f"{path}|{os.stat(path).st_mtime_ns}"
    t["bae_error"] = float(result.metrics[:, 2].mean())
    t["bae_count"] = result.n
    if layerfx.kind_of(m) == CAMERA:
        source = materials.tree_for(row.obj).nodes["BA.Image"]
        camera_solve.describe(t, result, source.image.size[0] / result.size[0])
    if "bae_note" in t:
        del t["bae_note"]
    refresh(scene, row)
    return result


def analyze(scene, row, m):
    path, analysis = prepare(scene, row, m)
    for _ in analyze_frames(path, analysis):
        pass
    return complete(scene, row, m, path, analysis)


def bake(ch, frames, samples):
    """Bulk-write a newly created channel. Do not overwrite unrelated animation."""
    if ch.fcurves():
        raise ValueError("输出目标已有关键帧")
    raw = np.asarray(samples, float)
    if raw.ndim == 1:
        raw = raw[:, None]
    if len(frames) != len(raw) or not np.isfinite(raw).all():
        raise ValueError("跟踪输出无效")
    ch.insert(float(frames[0]))
    for curve in ch.fcurves():
        index = ch.indices.index(curve.array_index)
        k = curve.keyframe_points
        if len(frames) > 1:
            k.add(len(frames) - 1)
        coords = np.c_[frames, raw[:, index]].astype(np.float32)
        k.foreach_set("co", coords.ravel())
        for point in k:
            point.interpolation = "LINEAR"
        curve.update()
    ch.owner.update_tag()


def projection(scene, row, m):
    result = shot.get(m.node_group)
    if not result:
        raise ValueError("请先分析画面")
    frames = np.arange(row.first, row.end)
    indexes = np.array([result.index(film.frame_at(scene, row, f)) for f in frames])
    config = values(m, scene.frame_current_final)
    method = round(config.get("运动模型", 4)) - 1
    return result, frames, result.path[indexes, method]


def outline(result):
    poly = result.data.get("region")
    if poly is not None:
        return poly
    return ft.rectangle(result.size)[[0, 1, 3, 2]]


def export_mask(scene, row, m):
    result, frames, path = projection(scene, row, m)
    poly = outline(result)
    handles = result.data.get("handles")
    dim = np.asarray(row.obj["bae_size"])
    xy = (ft.project(path, poly) / result.size - 0.5) * dim
    if handles is None:
        handles = np.zeros_like(poly)
    # Old solves store a single mirrored tangent per knot.
    out, enter = (handles, -handles) if handles.ndim == 2 else handles
    offsets = (ft.project(path, poly + out) / result.size - 0.5) * dim - xy
    incoming = (ft.project(path, poly + enter) / result.size - 0.5) * dim - xy
    arms = [
        v.tolist() if np.max(abs(incoming[:, j] + offsets[:, j])) > 1.0e-6 else None
        for j, v in enumerate(incoming[0])
    ]
    config = values(m, scene.frame_current_final)
    # Append a fresh path so the artist's original contour and keys survive.
    mask = paths.append(row, xy[0].tolist(), offsets[0].tolist(), True, incoming_arms=arms)
    index = paths.selected(mask)
    for j in range(len(poly)):
        for label, values_array in (("蒙版点", xy), ("手柄", offsets), ("入手柄", incoming)):
            port = paths.socket(mask, index, f"{label} {j + 1}")
            if port:
                ch = materials.make_control(port, "default_value", label, "VECTOR")
                ch.indices = (0, 1)
                bake(ch, frames, values_array[:, j])
    paths.socket(mask, index, "羽化").default_value = config.get("羽化", 0) * layerfx.pixel_size(row.obj)
    paths.socket(mask, index, "反转").default_value = bool(config.get("反转蒙版", False))
    scene.frame_set(scene.frame_current)
    return index


def export_null(scene, row, m):
    result, frames, path = projection(scene, row, m)
    center = outline(result).mean(axis=0)
    basis = center + np.array(((0, 0), (1, 0), (0, 1)))
    xy = (ft.project(path, basis) / result.size - 0.5) * row.obj["bae_size"]
    dx, dy = xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0]
    angle = np.unwrap(np.arctan2(dx[:, 1], dx[:, 0]))
    scale = np.c_[np.linalg.norm(dx, axis=1), np.linalg.norm(dy, axis=1)]
    scale /= np.asarray(row.obj["bae_size"]) / result.size
    parent = row.obj
    from .point_tools import anchor

    local = np.c_[xy[:, 0], np.zeros(len(xy))] - np.array(anchor(parent))
    obj = engine.create(scene, "NULL", "平面跟踪", first=row.first, duration=row.end - row.first)
    obj.obj.parent = parent
    ch = animation.channels(obj)
    bake(ch["P"], frames, local)
    bake(ch["R"], frames, np.c_[np.zeros((len(angle), 2)), angle])
    bake(ch["S"], frames, np.c_[scale, np.ones(len(scale))])
    scene.frame_set(scene.frame_current)
    return obj


def export_pin(scene, row, m, target):
    if (
        not target
        or target.locked
        or not target.obj
        or target.obj == row.obj
        or not target.obj.get("bae_size")
    ):
        raise ValueError("请选择另一个可编辑的平面图层")
    result, frames, path = projection(scene, row, m)
    poly = outline(result)
    if len(poly) == 4:
        # Preserve a quadrilateral even if its pen order starts at another corner.
        ids = poly[:, 1].argsort()
        poly = np.vstack([pair[pair[:, 0].argsort()] for pair in (poly[ids[2:]], poly[ids[:2]])])
    else:
        low, high = poly.min(axis=0), poly.max(axis=0)
        poly = low + ft.rectangle(tuple(high - low))
    xy = (ft.project(path, poly) / result.size - 0.5) * row.obj["bae_size"]
    from .point_tools import anchor

    transform = np.array(target.obj.matrix_world.inverted_safe() @ row.obj.matrix_world)
    offset = transform[:3, 3] - transform[:3, :3] @ np.array(anchor(row.obj))
    points = xy @ transform[:2, :2].T + offset[:2] + np.array(anchor(target.obj))[:2]
    mod = layerfx.add_corner(target.obj, "CORNER_PIN")
    try:
        for i, (_, ch) in enumerate(materials.mod_controls(mod)):
            if i >= 4:
                break
            bake(ch, frames, points[:, i])
    except Exception:
        materials.change(target.obj, "m:" + mod.name, "delete")
        raise
    scene.frame_set(scene.frame_current)
    return mod


def cancel_all():
    for task in JOBS.values():
        task["cancel"] = True
        task["frames"].close()
    JOBS.clear()
    shot.CACHE.clear()


def identifier(row, m):
    return (row.name, m.name)


def panel(c, y, w, row, m):
    from .canvas import BLUE, DIM, GOLD

    kind = layerfx.kind_of(m)
    t = m.node_group
    task = JOBS.get(identifier(row, m))
    count = t.get("bae_count", 0)
    title = "取消分析" if task else ("重新分析" if count else "开始分析")
    c.btn(90, y, 68, 18, title, "track", m.name, "analyze", bg=None, col=BLUE, size=10)
    if kind in {PLANAR, SHAPE}:
        c.btn(163, y, 67, 18, "钢笔路径", "tool", "PEN", bg=None, col=BLUE, size=10)
    if kind == CAMERA and count and not task:
        c.btn(163, y, 72, 18, "重新解算", "track", m.name, "solve", bg=None, col=BLUE, size=10)
    y += 21
    if task:
        message = task["message"]
    elif t.get("bae_note"):
        message = t["bae_note"]
    elif count:
        error = t.get("bae_error", 0.0)
        message = f"{count} 帧   ·   平均误差 {error:.2f} px"
        if kind == STABILIZE:
            goal = next(
                (round(ch.values()[0]) for _, ch in materials.mod_controls(m) if ch.label == "目标"), 1
            )
            if goal != 1:
                message += "   ·   " + (
                    "请选择目标图层"
                    if goal >= 4 and t.get("bae_missing_target")
                    else stabilize_motion.OBJECTIVES[goal - 1]
                )
            elif "bae_donors" in t:
                message += f"   ·   取样 {t['bae_donors']} 帧"
            else:
                message += f"   ·   自动缩放 {t.get('bae_auto_scale', 1.0) * 100:.1f}%"
        if kind == CAMERA:
            message = t.get("bae_solve_method", "") + "   " + message
    elif kind in {PLANAR, SHAPE}:
        message = "选闭合蒙版，或跟踪整个图层"
    else:
        message = "按视频原帧分析"
    c.label(17, y + 9, message, GOLD if t.get("bae_note") else DIM, 9.6, w - 26)
    y += 21
    if count and not task:
        buttons = ()
        if kind in {PLANAR, SHAPE}:
            buttons = (("创建蒙版", "mask"), ("创建空对象", "null"), ("应用四角…", "pin"))
        if kind == CAMERA:
            buttons = (("摄像机", "camera"), ("空对象", "landmark"), ("纯色", "solid"), ("文字", "text"))
        if buttons:
            for i, (label, action) in enumerate(buttons):
                span = min((w - 24) / len(buttons), 100.0)
                c.btn(
                    13 + i * span,
                    y,
                    span - 1,
                    18,
                    label,
                    "track",
                    m.name,
                    action,
                    bg=None,
                    col=BLUE,
                    size=10,
                )
            y += 21
    return y


def draw(ctx, row):
    if not row or not row.obj or not row.obj.get("bae_tracker") or ctx.scene.bae.tab != "FX":
        return
    from bpy_extras.view3d_utils import location_3d_to_region_2d

    from .point_tools import anchor

    for m in row.obj.modifiers:
        if layerfx.kind_of(m) not in {CAMERA, PLANAR, SHAPE} or not m.show_viewport:
            continue
        result = shot.get(m.node_group)
        if not result:
            continue
        opts = values(m, ctx.scene.frame_current_final)
        if not opts.get("显示跟踪点"):
            continue
        i = result.index(film.frame_at(ctx.scene, row, ctx.scene.frame_current_final))
        points = result.samples(i)[:, 1:]
        selected = -1
        if layerfx.kind_of(m) == CAMERA and opts.get("跟踪点类型", 1) == 1 and "xyz" in result.data:
            from . import camera_solve

            points = camera_solve.projected(result, i)
            try:
                selected = camera_solve.choose(
                    result, i, (opts["定位点"][:2] / row.obj["bae_size"] + 0.5) * result.size
                )
            except ValueError:
                pass
        coords = (points / result.size - 0.5) * row.obj["bae_size"]
        offset = anchor(row.obj)
        mw = row.obj.matrix_world
        c = canvas.Canvas(ctx, "POINTS")
        radius = opts.get("跟踪点大小", 2.0)
        for j, (x, y) in enumerate(coords):
            if (
                not np.isfinite(x + y)
                or abs(x) > row.obj["bae_size"][0] * 0.5
                or abs(y) > row.obj["bae_size"][1] * 0.5
            ):
                continue
            pos = location_3d_to_region_2d(ctx.region, ctx.region_data, mw @ (Vector((x, y, 0)) - offset))
            if pos is None:
                continue
            u, v = c.coords(*pos)
            if 0 <= u <= c.width and 0 <= v <= c.height:
                c.dot(u, v, radius + 1, "092d39")
                c.dot(
                    u, v, radius + 2 if j == selected else radius, "ff942f" if j == selected else "67d3ff"
                )
        c.finish()
        return


def action(ctx, row, modifier, task, target=""):
    if not row or not row.obj or row.locked:
        raise ValueError("请先选择视频图层")
    m = row.obj.modifiers.get(modifier)
    if not m or layerfx.kind_of(m) not in KINDS:
        raise ValueError("找不到跟踪效果")
    scene = ctx.scene
    key = identifier(row, m)
    if task == "analyze":
        if key in JOBS:
            JOBS[key]["cancel"] = True
        elif bpy.app.background:
            analyze(scene, row, m)
        else:
            bpy.ops.bae.analyze("INVOKE_DEFAULT", uid=row.name, modifier=m.name)
        return False
    if task == "mask":
        export_mask(scene, row, m)
    elif task == "null":
        export_null(scene, row, m)
    elif task == "pin":
        if not target:
            candidates = [
                r
                for r in scene.bae.layers
                if r.obj and r.name != row.name and r.obj.get("bae_size") and not r.locked
            ]
            if not candidates:
                raise ValueError("先导入要贴到平面上的图层")

            def menu(self, context):
                for r in candidates:
                    item = self.layout.operator("bae.action", text=r.title)
                    item.action = "track"
                    item.uid = modifier
                    item.option = "pin|" + r.name

            ctx.window_manager.popup_menu(menu, title="将四角动画应用到")
            return False
        export_pin(scene, row, m, scene.bae.layers.get(target))
    else:
        from . import camera_solve

        camera_solve.export(scene, row, m, task)
    return True


class BAE_OT_analyze(bpy.types.Operator):
    bl_idname = "bae.analyze"
    bl_label = "分析视频运动"
    bl_options = {"UNDO"}
    uid: StringProperty(options={"SKIP_SAVE"})
    modifier: StringProperty(options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        self.key = (self.uid, self.modifier)
        if self.key in JOBS:
            return {"CANCELLED"}
        row = ctx.scene.bae.layers.get(self.uid)
        m = row.obj.modifiers.get(self.modifier) if row and row.obj else None
        if not m:
            return {"CANCELLED"}
        try:
            path, analysis = prepare(ctx.scene, row, m)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        self.job = {
            "path": path,
            "analysis": analysis,
            "frames": analyze_frames(path, analysis),
            "message": "正在分析…",
            "cancel": False,
        }
        JOBS[self.key] = self.job
        self.timer = ctx.window_manager.event_timer_add(0.025, window=ctx.window)
        ctx.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def cancel(self, ctx):
        if getattr(self, "timer", None):
            ctx.window_manager.event_timer_remove(self.timer)
            self.timer = None
        self.job["frames"].close()
        if JOBS.get(self.key) is self.job:
            JOBS.pop(self.key)
        workspace.redraw(ctx)

    def modal(self, ctx, event):
        job = self.job
        if event.type == "ESC" or job["cancel"]:
            self.cancel(ctx)
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        row = ctx.scene.bae.layers.get(self.uid)
        m = row.obj.modifiers.get(self.modifier) if row and row.obj else None
        if not m or row.locked or layerfx.kind_of(m) not in KINDS:
            self.cancel(ctx)
            return {"CANCELLED"}
        try:
            stop = time.perf_counter() + 0.025
            while True:
                step = next(job["frames"], None)
                if step is None:
                    break
                done, total = step
                job["message"] = f"正在分析   {done} / {total} 帧   ·   Esc 取消"
                if time.perf_counter() >= stop:
                    workspace.redraw(ctx)
                    return {"RUNNING_MODAL"}
            complete(ctx.scene, row, m, job["path"], job["analysis"])
            self.cancel(ctx)
            return {"FINISHED"}
        except Exception as exc:
            if not isinstance(exc, (ValueError, OSError, RuntimeError)):
                import traceback

                traceback.print_exc()
            detail = str(exc) if isinstance(exc, ValueError) else "分析失败，请检查视频源或缩短分析范围"
            m.node_group["bae_note"] = detail
            self.report({"WARNING"}, detail)
            self.cancel(ctx)
            return {"CANCELLED"}
