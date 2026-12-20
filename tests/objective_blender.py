"""A duplicated inverse restores motion for a mask, and transfers motion to a second layer."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK
from geometry_probe import GeometryProbe

from blender_ae import engine, materials, paths, tracking

w, h = 288, 162
p = GeometryProbe("objective", w, h, 3)
s = p.scene
rng = np.random.default_rng(9)
texture = rng.integers(2, 254, (h // 3, w // 3, 3), np.uint8).repeat(3, 1).repeat(3, 0)
shifts = [(round(6 * np.sin(0.9 * i)), round(4 * np.sin(0.58 * i))) for i in range(30)]
clip = write_video(
    WORK / "motion.avi", [np.roll(texture, (dy, dx), axis=(0, 1)) for dx, dy in shifts], fps=30
)
p.row = engine.load(s, clip)
base = p.frame("track-base", 0)
before = p.frame("track-before", 8)

from blender_ae import fx_clip, fx_mix, references

raw = {t: p.frame("objective", t) for t in (0, 4, 9, 17, 23)}
m = p.effect("E07.35", 目标=2, 方法=1, 结果=2)
result = tracking.analyze(s, p.row, m)
stable = p.frame("steady", 9)
print("stable", abs(stable[10:-10, 10:-10] - base[10:-10, 10:-10]).mean(), flush=True)
assert abs(stable[10:-10, 10:-10] - base[10:-10, 10:-10]).mean() < 0.004
records = [fx_clip.Record.capture(s, p.row, m, False)]
key = fx_clip.insert(s, [p.row], records, duplicate=True)[p.row.name][0]
print("dup", key, flush=True)
p.mod = p.row.obj.modifiers[key[2:]]
p.set(目标=3)
for i, original in raw.items():
    restored = p.frame("restored", i)
    print("restore", i, abs(original - restored).mean(), flush=True)
    assert abs(original - restored).mean() < 0.004
paths.append(p.row, [(-0.8, -0.58), (0.8, -0.58), (0.8, 0.58), (-0.8, 0.58)])
inv = p.add("E04.06")
fx_mix.set_masks(p.row.obj, inv, [0])
for i, original in raw.items():
    paint = p.frame("paired", i)
    detail = np.abs(paint - original)[..., :3].max(-1) > 0.25
    y, x = np.nonzero(detail)
    center = np.array([x.mean() + 0.5 - w / 2, y.mean() + 0.5 - h / 2])
    print("patch", i, center, shifts[i], detail.mean(), flush=True)
    assert np.linalg.norm(center - shifts[i]) < 0.9 and 0.025 < detail.mean() < 0.037
p.clear()
p.remove()
assert not materials.tree_for(p.row.obj).nodes.get("BA.ReverseCoord")
p.mod = m
p.remove()
engine.delete(s, p.row)
s.frame_set(0)
p.row = engine.load(s, clip)
target = engine.create(s, "SOLID", "标记", size=(1.6, 1.2), color=(0.93, 0.25, 0.04, 1))
target_id = target.name
target.enabled = False
engine.refresh(s)
m = p.effect("E07.35", 目标=4, 方法=1, 结果=2)
result = tracking.analyze(s, p.row, m)
control = p.controls()["目标图层"]
print("targets", control.choices, flush=True)
control.set(0, control.targets.index(target_id) + 1)
for i, original in raw.items():
    frame = p.frame("transfer", i, 目标=4)
    y, x = np.nonzero(frame[..., 3] > 0.5)
    center = np.array([x.mean() + 0.5 - w / 2, y.mean() + 0.5 - h / 2])
    print("target", i, center, shifts[i], frame[..., 3].mean(), flush=True)
    assert np.linalg.norm(center - shifts[i]) < 0.9 and 0.03 < frame[..., 3].mean() < 0.04
    mix = p.frame("over", i, 目标=5)
    assert np.allclose(mix[h // 2, w // 2, :3], (0.93, 0.25, 0.04), atol=0.01)
    assert abs(original[:45] - mix[:45]).mean() < 0.005
# Deleting a reference clears the target and its sampler without affecting the clip.
engine.delete(s, s.bae.layers[target_id])
clear = p.frame("transfer-empty", 4)
assert np.abs(clear - raw[4]).mean() < 0.002
assert p.controls()["目标图层"].values() == [1]
edge = materials.tree_for(p.row.obj).nodes["BA.Edges"]
assert references.uid(edge, 0) == references.NONE
assert p.frame("transfer-alone", 4, 目标=4)[..., 3].max() == 0
p.frame("steady-back", 4, 目标=1, 取景=4)
assert materials.tree_for(p.row.obj).nodes["BA.Edges"].node_tree.get("bae_synthesis")
p.remove()
assert not materials.tree_for(p.row.obj).nodes.get("BA.Edges")
p.finish("objective")
