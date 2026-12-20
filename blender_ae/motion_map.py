# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-source motion fields for temporal shader effects. All work stays in memory."""

import math
import os

import bpy
import numpy as np

from . import film, materials, motion_field, paintdata, references, temporal

# Only identifiers, never RNA pointers. Data images are private to each effect.
LAST = {}
LOCAL = np.zeros((1, 1, 4), np.float32)
ZERO = np.array([[[0, 0, 1, 1]]], np.float32)
CUT = np.array([[[0, 0, 2, 1]]], np.float32)


def clear():
    from . import flat_pixels

    LAST.clear()
    flat_pixels.clear()


def dimensions(size, detail):
    w, h = size
    limit = round(128 + detail * 4.8)
    scale = min(1, limit / max(w, h))
    return (max(1, round(w * scale)), max(1, round(h * scale)))


def luma(image, index, size, weights):
    rgba = film.pixels(image, index, size)
    rgb = rgba[:, :, :3].astype(np.float32)
    gray = np.einsum("ijk,k->ij", rgb, np.asarray(weights, dtype=np.float32))
    gray /= max(1, sum(weights)) * 255.0
    gray *= rgba[:, :, 3] * (1 / 255.0)
    return gray


def sparse_field(a, b, t, detailed):
    from .feature_track import Tracker, project

    try:
        step = Tracker(a, detailed=detailed).advance(b)
        mat = step.h
        # Interpolate the source-to-output transform, then locate each
        # output pixel in that tracked plane before measuring its velocity.
        at_t = np.linalg.inv(np.eye(3) * (1 - t) + mat * t)
    except (ValueError, np.linalg.LinAlgError):
        return None
    h, w = a.shape
    y, x = np.indices((h, w), dtype=np.float32) + 0.5
    xy = np.stack((x, y), axis=-1).reshape(-1, 2)
    orig = project(at_t, xy)
    v = project(mat, orig) - orig
    out = np.ones((h, w, 4), np.float32)
    out[:, :, :2] = v.reshape(h, w, 2) / [w, h]
    return out


def field(a, b, t, p):
    h, w = a.shape
    if "详细分析" in p and p.get("方法") == 1:
        warp = sparse_field(a, b, t, bool(p["详细分析"]))
        if warp is not None:
            return warp
    if p.get("适当明亮度更改"):
        b = (b - b.mean()) * np.clip(a.std() / max(b.std(), 0.002), 0.33, 3) + a.mean()
    smooth = p.get("局部平滑度", 25) * 0.01
    u, v, error = motion_field.match(
        a, b, t, p.get("块大小", 9), p.get("错误阈值", 0) * 0.01, smooth, int(p.get("平滑迭代", 1))
    )
    # At a hard edit, avoid inventing motion between unrelated textures.
    if error > 0.035 and min(a.std(), b.std()) > 0.025:
        # High residual and spatially incoherent matches indicate a cut.
        # Large coherent rotations are allowed, even with some occlusion.
        ratio = error / max(1.0e-6, abs(a - b).mean())
        scatter = abs(u - motion_field.means(u, 2)).mean() + abs(v - motion_field.means(v, 2)).mean()
        if ratio > 0.68 or (ratio > 0.33 and scatter > 2.5):
            return CUT
    out = np.ones((h, w, 4), np.float32)
    if smoothing := p.get("全局平滑度", 0):
        r = max(2, int(min(w, h) * 0.08))
        amount = smoothing * 0.01
        for d in (u, v):
            d += (motion_field.means(d, r) - d) * amount
    if extra := p.get("其他平滑度", 0):
        r = 1 + int(extra / 100 * 0.12 * min(w, h))
        u, v = motion_field.means(u, r), motion_field.means(v, r)
    out[:, :, 0] = u / w
    out[:, :, 1] = v / h
    return out


def controls(fx, frame):
    out = {}
    for name, ch in paintdata.channels(fx).items():
        temporal.control(fx, ch)
        out[name] = paintdata.values(ch, frame)[0]
    return out


