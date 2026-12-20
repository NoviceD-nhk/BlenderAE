"""Native footage, bidirectional planar tracking, grid stabilization and key export."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK
from geometry_probe import GeometryProbe

from blender_ae import animation, engine, materials, paths, shot, tracking, warp
from blender_ae import feature_track as ft
from blender_ae.timing import Span

w, h = 288, 162
p = GeometryProbe("tracking", w, h, 3)
s = p.scene
rng = np.random.default_rng(9)
texture = rng.integers(2, 254, (h // 3, w // 3, 3), np.uint8).repeat(3, 1).repeat(3, 0)
shifts = [(round(6 * np.sin(0.9 * i)), round(4 * np.sin(0.58 * i))) for i in range(30)]
clip = write_video(
    WORK / "camera.avi", [np.roll(texture, (dy, dx), axis=(0, 1)) for dx, dy in shifts], fps=30
)
p.row = engine.load(s, clip)
base = p.frame("track-base", 0)
before = p.frame("track-before", 8)
m = p.effect("E07.35", 方法=1, 结果=2, 取景=1)
result = tracking.analyze(s, p.row, m)
assert result.metrics[1:, 0].min() > 40
assert abs(result.path[:, 0, :2, 2] - np.array(shifts)).max() < 0.04
assert len(p.points()) == 693
out = p.frame("track-after", 8)
prior = np.abs(before - base)[12:-12, 12:-12].mean()
error = np.abs(out - base)[12:-12, 12:-12].mean()
print("stabilize", prior, error, flush=True)
assert prior > 0.12 and error < 0.003
scaled = p.frame("track-scale", 12, 取景=3, 方法=4)
assert 1.049 < m.node_group.get("bae_auto_scale") < 1.06 and scaled[..., 3].mean() > 0.997
p.set(方法=2, 取景=2)
cropped = p.frame("track-crop", 12)
assert 0.8 < cropped[..., 3].mean() < 0.96
p.set(方法=3, 结果=1, 取景=1, 平滑度=0)
assert abs(before - p.frame("track-zero", 8)).mean() < 0.005
p.set(平滑度=52)
assert abs(before - p.frame("track-smooth", 8)).mean() > 0.06
p.set(方法=1, 结果=2)
span = Span.read(p.row)
engine.change_span(s, p.row, span.retime(200))
assert abs(out - p.frame("track-stretch", 16)).mean() < 0.001
engine.change_span(s, p.row, span)
shot.CACHE.clear()
assert np.allclose(result.path, shot.get(m.node_group).path)
copy = engine.duplicate(s, p.row)
assert warp.data_object(copy.obj.modifiers[m.name].node_group) != warp.data_object(m.node_group)
assert (
    copy.obj.modifiers[m.name].node_group.nodes["BA.TrackMaterial"].inputs["Material"].default_value
    == copy.obj.active_material
)
engine.delete(s, copy)
p.remove()
mask = paths.append(
    p.row,
    [(-3.0, -2.0), (3.0, -2.0), (3.0, 2.0), (-3.0, 2.0)],
    [(0.1, 0.3), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)],
    incoming_arms=[(-0.13, -0.06), None, None, None],
)
mask.inputs["模式"].default_value = 1
s.frame_set(13)
m = p.effect("E03.00")
assert p.controls()["跟踪区域"].values()[0] == 2
result = tracking.analyze(s, p.row, m)
assert result.ref == 13
delta = (np.array(shifts) - shifts[13]) * (10.0 / w)
i = tracking.export_mask(s, p.row, m)
assert i == 1
mask = materials.tree_for(p.row.obj).nodes["BA.Mask"]
ch = dict(paths.channels(p.row.obj))["mask:p1:0"]
assert len(ch.times()) == 30
left = dict(paths.channels(p.row.obj))["mask:p1:handle:in:0"]
assert len(left.times()) == 30
for j in (0, 8, 13, 21, 29):
    s.frame_set(j)
    assert abs(np.array(ch.values()) - (-3.0, -2.0) - delta[j]).max() < 0.001
    assert np.allclose(left.values(), (-0.13, -0.06), atol=0.003), left.values()
    assert tuple(mask.inputs["蒙版点 1"].default_value[:2]) == (-3.0, -2.0)
point = tracking.export_null(s, p.row, m)
s.frame_set(24)
assert np.allclose(point.obj.location[:2], delta[24], atol=0.001)
assert len(animation.channels(point)["R"].times()) == 30
target = engine.create(s, "SOLID", "替换图案")
pin = tracking.export_pin(s, p.row, m, target)
s.frame_set(18)
tl = next(ch for _, ch in materials.mod_controls(pin) if ch.label == "左上")
assert np.allclose(tl.values(), np.array([-3.0, 2.0]) + delta[18], atol=0.001)
p.remove()
s.frame_set(10)
m = p.effect("E12.01", 跟踪区域="蒙版 1", 反转蒙版=1, 羽化=5, 运动模型=2)
tracking.analyze(s, p.row, m)
i = tracking.export_mask(s, p.row, m)
assert i == 2 and paths.socket(mask, i, "反转").default_value
assert abs(paths.socket(mask, i, "羽化").default_value - 50 / w) < 0.001

# Save, clear the Python cache and verify the persisted measurements.
uid = p.uid
name = m.name
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "track.blend"), copy=True)
bpy.ops.wm.open_mainfile(filepath=str(WORK / "track.blend"), load_ui=False)
r = bpy.context.scene.bae.layers[uid]
saved = shot.get(r.obj.modifiers[name].node_group)
assert saved.n == 30 and saved.ref == 10
assert np.allclose(saved.path[6, 1, :2, 2], np.array(shifts[6]) - shifts[10], atol=0.05)

# Known camera shake containing translation, scale, rotation and perspective.
tex = texture[:, :, 0] / 255.0
y, x = np.mgrid[:h, :w]
xy = np.c_[x.ravel(), y.ravel()] + 0.5
rect = ft.rectangle((w, h))
roi = np.array(((55, 18), (235, 18), (235, 137), (55, 137)), float)
tr = ft.Tracker(tex, region=roi)
errors = []
for i in range(1, 41):
    v = 0.022 * np.sin(i * 1.2)
    c, d = np.cos(v), np.sin(v)
    rot = np.array([[c, -d, 0.0], [d, c, 0.0], [0.00007 * np.sin(0.5 * i), 0.00004 * np.sin(2 * i), 1.0]])
    center = np.array([[1, 0, -w / 2], [0, 1, -h / 2], [0, 0, 1.0]])
    dest = np.linalg.inv(center)
    dest[:2, 2] += (i * 0.65 + 3 * np.sin(0.7 * i), 4 * np.sin(0.63 * i))
    matrix = dest @ rot @ center
    image = ft.sample(tex, ft.project(np.linalg.inv(matrix), xy)).reshape(h, w)
    image[54:84, 65 + i : 120 + i] = 0.45
    tr.advance(image)
    errors.append(np.linalg.norm(ft.project(tr.path, roi) - ft.project(matrix, roi), axis=1).max())
print("plane error", max(errors), flush=True)
assert max(errors) < 1.0
bad = ft.Tracker(np.zeros((h, w)))
try:
    bad.advance(tex)
except ValueError:
    pass
else:
    raise AssertionError("uniform frame should not be tracked")
p.finish("tracking")
