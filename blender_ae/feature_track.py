# SPDX-License-Identifier: GPL-3.0-or-later
"""Small NumPy image tracker, in bottom-left pixel coordinates at pixel centres."""

import numpy as np

SHIFT, SIMILARITY, AFFINE, PERSPECTIVE = range(4)
MINIMUM = (1, 2, 3, 4)


def project(h, pts):
    """Project rows of xy points through one or more 3x3 homographies."""
    mapped = np.asarray(pts) @ np.swapaxes(h[..., :2, :2], -1, -2) + h[..., None, :2, 2]
    denom = np.asarray(pts) @ np.swapaxes(h[..., 2:3, :2], -1, -2) + h[..., None, 2:3, 2]
    return mapped / np.where(abs(denom) > 1.0e-9, denom, 1.0e-9)


def box_sum(arr, r=2):
    s = np.pad(arr, r, mode="edge")
    s = np.pad(s, ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
    k = 2 * r + 1
    return s[k:, k:] + s[:-k, :-k] - s[k:, :-k] - s[:-k, k:]


def pyramid(frame, levels=4):
    img = np.asarray(frame, dtype=np.float32)
    if img.max() > 1.5:
        img = img / 255.0

    # A mild low-pass also improves the derivatives on hard-edged source art.
    def blur(a):
        s = np.pad(a, 1, mode="edge")
        b = 0.5 * s[1:-1] + 0.25 * (s[2:] + s[:-2])
        return 0.5 * b[:, 1:-1] + 0.25 * (b[:, 2:] + b[:, :-2])

    images = [blur(img)]
    for _ in range(1, levels):
        x = images[-1]
        if min(x.shape) < 42:
            break
        h, w = x.shape
        a = x[: h - h % 2, : w - w % 2]
        images.append(blur(0.25 * (a[::2, ::2] + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2])))
    return images


def contained(pts, polygon):
    if polygon is None:
        return np.ones(len(pts), bool)
    x, y = pts.T
    result = np.zeros(len(pts), bool)
    a, b = polygon[-1]
    for u, v in polygon:
        if abs(v - b) > 1.0e-8:
            result ^= ((v > y) != (b > y)) & (x < a + (y - b) * (u - a) / (v - b))
        a, b = u, v
    return result


