# SPDX-License-Identifier: GPL-3.0-or-later
"""Baked Blender examples. Only visible pages enter the bounded GPU cache."""

import json
import zlib
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader

from . import audition

PATH = Path(__file__).with_name("previews.dat")
W, H, COLS = 96, 54, 16
SMALL = H // 2
cursor = {}
_shader = None
CONTROL_ICONS = {
    "E08.00": "ORIENTATION_GLOBAL",
    "E08.01": "UI_SPIN",
    "E08.02": "CHECKMARK",
    "E08.03": "COLOR",
    "E08.04": "DOWNARROW_HLT",
    "E08.05": "UI_STAGGER",
    "E08.06": "PIVOT_CURSOR",
    "E08.07": "UI_CONTROLS",
    "P04.08": "UI_ANCHOR",
    "P04.24": "MOD_NOISE",
    "P04.25": "UI_GRAPH",
    "P04.26": "DRIVER_DISTANCE",
    "P07.13": "UI_EYEDROPPER",
    "P08.54": "UI_MOVE",
}


@lru_cache(maxsize=1)
def header():
    if not PATH.is_file():
        return {}, []
    with PATH.open("rb") as f:
        line = f.readline()
    data = json.loads(line)
    if data["version"] != 1:
        return {}, []
    return data["index"], [(offset + len(line), length, rows) for offset, length, rows in data["pages"]]


def index():
    return header()[0]


def decode(page):
    offset, length, rows = header()[1][page]
    with PATH.open("rb") as f:
        f.seek(offset)
        raw = zlib.decompress(f.read(length))
    delta = np.frombuffer(raw, np.uint8).reshape(rows, H, COLS, W, 3)
    return delta.cumsum(axis=3, dtype=np.uint8)


@lru_cache(maxsize=8)
def atlas(page):
    rgb = decode(page)
    rows = rgb.shape[0]
    # Small versions avoid aliasing fine text and texture at standard list row height.
    thumb = rgb.reshape(rows, SMALL, 2, COLS, W // 2, 2, 3).mean((2, 5), dtype=np.float32)
    texels = np.zeros((rows, H + SMALL, COLS, W, 4), np.float32)
    texels[:, :H, :, :, :3] = rgb
    texels[:, H:, :, : W // 2, :3] = thumb
    texels[..., :3] *= 1 / 255
    texels[..., 3] = 1
    height = rows * (H + SMALL)
    texture = gpu.types.GPUTexture(
        (W * COLS, height), format="RGBA8", data=gpu.types.Buffer("FLOAT", texels.size, texels.ravel())
    )
    return texture


def draw(cards):
    global _shader
    if not cards:
        return
    if _shader is None:
        _shader = gpu.shader.from_builtin("IMAGE_COLOR")
    batches = defaultdict(lambda: ([], []))
    records, pages = header()
    for code, idx, x, y, r, b in cards:
        page, start, poster, *times = records[code]
        frame = poster if idx is None else max(0, min(len(times) - 1, idx))
        row, col = divmod(start + frame, COLS)
        width, height = W * COLS, pages[page][2] * (H + SMALL)
        small = r - x <= W // 2
        dx, dy = (W // 2, SMALL) if small else (W, H)
        top = row * (H + SMALL) + (H if small else 0)
        left = col * W
        u, v = (left + 0.5) / width, (top + 0.5) / height
        s, t = (left + dx - 0.5) / width, (top + dy - 0.5) / height
        pos, uv = batches[page]
        pos.extend(((x, y), (x, b), (r, b), (x, y), (r, b), (r, y)))
        uv.extend(((u, v), (u, t), (s, t), (u, v), (s, t), (s, v)))
    _shader.bind()
    _shader.uniform_float("color", (1.0, 1.0, 1.0, 1.0))
    for page, (pos, uv) in batches.items():
        _shader.uniform_sampler("image", atlas(page))
        batch_for_shader(_shader, "TRIS", {"pos": pos, "texCoord": uv}).draw(_shader)


def shutdown():
    global _shader
    cursor.clear()
    audition.shutdown()
    _shader = None
    atlas.cache_clear()
    header.cache_clear()


def move(c, cmd, x):
    """Read-only hover state. Do not disturb the scene, selection or undo history."""
    if not getattr(c, "sample_open", False) or cmd[:1] not in {
        ("effect",),
        ("catalog_info",),
        ("sample_seek",),
    }:
        return False
    key = cmd[1]
    old = cursor.get(c.id)
    record = index().get(key)
    idx = None
    anchor = x
    if record and (cmd[0] == "sample_seek" or old and old[0] == key):
        seek = cmd[0] == "sample_seek"
        if old and old[0] == key:
            anchor = old[2]
        if seek or abs(anchor - x) > 3 or old and old[1] is not None:
            count = len(record) - 3
            fraction = (x - 9) / 96 if seek else (x - 12) / max(c.width - 24, 1)
            idx = max(0, min(count - 1, int(fraction * count)))
    new = (key, idx, anchor)
    cursor[c.id] = new
    return old != new


def detail(c, y, groups, p, state):
    from . import catalog
    from .canvas import BLUE, BORDER, DIM, QUIET, TEXT

    entries = {k: (name, cat, symbol) for cat, items in groups.items() for k, name, symbol in items}
    if not entries:
        c.sample_open = False
        return y
    key, idx, _ = cursor.get(c.id, ("", None, 0))
    if key not in entries or key not in c.library_order:
        choices = c.library_order or list(entries)
        key = (
            p.library_anchor
            if p.library_anchor in choices
            else next(
                (k for k in choices if k in index() or k in catalog.VECTORS or k in catalog.AUDIO),
                choices[0],
            )
        )
        idx = None
    name, cat, symbol = entries[key]
    rec = index().get(key)
    count = None
    c.preview_key = key
    c.rect(0, y, c.width, 65, "232323")
    c.rect(8, y + 4, 98, 56, BORDER)
    if rec:
        _, _, poster, *times = rec
        count = len(times)
        idx = poster if idx is None else min(count - 1, idx)
        c.swatch(57, y + 32, key, idx, 96)
        if count > 1:
            c.hit(9, y + 5, 96, 54, "sample_seek", key)
            for i in range(count):
                c.rect(9 + i * 96 / count, y + 60, 96 / count - 1, 1.45, BLUE if i == idx else "454545")
        c.preview_index = idx
    elif key in catalog.VECTORS:
        c.icon(57, y + 32, key, "ffffff", 46)
    elif key in CONTROL_ICONS:
        c.icon(57, y + 32, CONTROL_ICONS[key], TEXT, 34)
    elif key in catalog.AUDIO:
        audition.detail(c, y, key)
    elif symbol == "SHADERFX":
        c.label(57, y + 32, "fx", DIM, 19, align="CENTER")
    else:
        c.icon(57, y + 32, symbol, DIM, 32)
    width = c.width - 120
    c.label(114, y + 14, name, TEXT, 11.0, width)
    c.label(114, y + 31, cat, DIM, 10.1, width)
    if key in catalog.AUDIO:
        c.rect(0, y + 64, c.width, 0.7, BORDER)
        return y + 68
    if count and count > 1:
        info = f"第 {times[idx]} 帧   {idx + 1} / {count}"
    elif count:
        info = "效果示例"
    elif key in CONTROL_ICONS:
        info = "表达式控制" if key.startswith("P") else "可链接到图层属性"
    else:
        info = state.get(key) or "图层效果"
    c.label(114, y + 48, info, BLUE if count and count > 1 else QUIET, 10.0, width)
    c.rect(0, y + 64, c.width, 0.7, BORDER)
    return y + 68
