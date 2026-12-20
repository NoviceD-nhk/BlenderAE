# SPDX-License-Identifier: GPL-3.0-or-later
"""Read flat and multipart OpenEXR files through Blender's own OpenImageIO.

Keep the Combined image separate from the auxiliary passes. Only the channels
selected by a layer effect are read. Windows are aligned to the display window.
"""

import json
import os
import re
from pathlib import Path

import bpy
import numpy as np
import OpenImageIO as oi

from . import paintdata

PATH = "bae_exr_path"
NAMES = {
    "combined": "合成图",
    "beauty": "合成图",
    "rgba": "合成图",
    "": "合成图",
    "depth": "深度",
    "z": "深度",
    "zdepth": "深度",
    "mist": "雾",
    "normal": "法线",
    "position": "位置",
    "worldposition": "世界坐标",
    "vector": "运动矢量",
    "velocity": "速度",
    "coverage": "覆盖率",
    "uv": "纹理 UV",
    "texcoord": "纹理坐标",
    "indexob": "物体 ID",
    "objectindex": "物体 ID",
    "objectid": "物体 ID",
    "objid": "物体 ID",
    "indexma": "材质 ID",
    "materialid": "材质 ID",
    "materialindex": "材质 ID",
    "matid": "材质 ID",
    "cryptoobject": "物体",
    "cryptomaterial": "材质",
    "cryptoasset": "资产",
    "diffusecolor": "漫射颜色",
    "ambientocclusion": "环境光遮蔽",
    "ao": "环境光遮蔽",
    "shadow": "阴影",
    "environment": "环境",
    "emit": "自发光",
    "emission": "自发光",
    "diffdir": "直接漫射",
    "diffind": "间接漫射",
    "diffcol": "漫射颜色",
}
CHANNELS = {
    "r": "R",
    "g": "G",
    "b": "B",
    "a": "A",
    "red": "R",
    "green": "G",
    "blue": "B",
    "alpha": "A",
    "u": "U",
    "v": "V",
    "x": "X",
    "y": "Y",
    "z": "Z",
    "w": "W",
}


def suffix(key):
    return re.sub(r"[ _-]", "", key.rsplit(".", 1)[-1].lower())


def display(key):
    base = suffix(key)
    name = NAMES.get(base, key.rsplit(".", 1)[-1])
    parts = key.rsplit(".", 1)
    if len(parts) > 1 and parts[0].lower() not in {"viewlayer", "view layer", "renderlayer"}:
        name = parts[0] + " · " + name
    return name.replace("|", "｜")


def component(name):
    head, _, tail = name.rpartition(".")
    tag = CHANNELS.get(tail.lower())
    if not tag:
        return name, "value"
    if not head and tag in "XYZWUV":
        return (tag, "value")
    return head, tag


def rgba(mapping):
    if "R" in mapping:
        return tuple(mapping.get(k) for k in "RGBA")
    if "U" in mapping:
        return (mapping["U"], mapping.get("V"), None, mapping.get("A"))
    if "X" in mapping and ("Y" in mapping or "Z" in mapping):
        return tuple(mapping.get(k) for k in "XYZW")
    value = next(iter(mapping.values()))
    return value, value, value, None


def float_id(s):
    # Cryptomatte stores a 32-bit object label in a float slot. Compare the
    # original bit patterns, keeping subnormal/NaN encodings out of the file.
    word = int(s, 16)
    if not 0 <= word < 2**32:
        raise ValueError("物体编号超出范围")
    if ((word >> 23) & 255) in (0, 255):
        word ^= 1 << 23
    return word