def features(image, n=180, region=None, exclude=None):
    """Well conditioned structure tensors with spatial suppression."""
    h, w = image.shape
    x0 = y0 = 0
    if region is not None:
        x0, y0 = np.floor(region.min(axis=0) - 1).astype(int).clip((0, 0), (w, h))
        x1, y1 = np.ceil(region.max(axis=0) + 1).astype(int).clip((0, 0), (w, h))
        image = image[y0:y1, x0:x1]
    rows, cols = image.shape
    if min(rows, cols) < 8:
        return np.empty((0, 2))
    gy, gx = np.gradient(image)
    xx, yy, xy = box_sum(gx * gx), box_sum(gy * gy), box_sum(gx * gy)
    score = xx + yy - np.hypot(xx - yy, 2 * xy)
    r = 3
    score[:r] = score[-r:] = 0
    score[:, :r] = score[:, -r:] = 0
    cutoff = max(0.00016, score.max() * 0.004)
    if score.max() < cutoff:
        return np.empty((0, 2))
    # Select the strongest point in each small cell rather than many adjacent
    # corners of the same textured object.
    pitch = max(3, min(22, int(np.sqrt(rows * cols / max(1, n) * 0.48))))
    i, j = rows // pitch, cols // pitch
    blocks = (
        score[: i * pitch, : j * pitch]
        .reshape(i, pitch, j, pitch)
        .transpose(0, 2, 1, 3)
        .reshape(-1, pitch * pitch)
    )
    arg = blocks.argmax(axis=1)
    cells = np.arange(i * j)
    y, x = (cells // j) * pitch + arg // pitch, (cells % j) * pitch + arg % pitch
    vals = score[y, x]
    pts = np.c_[x + x0 + 0.5, y + y0 + 0.5]
    inside = (
        (vals > cutoff)
        & contained(pts, region)
        & (pts.min(axis=1) > 4)
        & (pts[:, 0] < w - 4)
        & (pts[:, 1] < h - 4)
    )
    if exclude is not None and len(exclude):
        select = np.flatnonzero(inside)
        for start in range(0, len(select), 256):
            ids = select[start : start + 256]
            d = pts[ids, None] - exclude
            inside[ids] &= np.einsum("ijk,ijk->ij", d, d).min(axis=1) > (pitch * 0.8) ** 2
    order = np.flatnonzero(inside)
    return pts[order[np.argsort(-vals[order], kind="stable")[:n]]]


def sample(image, xy):
    """Bilinear interpolation with a replicated border."""
    h, w = image.shape
    x = np.clip(xy[..., 0] - 0.5, 0.0, w - 1.00001)
    y = np.clip(xy[..., 1] - 0.5, 0.0, h - 1.00001)
    u = x.astype(np.int32)
    v = y.astype(np.int32)
    dx = x - u
    dy = y - v
    base = u + v * w
    a = image.take(base) * (1.0 - dx) + image.take(base + 1) * dx
    b = image.take(base + w) * (1.0 - dx) + image.take(base + w + 1) * dx
    return a + (b - a) * dy


def phase_hint(x, y):
    """A coarse translation seed for large changes; the local fit can reject it."""
    h, w = x.shape
    window = np.hanning(h)[:, None] * np.hanning(w)
    a = np.fft.rfft2((x - x.mean()) * window)
    b = np.fft.rfft2((y - y.mean()) * window)
    cross = b * a.conj()
    phase = np.fft.irfft2(cross / np.maximum(abs(cross), 1.0e-10), s=(h, w), axes=(0, 1))
    v, u = np.unravel_index(phase.argmax(), phase.shape)
    if phase[v, u] < 0.085:
        return None
    return np.array((u if u < w * 0.5 else u - w, v if v < h * 0.5 else v - h), float)


def refine(prev, curr, source, guess, detailed=False):
    """Pyramidal inverse-compositional Lucas-Kanade on zero-mean patches."""
    r = 5 if detailed else 4
    y, x = np.mgrid[-r - 1 : r + 2, -r - 1 : r + 2]
    full = np.stack((x, y), axis=-1)
    small = full[1:-1, 1:-1].reshape(-1, 2)
    result = guess.copy()
    errors = np.full(len(source), 1.0e6)
    for level in range(len(prev) - 1, -1, -1):
        factor = 1 << level
        src = source / factor
        h, w = prev[level].shape
        use = np.flatnonzero(
            (src[:, 0] > 1.5) & (src[:, 1] > 1.5) & (src[:, 0] < w - 1.5) & (src[:, 1] < h - 1.5)
        )
        if not len(use):
            continue
        approx = result[use] / factor
        reference = sample(prev[level], src[use, None, None, :] + full)
        gx = 0.5 * (reference[:, 1:-1, 2:] - reference[:, 1:-1, :-2]).reshape(len(use), -1)
        gy = 0.5 * (reference[:, 2:, 1:-1] - reference[:, :-2, 1:-1]).reshape(len(use), -1)
        gx -= gx.mean(axis=1, keepdims=True)
        gy -= gy.mean(axis=1, keepdims=True)
        template = reference[:, 1:-1, 1:-1].reshape(len(use), -1)
        template -= template.mean(axis=1, keepdims=True)

        def dot(a, b):
            return np.einsum("ij,ij->i", a, b)

        xx, yy, xy = dot(gx, gx), dot(gy, gy), dot(gx, gy)
        det = xx * yy - xy * xy
        valid = (det > 1.0e-8) & (xx + yy > 0.0003)
        inv = 1.0 / np.maximum(det, 1.0e-8)
        active = np.flatnonzero(valid)
        for _ in range(12 if detailed else 8):
            if not len(active):
                break
            warped = sample(curr[level], approx[active, None, :] + small)
            diff = template[active] - warped + warped.mean(axis=1, keepdims=True)
            bx, by = dot(gx[active], diff), dot(gy[active], diff)
            du = (yy[active] * bx - xy[active] * by) * inv[active]
            dv = (xx[active] * by - xy[active] * bx) * inv[active]
            delta = np.c_[du, dv]
            norm = du * du + dv * dv
            approx[active] += delta / np.maximum(1.0, np.sqrt(norm) * 0.45)[:, None]
            active = active[norm > (0.000025 if detailed else 0.0004)]
        if level == 0:
            final = sample(curr[0], approx[:, None, :] + small)
            final -= final.mean(axis=1, keepdims=True)
            err = 1.0 - dot(template, final) / np.maximum(
                1.0e-10, np.sqrt(dot(template, template) * dot(final, final))
            )
            inside = (
                (approx[:, 0] > 2) & (approx[:, 1] > 2) & (approx[:, 0] < w - 2) & (approx[:, 1] < h - 2)
            )
            errors[use] = np.where(valid & inside, err, 1.0e6)
        result[use] = approx * factor
    return result, errors


def normalized(data):
    center = data.mean(axis=0)
    scale = 1.0 / max(1.0e-8, np.sqrt(((data - center) ** 2).mean()))
    t = np.eye(3)
    t[0, 0] = t[1, 1] = scale
    t[:2, 2] = -center * scale
    return (data - center) * scale, t


def equations(a, b, model):
    x, y = a[:, 0], a[:, 1]
    o, z = np.ones_like(x), np.zeros_like(x)
    if model == SIMILARITY:
        mat = np.stack((np.c_[x, -y, o, z], np.c_[y, x, z, o]), axis=1)
    else:
        mat = np.stack((np.c_[x, y, o, z, z, z], np.c_[z, z, z, x, y, o]), axis=1)
        if model == PERSPECTIVE:
            mat = np.concatenate((mat, -b[:, :, None] * a[:, None, :]), axis=2)
    return mat, b


def matrix(coef, model):
    shape = coef.shape[:-1]
    out = np.zeros((*shape, 3, 3))
    out[..., 2, 2] = 1.0
    if model == SIMILARITY:
        out[..., 0, 0] = out[..., 1, 1] = coef[..., 0]
        out[..., 1, 0] = coef[..., 1]
        out[..., 0, 1] = -coef[..., 1]
        out[..., :2, 2] = coef[..., 2:4]
    else:
        out[..., :2, :] = coef[..., :6].reshape(*shape, 2, 3)
        if model == PERSPECTIVE:
            out[..., 2, :2] = coef[..., 6:]
    return out


def fit(a, b, model, weights=None):
    if model == SHIFT:
        h = np.eye(3)
        h[:2, 2] = np.median(b - a, axis=0)
        return h
    src, x = normalized(a)
    dst, y = normalized(b)
    A, B = equations(src, dst, model)
    if weights is not None:
        A = A * weights[:, None, None]
        B = B * weights[:, None]
    values = np.linalg.lstsq(A.reshape(-1, A.shape[-1]), B.ravel(), rcond=1.0e-8)[0]
    h = np.linalg.inv(y) @ matrix(values, model) @ x
    return h / h[2, 2] if abs(h[2, 2]) > 1.0e-9 else np.eye(3)


def robust(a, b, model, threshold=1.6, rounds=64):
    """Fit using vectorized random minimal samples, then downweight outliers."""
    count = len(a)
    if not count:
        return None, np.zeros(0, bool), SHIFT
    while model > SHIFT:
        k = MINIMUM[model]
        if count < k + 2:
            model -= 1
            continue
        src, x = normalized(a)
        dst, y = normalized(b)
        A, B = equations(src, dst, model)
        # A fixed generator gives identical results on replay.
        rng = np.random.default_rng(5971)
        choose = np.argpartition(rng.random((rounds, count)), k, axis=1)[:, :k]
        block = A[choose].reshape(rounds, 2 * k, 2 * k)
        rhs = B[choose].reshape(rounds, 2 * k, 1)
        good = abs(np.linalg.det(block)) > 1.0e-6
        if not good.any():
            model -= 1
            continue
        solution = np.linalg.solve(block[good], rhs[good])[..., 0]
        options = np.linalg.inv(y) @ matrix(solution, model) @ x
        residual = project(options, a) - b
        distance = np.einsum("ijk,ijk->ij", residual, residual) / threshold**2
        objective = (1.0 - distance.clip(0, 1)).sum(axis=1)
        mask = distance[objective.argmax()] < 1.0
        if mask.sum() < max(k + 1, count * 0.19):
            model -= 1
            continue
        for _ in range(3):
            h = fit(a[mask], b[mask], model)
            dist = np.linalg.norm(project(h, a) - b, axis=1)
            updated = dist < threshold
            if updated.sum() < k + 1 or np.array_equal(mask, updated):
                break
            mask = updated
        if model == PERSPECTIVE:
            # Degenerate, almost collinear or repeated textures favour simpler fits.
            v = np.linalg.svd(a[mask] - a[mask].mean(axis=0), compute_uv=False)
            if v[-1] < v[0] * 0.045:
                model -= 1
                continue
        return h, mask, model
    h = fit(a, b, SHIFT)
    mask = np.linalg.norm(project(h, a) - b, axis=1) < threshold
    if mask.any():
        h = fit(a[mask], b[mask], SHIFT)
    return h, mask, SHIFT


def rectangle(size):
    w, h = size
    return np.array(((0.0, h), (w, h), (0.0, 0.0), (w, 0.0)))


def plausible(h, shape):
    if h is None or not np.isfinite(h).all():
        return False
    src = rectangle(shape)
    dst = project(h, src)
    d = dst[[1, 2, 3, 3]] - dst[[0, 0, 2, 1]]
    length = np.linalg.norm(d, axis=1) / np.asarray(shape * 2)
    det = d[1, 0] * d[0, 1] - d[0, 0] * d[1, 1]
    return bool(
        det > 0 and length.min() > 0.5 and length.max() < 2.0 and abs(h[2, :2] * shape).max() < 0.46
    )


class Step:
    def __init__(self, h, model, a, b, idx, keep):
        self.h = h
        self.model = model
        self.a = a
        self.b = b
        self.ids = idx
        self.keep = keep

    @property
    def error(self):
        if not self.keep.any():
            return 0.0
        return float(
            np.mean(np.linalg.norm(self.b[self.keep] - project(self.h, self.a[self.keep]), axis=1))
        )


class Tracker:
    def __init__(self, first, model=PERSPECTIVE, region=None, detailed=False, parallax=False):
        self.model = model
        self.detailed = detailed
        self.prev = pyramid(first)
        self.size = first.shape[::-1]
        self.max_features = (220 if detailed else 105) * (2 if parallax else 1)
        self.parallax = parallax
        self.region = region
        self.local = region is not None
        self.ids = np.empty(0, dtype=np.int32)
        self.next_id = 0
        self.coords = np.empty((0, 2))
        self.last = np.eye(3)
        self.path = np.eye(3)
        self.replenish()

    def replenish(self):
        count = self.max_features - len(self.coords)
        if count < self.max_features * 0.25:
            return
        additional = features(self.prev[0], self.max_features, self.region, self.coords)[:count]
        self.coords = np.concatenate((self.coords, additional))
        self.ids = np.r_[self.ids, np.arange(self.next_id, self.next_id + len(additional), dtype=np.int32)]
        self.next_id += len(additional)

    def advance(self, image):
        if image.shape[::-1] != self.size:
            raise ValueError("跟踪期间视频尺寸发生变化")
        curr = pyramid(image)
        a = self.coords
        if not len(a):
            raise ValueError("当前区域缺少清晰的角点，请扩大范围或换一帧")
        if np.array_equal(curr[0], self.prev[0]):
            return Step(np.eye(3), self.model, a, a, self.ids, np.ones(len(a), bool))
        guess = project(self.last, a)
        if not self.local:
            level = max(0, len(curr) - 2)
            shift = phase_hint(self.prev[level], curr[level])
            if shift is not None:
                guess = a + shift * (1 << level)
        b, err = refine(self.prev, curr, a, guess, self.detailed)
        good = err < (0.24 if self.detailed else 0.29)
        if self.detailed and good.any():
            back, _ = refine(curr, self.prev, b[good], a[good], False)
            good[good] = np.linalg.norm(back - a[good], axis=1) < 1.25
        a, b, idx = a[good], b[good], self.ids[good]
        if len(a) < 2:
            raise ValueError("相邻帧缺少可靠的匹配点，请检查切镜或遮挡")
        target = self.model
        while target >= SHIFT:
            h, keep, used = robust(a, b, target, 1.35 if self.local else 1.8)
            if plausible(h, self.size):
                break
            target = used - 1
        else:
            raise ValueError("画面变化过大，无法可靠估计运动")
        if keep.sum() < max(2, len(a) * 0.14):
            raise ValueError("跟踪点分散，请缩小到同一个平面")
        result = Step(h, used, a, b, idx, keep)
        self.last = h
        self.path = h @ self.path
        self.path /= self.path[2, 2]
        self.prev = curr
        if self.local:
            self.region = project(h, self.region)
        use = np.ones(len(b), bool) if self.parallax else keep
        self.coords, self.ids = b[use], idx[use]
        self.replenish()
        return result
