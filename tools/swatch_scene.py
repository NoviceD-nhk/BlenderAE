# SPDX-License-Identifier: GPL-3.0-or-later
"""Original sample artwork. Linear premultiplied RGBA, bottom row first."""

import numpy as np


def rgb(code):
    return np.array(tuple(bytes.fromhex(code)), np.float32) / 255


def lake(w=960, h=540, variant="image"):
    y, x = np.mgrid[:h, :w].astype(np.float32)
    x, y = (x + 0.5) / w, (y + 0.5) / h

    def ramp(v, *keys):
        return np.stack(
            [np.interp(v, [k for k, _ in keys], ch) for ch in zip(*(rgb(c) for _, c in keys))],
            axis=2,
        ).astype(np.float32)

    def circle(cx, cy, r):
        return np.hypot((x - cx) * w / h, y - cy) <= r

    def path(points):
        from mathutils import Vector
        from mathutils.geometry import tessellate_polygon

        vecs = [Vector((a, b, 0)) for a, b in points]
        mask = np.zeros_like(x, bool)
        for i, j, k in tessellate_polygon([vecs]):
            a, b, c = vecs[i], vecs[j], vecs[k]

            def orient(p, q):
                return (x - p[0]) * (q[1] - p[1]) > (y - p[1]) * (q[0] - p[0])

            u, v, t = orient(a, b), orient(b, c), orient(c, a)
            mask |= (u == v) & (v == t)
        return mask

    def ridge(nodes):
        return y < np.interp(x, *zip(*nodes))

    # Sky, late sunlight, and reflected sky in the water.
    col = ramp(
        y,
        (0, "043f67"),
        (0.39, "23cddd"),
        (0.391, "ffc47c"),
        (0.57, "ff9467"),
        (0.79, "f05458"),
        (1, "73295e"),
    )
    sun = circle(0.641, 0.657, 0.202)
    col[sun] = ramp(y[sun, None], (0.48, "ffbc36"), (0.65, "ffeb6e"), (0.8, "fffdd3"))[:, 0]
    for a, b, c, dy in [
        (0.04, 0.3, 0.82, 0.009),
        (0.2, 0.4, 0.79, 0.004),
        (0.49, 0.64, 0.586, 0.006),
        (0.6, 0.81, 0.615, 0.004),
        (0.7, 0.93, 0.77, 0.009),
        (0.86, 1, 0.79, 0.009),
    ]:
        col[(x > a) & (x < b) & (abs(y - c) < dy)] = rgb("ffb97c")
    col[
        ridge(
            [
                (0, 0.50),
                (0.22, 0.69),
                (0.245, 0.67),
                (0.39, 0.79),
                (0.51, 0.568),
                (0.55, 0.59),
                (0.63, 0.51),
                (0.83, 0.6),
                (0.94, 0.71),
                (1, 0.66),
            ]
        )
        & (y > 0.39)
    ] = rgb("bb5064")
    col[
        path(
            [
                (0.28, 0.694),
                (0.39, 0.79),
                (0.476, 0.63),
                (0.413, 0.699),
                (0.405, 0.685),
                (0.379, 0.727),
                (0.354, 0.722),
                (0.364, 0.746),
            ]
        )
    ] = rgb("ffd6b2")
    col[
        ridge(
            [
                (0, 0.74),
                (0.14, 0.60),
                (0.245, 0.634),
                (0.28, 0.58),
                (0.34, 0.59),
                (0.46, 0.486),
                (0.49, 0.5),
                (0.61, 0.397),
                (0.72, 0.466),
                (0.76, 0.46),
                (0.88, 0.635),
                (0.9, 0.62),
                (1, 0.72),
            ]
        )
        & (y > 0.39)
    ] = rgb("5d3d70")
    col[
        ridge(
            [
                (0, 0.53),
                (0.08, 0.57),
                (0.21, 0.5),
                (0.27, 0.48),
                (0.34, 0.43),
                (0.48, 0.38),
                (0.75, 0.39),
                (0.79, 0.445),
                (0.88, 0.49),
                (0.93, 0.54),
                (1, 0.49),
            ]
        )
        & (y > 0.367)
    ] = rgb("162f58")
    rng = np.random.default_rng(84171)
    for i in range(78):
        t = rng.uniform(0.005, 0.364)
        a = rng.uniform(0, 1)
        b = rng.uniform(0.006, 0.115)
        row = int(t * h)
        col[row : row + max(1, int(h * rng.uniform(0.002, 0.008))), int(w * a) : int(w * (a + b))] = rgb(
            "69e0d5" if i % 4 else "066c8a"
        )
    for i in range(17):
        cy = 0.375 - i * 0.022
        width = rng.uniform(0.024, 0.103) * (0.62 + cy)
        center = 0.641 + rng.uniform(-0.022, 0.022)
        col[(abs(y - cy) < 0.006) & (abs(x - center) < width)] = rgb("ffd782" if i < 11 else "ff9a59")

    # Catboat with two sails and dark hull.
    hull = path([(0.188, 0.199), (0.433, 0.199), (0.413, 0.147), (0.251, 0.147)])
    mast = (abs(x - 0.316) < 0.002) & (y > 0.199) & (y < 0.566)
    left = path([(0.197, 0.23), (0.31, 0.56), (0.31, 0.23)])
    right = path([(0.327, 0.23), (0.327, 0.51), (0.408, 0.23)])
    col[hull | mast] = rgb("091c37")
    col[hull & (y > 0.18)] = rgb("ff5931")
    col[left] = rgb("fffaeb")
    col[right] = rgb("ffbf50")
    col[right & (y > 0.285) & (y < 0.318)] = rgb("ff612f")
    for a, b, d in [
        (0.728, 0.848, 0.022),
        (0.762, 0.811, 0.016),
        (0.804, 0.844, 0.012),
        (0.568, 0.717, 0.02),
        (0.597, 0.751, 0.012),
    ]:
        v = abs(x - a) / d
        col[(v < 1) & (y > b + d * 0.60 * v) & (y < b + d * (0.48 + 0.18 * v))] = rgb("121c39")
    if variant == "ids":
        ids = np.where(y < 0.355, 2, 3)
        ids[sun] = 4
        ids[left | right | mast | hull] = 1
        return ids
    alpha = np.ones_like(y)
    if variant in {"alpha", "key", "blue"}:
        # Cut-out with round silhouette and asymmetric diagonal slot.
        inside = circle(0.48, 0.51, 0.407) & ~((x > 0.489) & (y < 0.46) & ((y + 0.34 * x) > 0.533))
        if variant == "alpha":
            alpha = inside.astype(np.float32)
        else:
            col[~inside] = rgb("02dd16" if variant == "key" else "040cff")
    col = np.where(col <= 0.04045, col / 12.92, ((col + 0.055) / 1.055) ** 2.4)
    if variant == "grain":
        rng = np.random.default_rng(439)
        grain = rng.normal(0, 0.08, (h // 2, w // 2, 3)).repeat(2, 0).repeat(2, 1)
        col = np.clip(col + grain, 0, 1).astype(np.float32)
    if variant == "fringe":
        alpha = np.clip((0.44 - np.hypot((x - 0.5) * w / h, y - 0.5)) / 0.17, 0, 1)
        col = col * alpha[..., None] + (1 - alpha[..., None]) * np.array([0.045, 0.18, 0.88], np.float32)
    return np.concatenate((col * alpha[..., None], alpha[..., None]), axis=2)


def channel_example(folder):
    """Synthetic multilayer source for matte, identifier and depth controls."""
    import OpenImageIO as oi

    path = folder / "sample_layers.exr"
    if path.exists():
        return str(path)
    w, h = 480, 270
    ids = lake(w, h, "ids")[::-1]
    pixels = lake(w, h)[::-1]
    channels = [
        "R",
        "G",
        "B",
        "A",
        "Z",
        "ViewLayer.IndexOB.X",
        "ViewLayer.IndexMA.X",
        "ViewLayer.Normal.X",
        "ViewLayer.Normal.Y",
        "ViewLayer.Normal.Z",
        *["ViewLayer.CryptoObject00." + k for k in "rgba"],
    ]
    spec = oi.ImageSpec(w, h, len(channels), oi.FLOAT)
    spec.channelnames = channels
    spec.attribute("cryptomatte/ae105af/name", "ViewLayer.CryptoObject")
    spec.attribute(
        "cryptomatte/ae105af/manifest",
        '{"Boat":"3f800000","Sea":"40000000","Sky":"40400000","Sun":"40800000"}',
    )
    spec.alpha_channel = 3
    spec.z_channel = 4
    out = oi.ImageOutput.create(str(path))
    assert out.open(str(path), spec)
    image = np.zeros((h, w, len(channels)), np.float32)
    image[..., :4] = pixels
    image[..., 4] = np.choose(ids, [0, 1, 6, 15, 20])
    image[..., 5] = ids
    image[..., 6] = np.where(ids < 3, 4, 9)
    image[..., 7:10] = np.eye(3, dtype=np.float32)[ids % 3]
    image[..., 10] = ids
    image[..., 11] = 1
    assert out.write_image(image)
    out.close()
    return str(path)