class Book:
    def __init__(self, path):
        self.path = path
        self.file = oi.ImageInput.open(path)
        if not self.file:
            raise ValueError("无法打开 EXR 文件 " + Path(path).name)
        self.channels = {}
        self.groups = {}
        self.info = {}
        self.crypto = {}
        self.ids = {}
        self.z = []
        self.mattes = []
        self.coverage = None
        self.cache = {}
        try:
            self.describe()
        except Exception:
            self.close()
            raise

    def close(self):
        self.file.close()
        self.cache.clear()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def describe(self):
        i = 0
        while self.file.seek_subimage(i, 0):
            spec = self.file.spec()
            if spec.deep:
                raise ValueError("请先将深度采样 EXR 转换成普通多通道 EXR")
            if i == 0:
                self.shape = spec.full_height, spec.full_width
                self.offset = spec.full_y, spec.full_x
                if min(self.shape) < 1 or self.shape[0] * self.shape[1] > 268435456:
                    raise ValueError("EXR 画面尺寸无效")
            part = spec.get_string_attribute("oiio:subimagename")
            for attr in spec.extra_attribs:
                if attr.name.lower().startswith("cryptomatte/"):
                    self.info[attr.name] = attr.value
            for j, name in enumerate(spec.channelnames):
                if part and not name.startswith(part + ".") and name != part:
                    name = part + "." + name
                if name in self.channels:
                    name = str(i + 1) + "." + name
                group, tag = component(name)
                dtype = spec.channelformats[j] if spec.channelformats else spec.format
                self.channels[name] = (i, j, dtype == oi.TypeDesc(oi.UINT))
                self.groups.setdefault(group, {})[tag] = name
            i += 1
        if not self.groups:
            raise ValueError("未找到 EXR 图像通道")
        manifests = {}
        for key, name in self.info.items():
            if not key.endswith("/name"):
                continue
            raw = self.info.get(key[:-4] + "manifest", "{}")
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    manifests[name] = {label: float_id(val) for label, val in parsed.items()}
            except (TypeError, ValueError):
                continue
        self.beauty = None
        self.passes = []
        for name, group in self.groups.items():
            short = suffix(name)
            semantic = NAMES.get(short)
            if semantic == "合成图" and "R" in group and not self.beauty:
                self.beauty = rgba(group)
            if semantic == "深度" or (len(group) == 1 and "Z" in group):
                self.z.append(name)
            if semantic in {"物体 ID", "材质 ID"} or short.endswith(("id", "index")):
                self.mattes.append(name)
            if semantic == "覆盖率":
                self.coverage = rgba(group)[0]
            prefix = name[:-2]
            if name[-2:].isdigit() and ("crypto" in prefix.lower() or prefix in manifests):
                if all(axis in group for axis in "RGBA"):
                    self.crypto.setdefault(prefix, []).append(name)
                    self.ids[prefix] = manifests.get(prefix, {})
                    continue
            self.passes.append(name)
        self.beauty = self.beauty or next(
            (rgba(group) for group in self.groups.values() if "R" in group),
            rgba(next(iter(self.groups.values()))),
        )
        self.labels = sorted(set(label for ids in self.ids.values() for label in ids), key=str.casefold)

    def read(self, name, default=0.0):
        if name is None:
            return default
        if name in self.cache:
            return self.cache[name]
        part, idx, integer = self.channels[name]
        if not self.file.seek_subimage(part, 0):
            raise ValueError("无法读取 EXR 图像通道")
        spec = self.file.spec()
        x, y = spec.x - self.offset[1], spec.y - self.offset[0]
        data = self.file.read_image(part, 0, idx, idx + 1, oi.UINT if integer else oi.FLOAT)
        if data is None:
            raise ValueError("无法读取 EXR 通道 " + name)
        data = data.reshape(spec.height, spec.width).astype(np.float32, copy=False)
        if (x, y) != (0, 0) or data.shape != self.shape:
            crop = np.zeros(self.shape, np.float32)
            h, w = self.shape
            l, b = max(x, 0), max(y, 0)
            r, t = min(w, x + spec.width), min(h, y + spec.height)
            if r > l and t > b:
                crop[b:t, l:r] = data[b - y : t - y, l - x : r - x]
            data = crop
        self.cache[name] = data[::-1]
        return self.cache[name]

    def pack(self, keys):
        data = np.empty((*self.shape, 4), np.float32)
        for i, name in enumerate(keys):
            data[..., i] = self.read(name, float(i == 3))
        return np.nan_to_num(data, copy=False, posinf=1e10, neginf=-1e10)


