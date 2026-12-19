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
p.finish("text_ranges")
