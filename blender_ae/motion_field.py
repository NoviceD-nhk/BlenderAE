# SPDX-License-Identifier: GPL-3.0-or-later
"""Two-sided motion at a requested subframe, in bottom-up image coordinates.

Match in the output coordinate system. At position x, velocity v maps to
x - t*v in A and x + (1-t)*v in B. That also works at t=0 or 1 when we
need velocities on a real frame for shutter integration. No model weights,
extra Python packages, render calls or intermediate media are needed.
"""

import numpy as np

from .feature_track import box_sum, pyramid


def means(a, r):
    return (box_sum(a, r) * (1.0 / (2 * r + 1) ** 2)).astype(np.float32)


def sample(a, x, y):
    """Bilinear sampling, centres at integer pixel locations."""
    h, w = a.shape
    x = x.clip(0, w - 1)
    y = y.clip(0, h - 1)
    u = x.astype(np.int32)
    v = y.astype(np.int32)
    fx = x - u.astype(np.float32)
    fy = y - v.astype(np.float32)
    base = v * w + u
    right = base + (u < w - 1)
    top = (v < h - 1) * np.int32(w)
    c0 = a.take(base)
    c1 = a.take(base + top)
    return (c0 + (a.take(right) - c0) * fx) * (1 - fy) + (c1 + (a.take(right + top) - c1) * fx) * fy


def shift(a, x, y):
    """Specialise the common case of a single translation over all pixels."""
    h, w = a.shape
    i, j = int(np.floor(x)), int(np.floor(y))
    u = np.arange(w) + i
    v = np.arange(h) + j
    b = a.take(u, axis=1, mode="clip")
    if x != i:
        b += (a.take(u + 1, axis=1, mode="clip") - b) * np.float32(x - i)
    c = b.take(v, axis=0, mode="clip")
    if y != j:
        c += (b.take(v + 1, axis=0, mode="clip") - c) * np.float32(y - j)
    return c


def seeds(a, b):
    # Keep several peaks. A single translation would drag the entire frame
    # with the strongest moving subject, including static backgrounds.
    h, w = a.shape
    taper = (np.hanning(h)[:, None] * np.hanning(w)).astype(np.float32)
    taper = 0.15 + 0.85 * np.sqrt(taper)
    f = np.fft.rfft2((a - a.mean()) * taper)
    g = np.fft.rfft2((b - b.mean()) * taper)
    cross = g * f.conj()
    phase = np.fft.irfft2(cross / np.maximum(abs(cross), 1.0e-9), s=(h, w), axes=(0, 1))
    results = []
    for _ in range(8):
        j, i = np.unravel_index(phase.argmax(), phase.shape)
        if phase[j, i] < max(0.023, 5.0 / np.sqrt(h * w)):
            break
        x, y = int(i if i <= w / 2 else i - w), int(j if j <= h / 2 else j - h)
        results.append((x, y))
        phase[np.ix_((np.arange(-1, 2) + j) % h, (np.arange(-1, 2) + i) % w)] = 0
    return results


def winner(a, b, candidates, t, r):
    h, w = a.shape
    u = np.zeros_like(a)
    v = np.zeros_like(b)
    # The bias breaks ties in flat areas, where the source has no texture
    # to support any particular vector.
    costs = means(abs(a - b), r)
    for x, y in candidates:
        if x == y == 0:
            continue
        left = shift(a, -t * x, -t * y)
        right = shift(b, (1 - t) * x, (1 - t) * y)
        error = means(abs(left - right), r)
        take = error + 0.001 < costs
        u[take] = x
        v[take] = y
        costs[take] = error[take]
    return u, v, costs


