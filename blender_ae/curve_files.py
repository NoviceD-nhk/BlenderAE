# SPDX-License-Identifier: GPL-3.0-or-later
"""Photoshop Curves and Arbitrary Map interchange (big-endian ACV, byte AMP)."""

from pathlib import Path
from struct import pack, unpack_from

import bpy
import numpy as np
from bpy.props import BoolProperty, StringProperty

from . import curve_motion as cm
from . import materials, tonality

LINE = ((0.0, 0.0), (1.0, 1.0))
RAMP = np.arange(256, dtype=np.uint8)


def tables(data):
    count, tail = divmod(len(data), 256)
    if tail or not 1 <= count <= 5:
        raise ValueError("AMP 文件应含 1 至 5 张完整的 256 级映射表")
    maps = np.frombuffer(data, dtype=np.uint8).reshape(count, 256)
    out = np.tile(RAMP, (5, 1))
    # Exactly three tables are R, G, B. Otherwise the first one is
    # the composite followed by each individual channel in order.
    first = 1 if count == 3 else 0
    out[first : first + count] = maps
    return out


def decode(data):
    pos = 0

    def number():
        nonlocal pos
        if pos + 2 > len(data):
            raise ValueError("ACV 曲线数据不完整")
        value = unpack_from(">H", data, pos)[0]
        pos += 2
        return value

    version, entry = number(), number()
    if version == 1:
        indices = [i for i in range(16) if entry & (1 << i)]
    elif version == 4 and entry <= 17:
        indices = list(range(entry))
    else:
        raise ValueError("只支持版本 1 或 4 的 ACV 文件")
    if not indices or max(indices) > 4:
        raise ValueError("请选择含有 RGB 或 Alpha 通道的 ACV 文件，最多 5 条曲线")
    result = [LINE] * 5
    for i in indices:
        length = number()
        if not 2 <= length <= 19:
            raise ValueError("ACV 的每条曲线需要 2 至 19 个控制点")
        points = []
        prev = -1
        for _ in range(length):
            y, x = number(), number()
            if max(x, y) > 255 or x <= prev:
                raise ValueError("ACV 坐标须在 0 至 255，输入亮度须递增")
            prev = x
            points.append((x / 255, y / 255))
        result[i] = tuple(points)
    return result


def path_for(filename):
    path = Path(bpy.path.abspath(str(filename)))
    if path.suffix.lower() not in {".amp", ".acv"}:
        raise ValueError("请选择 .acv 曲线或 .amp 映射文件")
    return path


def read(filename):
    path = path_for(filename)
    with path.open("rb") as f:
        data = f.read(65537)
    if len(data) > 65536:
        raise ValueError("曲线文件过大")
    if path.suffix.lower() == ".acv":
        return decode(data)
    return [
        LINE if np.array_equal(row, RAMP) else tuple(zip(RAMP / 255, row / 255)) for row in tables(data)
    ]


def quant(v):
    return int(min(1.0, max(0.0, v)) * 255 + 0.5)


def points(t, i):
    return [(quant(p.location.y), quant(p.location.x)) for p in tonality.curve(t, i)[1].points]


def encode(t):
    arrays = [points(t, i) for i in range(tonality.rgb_count(t))]
    if len(arrays) == 5 and arrays[-1] == [(0, 0), (255, 255)]:
        arrays.pop()
    parts = [pack(">HH", 4, len(arrays))]
    for pairs in arrays:
        if len(pairs) > 19 or any(a[1] >= b[1] for a, b in zip(pairs, pairs[1:])):
            raise ValueError("ACV 最多保存 19 个不同亮度的控制点，请改用 AMP 格式")
        parts.append(pack(">H", len(pairs)))
        parts.extend(pack(">HH", y, x) for y, x in pairs)
    return b"".join(parts)


def encode_amp(t):
    arrays = [bytes(map(quant, cm.response(t, i))) for i in range(tonality.rgb_count(t))]
    if len(arrays) == 5 and arrays[-1] == bytes(RAMP):
        arrays.pop()
    return b"".join(arrays)


def save(t, filename):
    path = path_for(filename)
    data = encode(t) if path.suffix.lower() == ".acv" else encode_amp(t)
    path.write_bytes(data)


def load(n, filename, frame):
    data = read(filename)
    t = n.node_tree
    # Validate the complete file and both native nodes before mutating a channel.
    for i in range(tonality.rgb_count(t)):
        tonality.curve(t, i)
    for i, values in enumerate(data[: tonality.rgb_count(t)]):
        cm.replace(t, i, values, "VECTOR" if len(values) == 256 else "AUTO", frame)
        n[cm.ACTIVE + str(i)] = 0
    n["bae_pencil"] = Path(filename).suffix.lower() == ".amp"


def effect(ctx, uid, fx):
    row = ctx.scene.bae.layers.get(uid)
    if row and not row.locked and row.obj:
        for n in materials.effects(row.obj):
            if n.get("bae_fx") == fx and tonality.registered(n.node_tree):
                return n
    raise ValueError("未找到可编辑的曲线效果")


class BAE_OT_curve_file(bpy.types.Operator):
    bl_idname = "bae.curve_file"
    bl_label = "曲线文件"
    bl_options = {"UNDO"}
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(default="*.acv;*.amp", options={"SKIP_SAVE", "HIDDEN"})
    uid: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    fx: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    saving: BoolProperty(default=False, options={"SKIP_SAVE", "HIDDEN"})
    check_existing: BoolProperty(default=True, options={"SKIP_SAVE", "HIDDEN"})

    def invoke(self, ctx, event):
        self.check_existing = self.saving
        if self.saving:
            try:
                n = effect(ctx, self.uid, self.fx)
                encode(n.node_tree)
                self.filepath = "曲线.acv"
            except ValueError:
                self.filepath = "曲线.amp"
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        from .dialogs import finish

        try:
            n = effect(ctx, self.uid, self.fx)
            if self.saving:
                save(n.node_tree, self.filepath)
            else:
                load(n, self.filepath, ctx.scene.frame_current_final)
                finish(ctx, sync=False)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({"WARNING"}, str(exc) if isinstance(exc, ValueError) else "曲线文件读写失败")
            return {"CANCELLED"}
        return {"FINISHED"}
