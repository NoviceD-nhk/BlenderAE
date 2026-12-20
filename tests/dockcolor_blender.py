# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import struct

import bpy
import numpy as np
from frame_probe import FrameProbe

from blender_ae import ase, engine, model
from blender_ae import motion_color as color
from blender_ae import motion_ink as ink


def block(kind, content):
    return struct.pack(">HI", kind, len(content)) + content


def label(name):
    return struct.pack(">H", len(name) + 1) + name.encode("utf-16-be") + b"\x00\x00"


def swatch(name, model, *parts):
    return block(1, label(name) + model.encode("ascii") + struct.pack(f">{len(parts)}fH", *parts, 0))


buf = (
    struct.pack(">4sHHI", b"ASEF", 1, 0, 6)
    + block(0xC001, label("测试"))
    + swatch("蓝", "RGB ", 0.0, 0.5, 1.0)
    + swatch("黑", "CMYK", 0.0, 0.0, 0.0, 1.0)
    + swatch("白", "LAB ", 1.0, 0.0, 0.0)
    + swatch("灰", "Gray", 0.5)
    + block(0xC002, b"")
)
pal = ase.blocks(buf, "默认")
assert pal == [{"label": "测试", "colors": ["0080FF", "000000", "FFFFFF", "808080"]}], pal
for i in range(0, len(buf), 5):
    try:
        ase.blocks(buf[:i], "错误")
    except ValueError:
        pass
    else:
        assert False
p = FrameProbe("dockcolor", 256, 144, 6)
s = p.scene
ls = s.bae.layers
ctx = bpy.context


def op(*args):
    return color.action(ctx, *args)


for kind in ("RECT", "TEXT"):
    r = engine.create(s, kind, text="R", color=(1.0, 0.0, 0.0, 1.0))
    if kind == "TEXT":
        r.obj.data.size = 2.5
    model.select(s, r)
    op("target", "STROKE")
    op("set", "00FF00")
    a = p.render(0)
    print(kind, np.sum(a[:, :, 1] > 0.1), np.sum(a[:, :, 0] > 0.1), flush=True)
    assert a[:, :, 1].sum() > 50 and a[:, :, 0].sum() > 240
    op("swap")
    b = p.render(0)
    assert abs(b[:, :, 1].sum() - a[:, :, 0].sum()) < 10
    op("target", "FILL")
    op("set", "#24519f")
    op("save")
    assert color.palettes(s.bae)[0]["colors"][-1] == "24519F"
    op("set", "00ffff")
    op("swatch", 12)
    op("remove", 12)
    assert len(color.palettes(s.bae)[0]["colors"]) == 12
    assert np.allclose(r.obj.color[:], color.rgba("24519f"))
    d = color.Drag(s, ("motion_color_drag", 3, 0, 0, 100))
    d.move(s, 45, 0)
    assert abs(r.obj.color[3] - 0.45) < 0.0001
    d.restore(s)
    assert r.obj.color[3] == 1
    engine.delete(s, r)
r = p.image()
op("target", "FILL")
op("set", "F0F")
a = p.render(0)
print("图片填充", a[72, 128], ink.active(s)[1])
assert a[72, 128, 0] > 0.95 and a[72, 128, 1] < 0.02 and a[72, 128, 2] > 0.95
p.finish("dockcolor")
