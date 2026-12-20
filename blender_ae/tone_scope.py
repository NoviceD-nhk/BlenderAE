# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, read-only input scopes for the Effects panel.

Read a regular subset of the source texels, never a display transform, screen
grab or rendered output file. Expose the scope boundary when an earlier
effect cannot be evaluated by the pointwise preview.
"""

from collections import OrderedDict
from time import monotonic

import bpy
import numpy as np

from . import materials, tonality

cache = OrderedDict()
preview = OrderedDict()


def clear():
    from . import color_stats

    color_stats.clear()
    cache.clear()
    preview.clear()


def store(items, key, value):
    if len(items) >= 6:
        items.popitem(last=False)
    items[key] = value
    return value


def gpu_samples(image):
    import gpu

    from . import live_mix

    tex = gpu.texture.from_image(image)
    width, height = min(512, tex.width), min(256, tex.height)
    handle, batch = live_mix.shader(
        "HISTOGRAM",
        """
        void main(){
            ivec2 sizeBAE=textureSize(sourceBAE,0);
            imageBAE=texelFetch(sourceBAE,min(ivec2(uvBAE*vec2(sizeBAE)),sizeBAE-1),0);
        }
    """,
        textures=(("FLOAT_2D", "sourceBAE"),),
    )
    small = gpu.types.GPUTexture((width, height), format="RGBA32F")
    fb = gpu.types.GPUFrameBuffer(color_slots=small)
    viewport = gpu.state.viewport_get()
    blend, depth = gpu.state.blend_get(), gpu.state.depth_test_get()
    try:
        with fb.bind():
            gpu.state.viewport_set(0, 0, width, height)
            gpu.state.blend_set("NONE")
            gpu.state.depth_test_set("NONE")
            handle.bind()
            handle.uniform_sampler("sourceBAE", tex)
            batch.draw(handle)
            rgba = fb.read_color(0, 0, width, height, 4, 0, "FLOAT")
            return np.asarray(rgba, dtype=np.float32).reshape(height, width, 4).copy()
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)
        gpu.state.viewport_set(*viewport)


def source(row):
    from . import film, projected

    scene = row.id_data
    if row.kind == "ADJUST":
        from . import live_adjust

        stage = live_adjust.sources(scene).get(row.name)
        if stage:
            for obj in stage.objects:
                if obj.type == "MESH" and obj.get(live_adjust.TAG):
                    return obj.active_material.node_tree.nodes["BA.Image"].image, -1, True
        return None, -1, True
    if row.stage:
        return projected.image(row.obj), -1, True
    tree = materials.surface_tree(row.obj)
    node = tree.nodes.get("BA.Image") if tree else None
    image = node.image if node else None
    frame = film.frame_at(scene, row, scene.frame_current_final) if image and row.kind == "MOVIE" else -1
    return image, frame, False


def read_pixels(image, frame=-1, live=False):
    if not bpy.app.background and frame < 0:
        grid = gpu_samples(image)
        values = grid.reshape(-1, 4)
    else:
        from . import fill, film

        raw = film.pixels(image, frame) if frame >= 0 else fill.source_data(image)

        def indices(n, limit):
            return ((np.arange(min(n, limit)) + 0.5) * (n / min(n, limit))).astype(np.intp)

        grid = raw[indices(raw.shape[0], 256)[:, None], indices(raw.shape[1], 512)].astype(np.float32)
        values = grid.reshape(-1, 4)
        if raw.dtype == np.uint8:
            values *= 1 / 255
        if not image.is_float and image.colorspace_settings.name in {"sRGB", "sRGB - Texture"}:
            rgb = values[:, :3].clip(0, 1)
            values[:, :3] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    if live or image.is_float and image.alpha_mode == "PREMUL":
        values[:, :3] /= np.where(values[:, 3:4] > 0.000001, values[:, 3:4], 1)
    return grid


def pixels(row):
    if row.kind == "FLAT":
        from . import compositions, flat_pixels

        if art := flat_pixels.identity(row):
            at = compositions.sample(row.id_data, row, row.id_data.frame_current_final)
            dims = flat_pixels.dimensions(row.source, 512, 256)
            key = art, at, dims
            if key not in cache:
                store(cache, key, flat_pixels.picture(row.source, at, dims))
            return key, cache[key]
    im, frame, live = source(row)
    if not im or min(im.size) < 1:
        if not live and row.kind in {"SOLID", "SHAPE", "TEXT", "MESH", "PSD"}:
            key = tuple(row.obj.color[:3]) + (1.0,)
            return key, np.array([[key]], dtype=np.float32)
        return (), None
    key = (
        im.session_uid,
        frame,
        tuple(im.size),
        im.alpha_mode,
        im.colorspace_settings.name,
        im.get("bae_exr_path", ""),
        int(monotonic() * 4) if live or im.is_dirty else None,
    )
    if key in cache:
        return key, cache[key]
    values = read_pixels(im, frame, live)
    return key, store(cache, key, values)


def distribution(values):
    if values is None or not len(values):
        return None
    values = values[np.isfinite(values).all(axis=1)]
    indices = np.rint(values.clip(0, 1) * 255).astype(np.int32)
    opaque = values[:, 3] > 0.00001
    return np.stack(
        [np.bincount(indices[opaque, i] if i != 3 else indices[:, 3], minlength=256) for i in range(4)]
    )


def prior_fx(row, fx):
    for node in materials.effects(row.obj):
        if node == fx:
            return
        if not node.mute:
            yield node


def apply(pixels, n, read=None):
    def get(key):
        s = n.inputs[key]
        return read(s) if read else s.default_value

    def color(key):
        s = n.inputs[key]
        return np.array([read(s, i) for i in range(3)] if read else s.default_value[:3], np.float32)

    kind = n.get("kind")
    rgb = pixels[:, :3]
    if n.node_tree.get("bae_levels"):

        def adjust(data, prefix):
            black, white, gamma, lo, hi = (get(prefix + name) for name in tonality.STOPS)
            width = white - black
            u = (data - black) / (width if abs(width) >= 0.000001 else 0.000001)
            if get(tonality.CLIP[0]) == 1:
                u = u.clip(min=0)
            if get(tonality.CLIP[1]) == 1:
                u = u.clip(max=1)
            return lo + (hi - lo) * np.sign(u) * np.abs(u) ** (1 / max(0.1, gamma))

        rgb[:] = adjust(rgb, "")
        for i, prefix in enumerate(tonality.PREFIX[1:]):
            pixels[:, i] = adjust(pixels[:, i], prefix)
        pixels[:, 3] = pixels[:, 3].clip(0, 1)
    elif n.node_tree.get("bae_curves"):
        old = pixels.copy()
        for i in range(5):
            m, c = tonality.curve(n.node_tree, i)
            axis = np.linspace(0, 1, 256)
            mapped = np.array([m.evaluate(c, v) for v in axis])
            view = rgb if not i else pixels[:, i - 1]
            view[:] = np.interp(view, axis, mapped)
        pixels[:] = old + get("强度") * (pixels - old)
    elif kind == "EXPOSURE":

        def transfer(v, decode):
            a = np.abs(v)
            if decode:
                raw = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
            else:
                raw = np.where(a <= 0.0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - 0.055)
            return np.copysign(raw, v)

        encoded = get("不使用线性光转换")
        for i, channel in enumerate(("红色", "绿色", "蓝色")):
            prefix = channel if get("通道") == 2 else ""
            v = rgb[:, i]
            data = transfer(v, False) if encoded else v
            raw = data * 2 ** get(prefix + "曝光度") + get(prefix + "偏移")
            with np.errstate(over="ignore"):
                mapped = np.sign(raw) * abs(raw) ** (1 / max(0.01, get(prefix + "灰度系数")))
                v[:] = transfer(mapped, True) if encoded else mapped
    elif kind == "BRIGHT_TONE":
        v = rgb.clip(0, 1)
        rgb[:] = 0.5 + (rgb + v * (1 - v) * (get("亮度") / 150) - 0.5) * 2 ** (get("对比度") * 0.02)
    elif kind == "FILL":
        rgb += (color("填充颜色") - rgb) * get("不透明度")
    elif kind in ("TINT", "TRITONE"):
        gray = (rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32))[:, None]
        low, high = color("阴影"), color("高光")

        def lerp(a, b, f):
            return a + (b - a) * f.clip(0, 1)

        if kind == "TINT":
            tint = lerp(low, high, gray)
        else:
            pivot = get("中点")
            tint = lerp(lerp(low, color("中间调"), gray / pivot), high, (gray - pivot) / (1 - pivot))
        rgb += (tint - rgb) * get("着色量")
    elif kind == "ALPHA_INVERT":
        pixels[:, 3] = 1 - pixels[:, 3]
    elif kind == "INVERT":
        rgb += (1 - 2 * rgb) * get("强度")
    elif kind == "GAMMA":
        rgb[:] = np.where(rgb > 0, np.maximum(0, rgb) ** get("伽马"), rgb)
    elif kind == "BRIGHT":
        rgb[:] = np.maximum(0, (1 + get("对比度")) * rgb + get("亮度") - 0.5 * get("对比度"))
    elif kind == "MONO":
        rgb[:] = rgb.max(axis=1, keepdims=True) - (rgb.max(axis=1, keepdims=True) - rgb) * get("饱和度")
    elif kind == "CHANNEL_INVERT" and get("通道") in (1, 2, 3, 4, 13):
        mode = get("通道")
        view = rgb if mode == 1 else pixels[:, 3 if mode == 13 else mode - 2]
        view[:] += (1 - 2 * view) * (1 - get("与原始图像混合") * 0.01)
    else:
        return False
    return True


def curve_signature(t):
    if not t.get("bae_curves"):
        return ()
    return tuple(
        (p.location.x, p.location.y, p.handle_type)
        for k in range(5)
        for p in tonality.curve(t, k)[1].points
    )


def settings(n, read):
    """Include colour controls and effect opacity when reusing a measurement."""
    return tuple(
        tuple(read(s, i) for i in range(3)) if s.type == "RGBA" else read(s)
        for s in n.inputs
        if s.type in {"BOOLEAN", "INT", "VALUE", "RGBA"} and not s.is_linked
    )


def process(current, n, read=None, coverage=None):
    from . import fx_mix

    amount = 1.0
    if fx_mix.active(n):
        s = n.inputs[fx_mix.AMOUNT]
        amount = (read(s) if read else s.default_value) * 0.01
    if amount <= 0:
        return True
    if (coverage is None and fx_mix.refs(n)) or materials.edited(n):
        return False
    old = current.copy() if amount < 1 or coverage is not None else None
    if coverage is not None:
        amount = amount * coverage.reshape(-1, 1)
    if not apply(current, n, read):
        return False
    if old is not None:
        contribution = amount * current[:, 3:4]
        alpha = (1 - amount) * old[:, 3:4] + contribution
        weight = contribution / np.maximum(alpha, 1e-8)
        current[:, :3] = old[:, :3] + weight * (current[:, :3] - old[:, :3])
        current[:, 3:4] = alpha
    return True


def samples(row, fx):
    """Return a 4 x 256 count table and the domain represented."""
    from . import fx_mix, matte_pixels

    source_key, grid = pixels(row)
    if grid is None:
        return None, ""
    prior = list(prior_fx(row, fx))

    def read(s, i=0):
        return s.default_value[i] if s.type in {"RGBA", "VECTOR"} else s.default_value

    obj = row.obj if row.kind != "ADJUST" and materials.tree_for(row.obj) else None
    mask = matte_pixels.capture(obj, read) if obj else ()
    masks = tuple(
        matte_pixels.capture(obj, read, only=refs) if obj and (refs := fx_mix.refs(n)) else ()
        for n in prior
    )
    meta = tuple(
        (
            n.node_tree.session_uid,
            settings(n, read),
            fx_mix.refs(n),
            curve_signature(n.node_tree),
            materials.edited(n),
            row.id_data.frame_current_final
            if n.node_tree.get("bae_curves") and n.node_tree.animation_data
            else None,
        )
        for n in prior
    )
    key = (source_key, meta, mask, masks)
    if key in preview:
        return preview[key]
    label = "下方画面" if row.kind == "ADJUST" else "预合成" if row.kind == "FLAT" else "素材"
    h, w = grid.shape[:2]
    if (w, h) == (1, 1) and (mask or any(masks)):
        w, h = 256, 256
        grid = np.broadcast_to(grid, (h, w, 4))
    values = grid.reshape(-1, 4)
    if mask:
        values = values.copy()
        values[:, 3] *= matte_pixels.alpha(mask, w, h, 0, h).ravel()
        label = "蒙版"
    if prior:
        current = values.copy()
        for n, local in zip(prior, masks):
            weight = matte_pixels.effect_weight(n, local, w, h) if obj else None
            if not process(current, n, coverage=weight):
                break
        else:
            values, label = current, "效果输入"
    return store(preview, key, (distribution(values), label))


def histogram(row, fx):
    try:
        return samples(row, fx)
    except (ValueError, OSError, RuntimeError, KeyError, AttributeError, ReferenceError, TypeError):
        return None, ""
