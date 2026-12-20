# SPDX-License-Identifier: GPL-3.0-or-later
"""Read Adobe Swatch Exchange groups as sRGB. No external application required."""

import math
import struct
from pathlib import Path


def clip(v):
    return min(1.0, max(0.0, v))


def encode(c):
    c = clip(c)
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def decode(c):
    c = clip(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hexcode(values):
    return "".join(f"{round(clip(c) * 255):02X}" for c in values)


def lab_rgb(light, a, b):
    # Lab D50 via Bradford-adapted XYZ to linear sRGB.
    def curve(x):
        return x**3 if x > 6 / 29 else (x - 4 / 29) * (108 / 841)

    f = (100 * light + 16) / 116
    x, y, z = 0.96422 * curve(f + a / 500), curve(f), 0.82521 * curve(f - b / 200)
    return tuple(
        map(
            encode,
            (
                3.133856 * x - 1.616867 * y - 0.490615 * z,
                -0.978768 * x + 1.916142 * y + 0.033454 * z,
                0.071945 * x - 0.228991 * y + 1.405243 * z,
            ),
        )
    )


def blocks(data, basename):
    if len(data) < 12 or data[:4] != b"ASEF":
        raise ValueError("请选择 ASE 色板")
    major, minor, n = struct.unpack_from(">HHI", data, 4)
    if major != 1 or n > 100000:
        raise ValueError("无法读取此版本或大小的色板")
    groups = []
    stack = []
    off = 12
    for _ in range(n):
        if off + 6 > len(data):
            raise ValueError("色板文件不完整")
        kind, length = struct.unpack_from(">HI", data, off)
        off += 6
        if off + length > len(data):
            raise ValueError("色板数据不完整")
        buf = data[off : off + length]
        off += length
        if kind == 0xC002:
            if stack:
                stack.pop()
            continue
        if kind not in (0xC001, 1):
            continue
        if len(buf) < 2:
            raise ValueError("色板名称不完整")
        count = struct.unpack_from(">H", buf, 0)[0]
        skip = 2 + count * 2
        if skip > len(buf):
            raise ValueError("色板名称不完整")
        label = buf[2:skip].decode("utf-16-be", errors="replace").rstrip("\0")
        if kind == 0xC001:
            stack.append(label.strip() or basename)
            continue
        model = buf[skip : skip + 4].strip().upper()
        count = {b"RGB": 3, b"CMYK": 4, b"GRAY": 1, b"LAB": 3}.get(model)
        if not count:
            continue
        if skip + 4 + count * 4 + 2 > len(buf):
            raise ValueError("色值不完整")
        values = struct.unpack_from(f">{count}f", buf, skip + 4)
        if not all(map(math.isfinite, values)):
            continue
        if model == b"GRAY":
            rgb = values * 3
        elif model == b"CMYK":
            rgb = tuple((1 - clip(v)) * (1 - clip(values[3])) for v in values[:3])
        elif model == b"LAB":
            rgb = lab_rgb(*values)
        else:
            rgb = values
        title = stack[-1] if stack else basename
        if not groups or title != groups[-1]["label"]:
            groups.append({"label": title, "colors": []})
        groups[-1]["colors"].append(hexcode(rgb))
    if not groups:
        raise ValueError("色板中没有可用的颜色")
    return groups


def load(path):
    file = Path(path)
    if file.stat().st_size > 32 * 1024**2:
        raise ValueError("请选择小于 32 MB 的色板")
    return blocks(file.read_bytes(), file.stem)
