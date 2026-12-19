# SPDX-License-Identifier: GPL-3.0-or-later
"""An imported hand, two clipped paint layers and an ordinary lower background."""

import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    blending,
    compositions,
    deform,
    engine,
    flat,
    layer_stack,
    mixmath,
)

p = FrameProbe("clipping", 96, 64, 4)
s = p.scene


def pack(fmt, *values):
    return struct.pack(">" + fmt, *values)


def chunk(data):
    return pack("I", len(data)) + data


def psd(path):
    header = pack("4sH6sHIIHH", b"8BPS", 1, b"", 3, 64, 96, 8, 3)
    records, body = bytearray(), bytearray()
    for i, (name, mode, clip, color) in enumerate(
        (
            ("背景", b"norm", 0, (230, 50, 90, 255)),
            ("手掌", b"scrn", 0, (120, 210, 155, 102)),
            ("指节", b"mul ", 1, (222, 70, 175, 140)),
            ("高光", b"scrn", 1, (23, 95, 205, 160)),
        )
    ):
        records.extend(pack("iiiiH", 0, 0, 64, 96, 4))
        for key, value in enumerate(color):
            raw = bytes([value]) * 96 * 64
            if key == 3 and i == 1:
                raw = (bytes(32) + bytes([value]) * 32 + bytes([255]) * 32) * 64
            channel = bytes(2) + raw
            body.extend(channel)
            records.extend(pack("hI", key if key < 3 else -1, len(channel)))
        extra = chunk(b"") * 2 + bytes(4) + b"8BIMluni" + chunk(pack("I", 2) + name.encode("utf-16-be"))
        records.extend(b"8BIM" + mode + bytes((255, clip, 0, 0)) + chunk(extra))
    info = pack("h", 4) + records + body
    path.write_bytes(header + chunk(b"") * 2 + chunk(chunk(info) + chunk(b"")) + bytes(2 + 96 * 64 * 3))


def linear(*rgb):
    return ((np.array(rgb) / 255 + 0.055) / 1.055) ** 2.4


def screen(a, b):
    return a + b - a * b


def near(actual, expected, tol=0.014):
    assert np.allclose(actual, expected, atol=tol), (actual, expected)


def sample(frame=0):
    v = p.render(frame)[30, [16, 48, 80]]
    print(frame, np.round(v, 3), flush=True)
    return v


path = WORK / "剪贴.psd"
psd(path)
engine.load(s, str(path), 0)
rows = s.bae.layers
assert [(r.blend, r.clipping) for r in rows[:4]] == [
    ("SCREEN", True),
    ("MULTIPLY", True),
    ("SCREEN", False),
    ("NORMAL", False),
]
assert len(mixmath.PSD) == 27 and len(layer_stack.layers(s)) == 4
bg = linear(230, 50, 90)
hand = linear(120, 210, 155)
ink = linear(222, 70, 175)
light = linear(23, 95, 205)
tint = hand * (1 + (ink - 1) * (140 / 255))
rgb = tint + (screen(tint, light) - tint) * (160 / 255)
result = screen(bg, rgb)
v = sample()
near(v[:, :3], np.array([bg, 0.6 * bg + 0.4 * result, result]))
near(v[:, 3], 1)
rows[3].enabled = False
engine.refresh(s)
v = sample()
near(v[:, 3], [0, 0.4, 1])
near(v[1:, :3], rgb)
r = compositions.nest(s, "手部")
assert r.kind == "FLAT" and not layer_stack.current(s)
near(sample(), v, 0.032)
flat.toggle(s, r)
assert r.kind == "COMP" and layer_stack.current(s)
near(sample(), v)
flat.toggle(s, r)
assert r.kind == "FLAT" and not layer_stack.current(s)
near(sample(), v, 0.032)
deform.add_pin(r, (-1, 0), 0)
deform.add_pin(r, (1, 0), 0)
near(sample(), v, 0.032)
engine.delete(s, r)
# Check the AE option Preserve Underlying Transparency on its own.
low = engine.create(s, "SOLID", "下方", size=(10, 8), color=(0.2, 0.7, 0.3, 0.45)).obj
front = engine.create(s, "SOLID", "上方", size=(10, 8), color=(0.8, 0.1, 0.9, 0.3))
front.preserve_alpha = True
engine.refresh(s)
near(sample()[1], [0.38, 0.52, 0.48, 0.45])
front.preserve_alpha = False
blending.set_blend(front.obj, "STENCIL_ALPHA")
front.first = 8
front.end = 18
engine.refresh(s)
early = sample(3)
middle = sample(10)
near(early[1, 3], 0.45)
near(middle[1, 3], 0.135)
# Reuse the real clock after nesting and stretching the matte.
for row in rows:
    row.selected = row.obj is not None and row.kind == "SOLID"
r = compositions.nest(s, "手部边缘")
assert r.kind == "FLAT"
near(sample(3)[1], early[1], 0.035)
near(sample(10)[1], middle[1], 0.035)
p.finish("clipping")
