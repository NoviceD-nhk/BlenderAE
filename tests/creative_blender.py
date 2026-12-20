"""Sample generated shadows, holdouts, motion and editable utility stacks."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import deform, materials, paths

p = FrameProbe("creative")
p.image(0.8, 0.4, 0.2, ((p.x > 0.25) & (p.x < 0.75) & (p.y > 0.55) & (p.y < 0.81)))
p.add("P05.31")
a = p.render()
assert np.allclose(a[48, 60], (0.8, 0.4, 0.2, 1), atol=0.03)
assert a[39, 60, :3].max() < 0.02 and a[39, 60, 3] > 0.98
assert a[27, 60, 0] > 0.93 and a[27, 60, 2] < 0.03
assert a[16, 60, 2] > 0.5 and a[9, 60, 3] < 0.03
p.clear()
p.add("P05.16")
a = p.render()
assert a[39, 60, 3] > 0.14 and a[39, 60, 0] > 0.22
p.clear()
p.add("P05.15")
a = p.render()
assert a[:, :, 3].sum() > 800
p.image()
for code in ("P05.19", "P05.20"):
    p.add(code)
    a = p.render()
    assert 0.068 < a[..., 3].mean() < 0.146
    assert a[58, 94, 3] > 0.99 and a[40, 64, 3] < 0.03
    p.clear()
p.image()
for code in ("P05.21", "P05.24"):
    p.scene.frame_set(0)
    n = p.add(code)
    assert paths.indices(n) == (0, 1, 2, 3)
    assert not materials.effects(p.row.obj)
    ctrl = dict(paths.channels(p.row.obj))
    assert not ctrl["mask:0"].times()
    assert ctrl["mask:p2:handle:2"].times() == [0, 90, 179]
    a, b, c = p.render(0), p.render(90), p.render(179)
    print("SCOOP", code, a[..., 3].mean(), abs(a[..., 3] - b[..., 3]).mean(), flush=True)
    assert abs(a[..., 3] - b[..., 3]).mean() > 0.01
    assert abs(a[..., 3] - c[..., 3]).mean() < 0.002
    assert 0.18 < a[..., 3].mean() < 0.35
    assert (a[40, 5, 3] > 0.8) == (code == "P05.21")
    assert (a[5, 64, 3] > 0.8) == (code == "P05.24")
    deform.remove(p.row, "ALL_MASKS")
    assert not deform.mask_node(p.row.obj)
p.scene.frame_set(0)
base = p.render()
for i in [0, 1, 2, 18, 25, 26]:
    p.add(f"P05.{i:02}")
    a = p.render()
    print("difference", i, abs(a - base).mean(), flush=True)
    assert abs(a - base).mean() > 0.002
    if i in (25, 26):
        assert abs(a[61:72] - base[61:72]).mean() < 0.002
    if i == 18:
        assert np.allclose(a, p.render(1), atol=0.03)
        assert abs(p.render(6) - a).mean() > 0.005
    p.clear()
p.scene.frame_set(0)
for code in ("P06.00", "P07.07", "P07.08", "P07.09", "P07.12", "P07.14", "P14.12", "P34.08"):
    fx = p.add(code)
    a = p.render()
    if code == "P07.09":
        stack = materials.effects(p.row.obj)
        assert [n["kind"] for n in stack] == ["KEYLIGHT", "KEY_CLEAN", "SPILL"]
        assert stack[-1].mute and stack[0].inputs["视图"].default_value == 10
    elif code == "P07.14":
        assert np.allclose(a[9:-9, 9:-9, 3], 1, atol=0.01)
    elif code == "P34.08":
        assert np.abs(a - p.render(48)).mean() > 0.03
    else:
        assert abs(a - base).max() > 0.005
    p.clear()
p.finish("creative")
