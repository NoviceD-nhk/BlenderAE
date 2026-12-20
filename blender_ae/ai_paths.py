# SPDX-License-Identifier: GPL-3.0-or-later
"""Path-only reader for the public PDF page of a compatible Illustrator file.

The Illustrator private data is not an input. Content is tokenized as a data
format. Nothing in the document is run and no external resource is opened.
"""

import math
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import ase

LIMIT = 64 * 1024**2
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
OBJECT = re.compile(rb"(?<!\d)(\d{1,10})\s+(\d{1,5})\s+obj\b")
REF = re.compile(rb"(\d{1,10})\s+\d{1,5}\s+R\b")
NAME = re.compile(rb"/([^\s\[\]()/<>%]+)\s+(\d{1,10})\s+\d{1,5}\s+R\b")
TOKEN = re.compile(
    rb"%[^\n\r]*|\((?:[^\\()]|\\.)*\)|<[0-9a-fA-F\s]*>|/[^\s\[\]{}()<>/%]+|[^\s\[\]{}()<>/%]+|\S"
)
NUM = rb"[-+]?(?:\d+\.?\d*|\.\d+)"


def multiply(a, b):
    p, q, r, s, x, y = a
    u, v, w, z, h, k = b
    return (
        p * u + r * v,
        q * u + s * v,
        p * w + r * z,
        q * w + s * z,
        p * h + r * k + x,
        q * h + s * k + y,
    )


def transform(matrix, x, y):
    p, q, r, s, dx, dy = matrix
    a, b = x * p + y * r + dx, x * q + y * s + dy
    if not max(abs(a), abs(b)) <= 1e8:
        raise ValueError("文件中的路径坐标超出范围")
    return a, b


@dataclass
class Shape:
    paths: list
    rgb: tuple
    width: float = 0.0
    alpha: float = 1.0


def reference(obj, key):
    m = re.search(rb"/" + key + rb"\s+" + REF.pattern, obj)
    return int(m[1]) if m else 0


