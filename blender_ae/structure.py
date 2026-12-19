# SPDX-License-Identifier: GPL-3.0-or-later
"""Calibrated camera reconstruction. Coordinates use +Y up and positive optical depth."""

import numpy as np


def rotation(a):
    u, _, v = np.linalg.svd(a)
    u[..., :, -1] *= np.linalg.det(u @ v)[..., None]
    return u @ v


def skew(v):
    x, y, z = np.moveaxis(v, -1, 0)
    zero = x * 0
    return np.stack((zero, -z, y, z, zero, -x, -y, x, zero), axis=-1).reshape(v.shape[:-1] + (3, 3))


def exp_rotation(v):
    theta = np.linalg.norm(v, axis=-1, keepdims=True)[..., None]
    a = skew(v)
    return np.eye(3) + np.sinc(theta / np.pi) * a + 0.5 * np.sinc(0.5 * theta / np.pi) ** 2 * (a @ a)


def rays(xy):
    return np.concatenate((xy, np.ones((*xy.shape[:-1], 1))), axis=-1)


def divide(xyz):
    return xyz[..., :2] / np.maximum(1.0e-6, xyz[..., 2:])


def normalize(x):
    return x / np.maximum(1.0e-9, np.linalg.norm(x, axis=-1, keepdims=True))


def observe(shot):
    first = shot.samples(0)
    ids = first[:, 0].astype(int)
    seen = np.full((shot.n, len(first), 2), np.nan)
    for i in range(shot.n):
        points = shot.samples(i)
        common, original, idx = np.intersect1d(
            ids, points[:, 0].astype(int), assume_unique=True, return_indices=True
        )
        seen[i, original] = points[idx, 1:]
    return seen, ids


def triangulate(a, b, R, t):
    v0 = normalize(rays(a))
    v1 = normalize(rays(b) @ R)
    C = -R.T @ t
    c = (v0 * v1).sum(axis=1)
    rhs0, rhs1 = v0 @ C, v1 @ C
    d = np.maximum(1.0e-10, 1.0 - c * c)
    x = (rhs0 - c * rhs1) / d
    y = (c * rhs0 - rhs1) / d
    pts = (x[:, None] * v0 + C + y[:, None] * v1) * 0.5
    return pts, (x > 0) & (y > 0) & (d > 0.000002)


def centering(p):
    center = p.mean(axis=0)
    scale = 1.0 / np.maximum(0.0001, np.std(p - center))
    t = np.eye(3)
    t[:2, :2] *= scale
    t[:2, 2] = -scale * center
    return t, rays((p - center) * scale)


def fundamental(a, b):
    A, p = centering(a)
    B, q = centering(b)
    design = (q[:, :, None] * p[:, None, :]).reshape(len(a), 9)
    *_, vectors = np.linalg.svd(design, full_matrices=len(a) < 9)
    u, s, v = np.linalg.svd(vectors[-1].reshape(3, 3))
    s[-1] = 0.0
    return B.T @ (u * s) @ v @ A


def sampson(a, b, F):
    ra, rb = rays(a), rays(b)
    l, r = ra @ F.T, rb @ F
    d = np.sum(rb * l, axis=1)
    return d * d / np.maximum(1.0e-12, np.sum(l[:, :2] ** 2 + r[:, :2] ** 2, axis=1))


def stereo(a, b, f):
    n = len(a)
    if n < 12:
        raise ValueError("首尾帧间可用的共同跟踪点不足")
    rng = np.random.default_rng(3189)
    best = -1
    threshold = (0.95 / f) ** 2
    for i in range(140):
        sample = rng.choice(n, 8, replace=False) if i else np.arange(n)
        F = fundamental(a[sample], b[sample])
        score = sampson(a, b, F) / threshold
        quality = np.maximum(0.0, 1.0 - score).sum()
        if quality > best:
            mask = score < 1.0
            best = quality
            if best > 0.98 * n:
                break
    for _ in range(3):
        if mask.sum() < 10:
            raise ValueError("可用于立体解算的匹配点过少")
        F = fundamental(a[mask], b[mask])
        mask = sampson(a, b, F) < threshold
    u, _, v = np.linalg.svd(F)
    if np.linalg.det(u) < 0:
        u[:, -1] *= -1
    if np.linalg.det(v) < 0:
        v[-1] *= -1
    q = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    accepted = None
    for W in (q, q.T):
        for sign in (-1.0, 1.0):
            R, t = u @ W @ v, u[:, 2] * sign
            pts, front = triangulate(a, b, R, t)
            valid = front & mask
            if accepted is None or valid.sum() > accepted[-1].sum():
                accepted = (R, t, pts, valid)
    R, t, pts, valid = accepted
    if valid.sum() < max(10, mask.sum() * 0.55):
        raise ValueError("视差不足，无法稳定判断景深")
    mid = np.median(pts[valid, 2])
    return R, t / mid, pts / mid, valid


