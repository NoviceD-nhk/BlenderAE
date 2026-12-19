# SPDX-License-Identifier: GPL-3.0-or-later
"""Read uncompressed Cinema 4D HyperFile scene data without executing scene code.

Only the data needed for an editable scene is interpreted. File chunks have a
type, a version and an ordered stream of typed values or subchunks. Arrays are
views of the input until validated. Unknown fixed-size fields stop the read.
"""

from dataclasses import dataclass, field
from pathlib import Path
from struct import Struct

import numpy as np

HEADER = Struct(">II")
LENGTH = Struct(">I")
VALUES = {
    i: Struct(">" + fmt)
    for i, fmt in enumerate(
        (
            "b",
            "B",
            "h",
            "H",
            "i",
            "I",
            "q",
            "Q",
            "d",
            "d",
            "?",
            "dd",
            "3d",
            "3d",
            "12d",
            "12d",
            "3f",
            "12f",
            "f",
        ),
        11,
    )
}
SMALL = {**VALUES, 19: Struct(">f"), 22: Struct(">ff"), 23: Struct(">3f"), 25: Struct(">12f")}
MAX_BYTES = 512 * 1024 * 1024
MAX_VALUES = 3000000
MAX_OBJECTS = 10000
MAX_POINTS = 6000000
MAX_FACES = 6000000
NAMES = {
    5142: "对称",
    1007455: "细分曲面",
    5104: "地面",
    5100: "多边形",
    5101: "样条",
    5102: "灯光",
    5103: "摄像机",
    5116: "挤出",
    5126: "实例",
    5140: "空对象",
    5159: "立方体",
    5160: "球体",
    5161: "多面体",
    5162: "圆锥",
    5163: "圆环",
    5164: "圆盘",
    5165: "管道",
    5167: "棱锥",
    5168: "平面",
    5170: "圆柱",
    5171: "胶囊",
    5178: "样条文字",
}


@dataclass(slots=True)
class Chunk:
    tag: int
    version: int
    items: list = field(default_factory=list)

    def children(self):
        return [x for x in self.items if isinstance(x, Chunk)]

    def values(self):
        return [x for x in self.items if not isinstance(x, Chunk)]

    def get(self, *path):
        node = self
        for tag in path:
            node = next((x for x in node.items if isinstance(x, Chunk) and x.tag == tag), None)
            if node is None:
                return EMPTY
        return node

    def members(self, *path):
        return [x for x in self.get(*path, 110100).children() if x.tag != 110069]

    def properties(self):
        values = self.get(110050, 132).items
        # Consecutive key/type/value triplets follow the container identifier.
        return {
            values[i]: values[i + 2] for i in range(1, len(values) - 2, 3) if isinstance(values[i], int)
        }

    def name(self, backup):
        return next((v for v in self.get(110050).items if isinstance(v, str) and v.strip()), backup)[:62]

    def link(self):
        return next(
            (
                bytes(v[6:])
                for v in self.get(110050).items
                if isinstance(v, memoryview) and len(v) == 14 and v[:6] == b"agoal1"
            ),
            None,
        )


EMPTY = Chunk(-1, 0)


def chunks(buffer):
    if len(buffer) > MAX_BYTES:
        raise ValueError("场景文件超过读取上限")
    legacy = buffer[:8] == b"6C4DC4D6"
    fmt_by_tag = SMALL if legacy else VALUES
    if len(buffer) < 22 or (not legacy and buffer[:8] != b"QC4DC4D6"):
        raise ValueError("仅支持未压缩的 C4D6 场景数据")
    if not legacy and buffer[12]:
        raise ValueError("暂不支持这种 C4D 文件编码")
    stack = [Chunk(0, 0)]
    i = 8 if legacy else 13
    raw = memoryview(buffer)
    for _ in range(MAX_VALUES):
        if i >= len(raw):
            break
        tag = raw[i]
        i += 1
        if tag == 1:
            if i + 8 > len(raw):
                break
            if len(stack) > 128:
                raise ValueError("C4D 场景嵌套过深")
            part = Chunk(*HEADER.unpack_from(raw, i))
            stack[-1].items.append(part)
            stack.append(part)
            i += 8
        elif tag == 2:
            if len(stack) <= 1:
                break
            stack.pop()
            if len(stack) == 1:
                root = stack[0].get(110059)
                if root is EMPTY:
                    raise ValueError("没有找到 C4D 场景")
                return root
        elif tag >= 128:
            if i + 4 > len(raw):
                break
            length = LENGTH.unpack_from(raw, i)[0]
            i += 4
            if length > len(raw) - i:
                break
            payload = raw[i : i + length]
            if tag == 130:
                if length % 2:
                    raise ValueError("C4D 文字损坏")
                # Skip unneeded long text (e.g. script tags and node source).
                payload = (
                    bytes(payload).decode("utf-16-be", "replace").replace("\0", "")
                    if length <= 32768
                    else ""
                )
            stack[-1].items.append(payload)
            i += length
        elif tag in fmt_by_tag:
            fmt = fmt_by_tag[tag]
            if i + fmt.size > len(raw):
                break
            v = fmt.unpack_from(raw, i)
            i += fmt.size
            stack[-1].items.append(v[0] if len(v) == 1 else v)
        else:
            raise ValueError(f"不支持的 C4D 数据类型 {tag}（位置 {i - 1}）")
    raise ValueError("C4D 文件不完整或内容过大")