class Page:
    def __init__(self, source):
        if not source.startswith(b"%PDF-"):
            raise ValueError("请在 Illustrator 中另存 AI，并勾选「创建 PDF 兼容文件」")
        if re.search(rb"/Encrypt(?:\s|<)", source):
            raise ValueError("不支持受保护的文件")
        self.objects = {}
        self.headers = {}
        self.warnings = set()
        self.remaining = LIMIT
        self.cache = {}
        self.paths = []
        self.box = None
        self.steps = 0
        seek = 0
        while m := OBJECT.search(source, seek):
            off = m.end()
            end = source.find(b"endobj", off)
            if end < 0:
                break
            body = source[off:end]
            index = int(m[1])
            self.headers[index] = re.split(rb"\bstream(?:\r\n|\r|\n)", body, maxsplit=1)[0]
            self.objects[index] = body
            seek = end + 6
        for index, head in list(self.headers.items()):
            if not re.search(rb"/Type\s*/ObjStm\b", head):
                continue
            stream = self.read(index)
            size = re.search(rb"/First\s+(\d+)", head)
            if not size:
                continue
            offset = int(size[1])
            refs = [(int(a), offset + int(b)) for a, b in re.findall(rb"(\d+)\s+(\d+)", stream[:offset])]
            for (uid, first), (_, end) in zip(refs, refs[1:] + [(0, len(stream))]):
                self.headers.setdefault(uid, stream[first:end])
        page_id = self.first_page()
        if not page_id:
            raise ValueError("找不到 AI 的兼容画板，请使用 PDF 兼容格式另存")
        page = self.headers[page_id]
        ancestor = page
        resources = {}
        for _ in range(16):
            if not self.box:
                m = re.search(rb"/(?:ArtBox|CropBox|TrimBox|MediaBox)\s*\[([^]]+)\]", ancestor)
                if m:
                    vals = tuple(map(float, re.findall(NUM, m[1])))
                    if len(vals) == 4 and vals[0] < vals[2] and vals[1] < vals[3]:
                        self.box = vals
            if not resources:
                resources = self.names(ancestor)
            ancestor = self.headers.get(reference(ancestor, b"Parent"))
            if not ancestor:
                break
        found = re.search(rb"/Contents\s*(\[[^\]]+\]|\d+\s+\d+\s+R)", page)
        if not found:
            raise ValueError("画板里没有可读的矢量内容")
        ids = [int(m[1]) for m in REF.finditer(found[1])]
        if len(ids) == 1 and self.headers.get(ids[0], b"").lstrip().startswith(b"["):
            ids = [int(m[1]) for m in REF.finditer(self.headers[ids[0]])]
        if sum(len(self.objects.get(i, b"")) for i in ids) > LIMIT:
            raise ValueError("矢量内容过大，请分画板导入")
        content = b"\n".join(self.read(i) for i in ids)
        self.paint(content, resources)
        if not self.paths:
            raise ValueError("没有可拆分的矢量路径。请先把文字转为轮廓，并展开外观")
        if not self.box:
            points = [v[-2:] for e in self.paths for path in e.paths for v in path]
            x, y = zip(*points)
            self.box = (min(x), min(y), max(x), max(y))

    def first_page(self):
        pages = [i for i, h in self.headers.items() if re.search(rb"/Type\s*/Page\b", h)]
        if len(pages) > 1:
            self.warnings.add("仅导入首个画板")
        root = next((h for h in self.headers.values() if re.search(rb"/Type\s*/Catalog\b", h)), b"")
        index = reference(root, b"Pages")
        for _ in range(16):
            if index in pages:
                return index
            group = self.headers.get(index, b"")
            child = re.search(rb"/Kids\s*\[\s*" + REF.pattern, group)
            if not child:
                break
            index = int(child[1])
        return pages[0] if pages else 0

    def names(self, head):
        target = reference(head, b"Resources")
        data = self.headers.get(target, head if b"/Resources" in head else b"")
        sources = [data]
        for key in (b"XObject", b"ExtGState"):
            ref = reference(data, key)
            if ref:
                sources.append(self.headers.get(ref, b""))
        return {key: int(ref) for source in sources for key, ref in NAME.findall(source)}

    def read(self, i):
        if i in self.cache:
            return self.cache[i]
        head = self.headers.get(i, b"")
        body = self.objects.get(i, b"")
        marker = re.match(rb"stream(?:\r\n|\r|\n)", body[len(head) :])
        if not marker:
            return b""
        start = len(head) + marker.end()
        data = body[start : body.rfind(b"endstream")]
        if b"/Filter" in head:
            if not re.search(rb"/Filter\s*(?:\[\s*)?/FlateDecode\b", head):
                self.warnings.add("不支持的压缩内容")
                return b""
            try:
                z = zlib.decompressobj()
                data = z.decompress(data, self.remaining + 1)
                if not z.eof:
                    raise ValueError("路径数据不完整或超出大小限制")
            except zlib.error as exc:
                raise ValueError("无法读取压缩的矢量路径") from exc
        self.remaining -= len(data)
        if self.remaining < 0:
            raise ValueError("矢量内容过大")
        self.cache[i] = data
        return data

    def paint(self, data, names, initial=None, parents=()):
        state = dict(
            initial
            or {
                "ctm": IDENTITY,
                "fill": (0.0, 0.0, 0.0),
                "stroke": (0.0, 0.0, 0.0),
                "width": 1.0,
                "ca": 1.0,
                "CA": 1.0,
            }
        )
        stack = []
        paths = []
        values = []
        last = b""
        skip = False
        for match in TOKEN.finditer(data):
            key = match.group(0)
            if key.startswith((b"%", b"(", b"<", b">")):
                continue
            self.steps += 1
            if self.steps > 1200000:
                raise ValueError("画板中的路径数量过多，请分组导入")
            if key == b"BT":
                self.warnings.add("未转轮廓的文字")
                skip = True
            if key == b"ET":
                skip = False
            if skip:
                continue
            if key.startswith(b"/"):
                last = key[1:]
                continue
            if key[:1] in b"0123456789-+.":
                try:
                    num = float(key)
                except ValueError:
                    continue
                if not math.isfinite(num):
                    raise ValueError("无效的路径数据")
                values.append(num)
                if len(values) > 16:
                    values = values[-16:]
                continue
            v, values = values, []
            ctm = state["ctm"]
            if key == b"q":
                if len(stack) > 512:
                    raise ValueError("画板层级过深")
                stack.append(dict(state))
            elif key == b"Q" and stack:
                state = stack.pop()
            elif key == b"cm" and len(v) == 6:
                state["ctm"] = multiply(ctm, v)
            elif key == b"w" and v:
                state["width"] = abs(v[-1])
            elif key in (b"g", b"G", b"rg", b"RG", b"k", b"K", b"sc", b"SC", b"scn", b"SCN"):
                field = "fill" if key.islower() else "stroke"
                if len(v) == 1:
                    rgb = v * 3
                elif len(v) == 3:
                    rgb = v
                elif len(v) == 4:
                    rgb = [(1 - ase.clip(c)) * (1 - ase.clip(v[3])) for c in v[:3]]
                else:
                    state[field] = None
                    self.warnings.add("图案或专色")
                    continue
                state[field] = tuple(map(ase.decode, rgb))
            elif key == b"gs":
                ref = self.headers.get(names.get(last), b"")
                for opacity in ("ca", "CA"):
                    m = re.search(b"/" + opacity.encode() + rb"\s*(" + NUM + rb")", ref)
                    if m:
                        state[opacity] = ase.clip(float(m[1]))
                if b"/SMask" in ref or b"/BM" in ref and b"/Normal" not in ref:
                    self.warnings.add("复杂混合或蒙版")
            elif key == b"m" and len(v) == 2:
                paths.append([transform(ctm, *v)])
            elif key == b"l" and len(v) == 2 and paths:
                paths[-1].append(transform(ctm, *v))
            elif key in {b"c", b"v", b"y"} and paths and len(v) == (6 if key == b"c" else 4):
                coords = tuple(a for i in range(0, len(v), 2) for a in transform(ctm, *v[i : i + 2]))
                if key == b"v":
                    coords = paths[-1][-1][-2:] + coords
                if key == b"y":
                    coords += coords[-2:]
                paths[-1].append(coords)
            elif key == b"h" and paths and paths[-1][0] != paths[-1][-1][-2:]:
                paths[-1].append(paths[-1][0])
            elif key == b"re" and len(v) == 4:
                x, y, w, h = v
                pts = [
                    transform(ctm, x + i * w, y + j * h)
                    for i, j in ((0, 0), (1, 0), (1, 1), (0, 1), (0, 0))
                ]
                paths.append(pts)
            elif key in (b"n", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s"):
                if paths and key in {b"s", b"b", b"b*"} and paths[-1][0] != paths[-1][-1][-2:]:
                    paths[-1].append(paths[-1][0])
                path = [p for p in paths if len(p) > 1]
                if path:
                    if key not in {b"n", b"S", b"s"} and state["fill"]:
                        self.paths.append(Shape(path, state["fill"], 0.0, state["ca"]))
                    if key not in {b"n", b"f", b"F", b"f*"} and state["stroke"]:
                        width = state["width"] * math.hypot(*ctm[0:2])
                        if not math.isfinite(width):
                            raise ValueError("描边过大")
                        self.paths.append(Shape(path, state["stroke"], max(0.01, width), state["CA"]))
                paths = []
                if len(self.paths) > 2048:
                    raise ValueError("单画板超过 2048 条独立路径，请分组导入")
            elif key == b"Do":
                uid = names.get(last)
                header = self.headers.get(uid, b"")
                if not re.search(rb"/Subtype\s*/Form\b", header):
                    self.warnings.add("嵌入的位图或其他对象")
                    continue
                if uid in parents or len(parents) > 16:
                    raise ValueError("画板内存在无效的嵌套对象")
                child = dict(state)
                if matrix := re.search(rb"/Matrix\s*\[([^]]+)\]", header):
                    tr = tuple(map(float, re.findall(NUM, matrix[1])))
                    if len(tr) == 6:
                        child["ctm"] = multiply(ctm, tr)
                self.paint(self.read(uid), {**names, **self.names(header)}, child, parents + (uid,))
            elif key in {b"W", b"W*"}:
                self.warnings.add("剪切路径")
            elif key == b"sh":
                self.warnings.add("渐变网格")
            elif key == b"BI":
                raise ValueError("画板包含内嵌像素块，请分离位图后导入")


def read(path):
    path = Path(path)
    if path.stat().st_size > 256 * 1024**2:
        raise ValueError("AI 文件过大，请分画板导入")
    return Page(path.read_bytes())
