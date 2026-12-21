# SPDX-License-Identifier: GPL-3.0-or-later
"""Export reconstructed cameras and landmarks as native, editable timeline layers."""

import numpy as np
from mathutils import Euler, Matrix

from . import animation, engine, feature_edits, film, shot, structure, tracking

METHOD = ("自动检测", "常规场景", "大致平坦", "三脚架摇摄")
FOLLOW = "跟踪底片 · "
FLIP = np.diag([1.0, 1.0, -1.0])


def solve(result, config):
    try:
        values = structure.solve(
            result, round(config["解算方法"]), config["水平视角"], round(config["镜头类型"])
        )
    except np.linalg.LinAlgError as exc:
        raise ValueError("镜头解算退化，请检查视角或跟踪点") from exc
    values["input"] = np.array((config["解算方法"], config["水平视角"], config["镜头类型"]))
    result.data.update(values)
    if "ground" in result.data and not np.isin(result.data["ground"], values["solved_ids"]).all():
        del result.data["ground"]


def describe(tree, result, scale):
    mode, _, err, _ = result.data["solve"]
    tree["bae_solve_method"] = METHOD[int(mode) - 1] + f" {result.data['solve'][3]:.1f}°"
    tree["bae_error"] = float(err) * scale


def resolve(scene, row, m, force=False):
    t = m.node_group
    values = tracking.values(m, scene.frame_current_final)
    result = shot.get(t)
    if result is None:
        raise ValueError("请先分析视频运动")
    params = (values["解算方法"], values["水平视角"], values["镜头类型"])
    if (
        force
        or len(result.data.get("input", [])) != len(params)
        or not np.allclose(params, result.data["input"])
    ):
        # Duplicated effects may share the old immutable cache entry.
        result = shot.Shot(result.data.copy())
        solve(result, values)
        shot.save(t, result)
        source = tracking.materials.tree_for(row.obj).nodes.get("BA.Image")
        describe(t, result, source.image.size[0] / result.size[0] if source and source.image else 1.0)
        if "bae_note" in t:
            del t["bae_note"]
    return result


def projected(result, i):
    d = result.data
    return structure.reprojection(
        d["xyz"], d["rotation"][i], d["translation"][i], d["solve"][1] * d["zoom"][i], result.size
    )


def choose(result, i, xy):
    points = projected(result, i)
    inside = (
        np.isfinite(points).all(axis=1) & (points >= 0.0).all(axis=1) & (points < result.size).all(axis=1)
    )
    inside &= feature_edits.visible(result, i)
    if not inside.any():
        raise ValueError("此帧内没有已解算的跟踪点")
    distance = np.linalg.norm(points - xy, axis=1)
    return int(np.argmin(np.where(inside, distance, np.inf)))


def sync(scene, removed=None):
    """A tracked backplate follows only its own active camera."""
    for row in scene.bae.layers:
        if not row.obj or not row.obj.get("bae_follow"):
            continue
        exists = False
        for constraint in list(row.obj.constraints):
            if constraint.type != "CHILD_OF" or not constraint.name.startswith(FOLLOW):
                continue
            if removed and constraint.target == removed:
                row.obj.constraints.remove(constraint)
                continue
            exists = True
            mute = not constraint.target or scene.camera != constraint.target
            if constraint.mute != mute:
                constraint.mute = mute
        if not exists:
            del row.obj["bae_follow"]


def bind(obj, cam, start, scale):
    c = obj.constraints.new("CHILD_OF")
    c.target = cam
    c.name = FOLLOW + cam.name
    c.inverse_matrix = Matrix.Scale(float(scale), 4) @ Matrix.Translation(start).inverted()
    c.set_inverse_pending = False
    obj["bae_follow"] = True
    return c


def bearing(scene, row, result):
    """Lengths are in scene units, FOV is referred to the unscaled source, not the comp."""
    from .point_tools import anchor

    obj = row.obj
    mw = obj.matrix_world.copy()
    for c in reversed(obj.constraints):
        if c.type == "CHILD_OF" and c.name.startswith(FOLLOW) and c.target and not c.mute:
            mw = (c.target.matrix_world @ c.inverse_matrix).inverted_safe() @ mw
    axis = np.asarray(mw.to_3x3())
    sx, sy = np.linalg.norm(axis[:, :2], axis=0)
    if (
        min(sx, sy) < 0.00001
        or abs(sx / sy - 1.0) > 0.0005
        or np.linalg.det(axis[:2, :2]) <= 0
        or abs(axis[2, :2]).max() > 1.0e-4
    ):
        raise ValueError("请使用正对视图、等比缩放的原始视频解算")
    basis = np.eye(3)
    basis[:2, :2] = axis[:2, :2] / sx
    depth = float(result.data["solve"][1]) * obj["bae_size"][0] * sx / result.size[0]
    origin = np.array(mw @ (-anchor(obj))) + np.array([0.0, 0.0, depth])
    return origin, basis, depth