def chosen(scene, row, fx, slot):
    if fx["kind"] != "TIMEWARP":
        return
    uid = references.uid(fx, slot)
    if uid == references.LOCAL:
        return row
    if uid != references.NONE:
        return scene.bae.layers.get(uid)


def source(row):
    if not row or not row.obj:
        return
    tree = materials.tree_for(row.obj)
    tex = tree.nodes.get("BA.Image") if tree else None
    if tex and tex.image and min(tex.image.size) > 0:
        return tex


def identity(tex):
    image = tex.image
    stamp = None
    if image.source == "MOVIE":
        path = bpy.path.abspath(image.filepath, library=image.library)
        stamp = (path, os.stat(path).st_mtime_ns)
    return image.session_uid, stamp


def mask_frames(row, tex, size, i, j, channel, frame):
    from . import animation, fill, flat_pixels

    def get(index):
        if flat_pixels.identity(row):
            at = min(row.source.frame_end, max(row.source.frame_start, index))
            rgba = flat_pixels.straight(flat_pixels.Frame(row.source, at, size).render())
        elif row.kind == "SOLID":
            color = animation.Channel(row.obj, "color", "", (0, 1, 2), indexed=True)
            rgb = paintdata.values(color, frame)
            rgba = np.broadcast_to(np.array([*rgb[:3], 1], np.float32), (*size[::-1], 4))
        elif row.kind == "MOVIE":
            n = tex.image_user.frame_duration
            rgba = film.pixels(tex.image, min(index, n - 1), size).astype(np.float32) * (1 / 255)
        else:
            rgba = fill.source_data(tex.image)
        m = (
            rgba[:, :, 3]
            if channel >= 3
            else np.einsum("ijk,k->ij", rgba[:, :, :3], np.array([0.2126, 0.7152, 0.0722], np.float32))
        )
        w, h = size
        if m.shape != (h, w):
            y, x = np.indices((h, w), np.float32)
            m = motion_field.sample(m, (x + 0.5) * m.shape[1] / w - 0.5, (y + 0.5) * m.shape[0] / h - 0.5)
        m = np.clip(m, 0, 1)
        return 1 - m if channel in {2, 4} else m

    a = get(i)
    return a, get(j) if row.kind in {"MOVIE", "FLAT"} and i != j else a


def separated(a, b, t, p, ma, mb):
    # Use the silhouette as another matching cue. A textured background
    # should not drag a featureless foreground with it, or vice versa.
    front = field((0.15 + 0.85 * a) * ma, (0.15 + 0.85 * b) * mb, t, p)
    back = field((0.15 + 0.85 * a) * (1 - ma), (0.15 + 0.85 * b) * (1 - mb), t, p)
    h, w = a.shape
    y, x = np.indices((h, w), np.float32)
    u = front[:, :, 0] * w
    v = front[:, :, 1] * h
    matte = (1 - t) * motion_field.sample(ma, x - t * u, y - t * v) + t * motion_field.sample(
        mb, x + (1 - t) * u, y + (1 - t) * v
    )
    out = np.empty((*matte.shape, 4), np.float32)
    out[:, :, :3] = back[:, :, :3] + matte[:, :, None] * (front[:, :, :3] - back[:, :, :3])
    out[:, :, 3] = matte
    return out