def fit(a, b, t, x, y, u, v, r):
    """One robust Lucas-Kanade update at the current pyramid scale."""
    aa = sample(a, x - t * u, y - t * v)
    bb = sample(b, x + (1 - t) * u, y + (1 - t) * v)
    # At a newly uncovered edge, an isolated high residual should not pull
    # a whole block across the motion boundary.
    gy, gx = np.gradient(aa * t + bb * (1 - t))
    dz = aa - bb
    confidence = 1 / (1 + 64 * dz * dz)
    wx, wy = gx * confidence, gy * confidence
    xx, yy, xy = means(wx * gx, r) + 0.00008, means(wy * gy, r) + 0.00008, means(wx * gy, r)
    xt, yt = means(wx * dz, r), means(wy * dz, r)
    det = xx * yy - xy * xy
    u += np.clip((yy * xt - xy * yt) / det, -1.5, 1.5)
    v += np.clip((xx * yt - xy * xt) / det, -1.5, 1.5)
    return abs(dz)


def match(a, b, t=0.5, block=9, threshold=0, smooth=0.25, iterations=1):
    """Return two displacement planes in pixels and the mean warped residual."""
    h, w = a.shape
    empty = np.zeros_like(a)
    if min(h, w) < 6 or np.allclose(a, b, atol=1e-5) or min(a.std(), b.std()) < 1.0e-4:
        return empty, empty, float(abs(a - b).mean())
    candidates = seeds(a, b)
    if candidates:
        dx, dy = candidates[0]
        # A true pan can be solved exactly without any additional search.
        sl = np.s_[max(0, -dy) : h - max(0, dy), max(0, -dx) : w - max(0, dx)]
        diff = abs(a[sl] - np.roll(b, (-dy, -dx), axis=(0, 1))[sl])
        if diff.mean() < 0.0008:
            return np.full_like(a, dx), np.full_like(b, dy), float(diff.mean())
    r = max(1, min(15, int(block) // 2))
    u, v, costs = winner(a, b, candidates, t, r)
    if costs.mean() > 0.001:
        # Seek new motion first on small images. Use the initial phase
        # matches wherever they explain a block better than the local fit.
        first = pyramid(a, 5)
        second = pyramid(b, 5)
        du = dv = None
        for level in reversed(range(len(first))):
            scale = 1 << level
            aa, bb = first[level], second[level]
            hh, ww = aa.shape
            y, x = np.indices(aa.shape, dtype=np.float32)
            if du is None:
                du = np.zeros_like(aa)
                dv = np.zeros_like(bb)
            else:
                du = sample(du, x * 0.5 - 0.25, y * 0.5 - 0.25) * 2
                dv = sample(dv, x * 0.5 - 0.25, y * 0.5 - 0.25) * 2
            region = np.s_[: hh * scale : scale, : ww * scale : scale]
            coarse_u, coarse_v = u[region] / scale, v[region] / scale
            if candidates:
                e1 = abs(
                    sample(aa, x - t * du, y - t * dv) - sample(bb, x + (1 - t) * du, y + (1 - t) * dv)
                )
                take = means(e1, r) >= costs[region] * 0.8
                du[take] = coarse_u[take]
                dv[take] = coarse_v[take]
            for i in range(2 if level == 0 else 4):
                diff = fit(aa, bb, t, x, y, du, dv, min(r, 4))
                if diff.mean() < 0.001:
                    break
            if level and smooth:
                du += (means(du, 1) - du) * smooth
                dv += (means(dv, 1) - dv) * smooth
        error = abs(sample(a, x - t * du, y - t * dv) - sample(b, x + (1 - t) * du, y + (1 - t) * dv))
        residual = means(error, r)
        take = residual + 0.001 < costs
        u[take] = du[take]
        v[take] = dv[take]
        costs[take] = residual[take]
    if smooth:
        for _ in range(iterations):
            for d in (u, v):
                value = means(d, 1)
                weight = smooth / (1 + (value - d) ** 2)
                d += (value - d) * weight
    if threshold:
        weight = 1.0 / (1 + threshold * costs * 24)
        u *= weight
        v *= weight
    return u, v, float(costs.mean())