def write_camera(scene, row, tree, result):
    uid, src, first, duration = row.name, row.obj, row.first, row.end - row.first
    frames = np.arange(row.first, row.end)
    ids = np.array([result.index(film.frame_at(scene, row, f)) for f in frames])
    origin, basis, depth = bearing(scene, row, result)
    axes = basis @ FLIP
    d = result.data
    rotations = d["rotation"][ids].transpose(0, 2, 1)
    centers = -(rotations @ d["translation"][ids, :, None])[..., 0]
    source_origin = origin
    transform = np.eye(3)
    if "ground" in d:
        indices = feature_edits.indices(result, tuple(d["ground"]))
        center, reference = feature_edits.frame((d["xyz"][indices] @ axes.T) * depth)
        transform = reference.T
        origin = -(transform @ center)
    world = transform @ axes
    coords = origin + depth * (centers @ world.T)
    previous = Euler((0.0, 0.0, 0.0), "XYZ")
    angles = []
    for mat in world @ rotations @ axes.T:
        previous = Matrix(mat.tolist()).to_euler("XYZ", previous)
        angles.append(tuple(previous))
    lens = 36.0 * depth / scene.bae.width
    zoom = d["zoom"][ids]
    if lens * zoom.min() < 1.0 or lens * zoom.max() > 5000.0:
        raise ValueError("视频缩放或视角超出摄像机范围")
    new = engine.create(scene, "CAMERA", "3D 跟踪摄像机", first=first, duration=duration)
    try:
        cam = new.obj
        cam.data.lens = lens
        cam.data.shift_x = -source_origin[0] / scene.bae.width
        cam.data.shift_y = -source_origin[1] / scene.bae.width
        scale = max(5.0, float(d["xyz"][:, 2].max() + 2.0))
        cam.data.clip_end = max(cam.data.clip_end, depth * scale * 2.0 + 10.0)
        cam.data.clip_start = min(cam.data.clip_start, depth * 0.002)
        cam["bae_tracked_source"] = uid
        cam["bae_result"] = tree["bae_shot_id"]
        cam["bae_origin"] = origin.tolist()
        cam["bae_axes"] = (world * depth).ravel().tolist()
        ch = animation.channels(new)
        tracking.bake(ch["P"], frames, coords)
        tracking.bake(ch["R"], frames, angles)
        if not np.allclose(zoom, 1.0):
            tracking.bake(ch["T"], frames, lens * zoom)
            # Perspective ignores camera object scale. Its Z scale moves the child
            # plate by the matching optical distance without scaling the picture.
            tracking.bake(ch["S"], frames, np.c_[np.ones((len(ids), 2)), zoom])
        bind(src, cam, source_origin, scale)
        sync(scene)
        scene.frame_set(scene.frame_current)
        return new
    except Exception:
        engine.delete(scene, new)
        raise


def export(scene, row, m, task):
    result = resolve(scene, row, m, task == "solve")
    if task == "solve":
        return result
    if task not in {"camera", "landmark", "solid", "text"}:
        raise ValueError("未知摄像机操作")
    tree = m.node_group
    if task == "camera":
        return write_camera(scene, row, tree, result)
    camera = next(
        (
            r
            for r in scene.bae.layers
            if r.obj
            and r.kind == "CAMERA"
            and r.obj.get("bae_tracked_source") == row.name
            and r.obj.get("bae_result") == tree["bae_shot_id"]
        ),
        None,
    )
    i = result.index(film.frame_at(scene, row, scene.frame_current_final))
    selected = feature_edits.selection(tree)
    if selected:
        indices = feature_edits.indices(result, selected)
    else:
        target = tracking.values(m, scene.frame_current_final)["定位点"]
        indices = [choose(result, i, (target[:2] / row.obj["bae_size"] + 0.5) * result.size)]
    first, duration = row.first, row.end - row.first
    if len(indices) >= 3:
        feature_edits.frame(result.data["xyz"][indices])
    if not camera:
        camera = write_camera(scene, row, tree, result)
    origin = np.array(camera.obj["bae_origin"])
    world = np.array(camera.obj["bae_axes"]).reshape(3, 3)
    points = result.data["xyz"][indices] @ world.T
    orientation = None
    if len(points) >= 3:
        center, orientation = feature_edits.frame(points)
    else:
        center = points.mean(axis=0)
    point = origin + center
    kind, title = {
        "landmark": ("NULL", "跟踪定位点"),
        "solid": ("SOLID", "跟踪纯色"),
        "text": ("TEXT", "跟踪文字"),
    }[task]
    width = scene.bae.width * 0.12
    output = engine.create(scene, kind, title, first=first, duration=duration, size=(width, width), align_camera=False)
    output.obj.location = point
    if orientation is not None:
        output.obj.rotation_euler = Matrix(orientation.tolist()).to_euler("XYZ")
    output.obj["bae_feature"] = int(result.data["solved_ids"][indices[0]])
    output.obj["bae_features"] = [int(k) for k in result.data["solved_ids"][indices]]
    if kind == "TEXT":
        output.obj.data.size = width * 0.55
    if kind == "NULL":
        output.obj.empty_display_size = width * 0.15
    scene.frame_set(scene.frame_current)
    return output