def compute(scene, row, fx, bank):
    from . import compositions, flat_pixels

    if fx.mute:
        return "off", ZERO
    warp = chosen(scene, row, fx, 1) or row
    tex = source(warp)
    art = flat_pixels.identity(warp)
    if not art and (warp.kind != "MOVIE" or not tex):
        return None, LOCAL
    frame = scene.frame_current_final
    p = controls(fx, frame)
    if p.get("过滤"):
        from . import sampling

        mode = "Cubic" if p["过滤"] == 2 else "Linear"
        for tree in set(sampling.samplers(fx.node_tree)):
            if tree.get("bae_moment") is not None and (tap := tree.nodes.get("BA.Image")):
                if tap.interpolation != mode:
                    tap.interpolation = mode
    detail = p.get("矢量详细信息", p.get("像素运动细节", 80))
    if fx["kind"] == "ROLLING_REPAIR" and p.get("方法") == 1:
        detail = 100 if p["详细分析"] else 60
    matte = chosen(scene, row, fx, 0)
    mt = source(matte)
    matte_art = flat_pixels.identity(matte)
    if matte and matte.kind != "SOLID" and not mt and not matte_art:
        matte = None
    if art:
        size = dimensions(flat_pixels.size(warp.source), detail)
        time = compositions.sample(scene, warp, frame)
        n = warp.source.frame_end + 1
    else:
        size = dimensions(tex.image.size, detail)
        time = film.clock_at(scene, warp, frame)
        n = tex.image_user.frame_duration

    def index(t):
        return max(0, min(n - 1, math.floor(t + 0.00001)))

    active = detail > 0 and n > 1
    if fx["kind"] == "TIMEWARP":
        target = temporal.warp_time(
            time, dict(method=p["调整时间方式"], interpolation=p["方法"], source=p["源帧"], speed=p["速度"])
        )
        prev, index_b = index(target), index(target + 1)
        t = max(0, target - math.floor(target + 0.00001)) if p["方法"] != 1 else 0
        active = active and (p.get("启用运动模糊") or (p["方法"] == 3 and t >= 1e-5))
    else:
        step = p.get("模糊持续时间", 1)
        prev, index_b = index(time - step), index(time + step)
        t = 0 if index(time) == prev else 1 if index(time) == index_b else 0.5
    active = active and prev != index_b
    if not active and not matte:
        return "off", ZERO
    mask_key = matte_art or (
        identity(mt) if mt else (matte.name, frame, tuple(matte.obj.color)) if matte else None
    )
    # Mode, source frame and speed are already expressed in the two indices
    # and fraction. Changing only the view or shutter should be immediate.
    settings = tuple(
        p.get(k)
        for k in (
            "块大小",
            "错误阈值",
            "全局平滑度",
            "局部平滑度",
            "平滑迭代",
            "适当明亮度更改",
            "红色权重",
            "绿色权重",
            "蓝色权重",
            "遮罩通道",
            "方法",
            "详细分析",
            "其他平滑度",
        )
    )
    key = (art or identity(tex), mask_key, size, prev, index_b, t, active, settings)
    if LAST.get(bank.session_uid) == key:
        return key, None
    if matte:
        ma, mb = mask_frames(matte, mt, size, prev, index_b, p["遮罩通道"], frame)
    if not active:
        data = np.broadcast_to(ZERO, (*ma.shape, 4)).copy()
        data[:, :, 3] = ma * (1 - t) + mb * t
        return key, data
    weights = tuple(p.get(c + "色权重", w) for c, w in zip("红绿蓝", (30, 59, 11)))
    data = None
    if art:
        first = flat_pixels.Frame(warp.source, prev, size)
        last = flat_pixels.Frame(warp.source, index_b, size)
        if not matte:
            data = flat_pixels.vectors(first, last, t)
        if data is None:
            a, b = (flat_pixels.luma(f, weights) for f in (first, last))
    else:
        a = luma(tex.image, prev, size, weights)
        b = luma(tex.image, index_b, size, weights)
    if data is None:
        data = separated(a, b, t, p, ma, mb) if matte else field(a, b, t, p)
    if fx["kind"] != "TIMEWARP" and t == 0.5 and data is not CUT:
        data[:, :, :2] *= 0.5
    return key, data


def update(scene, row, fx):
    image = paintdata.bank(fx.node_tree)
    if not image:
        return
    try:
        key, data = compute(scene, row, fx, image)
    except (OSError, ValueError, RuntimeError, KeyError):
        # Keep the live shader gradient branch for unavailable decoders,
        # 3D stages and modified graphs without the published ports.
        key, data = None, LOCAL
    if data is not None and (image.session_uid not in LAST or LAST[image.session_uid] != key):
        paintdata.store(image, data, pack=False)
        if len(LAST) > 96:
            LAST.pop(next(iter(LAST)))
        LAST[image.session_uid] = key
