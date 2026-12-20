# SPDX-License-Identifier: GPL-3.0-or-later
"""RGB and luma distributions in layer space.

The stored summaries are independent of the clipping controls. Scrubbing a
percentile or changing the sample mode never rereads the source pixels.
"""

from collections import OrderedDict

import numpy as np

from . import animation, fx_mix, materials, paintdata, references, tone_scope

BINS = 4096
LAST = BINS - 1
SCALE = np.arange(BINS, dtype=np.float64) / LAST
REC709 = np.array([0.2126, 0.7152, 0.0722], np.float32)
HISTORY = OrderedDict()
CLIPS = ("修剪黑色", "修剪白色")


def clear():
    HISTORY.clear()


def encode(v):
    return np.rint(v.clip(0, 1) * LAST).astype(np.int32)


def bin_count(x):
    return np.bincount(x, minlength=BINS)


def clip_index(hist, fraction, upper=False):
    """Ignore floor(N * p) samples at this end. Skip empty end bins even at p=0."""
    cumulative = np.cumsum(hist[::-1] if upper else hist)
    if not cumulative[-1]:
        return LAST if upper else 0
    cut = min(cumulative[-1] - 1, int(cumulative[-1] * min(0.499999, max(0, fraction)) + 1e-6))
    j = int(np.searchsorted(cumulative, cut, side="right"))
    return LAST - j if upper else j