def jacobians(p, R):
    """Differential of perspective projection under left camera increments."""
    z = 1.0 / np.maximum(1.0e-5, p[..., 2])
    zero = z * 0.0
    matrix = np.stack((z, zero, -p[..., 0] * z * z, zero, z, -p[..., 1] * z * z), axis=-1).reshape(
        p.shape[:-1] + (2, 3)
    )
    pose = np.concatenate((-matrix @ skew(p), matrix), axis=-1)
    return pose, matrix @ R


def residuals(xyz, obs, R, t, delta):
    cam = xyz @ np.swapaxes(R, -2, -1) + t[:, None, :]
    valid = np.isfinite(obs[:, :, 0]) & (cam[:, :, 2] > 0.01)
    errors = np.where(valid[:, :, None], obs - divide(cam), 0.0)
    norm = np.linalg.norm(errors, axis=2)
    weights = valid * np.minimum(1.0, delta / np.maximum(norm, 1.0e-9))
    return cam, errors, weights


def bundle(xyz, obs, R, t, f, iterations=12):
    """Small keyframe bundle. Eliminate 3D point updates using the Schur complement."""
    frames, n = obs.shape[:2]
    nc = 6 * (frames - 1)
    # The first pose is held fixed, and the depth gauge is normalized after solving.
    for it in range(iterations):
        cam, error, weights = residuals(xyz, obs, R, t, (3.0 if it < 3 else 0.9) / f)
        J, K = jacobians(cam, R[:, None])
        W = weights[:, :, None, None]
        Kt = np.swapaxes(K, -2, -1) * W
        point = (Kt @ K).sum(axis=0)
        target = (Kt @ error[..., None]).sum(axis=0)
        damping = 0.0002 if it < 3 else 0.000002
        inv = np.linalg.inv(point + np.eye(3) * damping)
        Jt = np.swapaxes(J, -2, -1)[1:] * W[1:]
        H = (Jt @ J[1:]).sum(axis=1)
        rhs = (Jt @ error[1:, ..., None]).sum(axis=1).reshape(nc)
        B = Jt @ K[1:]
        U = (B @ inv).transpose(0, 2, 1, 3).reshape(nc, 3 * n)
        B = B.transpose(0, 2, 1, 3).reshape(nc, 3 * n)
        index = np.arange(frames - 1)
        system = np.zeros((frames - 1, 6, frames - 1, 6))
        system[index, :, index, :] = H
        lhs = system.reshape(nc, nc) - U @ B.T + np.eye(nc) * damping
        dc = np.linalg.solve(lhs, rhs - U @ target.ravel())
        dx = inv @ (target - (B.T @ dc).reshape(n, 3, 1))
        step = dc.reshape(-1, 6)
        scale = min(1.0, 0.25 / max(0.00001, float(abs(step).max())))
        update = exp_rotation(scale * step[:, :3])
        R[1:] = update @ R[1:]
        t[1:] = (update @ t[1:, :, None])[:, :, 0] + scale * step[:, 3:]
        xyz += np.clip(dx[..., 0] * scale, -0.4, 0.4)
        if np.max(abs(step)) < 1.0e-8:
            break
    return xyz, R, t


def pose(xyz, points, R, t, f):
    seen = np.isfinite(points[:, 0])
    if seen.sum() < 7:
        raise ValueError("有效跟踪点中断，建议在遮挡或切镜处拆分片段")
    pts, obs = xyz[seen], points[seen]
    for it in range(8):
        cam = pts @ R.T + t
        residual = obs - divide(cam)
        error = np.linalg.norm(residual, axis=1)
        weight = (cam[:, 2] > 0.01) * np.minimum(
            1.0, (2.0 if it < 2 else 0.75) / f / np.maximum(error, 1.0e-8)
        )
        J, _ = jacobians(cam, R)
        JT = np.swapaxes(J, -2, -1) * weight[:, None, None]
        step = np.linalg.solve(
            (JT @ J).sum(axis=0) + np.eye(6) * 1.0e-7, (JT @ residual[..., None]).sum(axis=0).ravel()
        )
        turn = exp_rotation(step[:3])
        R, t = turn @ R, turn @ t + step[3:]
        if abs(step).max() < 1.0e-8:
            break
    return R, t


