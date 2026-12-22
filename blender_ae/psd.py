# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline RGB, CMYK and grayscale PSD/PSB layer reader for Blender. No external Python dependencies.

Reads the stored layer rasters, not the merged preview. See Adobe Photoshop
File Formats Specification, Layer and Mask Information section.
"""

import os
import struct
import zlib
from dataclasses import dataclass, field

import numpy as np


class Reader:
    def __init__(self, f):
        self.f = f
        self.large = False
        self.gray = False
        self.cmyk = False
        self.profile = None
        self.gray_curve = None
        self.profile_warning = False
        self.end = os.fstat(f.fileno()).st_size

    def read(self, n):
        if n < 0 or n > self.end - self.f.tell():
            raise ValueError("PSD 数据不完整")
        b = self.f.read(n)
        if len(b) != n:
            raise ValueError("PSD 数据被截断")
        return b

    def unpack(self, fmt):
        return struct.unpack(">" + fmt, self.read(struct.calcsize(">" + fmt)))

    def length(self, large=False):
        return self.unpack("Q" if large and self.large else "I")[0]

    def skip(self, n):
        self.goto(self.f.tell() + n)

    def goto(self, pos):
        if pos < 0 or pos > self.end:
            raise ValueError("PSD 记录超出文件边界")
        self.f.seek(pos)


def channel(raw, w, h, depth, large=False):
    size = w * h * (depth // 8)
    if size <= 0 or size > 268435456 or len(raw) < 2:
        raise ValueError("PSD 图层尺寸或通道长度异常")
    mode = int.from_bytes(raw[:2], "big")
    raw = raw[2:]
    if mode == 0:
        pixels = raw
    elif mode in (2, 3):
        dec = zlib.decompressobj()
        pixels = dec.decompress(raw, size + 1)
        if len(pixels) != size or not dec.eof:
            raise ValueError("PSD 压缩数据无效")
    elif mode == 1:
        width = 4 if large else 2
        if len(raw) < h * width:
            raise ValueError("PSD 压缩行缺失")
        counts = np.frombuffer(raw, dtype=">u4" if large else ">u2", count=h)
        buf = bytearray()
        i = h * width
        for y, n in enumerate(counts):
            stop = i + int(n)
            line = (y + 1) * w * (depth // 8)
            if stop > len(raw):
                raise ValueError("PSD 行长度异常")
            while i < stop:
                tag = raw[i]
                i += 1
                if tag < 128:
                    buf.extend(raw[i : i + tag + 1])
                    i += tag + 1
                elif tag > 128:
                    buf.extend(raw[i : i + 1] * (257 - tag))
                    i += 1
                if i > stop or len(buf) > line:
                    raise ValueError("PSD 压缩行无效")
            if len(buf) != line:
                raise ValueError("PSD 行宽不匹配")
        pixels = buf
    else:
        raise ValueError("当前不支持这个 PSD 压缩方式")
    if len(pixels) < size:
        raise ValueError("PSD 通道数据不足")
    if depth == 32:
        if mode == 3:
            # Float prediction is byte-wise across a scan line of four
            # planes: all first bytes, followed by all second bytes, etc.
            rows = np.frombuffer(pixels, np.uint8, count=size).reshape(h, w * 4)
            diff = np.cumsum(rows, axis=1, dtype=np.uint8)
            pixels = np.ascontiguousarray(diff.reshape(h, 4, w).transpose(0, 2, 1))
        result = np.frombuffer(pixels, dtype=">f4", count=w * h).reshape(h, w).astype(np.float32)
        if not np.isfinite(result).all():
            raise ValueError("PSD 浮点通道含有非有限值")
        return result
    arr = np.frombuffer(pixels, dtype=">u2" if depth == 16 else "u1", count=w * h).reshape(h, w)
    if mode == 3:
        arr = np.cumsum(arr, axis=1, dtype=np.uint16 if depth == 16 else np.uint8)
    return arr.astype(np.float32) / (65535 if depth == 16 else 255)


@dataclass
class Record:
    name: str
    uid: str
    rect: tuple
    entries: list
    opacity: float
    hidden: bool
    blend: bytes
    clipping: int
    mask: tuple
    group: int
    pos: int = 0
    unsupported: bool = False
    children: list = field(default_factory=list)
    real_mask: tuple = None
    mask_density: float = 1.0
    mask_feather: float = 0.0
    vector_density: float = 1.0
    vector_feather: float = 0.0
    vector: object = None

    @property
    def shape(self):
        y, x, b, r = self.rect
        return (r - x, b - y)


def mask_record(reader, entries, size):
    end = reader.f.tell() + size
    user = real = None
    settings = [1.0, 0.0, 1.0, 0.0]
    if size >= 18:
        user = reader.unpack("iiiiBB")
        if size >= 36 and any(key == -3 for key, _ in entries):
            flags, bg, t, l, b, r = reader.unpack("BBiiii")
            real = (t, l, b, r, bg, flags)
        if user[5] & 16 and reader.f.tell() < end:
            options = reader.unpack("B")[0]
            for i in range(4):
                if options & (1 << i):
                    if i % 2:
                        settings[i] = max(0.0, reader.unpack("d")[0])
                    else:
                        settings[i] = reader.unpack("B")[0] / 255.0
    if reader.f.tell() > end or not np.isfinite(settings).all():
        raise ValueError("PSD 蒙版参数异常")
    reader.goto(end)
    return user, real, settings


def raster_key(item):
    if item.vector:
        if item.real_mask:
            return -3, item.real_mask
        if item.mask and item.mask[5] & 8:
            # This channel is just Photoshop's rendered copy of the path.
            return None, None
    return -2, item.mask


def feather_mask(data, pixels):
    if pixels < 0.35:
        return data
    # Use separable box filters, keeping the memory bound proportional to
    # the source rather than the requested feather width.
    radius = min(max(data.shape), max(1, round(pixels)))
    for _ in range(3):
        for a in (data, data.T):
            pos = np.arange(a.shape[1])
            start = np.maximum(pos - radius, 0)
            stop = np.minimum(pos + radius + 1, a.shape[1])
            left = np.maximum(radius - pos, 0)
            right = np.maximum(radius + pos - a.shape[1] + 1, 0)
            for j in range(0, len(a), 64):
                rows = a[j : j + 64]
                running = np.zeros((len(rows), a.shape[1] + 1), np.float64)
                np.cumsum(rows, axis=1, out=running[:, 1:])
                total = running[:, stop] - running[:, start]
                rows[:] = (total + left * rows[:, :1] + right * rows[:, -1:]) / (2 * radius + 1)
    return data


def record(reader, index):
    f = reader.f
    rect = reader.unpack("iiii")
    count = reader.unpack("H")[0]
    if count > 64:
        raise ValueError("PSD 图层通道过多")
    entries = [reader.unpack("hQ" if reader.large else "hI") for _ in range(count)]
    signature, mode, opacity, clip, flags, _ = reader.unpack("4s4sBBBB")
    if signature != b"8BIM":
        raise ValueError("PSD 图层记录无效")
    length = reader.length()
    end = f.tell() + length
    if end > reader.end:
        raise ValueError("PSD 图层记录被截断")
    mask, real, params = mask_record(reader, entries, reader.length())
    vector = None
    reader.skip(reader.length())
    n = reader.read(1)[0]
    name = reader.read(n).decode("gb18030", errors="replace")
    reader.skip((-n - 1) % 4)
    uid = ""
    group = 0
    extra = False
    while f.tell() + 12 <= end:
        signature, key = reader.unpack("4s4s")
        size = reader.length(key in LARGE_TAGS)
        if signature not in (b"8BIM", b"8B64") or size > end - f.tell():
            break
        next_pos = f.tell() + size
        if key == b"luni" and size >= 4:
            length = reader.length() * 2
            name = (
                reader.read(min(length, size - 4, 4096)).decode("utf-16-be", errors="replace").strip("\x00")
            )
        if key == b"lyid" and size == 4:
            num = reader.length()
            if num:
                uid = str(num)
        if key in (b"lsct", b"lsdk") and size >= 4:
            group = reader.length()
            if size >= 12 and reader.read(4) == b"8BIM":
                mode = reader.read(4)
        if key in (b"vmsk", b"vsms"):
            from . import psd_paths

            if size <= 16 * 1024 * 1024:
                vector = psd_paths.decode(reader.read(size))
            if vector is None:
                extra = True
        if key in (b"lfx2", b"lrFX", b"soLD"):
            extra = True
        reader.goto(next_pos)
        if size % 2 and f.tell() < end and reader.read(1) != b"\x00":
            reader.skip(-1)
    reader.goto(end)
    name = name or f"图层 {index + 1}"
    return Record(
        name,
        uid,
        rect,
        entries,
        opacity / 255,
        bool(flags & 2),
        mode,
        clip,
        mask,
        group,
        unsupported=extra,
        real_mask=real,
        mask_density=params[0],
        mask_feather=params[1],
        vector_density=params[2],
        vector_feather=params[3],
        vector=vector,
    )


# Large-document lengths are 64-bit only in these tagged blocks. Other
# tagged lengths and image resource sizes stay 32-bit, including in PSB.
LARGE_TAGS = set(b"LMsk Lr16 Lr32 Layr Mt16 Mt32 Mtrn Alph FMsk lnk2 FEid FXid PxSD".split())
LAYER_KEYS = {8: b"Layr", 16: b"Lr16", 32: b"Lr32"}


def resources(reader, depth):
    from . import icc

    length = reader.length()
    end = reader.f.tell() + length
    if end > reader.end:
        raise ValueError("PSD 图像资源区不完整")
    while reader.f.tell() + 12 <= end:
        signature, key = reader.unpack("4sH")
        if signature not in (b"8BIM", b"MeSa"):
            break
        n = reader.unpack("B")[0]
        reader.skip(n + (n + 1) % 2)
        size = reader.length()
        next_pos = reader.f.tell() + size + size % 2
        if next_pos > end:
            raise ValueError("PSD 图像资源长度无效")
        if key == 1039:
            try:
                if size > icc.MAX_FILE:
                    raise ValueError("颜色配置文件超过 16 MB")
                data = reader.read(size)
                if reader.gray:
                    reader.gray_curve = icc.gray_curve(data)
                elif reader.cmyk:
                    profile = icc.read_cmyk(data)
                    profile.apply(np.zeros((1, 4)), True, "relative", False)
                    reader.profile = profile
                else:
                    profile = icc.read(data)
                    if profile.model != b"RGB ":
                        raise ValueError("配置文件与 RGB 像素不符")
                    # Check availability of the required conversion once.
                    profile.apply(np.zeros((1, 3)), True, "relative", depth == 32)
                    reader.profile = profile
            except (ValueError, OverflowError, FloatingPointError, np.linalg.LinAlgError):
                reader.profile_warning = True
        reader.goto(next_pos)
    reader.goto(end)


def layer_block(reader, depth):
    length = reader.length(True)
    end = reader.f.tell() + length
    if length < (8 if reader.large else 4) or end > reader.end:
        raise ValueError("没有可读取的 PSD 图层")
    size = reader.length(True)
    offset = reader.f.tell()
    if offset + size > end:
        raise ValueError("PSD 图层区长度异常")
    if depth != 8 or size < 2:
        # Some files contain an empty compatibility section followed by the
        # real layers in an additional Layr, Lr16 or Lr32 block.
        reader.goto(offset + size)
        if reader.f.tell() + 4 <= end:
            reader.skip(reader.length())
        while reader.f.tell() + 12 <= end:
            sig, k = reader.unpack("4s4s")
            if sig not in (b"8BIM", b"8B64"):
                break
            n = reader.length(k in LARGE_TAGS)
            if reader.f.tell() + n > end:
                raise ValueError("PSD 附加区长度异常")
            if k == LAYER_KEYS[depth]:
                offset, size = reader.f.tell(), n
                break
            reader.skip((n + 3) // 4 * 4)
    if size < 2:
        raise ValueError("PSD 没有独立图层，请另存为分层文件")
    reader.goto(offset)
    return offset + size


def records(reader):
    sig, ver, _, channels, h, w, depth, mode = reader.unpack("4sH6sHIIHH")
    if (
        sig != b"8BPS"
        or ver not in (1, 2)
        or mode not in (1, 3, 4)
        or depth not in LAYER_KEYS
        or (mode == 4 and depth == 32)
    ):
        raise ValueError("请使用 RGB、灰度或 8、16 位 CMYK 分层 PSD")
    reader.large = ver == 2
    reader.gray = mode == 1
    reader.cmyk = mode == 4
    limit = 300000 if reader.large else 30000
    if not (0 < w <= limit and 0 < h <= limit and 0 < channels <= 56):
        raise ValueError("PSD 画布尺寸或通道数量异常")
    reader.skip(reader.length())
    resources(reader, depth)
    end = layer_block(reader, depth)
    n = abs(reader.unpack("h")[0])
    if not n or n > 10000:
        raise ValueError("PSD 图层数量异常")
    items = [record(reader, i) for i in range(n)]
    if reader.f.tell() > end:
        raise ValueError("PSD 图层记录超出边界")
    for item in items:
        item.pos = reader.f.tell()
        reader.skip(sum(size for _, size in item.entries))
        if reader.f.tell() > end:
            raise ValueError("PSD 图层通道被截断")
    from . import psd_layers

    reader.layers = psd_layers.structure(items)
    names = {}
    for item in items:
        names[item.name] = names.get(item.name, 0) + 1
    for i, item in enumerate(items):
        if not item.uid:
            item.uid = "name/" + item.name if names[item.name] == 1 else "ambiguous/" + str(i)
    return (
        w,
        h,
        depth,
        [
            item
            for item in items
            if not item.group and min(item.shape) > 0 and any(k in (0, 1, 2) for k, _ in item.entries)
        ],
    )


def pixels(reader, item, depth, mask_only=False):
    reader.goto(item.pos)
    w, h = item.shape
    if w * h > 64000000:
        raise ValueError("该 PSD 单层超过 6400 万像素，请先缩小画布")
    pix = np.ones((h, w, 4), np.float32)
    mask = None
    black = None
    channel_key, info = raster_key(item)
    wanted = (0, 1, 2, -1, channel_key) + ((3,) if reader.cmyk else ())
    for k, size in item.entries:
        if size < 2 or k not in wanted or (mask_only and k != channel_key):
            reader.skip(size)
            continue
        if size > max(16 * 1024 * 1024, w * h * 5 + 65536) and k != channel_key:
            raise ValueError("PSD 单个通道长度异常")
        if size > 268435456:
            raise ValueError("PSD 单个通道过大")
        raw = reader.read(size)
        if k == channel_key:
            if info:
                t, l, b, r, bg, flags = info
                if not flags & 2 and r > l and b > t:
                    src = channel(raw, r - l, b - t, depth, reader.large)
                    if not flags & 1:
                        t -= item.rect[0]
                        l -= item.rect[1]
                    mask = np.full((h, w), bg / 255, dtype=np.float32)
                    x0, y0 = max(0, l), max(0, t)
                    x1, y1 = min(w, l + src.shape[1]), min(h, t + src.shape[0])
                    if x1 > x0 and y1 > y0:
                        mask[y0:y1, x0:x1] = src[y0 - t : y1 - t, x0 - l : x1 - l]
                    if flags & 4:
                        mask = 1 - mask
            continue
        if k == 3:
            black = channel(raw, w, h, depth, reader.large)
        else:
            pix[:, :, 3 if k == -1 else k] = channel(raw, w, h, depth, reader.large)
    if reader.cmyk and not mask_only:
        separate_inks(reader, pix, black)
    if reader.gray:
        pix[:, :, 1:3] = pix[:, :, :1]
    if mask is not None:
        mask = feather_mask(mask, item.mask_feather)
        pix[:, :, 3] *= 1 - (1 - mask) * item.mask_density
    np.clip(pix[:, :, 3], 0, 1, out=pix[:, :, 3])
    return np.ascontiguousarray(pix[::-1]).ravel()


def separate_inks(reader, pix, black):
    """PSD stores the complement of each ink. Negative channel IDs carry
    alpha and masks and must never be colour converted or inverted."""
    from . import icc

    if reader.profile is None:
        if black is not None:
            pix[:, :, :3] *= black[:, :, None]
        return
    target = icc.builtin("linear")
    rows = pix.reshape(-1, 4)
    k = black.ravel() if black is not None else None
    for start in range(0, len(rows), 131072):
        sl = rows[start : start + 131072, :3]
        ink = np.empty((len(sl), 4), dtype=np.float64)
        ink[:, :3] = 1.0 - sl
        ink[:, 3] = 1.0 - k[start : start + len(sl)] if k is not None else 0
        sl[:] = icc.convert(ink, reader.profile, target, lin_dst=True)


def linearize(reader, data, depth):
    from . import icc

    values = data.reshape(-1, 4)
    destination = icc.builtin("linear")
    for offset in range(0, len(values), 131072):
        chunk = values[offset : offset + 131072]
        rgb = chunk[:, :3]
        if reader.profile and reader.cmyk:
            # Converted to linear RGB before dropping the separate K plane.
            pass
        elif reader.profile:
            rgb[:] = icc.convert(
                rgb, reader.profile, destination, lin_src=depth == 32, lin_dst=True, clip=False
            )
        elif depth != 32:
            if reader.gray_curve is not None:
                rgb[:] = icc.transfer(rgb[:, :1], reader.gray_curve)
            else:
                rgb[:] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        # Blender's packed float images round-trip through EXR. Mark the
        # buffer premultiplied so reopening never applies alpha twice.
        rgb *= chunk[:, 3:4]


def image_from_record(reader, item, depth, mask_only=False):
    import bpy

    data = pixels(reader, item, depth, mask_only)
    w, h = item.shape
    floating = reader.cmyk or depth > 8 or reader.profile is not None or reader.gray_curve is not None
    if floating:
        linearize(reader, data, depth)
    img = bpy.data.images.new(item.name, width=w, height=h, alpha=True, float_buffer=floating)
    try:
        img.colorspace_settings.name = "Linear Rec.709" if floating else "sRGB"
        img.alpha_mode = "PREMUL" if floating else "STRAIGHT"
        img.pixels.foreach_set(data)
        img.update()
        img.pack()
        img["bae_psd"] = True
        img["bae_depth"] = depth
        img["bae_gray"] = reader.gray
        img["bae_cmyk"] = reader.cmyk
        img["bae_psd_profile"] = reader.profile is not None or reader.gray_curve is not None
    except Exception:
        bpy.data.images.remove(img)
        raise
    return img


def import_psd(scene, filepath, first):
    from . import canvas, model, psd_layers

    with open(filepath, "rb") as stream:
        reader = Reader(stream)
        width, height, depth, items = records(reader)
        if not items:
            raise ValueError("未找到带有栅格内容的 PSD 图层")
        job = psd_layers.Import(scene, reader, filepath, width, height, depth)
        job.run(first if first is not None else scene.frame_start)
    if job.warning:
        canvas.status["text"] = "PSD 按普通透明材质导入，特殊混合、样式或智能对象需复核"
    if reader.cmyk and not reader.profile:
        canvas.status["text"] = "CMYK 缺少可用的印刷配置文件，已按油墨比例近似转为 RGB"
    elif reader.profile_warning:
        canvas.status["text"] = "嵌入的颜色配置文件无法读取，按默认色彩空间导入"
    return model.active(scene)


def reload(scene, row):
    """Refresh shared PSD media once, including sources inside nested compositions."""
    import bpy

    from . import materials, project, psd_layers, tone_scope

    path = bpy.path.abspath(row.path)
    canonical = project.normal(path)
    done = skipped = 0
    swaps = {}
    decoded = {}
    with open(path, "rb") as stream:
        reader = Reader(stream)
        width, height, depth, items = records(reader)
        lookup = {}
        for item in psd_layers.contents(reader.layers):
            lookup[item.uid] = None if item.uid in lookup else item

        def target(key, rect, old):
            item = lookup.get(key)
            if (
                not item
                or key.startswith("ambiguous/")
                or not old
                or old.library
                or not old.get("bae_psd")
                or tuple(rect) != item.rect
            ):
                return False
            if old in swaps and swaps[old] != key:
                raise ValueError("相同 PSD 图像对应多个来源，请检查同源图层")
            swaps[old] = key
            return True

        for owner in project.scenes():
            for r in owner.bae.layers:
                if r.kind != "PSD" or project.normal(r.path) != canonical:
                    continue
                tree = materials.tree_for(r.obj) if r.obj else None
                n = tree.nodes.get("BA.Image") if tree else None
                if n and target(r.original_layer_id, r.obj.get("bae_psd_rect", ()), n.image):
                    done += 1
                else:
                    skipped += 1
        # A source may be kept in Project after its last timeline use is removed.
        for asset in project.assets():
            if asset.kind == "PSD" and project.normal(asset.path) == canonical:
                target(asset.psd_id, asset.rect, asset.image)

        # Finish decoding *all* channels before replacing a single live image.
        try:
            for key in dict.fromkeys(swaps.values()):
                decoded[key] = image_from_record(reader, lookup[key], depth)
            for owner in project.scenes():
                old = owner.get(psd_layers.MASK)
                if not old or project.normal(owner.get(psd_layers.PATH, "")) != canonical:
                    continue
                uid = owner.get(psd_layers.GROUP)
                item = lookup.get(uid)
                if not item or not item.children or tuple(old.size) != (width, height):
                    continue
                key = "mask/" + uid
                if key not in decoded:
                    image = psd_layers.group_mask(reader, item, width, height, depth)
                    if not image:
                        continue
                    decoded[key] = image
                swaps[old] = key
        except Exception:
            for image in decoded.values():
                bpy.data.images.remove(image)
            raise

    # Project items, copied filter inputs, cached precomps and external layer
    # references share these generated image IDs. Keep every layer transform,
    # mesh, curve, pin and material graph intact.
    for old, key in swaps.items():
        old.user_remap(decoded[key])
        if not old.users:
            bpy.data.images.remove(old)
    tone_scope.clear()
    return done, skipped