def number(x, backup=0.0):
    return float(x) if isinstance(x, (float, int)) and abs(x) < 1.0e12 else float(backup)


def vector(x, default=(0.0, 0.0, 0.0)):
    return tuple(x) if isinstance(x, tuple) and len(x) == 3 and all(abs(t) < 1.0e12 for t in x) else default


def seconds(v):
    return number(v[0] / v[1]) if isinstance(v, tuple) and len(v) == 2 and v[1] else 0.0


def link(v):
    return bytes(v[6:]) if isinstance(v, memoryview) and len(v) == 14 and v[:6] == b"alias2" else None


def array(view, count, integral=False):
    if not isinstance(view, memoryview) or not view or count <= 0:
        raise ValueError("网格数组无效")
    size, rem = divmod(len(view) - 1, count)
    choices = {1: ">u1", 2: ">u2", 4: ">i4", 8: ">i8"} if integral else {4: ">f4", 8: ">f8"}
    if rem or size not in choices:
        raise ValueError("不支持此网格数组格式")
    return np.frombuffer(view[1:], dtype=choices[size], count=count)


def legacy_mesh(vertices, faces, uv):
    if len(vertices) % 12 or len(vertices) // 12 > MAX_POINTS:
        raise ValueError("旧版顶点数量无效")
    xyz = np.frombuffer(vertices, ">f4").reshape(-1, 3)
    if not np.isfinite(xyz).all() or (len(xyz) and np.abs(xyz).max() >= 1.0e12):
        raise ValueError("顶点坐标无效")
    if faces is None:
        return xyz, None, None
    if len(faces) < 4:
        raise ValueError("旧版面索引损坏")
    small = LENGTH.unpack_from(faces)[0] == 1
    stride = 8 if small else 16
    if (len(faces) - 4) % stride or (len(faces) - 4) // stride > MAX_FACES:
        raise ValueError("旧版面数量无效")
    idx = np.frombuffer(faces[4:], ">u2" if small else ">u4").reshape(-1, 4)
    if not len(idx) or idx.max() >= len(xyz):
        raise ValueError("旧版面索引无效")
    data = None
    if uv is not None and len(uv) == len(idx) * 48:
        verts = np.frombuffer(uv, ">f4").reshape(-1, 4, 3)
        if np.isfinite(verts).all():
            data = verts[:, :, :2]
    return xyz, idx, data


def geometry(tags):
    parts = {v.tag: v.get(v.tag).values() for v in tags if v.tag in (5600, 5604, 5671)}
    if parts.get(5600) and isinstance(parts[5600][0], memoryview):
        faces = parts.get(5604) or [None]
        uv = parts.get(5671) or []
        return legacy_mesh(
            parts[5600][0], faces[0], uv[1] if len(uv) > 1 and isinstance(uv[1], memoryview) else None
        )

    def fetch(k, limit):
        part = parts.get(k, [])
        if not part:
            return 0, []
        if not isinstance(part[0], int) or not 0 <= part[0] <= limit:
            raise ValueError("网格元素数量无效")
        return part[0], [v for v in part[1:] if isinstance(v, memoryview)]

    n, coords = fetch(5600, MAX_POINTS)
    if not n:
        return None
    if len(coords) != 3:
        raise ValueError("缺少顶点坐标")
    xyz = np.stack([array(x, n) for x in coords], axis=1)
    if not np.isfinite(xyz).all() or np.abs(xyz).max() >= 1.0e12:
        raise ValueError("顶点坐标无效")
    m, indices = fetch(5604, MAX_FACES)
    if not m:
        return xyz, None, None
    if len(indices) != 4:
        raise ValueError("缺少面顶点索引")
    faces = np.stack([array(x, m, True) for x in indices], axis=1)
    if faces.min() < 0 or faces.max() >= n:
        raise ValueError("面索引超出顶点数量")
    nuv, uv = fetch(5671, MAX_FACES)
    uvs = None
    if nuv == m and len(uv) == 1 and len(uv[0]) in (m * 32 + 1, m * 64 + 1):
        # U,V corners are interleaved in the polygon tag.
        uvs = array(uv[0], m * 8).reshape(m, 4, 2)
        if not np.isfinite(uvs).all():
            uvs = None
    return xyz, faces, uvs


@dataclass
class Item:
    name: str
    kind: int
    position: tuple
    scale: tuple
    rotation: tuple
    properties: dict
    parent: int
    material: bytes | None
    mesh: tuple | None
    visible: bool
    identity: bytes | None
    smooth: float = 0.0
    tracks: dict = field(default_factory=dict)


