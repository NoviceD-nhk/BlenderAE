# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline RGB PSD layer reader for Blender. No external Python dependencies.

Reads the stored layer rasters, not the merged preview. See Adobe Photoshop
File Formats Specification, Layer and Mask Information section.
"""

import os
import struct
import zlib
from dataclasses import dataclass

import numpy as np


class Reader:
    def __init__(self, f):
        self.f = f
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

    def length(self):
        return self.unpack("I")[0]

    def skip(self, n):
        self.goto(self.f.tell() + n)

    def goto(self, pos):
        if pos < 0 or pos > self.end:
            raise ValueError("PSD 记录超出文件边界")
        self.f.seek(pos)


def channel(raw, w, h, depth):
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
        if len(raw) < h * 2:
            raise ValueError("PSD 压缩行缺失")
        counts = np.frombuffer(raw, dtype=">u2", count=h)
        buf = bytearray()
        i = h * 2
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

    @property
    def shape(self):
        y, x, b, r = self.rect
        return (r - x, b - y)


def record(reader, index):
    f = reader.f
    rect = reader.unpack("iiii")
    count = reader.unpack("H")[0]
    if count > 64:
        raise ValueError("PSD 图层通道过多")
    entries = [reader.unpack("hI") for _ in range(count)]
    signature, mode, opacity, clip, flags, _ = reader.unpack("4s4sBBBB")
    if signature != b"8BIM":
        raise ValueError("PSD 图层记录无效")
    length = reader.length()
    end = f.tell() + length
    m = reader.length()
    mask = None
    if m >= 18:
        mask = reader.unpack("iiiiBB")
        reader.skip(m - 18)
    else:
        reader.skip(m)
    reader.skip(reader.length())
    n = reader.read(1)[0]
    name = reader.read(n).decode("gb18030", errors="replace")
    reader.skip((-n - 1) % 4)
    uid = ""
    group = 0
    extra = False
    while f.tell() + 12 <= end:
        signature, key, size = reader.unpack("4s4sI")
        if signature != b"8BIM" or size > end - f.tell():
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
        if key in (b"lfx2", b"lrFX", b"vmsk", b"vsms", b"soLD"):
            extra = True
        reader.goto(next_pos)
        if size % 2 and f.tell() < end and reader.read(1) != b"\x00":
            reader.skip(-1)
    reader.goto(end)
    name = name or f"图层 {index + 1}"
    return Record(
        name, uid, rect, entries, opacity / 255, bool(flags & 2), mode, clip, mask, group, unsupported=extra
    )


def records(reader):
    sig, ver, _, channels, h, w, depth, mode = reader.unpack("4sH6sHIIHH")
    if sig != b"8BPS" or ver != 1 or mode != 3 or depth not in (8, 16):
        raise ValueError("请使用 8 或 16 位 RGB 分层 PSD")
    if not (0 < w <= 30000 and 0 < h <= 30000):
        raise ValueError("PSD 画布尺寸异常")
    for _ in range(2):
        reader.skip(reader.length())
    length = reader.length()
    end = reader.f.tell() + length
    if length < 4 or end > reader.end:
        raise ValueError("没有可读取的 PSD 图层")
    main = reader.length()
    # 16-bit layer records generally live in a separate Lr16 block.
    if not main and depth == 16:
        if reader.f.tell() + 4 <= end:
            reader.skip(reader.length())
        while reader.f.tell() + 12 <= end:
            sig, k, size = reader.unpack("4s4sI")
            if k == b"Lr16":
                main = size
                break
            reader.skip((size + 3) // 4 * 4)
    if main < 2:
        raise ValueError("PSD 没有独立图层，请另存为分层文件")
    n = abs(reader.unpack("h")[0])
    if not n or n > 10000:
        raise ValueError("PSD 图层数量异常")
    items = [record(reader, i) for i in range(n)]
    for item in items:
        item.pos = reader.f.tell()
        reader.skip(sum(size for _, size in item.entries))
        if reader.f.tell() > end:
            raise ValueError("PSD 图层通道被截断")
    # Section dividers appear in reverse order in the file.
    hidden = [False]
    for item in reversed(items):
        if item.group in (1, 2):
            hidden.append(hidden[-1] or item.hidden)
        elif item.group == 3 and len(hidden) > 1:
            hidden.pop()
        else:
            item.hidden |= hidden[-1]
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


def pixels(reader, item, depth):
    reader.goto(item.pos)
    w, h = item.shape
    if w * h > 64000000:
        raise ValueError("该 PSD 单层超过 6400 万像素，请先缩小画布")
    pix = np.ones((h, w, 4), np.float32)
    mask = None
    for k, size in item.entries:
        if size < 2 or k not in (0, 1, 2, -1, -2):
            reader.skip(size)
            continue
        if size > max(16 * 1024 * 1024, w * h * 5 + 65536) and k != -2:
            raise ValueError("PSD 单个通道长度异常")
        if size > 268435456:
            raise ValueError("PSD 单个通道过大")
        raw = reader.read(size)
        if k == -2:
            if item.mask:
                t, l, b, r, bg, flags = item.mask
                if not flags & 2 and r > l and b > t:
                    src = channel(raw, r - l, b - t, depth)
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
        pix[:, :, 3 if k == -1 else k] = channel(raw, w, h, depth)
    if mask is not None:
        pix[:, :, 3] *= mask
    return np.ascontiguousarray(pix[::-1]).ravel()


def image_from_record(reader, item, depth):
    import bpy

    data = pixels(reader, item, depth)
    w, h = item.shape
    img = bpy.data.images.new(item.name, width=w, height=h, alpha=True)
    img.colorspace_settings.name = "sRGB"
    img.alpha_mode = "STRAIGHT"
    img.pixels.foreach_set(data)
    img.update()
    img.pack()
    img["bae_psd"] = True
    return img


def import_psd(scene, filepath, first):
    from . import canvas, engine, mixmath, model, project

    ids = []
    with open(filepath, "rb") as stream:
        reader = Reader(stream)
        width, height, depth, items = records(reader)
        if not items:
            raise ValueError("未找到带有栅格内容的 PSD 图层")
        unit = scene.bae.width / scene.render.resolution_x
        try:
            for item in items:
                img = image_from_record(reader, item, depth)
                w, h = item.shape
                row = engine.create(
                    scene,
                    "PSD",
                    item.name,
                    color=(1, 1, 1, item.opacity),
                    image=img,
                    size=(unit * w, unit * h),
                    first=first,
                )
                ids.append(row.name)
                row.path = filepath
                row.original_layer_id = item.uid
                top, left, bottom, right = item.rect
                row.obj.location = (
                    (left + right - width) * unit * 0.5,
                    (height - top - bottom) * unit * 0.5,
                    0,
                )
                row.obj["bae_psd_rect"] = item.rect
                row.obj["bae_psd_unit"] = unit
                row.enabled = not item.hidden
        except Exception:
            for uid in ids:
                engine.delete(scene, scene.bae.layers[uid])
            raise
    # Apply the complete stack once. Rebuilding render layers during each
    # engine.create would be quadratic on layered artwork.
    unsupported = False
    for index, (uid, item) in enumerate(zip(ids, items)):
        row = scene.bae.layers[uid]
        project.remember(row, label=item.name)
        row.blend = mixmath.PSD.get(item.blend, "NORMAL")
        row.clipping = bool(index and item.clipping)
        unsupported |= (
            item.blend not in mixmath.PSD or item.unsupported or bool(not index and item.clipping)
        )
    selected = set(ids)
    for r in scene.bae.layers:
        r.selected = r.name in selected
    if unsupported:
        canvas.status["text"] = "已读取像素层，部分样式、智能对象或混合设置需复核"
    engine.refresh(scene)
    return model.active(scene)


def reload(scene, row):
    """Match by layer ID, or unique name when no IDs exist. Never guess duplicates."""
    import bpy

    from . import materials

    path = bpy.path.abspath(row.path)
    done = 0
    skipped = 0
    with open(path, "rb") as stream:
        reader = Reader(stream)
        w, h, depth, items = records(reader)
        lookup = {i.uid: i for i in items}
        swaps = []
        for r in scene.bae.layers:
            if r.kind != "PSD" or r.path != row.path or not r.obj:
                continue
            item = lookup.get(r.original_layer_id)
            tree = materials.tree_for(r.obj)
            n = tree.nodes.get("BA.Image") if tree else None
            if (
                not item
                or item.uid.startswith("ambiguous/")
                or not n
                or list(item.rect) != list(r.obj.get("bae_psd_rect", []))
            ):
                skipped += 1
                continue
            swaps.append((r, n, image_from_record(reader, item, depth)))
        for r, n, image in swaps:
            from . import project, sampling

            asset = project.find(r.asset_id)
            if asset:
                asset.image = image

            old = n.image
            n.image = image
            sampling.refresh_image(n)
            if old and old.users == 0 and old.get("bae_psd"):
                bpy.data.images.remove(old)
            done += 1
    return done, skipped
