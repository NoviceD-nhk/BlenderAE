# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit measured features and construct a local plane in reconstruction space."""

import numpy as np

from . import layerfx, shot

KEY = "bae_marked_tracks"


def selection(tree):
    return tuple(int(x) for x in tree.get(KEY, "").split(",") if x)


def select(tree, ids):
    tree[KEY] = ",".join(str(int(i)) for i in dict.fromkeys(ids))


def manual(row, tag):
    if tag.startswith("mod:") and row.obj and row.obj.get("bae_tracker"):
        m = row.obj.modifiers.get(tag[4:].rsplit(":", 1)[0])
        if m and layerfx.kind_of(m) == "CAMERA_TRACK" and selection(m.node_group):
            select(m.node_group, ())


def visible(result, i):
    ids = result.data["solved_ids"]
    if "ignored" in result.data:
        ignored = result.data["ignored"]
        return ~np.isin(ids, ignored[ignored[:, 0] == i, 1])
    return np.ones(len(ids), bool)


def indices(result, ids):
    available = {j: i for i, j in enumerate(result.data["solved_ids"])}
    if not ids or not all(j in available for j in ids):
        raise ValueError("请从已解算的三维点中选择")
    return np.array([available[j] for j in ids], int)


def frame(points):
    """Right-handed orientation for a solid, with local Z towards the camera."""
    center = points.mean(axis=0)
    if len(points) < 3:
        raise ValueError("请至少选择三个已解算的点")
    _, scale, axes = np.linalg.svd(points - center, full_matrices=False)
    if scale[1] < max(1.0e-7, scale[0] * 0.001):
        raise ValueError("跟踪点几乎在同一直线上，请换一组点")
    normal = axes[-1]
    if np.dot(normal, center) > 0:
        normal = -normal
    right = np.array((1.0, 0.0, 0.0))
    if abs(normal[0]) > 0.96:
        right = np.array((0.0, 1.0, 0.0))
    up = np.cross(normal, right)
    up /= np.linalg.norm(up)
    return center, np.column_stack((np.cross(up, normal), up, normal))


def ground(result, ids):
    base = result.data["xyz"][indices(result, ids)]
    frame(base)
    copy = shot.Shot(result.data.copy())
    copy.data["ground"] = np.array(ids, int)
    return copy


def change(scene, row, modifier, task):
    from . import camera_solve, film, materials, tracking

    t = modifier.node_group
    camera = layerfx.kind_of(modifier) == tracking.CAMERA
    result = shot.get(t)
    if result is None:
        raise ValueError("请先分析视频运动")
    chosen = selection(t)
    if task == "ground" and camera:
        edited = ground(result, chosen)
    elif task == "clear_ground" and camera:
        edited = shot.Shot(result.data.copy())
        edited.data.pop("ground", None)
    elif task == "drop":
        if not chosen:
            raise ValueError("请先选择要删除的跟踪点")
        config = tracking.values(modifier, scene.frame_current_final)
        i = result.index(film.frame_at(scene, row, scene.frame_current_final))
        across = config.get("跨时间自动删除点", True)
        try:
            edited = shot.without(result, chosen, None if across else i)
            if camera:
                camera_solve.solve(edited, config)
                old = result.data.get("ground")
                if old is not None and np.isin(old, edited.data["solved_ids"]).all():
                    edited = ground(edited, tuple(old))
        except np.linalg.LinAlgError as exc:
            raise ValueError("删除后解算退化，已保留原分析") from exc
        select(t, ())
    else:
        raise ValueError("此效果不支持修改三维参考平面")
    shot.save(t, edited)
    if camera:
        tex = materials.tree_for(row.obj).nodes.get("BA.Image")
        camera_solve.describe(t, edited, tex.image.size[0] / edited.size[0] if tex and tex.image else 1.0)
    else:
        t["bae_error"] = float(edited.metrics[:, 2].mean())
        tracking.refresh(scene, row)
    return edited
