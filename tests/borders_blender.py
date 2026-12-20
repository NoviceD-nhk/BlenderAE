"""Native footage, bidirectional planar tracking, grid stabilization and key export."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK
from geometry_probe import GeometryProbe

from blender_ae import engine, materials, tracking
from blender_ae.timing import Span

w, h = 288, 162
p = GeometryProbe("borders", w, h, 3)
s = p.scene
rng = np.random.default_rng(9)
texture = rng.integers(2, 254, (h // 3, w // 3, 3), np.uint8).repeat(3, 1).repeat(3, 0)
shifts = [(round(6 * np.sin(0.9 * i)), round(4 * np.sin(0.58 * i))) for i in range(30)]
clip = write_video(
    WORK / "border.avi", [np.roll(texture, (dy, dx), axis=(0, 1)) for dx, dy in shifts], fps=30
)
p.row = engine.load(s, clip)
base = p.frame("border-base", 0)
before = p.frame("border-before", 8)
m = p.effect("E07.35", 方法=1, 结果=2, 取景=1)
result = tracking.analyze(s, p.row, m)

frame = 9
print("shift", shifts[frame], flush=True)
raw = p.frame("edge-empty", frame)
print("gaps", raw[..., 3].mean(), flush=True)
filled = p.frame("edge-fill", frame, 取景=4, 合成输入范围=0.5, 合成边缘羽化=3)
print("filled", filled[..., 3].mean(), "donors", m.node_group.get("bae_donors"), flush=True)
gap = raw[..., 3] < 0.2
print(
    "mae",
    np.abs(filled - base).mean(),
    np.abs(filled[gap] - base[gap]).mean(),
    np.abs(filled[~gap] - base[~gap]).mean(),
    flush=True,
)
assert 0.9 < raw[..., 3].mean() < 0.98
assert filled[..., 3].mean() > 0.998 and 0 < m.node_group["bae_donors"] <= 3
assert abs(filled[gap] - base[gap]).mean() < 0.025
assert abs(filled - base).mean() < 0.006


def options():
    return {c.label for _, c in tracking.visible(list(materials.mod_controls(m)))}


assert "合成边缘羽化" in options() and "最大缩放" not in options()
s.frame_set(0)
assert s.frame_current == 0
assert np.abs(p.frame("edge-back", frame) - filled).mean() < 0.003
cut = p.frame("edge-cut", frame, 合成输入范围=0)
print("cut", cut[..., 3].mean(), flush=True)
assert abs(cut[..., 3].mean() - raw[..., 3].mean()) < 0.003
trim = p.frame("edge-trim", frame, 左侧=12, 底部=7)
assert abs(trim[..., 3].mean() - (1 - 12 / w) * (1 - 10 / h)) < 0.01
p.set(左侧=0, 底部=0, 合成输入范围=0.5)
p.add("E04.06")
inverted = p.frame("edge-invert", frame)
assert np.abs(inverted[gap, :3] - (1 - filled[gap, :3])).mean() < 0.012
p.clear()
copy = engine.duplicate(s, p.row)


def mat(r):
    return materials.tree_for(r.obj)


assert mat(copy).nodes["BA.Edges"].node_tree != mat(p.row).nodes["BA.Edges"].node_tree
engine.delete(s, copy)
uid = "m:" + m.name
materials.change(p.row.obj, uid, "toggle")
assert not mat(p.row).nodes.get("BA.Edges")
assert abs(p.frame("edge-bypass", 8) - before).mean() < 0.001
materials.change(p.row.obj, uid, "toggle")
assert abs(p.frame("edge-again", frame) - filled).mean() < 0.003
p.frame("edge-auto", frame, 取景=3)
assert not mat(p.row).nodes.get("BA.Edges")
assert "合成边缘羽化" not in options() and "最大缩放" in options()
assert 1.049 < m.node_group["bae_auto_scale"] < 1.06
safe = p.frame("edge-safe", frame, 动作安全边距=5)
assert m.node_group["bae_auto_scale"] == 1 and 0.8 < safe[..., 3].mean() < 0.96
p.set(动作安全边距=0, 结果=1, 平滑度=65)
smooth = "更少的裁剪 ↔ 平滑更多"
assert smooth in options()
p.frame("edge-more", frame, **{smooth: 100})
large = m.node_group["bae_auto_scale"]
p.frame("edge-less", frame, **{smooth: 0})
assert m.node_group["bae_auto_scale"] < large
p.set(取景=4, 结果=2)
span = Span.read(p.row)
engine.change_span(s, p.row, span.retime(200))
assert abs(filled - p.frame("edge-stretch", 18)).mean() < 0.003
engine.change_span(s, p.row, span.retime(-100))
reverse = tracking.analyze(s, p.row, m)
print("reverse", reverse.first, reverse.n, flush=True)
assert reverse.n == result.n
assert abs(filled - p.frame("edge-reverse", 20)).mean() < 0.004
engine.change_span(s, p.row, span)
p.remove()
assert not mat(p.row).nodes.get("BA.Edges")
after = p.frame("edge-plain", 8)
print("remove", np.abs(after - before).mean(), flush=True)
assert np.abs(after - before).mean() < 0.001
p.finish("borders")