def estimate_3d(seen, f):
    count = seen.shape[0]
    valid = np.isfinite(seen[:, :, 0])
    flow = np.where(valid, np.linalg.norm(seen - seen[0], axis=-1), 0.0)
    score = np.quantile(flow, 0.75, axis=1) * np.sqrt(valid.sum(axis=1))
    score[valid.sum(axis=1) < 12] = 0.0
    if not (score > 0).any():
        raise ValueError("共同跟踪点或视差不足")
    # Prefer widely separated views, then select two-view landmarks with positive depth.
    choices = np.argsort(-score)
    candidates = []
    for j in choices:
        if not score[j] or len(candidates) >= 4:
            break
        if candidates and min(abs(j - i) for i in candidates) < max(1, count // 9):
            continue
        candidates.append(j)
    best = None
    for baseline in candidates:
        ids = np.flatnonzero(valid[baseline])
        try:
            angle, offset, pts, ok = stereo(seen[0, ids], seen[baseline, ids], f)
        except (ValueError, np.linalg.LinAlgError):
            continue
        ids = ids[ok]
        pts = pts[ok].copy()
        group = seen[[0, baseline]][:, ids]
        turns = np.stack((np.eye(3), angle))
        shifts = np.stack((np.zeros(3), offset))
        pts, turns, shifts = bundle(pts, group, turns, shifts, f, 8)
        errors = np.linalg.norm(divide(pts @ turns[1].T + shifts[1]) - group[1], axis=1) * f
        usable = (errors < 2.0) & (pts[:, 2] > 0.03) & (pts[:, 2] < 25.0)
        if usable.sum() < 10:
            continue
        quality = usable.sum() / (np.median(errors[usable]) + 0.7) * np.log1p(np.linalg.norm(shifts[1]) * f)
        if best is None or quality > best[0]:
            best = quality, baseline, ids[usable], pts[usable], turns[1], shifts[1]
    if not best:
        raise ValueError("没有足够的前后景视差，请尝试平面或三脚架解算")
    _, base, ids, points, turn, translation = best
    sample = seen[:, ids]
    keyframes = np.unique(np.r_[np.linspace(0, count - 1, min(12, count)).round().astype(int), base])
    R = np.tile(np.eye(3), (count, 1, 1))
    t = np.zeros((count, 3))
    for i in keyframes[1:]:
        alpha = min(1.0, i / base)
        r = rotation(np.eye(3) * (1.0 - alpha) + turn * alpha)
        R[i], t[i] = pose(points, sample[i], r, alpha * translation, f)
    points, R[keyframes], t[keyframes] = bundle(points, sample[keyframes], R[keyframes], t[keyframes], f)
    for i in range(1, count):
        if i in keyframes:
            continue
        R[i], t[i] = pose(points, sample[i], R[i - 1], t[i - 1], f)
    depth = np.median(points[:, 2])
    if not np.isfinite(depth) or depth <= 0.01:
        raise ValueError("摄像机解算失败，三维点位于镜头后方")
    return points / depth, R, t / depth, ids


def reprojection(pts, R, t, f, size):
    cam = pts @ np.swapaxes(R, -2, -1) + t[..., None, :]
    xy = divide(cam) * f + np.multiply(0.5, size)
    return np.where(cam[..., 2:] > 1.0e-5, xy, np.nan)


def planar(H, f, size):
    w, h = size
    K = np.array([[f, 0, w * 0.5], [0, f, h * 0.5], [0.0, 0.0, 1.0]])
    G = np.linalg.inv(K) @ H @ K
    scale = 2.0 / np.maximum(1.0e-9, np.linalg.norm(G[:, :, :2], axis=1).sum(axis=1))
    x, y, z = (G * scale[:, None, None]).transpose(2, 0, 1)
    R = rotation(np.stack((x, y, np.cross(x, y)), axis=2))
    t = z - R[:, :, 2]
    return R, t, rotation(G)


def tripod(seen, f, base):
    refs = normalize(rays(seen[0]))
    R = base.copy()
    for i in range(1, len(R)):
        use = np.isfinite(seen[i, :, 0])
        current = normalize(rays(seen[i]))
        for _ in range(4):
            if use.sum() < 4:
                break
            R[i] = rotation(current[use].T @ refs[use])
            d = np.linalg.norm(current - refs @ R[i].T, axis=1) * f
            inliers = d < max(0.7, 2.5 * np.median(d[use]))
            if np.array_equal(inliers, use):
                break
            use = inliers
    R[0] = np.eye(3)
    return R, np.zeros((len(R), 3))


def quality(points, raw, rot, trans, f, size):
    reproj = reprojection(points, rot, trans, f, size)
    error = np.linalg.norm(raw - reproj, axis=2)
    ok = np.isfinite(error)
    num = ok.sum(axis=0)
    total = np.where(ok, error, 0.0).sum(axis=0)
    per_point = total / np.maximum(1, num)
    return error, per_point, num


def typical_error(error):
    per_frame = [np.median(r[np.isfinite(r)]) for r in error[1:] if np.isfinite(r).sum() >= 5]
    if not per_frame:
        return np.inf
    return np.quantile(per_frame, 0.75)


def intrinsics(path, size, f, mode):
    """Estimate from orthogonal image-plane axes. Fall back to the initial FOV near degeneracy."""
    w, h = size
    center = np.array([[1.0, 0.0, -w * 0.5], [0.0, 1.0, -h * 0.5], [0.0, 0.0, 1.0]])
    G = center @ path @ np.linalg.inv(center)
    if mode == 1:
        # For a plane parallel to the first image, the first two normalized
        # columns of a homography have equal length and are orthogonal.
        a, b = G[:, :, :2].transpose(2, 0, 1)
        dot = (a[:, :2] * b[:, :2]).sum(axis=1)
        diff = 0.5 * (a[:, :2] ** 2 - b[:, :2] ** 2).sum(axis=1)
        x = np.r_[a[:, 2] * b[:, 2], 0.5 * (a[:, 2] ** 2 - b[:, 2] ** 2)]
        y = -np.r_[dot, diff]
        usable = np.abs(x) * w * w > 0.0004
        if usable.sum() >= 4:
            q = y[usable] / x[usable]
            mid = np.median(q)
            if (0.2 * w) ** 2 < mid < (6.0 * w) ** 2 and np.median(np.abs(q - mid)) < mid * 0.25:
                f = float(np.sqrt(mid))
    zoom = np.ones(len(G))
    if mode == 2:
        # Isolate magnification at the image centre, compensating for a pan.
        normalized = np.diag([1.0 / f, 1.0 / f, 1.0]) @ G @ np.diag([f, f, 1.0])
        v = np.sum(normalized[:, :2, :] ** 2, axis=1)
        u = normalized[:, 2, :] ** 2
        num = 0.5 * (v[:, 0] + v[:, 1]) - v[:, 2]
        den = u[:, 2] - 0.5 * (u[:, 0] + u[:, 1])
        good = (num > 0.0) & (den > 0.01)
        if not good.all():
            raise ValueError("变焦镜头的旋转幅度过大，请分段解算")
        zoom = np.sqrt(num / den)
        if np.min(zoom) < 0.06 or np.max(zoom) > 16.0:
            raise ValueError("估计焦距超出范围，请检查初始视角")
        G[:, :2, :] /= zoom[:, None, None]
        path = np.linalg.inv(center) @ G @ center
    return f, zoom, path


def solve(shot, method=1, angle=53.13, mode=3):
    if shot.ref != 0 or shot.n < 2:
        raise ValueError("摄像机需要从第一帧开始分析")
    w, h = shot.size
    f = 0.5 * w / np.tan(np.deg2rad(float(angle)) * 0.5)
    if not np.isfinite(f) or f <= 0:
        raise ValueError("水平视角无效")
    raw, ids = observe(shot)
    if raw.shape[1] < 5:
        raise ValueError("有效跟踪点不足")
    f, zoom, path = intrinsics(shot.path[:, 3], shot.size, f, mode)
    center = np.array([w, h]) * 0.5
    raw = (raw - center) / zoom[:, None, None] + center
    seen = (raw - center) / f
    points = rays(seen[0])
    R, t, fallback = planar(path, f, shot.size)
    if method in (1, 4):
        a, b = tripod(seen, f, fallback)
        errs = quality(points, raw, a, b, f, shot.size)[0]
        if method == 4 or typical_error(errs) < 0.38:
            R, t, method = a, b, 4
    if method == 1:
        score = typical_error(quality(points, raw, R, t, f, shot.size)[0])
        method = 3 if score < 0.95 else 2
    if method == 2:
        points, R, t, index = estimate_3d(seen, f)
        ids, raw = ids[index], raw[:, index]
    errors, means, count = quality(points, raw, R, t, f, shot.size)
    enough = (count >= min(len(raw), max(2, min(10, len(raw) // 4)))) & np.isfinite(means)
    if enough.sum() < 4:
        raise ValueError("缺少持续可见的跟踪点")
    cutoff = max(1.25, min(4.0, np.median(means[enough]) * 3.0))
    keep = enough & (means < cutoff) & (points[:, 2] > 0.03) & (points[:, 2] < 25.0)
    if keep.sum() < 4 or not np.isfinite(R).all() or not np.isfinite(t).all():
        raise ValueError("重投影误差过大，请检查镜头视角或解算方式")
    error = np.nanmean(errors[:, keep] * zoom[:, None])
    if not np.isfinite(error):
        raise ValueError("三维跟踪点无效")
    return {
        "xyz": points[keep],
        "rotation": R,
        "translation": t,
        "solved_ids": ids[keep],
        "solve": np.array([method, f, error, np.rad2deg(2 * np.arctan(0.5 * w / f))], float),
        "zoom": zoom,
    }