def load(path):
    stamp = str(os.stat(path).st_mtime_ns)
    img = next(
        (i for i in bpy.data.images if i.get(PATH) == path and i.get("bae_exr_stamp") == stamp), None
    )
    if img:
        return img
    with Book(path) as book:
        if (
            len(book.channels) <= 4
            and set(k.upper() for k in book.channels) <= set("RGBA")
            and book.groups.get("")
        ):
            return bpy.data.images.load(path, check_existing=True)
        rgba_data = book.pack(book.beauty)
        h, w = book.shape
    img = bpy.data.images.new(Path(path).name, width=w, height=h, alpha=True, float_buffer=True)
    try:
        img.alpha_mode = "PREMUL"
        img[PATH] = path
        img["bae_exr_stamp"] = stamp
        paintdata.store(img, rgba_data)
    except Exception:
        bpy.data.images.remove(img)
        raise
    return img


def path_of(obj):
    from . import materials

    mat = materials.tree_for(obj)
    pic = mat.nodes.get("BA.Image") if mat else None
    if pic and pic.image:
        path = pic.image.get(PATH) or bpy.path.abspath(pic.image.filepath, library=pic.image.library)
        if path.lower().endswith(".exr"):
            return path
    raise ValueError("请在带辅助通道的 EXR 素材图层上添加此效果")


SEQUENCE = "bae_exr_sequence"


def filenames(files):
    # A single chosen frame runs to the first numbering gap. Selecting
    # several explicitly limits the interval to the last selected frame.
    found = []
    for path in files:
        path = os.path.abspath(bpy.path.abspath(path))
        m = re.match(r"^(.*?)([0-9]+)(\.[Ee][Xx][Rr])$", path)
        if not m:
            raise ValueError("请选择结尾带连续编号的 EXR 文件")
        prefix, num, ext = m.groups()
        pattern = prefix, len(num), ext
        if found and pattern != found[0][0]:
            raise ValueError("请只选择同一组 EXR 序列")
        found.append((pattern, int(num)))
    first = min(v for _, v in found)
    last = max(v for _, v in found)
    pattern = (*found[0][0], first)
    count = 0
    while len(found) == 1 or first + count <= last:
        target = filename(pattern, count)
        if not os.path.isfile(target):
            if first + count <= last:
                raise ValueError("序列缺少 " + Path(target).name)
            break
        count += 1
    if count < 2:
        raise ValueError("未找到连续编号的下一帧，请关闭 EXR 序列后导入单张图片")
    return pattern, count


def filename(pattern, index):
    prefix, digits, ext, first = pattern
    return prefix + str(first + index).zfill(digits) + ext


def sequence(scene, files, first=None, *, asset_id=""):
    from . import engine
    from .timing import rate

    pattern, count = filenames(files)
    path = filename(pattern, 0)
    with Book(path) as book:
        data = book.pack(book.beauty)
        h, w = book.shape
    title = Path(path).stem + " · EXR 序列"
    img = bpy.data.images.new(title, width=w, height=h, alpha=True, float_buffer=True)
    img.alpha_mode = "PREMUL"
    img[PATH] = path
    paintdata.store(img, data, pack=False)
    pixel = scene.bae.width / scene.render.resolution_x
    row = engine.create(
        scene,
        "IMAGE",
        title,
        size=(w * pixel, h * pixel),
        color=(1, 1, 1, 1),
        image=img,
        first=first,
        duration=count,
        asset_id=asset_id,
    )
    row.obj[SEQUENCE] = json.dumps(pattern, ensure_ascii=False)
    row.obj["bae_local_data"] = True
    row.path = path
    row.media_fps = rate(scene)
    row.media_length = count
    from . import project

    project.remember(row)
    return row


def frame_path(scene, row, t):
    from . import film

    index = film.frame_at(scene, row, t)
    return filename(json.loads(row.obj[SEQUENCE]), index)


def update_sequence(scene, row):
    from . import materials

    path = frame_path(scene, row, scene.frame_current_final)
    pic = materials.tree_for(row.obj).nodes.get("BA.Image")
    if not pic or not pic.image:
        return
    image = pic.image
    if image.get(PATH) == path and image.has_data:
        return
    with Book(path) as book:
        if tuple(image.size) != tuple(reversed(book.shape)):
            raise ValueError("EXR 序列中途改变了画面尺寸")
        paintdata.store(image, book.pack(book.beauty), pack=False)
        image[PATH] = path
