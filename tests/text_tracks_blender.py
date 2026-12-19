"""Typography follows a real curve's length, tangent and animated controls."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials

p = FrameProbe("text_tracks", 416, 234, 4)
s = p.scene
p.row = engine.create(s, "TEXT", text="Motion 路径", color=(0.9, 0.88, 0.73, 1))
obj = p.row.obj
original = p.render()


def controls(m, **settings):
    for _, h in materials.mod_controls(m):
        if h.label in settings:
            h.set(0, settings[h.label])


def width(ar):
    x = np.where(ar[..., 3] > 0.1)[1]
    return np.ptp(x) if x.size else 0


for n in range(40):
    s.frame_set(0)
    code = f"P25.{n:02d}"
    m = catalog.apply(s, p.row, code)
    assert m.node_group.nodes.get("BA.Route")
    assert all(link.is_valid for link in m.node_group.links)
    t = round(next(materials.mod_controls(m))[1].times()[-1])
    a = p.render(round(0.33 * t))
    b = p.render(round(0.5 * t))
    print("track", code, width(a), width(b), abs(a - b).mean(), flush=True)
    assert max(width(a), width(b)) > 12 and np.abs(a - b).mean() > 0.0001, code
    if n in {24, 35}:
        assert width(b) > 110, code
    if n in {4, 11, 16, 24, 28, 38}:
        controls(m, 路径影响=0)
        base = p.render(round(0.5 * t))
        assert np.abs(base - original).mean() < 0.0005, code
        controls(m, 路径影响=100)
    if n == 24:
        forward = p.render(0)
        controls(m, 反向运动=1)
        assert abs(forward - p.render(t)).mean() < 0.001
        controls(m, 反向运动=0, 随路径旋转=0)
        assert abs(b - p.render(round(t * 0.5))).mean() > 0.002
        controls(m, 起始边距=-0.75)
        assert abs(forward - p.render(0)).mean() > 0.001
    if n == 38:
        assert abs(p.render(0) - p.render(t)).mean() < 0.0005
    materials.change(obj, "m:" + m.name, "delete")
assert not obj.modifiers[:]
assert abs(p.render() - original).mean() < 0.0005
p.finish("text_tracks")