def middle(hist):
    cumulative = np.cumsum(hist)
    n = cumulative[-1]
    if not n:
        return 0.0
    return np.searchsorted(cumulative, [(n + 1) // 2, n // 2 + 1]).mean() / LAST


def trimmed(hist, fraction):
    n = hist.sum()
    if not n:
        return 0.0
    f = int(min(0.49999, max(0, fraction)) * n + 1e-6)
    counts = np.diff(np.cumsum(hist).clip(f, n - f), prepend=f)
    return np.sum(counts * SCALE) / (n - 2 * f)


def spread(hist, data):
    # Avoid new steps in empty bins when EEVEE rounds source texels to half
    # precision. Preserve the exact ranks at populated bins.
    ids = np.flatnonzero(hist)
    return np.interp(SCALE, SCALE[ids], data[ids]) if ids.size > 1 else SCALE


def cumulative_map(hist):
    """Midrank CDF, stretched across occupied bins, including both endpoints."""
    if not np.any(hist):
        return SCALE
    rank = np.cumsum(hist) - 0.5 * hist
    lo, hi = rank[clip_index(hist, 0)], rank[clip_index(hist, 0, True)]
    if hi <= lo:
        return SCALE
    return spread(hist, (rank - lo) / (hi - lo))


class Distribution:
    def __init__(self, kind):
        self.kind = kind
        self.hist = np.zeros((5, BINS), np.int64)
        self.colors = np.zeros((3, BINS), np.float64) if kind == "COLOR_LINK" else None
        self.count = 0
        self.mean = np.zeros(3, np.float64)
        self.neutral = np.zeros(3, np.float64)
        self.mass = 0.0

    def accept(self, values):
        # Transparent pixels contribute to alpha statistics and to nothing else.
        alpha = values[:, 3]
        if self.colors is not None:
            self.hist[3] += bin_count(encode(alpha))
        rgb = values[:, :3]
        if alpha.min() <= 1.0e-5:
            rgb = rgb[alpha > 1.0e-5]
        if not len(rgb):
            return
        self.count += len(rgb)
        if self.kind in {"EQUALIZE", "AUTO_LEVELS", "COLOR_LINK"}:
            for j in range(3):
                self.hist[j] += bin_count(encode(rgb[:, j]))
        if self.kind != "AUTO_LEVELS":
            luma = rgb[:, 0] * REC709[0] + rgb[:, 1] * REC709[1] + rgb[:, 2] * REC709[2]
            indices = encode(luma)
            self.hist[4] += bin_count(indices)
            if self.colors is not None:
                for j in range(3):
                    self.colors[j] += np.bincount(indices, weights=rgb[:, j], minlength=BINS)
            if self.kind == "AUTO_COLOR":
                # Favour colours close to gray and away from clipped highlights
                # and shadows. Highly saturated subjects have very little weight.
                error = sum((rgb[:, j] - luma) ** 2 for j in range(3))
                weight = (luma * (1 - luma)).clip(0, 0.25) ** 2 / (1 + error * 160) ** 2
                self.mass += weight.sum(dtype=np.float64)
                for j in range(3):
                    self.neutral[j] += (rgb[:, j] * weight).sum(dtype=np.float64)
        if self.kind.startswith("AUTO"):
            for j in range(3):
                self.mean[j] += rgb[:, j].sum(dtype=np.float64)

    def automatic(self, black, white):
        channels = (0, 1, 2) if self.kind == "AUTO_LEVELS" else (4,) * 3

        def stop(p, upper):
            return np.array([clip_index(self.hist[i], p * 0.01, upper) for i in channels]) / LAST

        lo, hi = stop(black, False), stop(white, True)
        gamma = np.ones(3)
        if self.kind == "AUTO_COLOR" and self.mass > self.count * 1e-6 and hi[0] > lo[0]:
            rgb = (self.neutral / self.mass - lo) / (hi - lo)
            if np.all((rgb > 0.002) & (rgb < 0.998)):
                gamma = (np.log(rgb @ REC709) / np.log(rgb)).clip(0.25, 4)
        return np.stack((lo, hi, gamma))

    def link(self, trim):
        out = np.ones((1, 7, 4), np.float32)
        for j, h in enumerate(self.hist[:4]):
            out[0, 0, j] = trimmed(h, trim * 0.01)
            out[0, 1, j] = middle(h)
            for upper, k in ((True, 4), (False, 5)):
                out[0, k, j] = clip_index(h, trim * 0.01, upper) / LAST if np.any(h) else 0
        for upper, k in ((True, 2), (False, 3)):
            i = clip_index(self.hist[4], trim * 0.01, upper)
            out[0, k, :3] = self.colors[:, i] / max(1, self.hist[4, i])
        return out

    def equalize(self):
        out = np.ones((2, BINS, 4), np.float32)
        for i in range(3):
            out[0, :, i] = cumulative_map(self.hist[i])
        gray = self.hist[4]
        out[1, :, 0] = cumulative_map(gray)
        # Spread the brightness bins evenly using the unweighted histogram.
        end = gray[clip_index(gray, 0, True)]
        out[1, :, 1] = spread(gray, (np.cumsum(gray) - gray) / max(1, self.count - end))
        return out


def reader(tree, frame):
    bag = animation.bag(tree)
    curves = {(f.data_path, f.array_index): f for f in bag.fcurves if not f.mute} if bag else {}

    def current(s, i=0):
        curve = curves.get((s.path_from_id("default_value"), i)) if curves else None
        if curve is not None:
            value = curve.evaluate(frame)
            return round(value) if s.type in {"BOOLEAN", "INT"} else value
        return s.default_value[i] if s.type in {"VECTOR", "RGBA"} else s.default_value

    return current


def signature(stages, read):
    result = []
    for n in stages:
        if materials.edited(n):
            return None
        if not (
            n.node_tree.get("bae_curves")
            or n.node_tree.get("bae_levels")
            or n.get("kind")
            in {
                "BRIGHT_TONE",
                "CHANNEL_INVERT",
                "EXPOSURE",
                "FILL",
                "TINT",
                "TRITONE",
                "ALPHA_INVERT",
                "INVERT",
                "GAMMA",
                "BRIGHT",
                "MONO",
            }
        ):
            return None
        result.append(
            (
                n["kind"],
                tone_scope.settings(n, read),
                tone_scope.curve_signature(n.node_tree),
            )
        )
    return tuple(result)


def source_info(scene, row, fx):
    from . import compositions, film, flat_pixels, matte_pixels

    src = row
    mode = 3
    if fx["kind"] == "COLOR_LINK" and references.uid(fx, 0) != references.LOCAL:
        src = scene.bae.layers.get(references.uid(fx, 0))
        mode = references.mode(fx, 0)
    if not src or not src.obj or src.stage:
        return
    tree = materials.tree_for(src.obj)
    if not tree or tree.nodes.get("BA.ArtSource"):
        return
    frame = scene.frame_current_final
    read = reader(tree, frame)
    mask = matte_pixels.capture(src.obj, read) if mode >= 2 else ()
    stages = tuple(tone_scope.prior_fx(src, fx)) if mode == 3 else ()
    previous = signature(stages, read)
    if previous is None:
        return
    weights = tuple(
        matte_pixels.capture(src.obj, read, only=refs) if (refs := fx_mix.refs(n)) else () for n in stages
    )
    tex = tree.nodes.get("BA.Image")
    image = tex.image if tex else None
    index = -1
    flat = None
    if media := flat_pixels.identity(src):
        flat = src.source
        index = compositions.sample(scene, src, frame)
        image = None
    elif image and min(image.size) > 0:
        if src.obj.get("bae_exr_sequence"):
            from . import exr

            index = exr.frame_path(scene, src, frame)
        elif src.kind == "MOVIE":
            index = film.frame_at(scene, src, frame)
        media = (
            image.session_uid,
            tuple(image.size),
            image.filepath,
            image.alpha_mode,
            image.colorspace_settings.name,
        )
    elif src.kind == "SOLID":
        color = animation.Channel(src.obj, "color", "", (0, 1, 2), indexed=True)
        flat = tuple(paintdata.values(color, frame)[:3]) + (1.0,)
        media = flat
    else:
        return
    key = (fx["kind"], media, mask, previous, weights)
    return key, index, (image, flat, mask, tuple(zip(stages, weights)), read)


def measure(kind, index, image, flat, mask, stages, read):
    from . import grain_samples, matte_pixels

    if flat and not isinstance(flat, tuple):
        from . import flat_pixels

        w, h = flat_pixels.dimensions(flat, 768)
        picture = flat_pixels.picture(flat, index, (w, h))
        linear = True
    elif flat:
        w, h = (512, 512) if mask else (1, 1)
        picture = np.broadcast_to(np.array(flat, np.float32), (h, w, 4))
        linear = True
    else:
        picture, linear = grain_samples.read(image, index)
        if picture is None or not picture.size:
            return
        h, w = picture.shape[:2]
    stats = Distribution(kind)
    stride = max(1, 262144 // w)
    for start in range(0, h, stride):
        end = min(start + stride, h)
        pixels = picture[start:end].reshape(-1, 4).astype(np.float32)
        if picture.dtype == np.uint8:
            pixels *= 1 / 255
        if not linear:
            srgb = pixels[:, :3]
            srgb[:] = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
        if image and image.is_float and image.alpha_mode == "PREMUL":
            pixels[:, :3] /= np.where(pixels[:, 3:4] > 1.0e-6, pixels[:, 3:4], 1)
        if mask:
            pixels[:, 3] *= matte_pixels.alpha(mask, w, h, start, end).ravel()
        for n, local in stages:
            weight = matte_pixels.effect_weight(n, local, w, h, start, end)
            if not tone_scope.process(pixels, n, read, weight):
                return
        if not np.isfinite(pixels).all():
            pixels = np.nan_to_num(pixels, nan=0, posinf=1, neginf=0)
        stats.accept(pixels)
    return stats


def collect(key, index, source):
    item = (key, index)
    if item not in HISTORY:
        if len(HISTORY) >= 48:
            HISTORY.popitem(last=False)
        HISTORY[item] = measure(key[0], index, *source)
    HISTORY.move_to_end(item)
    return HISTORY[item]


def frames(scene, row, index, fx):
    if row.kind not in {"MOVIE", "FLAT"} or not fx.inputs.get("瞬时平滑"):
        return [index]
    from . import temporal
    from .timing import rate

    ch = animation.Channel(fx.inputs["瞬时平滑"], "default_value", "瞬时平滑")
    temporal.control(fx, ch)
    if row.kind == "FLAT":
        fps = rate(row.source)
        start, last = row.source.frame_start, row.source.frame_end
    else:
        fps = row.media_fps
        start, last = 0, max(0, round(row.media_length * fps / rate(scene)) - 1)
    radius = round(paintdata.values(ch, scene.frame_current_final)[0] * fps)
    if radius <= 0:
        return [index]
    # Evaluate contiguous source frames for short windows and spread the same
    # number of reads across long windows. Always include the current frame.
    lo, hi = max(-radius, int(np.ceil(start - index))), min(radius, int(np.floor(last - index)))
    if lo > hi or lo == hi == 0:
        return [index]
    offsets = {round(i) for i in np.linspace(lo, hi, min(hi - lo + 1, 17))}
    if len(offsets) == 17 and 0 not in offsets:
        offsets.remove(min(offsets, key=abs))
    return sorted({index, *(index + i for i in offsets)})


def around(all_frames, index, detect):
    center = all_frames[index]
    yield center
    timeline = sorted(all_frames)
    pos = timeline.index(index)
    for side in (timeline[:pos][::-1], timeline[pos + 1 :]):
        prev = center
        for i in side:
            current = all_frames[i]
            if not current or not current.count:
                break
            if detect and np.linalg.norm(prev.mean / prev.count - current.mean / current.count) > 0.36:
                break
            yield current
            prev = current


def compute(scene, row, fx):
    source = source_info(scene, row, fx)
    if source is None:
        return
    key, index, args = source
    read = reader(fx.id_data, scene.frame_current_final)
    kind = key[0]
    if kind == "EQUALIZE":
        stats = collect(key, index, args)
        return stats.equalize() if stats else None
    if kind == "COLOR_LINK":
        stats = collect(key, index, args)
        return stats.link(read(fx.inputs["剪切"])) if stats else None
    data = {i: collect(key, i, args) for i in frames(scene, row, index, fx)}
    if not data[index] or not data[index].count:
        return
    values = [read(fx.inputs[k]) for k in CLIPS]
    detect = fx.inputs.get("场景检测")
    out = np.ones((1, 4, 4), np.float32)
    out[0, :3, :3] = np.mean(
        [d.automatic(*values) for d in around(data, index, detect and read(detect))], axis=0
    )
    return out


def update(scene, row, fx):
    t = fx.node_tree
    im = paintdata.bank(t)
    if not im:
        return
    try:
        data = compute(scene, row, fx)
    except (ValueError, RuntimeError, OSError, KeyError, IndexError):
        # Animated generators, editable node graphs and offline sources can
        # still be evaluated by the material's spatial sampling branch.
        data = None
    if data is None:
        marker = "spatial"
        data = np.zeros((1, 1, 4), np.float32)
    else:
        from zlib import crc32

        marker = str(crc32(data))
    if marker != t.get("bae_data_key"):
        paintdata.store(im, data, pack=row.kind not in {"MOVIE", "FLAT"})
        t["bae_data_key"] = marker


def texture(g):
    g.t["bae_local_data"] = "COLOR_STATS"
    return paintdata.texture("统计 · " + g.t.name, 1, 1)


def table(g, count):
    image = texture(g)
    return [paintdata.read(g, image, g.combine((i + 0.5) / count, 0.5, 0), "Closest") for i in range(count)]


def equalized(g):
    image = texture(g)

    def lookup(value, y):
        x = g.mul(g.add(g.mul(g.clip(value), LAST), 0.5), 1 / BINS)
        return paintdata.read(g, image, g.combine(x, y, 0), "Closest")

    rgb = g.combine(*(g.parts(lookup(v, 0.25))[i] for i, v in enumerate(g.parts(g.color))))
    brightness, style, ok = g.parts(lookup(g.gray, 0.75))
    return rgb, brightness, style, ok