@dataclass
class Document:
    objects: list = field(default_factory=list)
    colors: dict = field(default_factory=dict)
    skipped: set = field(default_factory=set)
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    duration: float = 0.0


def tracks(node, kind, doc):
    """Read scalar tracks by parameter id, independent of the localized label."""
    channels = {}
    for track in node.members(110417):
        path = track.get(110414, 1).values()
        if len(path) < 2:
            continue
        prop = path[1]
        if prop in (903, 904, 905) and len(path) >= 5 and path[4] in (1000, 1001, 1002):
            axis = int(path[4]) - 1000
            channel = {903: "P", 904: "R", 905: "S"}[prop]
        elif (kind, prop) in ((5103, 500), (5102, 90001)):
            axis, channel = 0, "T"
        else:
            continue
        frames = {}
        curve = track.get(110418, 5351)
        for key in curve.get(110419).members():
            raw = key.get(110416).values()
            if len(raw) < 7:
                continue
            t = seconds(raw[0])
            if not -1048573 < t * doc.fps < 1048573:
                continue
            frames[t] = (
                t,
                number(raw[3]),
                seconds(raw[1]),
                number(raw[4]),
                seconds(raw[2]),
                number(raw[5]),
                int(number(raw[6])),
            )
            doc.duration = max(doc.duration, t)
        if frames:
            channels[channel, axis] = sorted(frames.values())
    return channels


def read(buffer):
    root = chunks(buffer)
    doc = Document()
    render = root.members(110106)
    if render:
        settings = render[0].properties()
        doc.width = int(np.clip(number(settings.get(5008), 1920), 4, 16384))
        doc.height = int(np.clip(number(settings.get(5009), 1080), 4, 16384))
        doc.fps = float(np.clip(number(settings.get(5020), 30.0), 1.0, 240.0))
        doc.duration = max(0.0, seconds(settings.get(5018)))
    for mat in root.members(110308):
        key = mat.link()
        if key is None:
            continue
        d = mat.properties()
        color = vector(d.get(2100), (0.65, 0.65, 0.65))
        gain = number(d.get(2101), 1.0)
        doc.colors[key] = (mat.name("材质"), tuple(max(0.0, min(1.0, x * gain)) for x in color))

    def visit(node, parent, material=None):
        if len(doc.objects) >= MAX_OBJECTS:
            raise ValueError("场景物体过多")
        info = node.get(110064).values()
        kind = info[0] if info and isinstance(info[0], int) else node.tag
        raw = node.get(110052).values()
        if len(raw) < 3:
            raise ValueError("缺少物体变换")
        title = node.name(NAMES.get(kind, "物体"))
        opts = node.properties()
        tags = node.members(110108)
        if kind == 5102 and not info:
            info = [kind, 0, title, *node.get(kind).values()]
        if kind == 5102 and len(info) >= 7:
            opts.setdefault(90000, tuple(number(x, 1.0) for x in info[3:6]))
            opts.setdefault(90001, number(info[6], 1.0))
            if len(info) > 8:
                opts.setdefault(90002, number(info[8]))
        for tag in tags:
            if tag.tag == 5691:
                doc.skipped.add("脚本标签")
            if tag.tag == 5616:
                material = link(tag.properties().get(1010)) or material
        geom = geometry(tags)
        children = node.members() or node.members(110107)
        # Generator caches may contain an already evaluated mesh. Prefer it over
        # approximating beveled solids or invoking the creator of the cache.
        cache = node.get(110052).members(110063)
        if not geom and len(cache) == 1 and cache[0].get(110064).items[:1] == [5100]:
            geom = geometry(cache[0].members(110108))
        smooth = 0.0
        for tag in tags:
            if tag.tag == 5612:
                phong = tag.properties()
                smooth = number(phong.get(1002), 0.69813) if number(phong.get(1001), 1) else np.pi
        if kind not in NAMES and not geom:
            title_zh = {
                5105: "天空",
                5122: "背景",
                1025800: "脚本",
                440000281: "随机场",
                1018544: "克隆",
                5143: "包裹",
            }.get(kind, f"物体 {kind}")
            doc.skipped.add(title_zh)
        index = len(doc.objects)
        doc.objects.append(
            Item(
                title,
                kind,
                vector(raw[0]),
                vector(raw[1], (1.0, 1.0, 1.0)),
                vector(raw[2]),
                opts,
                parent,
                material,
                geom,
                len(raw) < 5 or isinstance(raw[3], tuple) or raw[4] != 1,
                node.link(),
                smooth,
                tracks(node, kind, doc),
            )
        )
        for child in children:
            visit(child, index, material)

    for obj in root.members(110107):
        visit(obj, -1)
    if not doc.objects:
        raise ValueError("没有可读取的 C4D 物体")
    return doc


def load(path):
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("场景文件超过读取上限")
    return read(path.read_bytes())
