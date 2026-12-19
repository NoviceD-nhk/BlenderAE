"""Validate mixed language placement and preserve the editable source."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials, text_motion

p = FrameProbe("text_ranges", 520, 234, 6)
s = p.scene
p.row = engine.create(s, "TEXT", text="Motion设计", color=(0.83, 0.94, 1, 1))
obj = p.row.obj


def add(code):
    s.frame_set(0)
    return catalog.apply(s, p.row, code)


def remove(m):
    materials.change(obj, "m:" + m.name, "delete")


def columns(a):
    return np.where(a[..., 3].max(axis=0) > 0.2)[0]


original = p.render()
m = add("P31.07")
before = p.render(0)
after = p.render(36)
print("suffix", len(columns(before)), len(columns(after)), np.diff(columns(after)).max(), flush=True)
assert abs(original - before).mean() < 0.001
assert columns(after).size > columns(before).size + 40
assert np.diff(columns(after)).max() < 11
assert obj.data.body == "Motion设计"
obj.data.body = "中文"
text_motion.sync(obj)
b = p.render(36)
assert columns(b).size < columns(after).size and np.diff(columns(b)).max() < 11
remove(m)
assert obj.data.body == "中文"
obj.data.body = "Motion设计"
for code in ("P22.17", "P31.13", "P24.06", "P31.20", "P22.02", "P22.11", "P22.01", "P22.07", "P31.08"):
    m = add(code)
    mid = p.render(16)
    end = p.render(36)
    print("range", code, abs(mid - end).mean(), abs(end - original).mean(), flush=True)
    assert abs(mid - end).mean() > 0.0002
    assert abs(end - original).mean() < 0.001
    if code == "P22.17":
        assert columns(mid)[-1] < p.w * 0.6
    remove(m)
# The lines leave in opposite directions at different instants.
obj.data.body = "ABCD\nABCD"
m = add("P24.16")


def horizontal(a):
    h = p.h // 2
    return np.array([columns(r).mean() for r in (a[:h], a[h:])])


ctrl = next(ch for _, ch in materials.mod_controls(m) if ch.label == "水平偏移")
ctrl.set(0, 2.0)
base = horizontal(p.render(0))
early = horizontal(p.render(14)) - base
late = horizontal(p.render(22)) - base
print("incoming", early, late, flush=True)
assert abs(early[0]) < 1 and early[1] < -12
assert abs(late[1]) < 1 and late[0] > 12
assert np.max(abs(horizontal(p.render(36)) - base)) < 1
remove(m)
obj.data.body = "标题"
m = add("P24.16")
assert p.render(18)[..., 3].max() == 0
remove(m)
obj.data.body = "Motion设计"
for code in (
    "P18.06",
    "P18.07",
    "P18.10",
    "P18.18",
    "P18.19",
    "P22.05",
    "P22.08",
    "P22.09",
    "P22.12",
    "P24.11",
    "P24.17",
    "P24.18",
    "P26.14",
    "P26.16",
    "P26.27",
    "P26.29",
    "P31.17",
    "P31.19",
):
    m = add(code)
    mid = p.render(16)
    end = p.render(36)
    print("motion", code, abs(mid - end).mean(), abs(end - original).mean(), flush=True)
    assert abs(mid - end).mean() > 0.00015
    assert abs(end - original).mean() < 0.001
    remove(m)
p.finish("text_ranges")
