"""Native camera solve, projection, editable export and a screen-locked backplate."""

import sys
from pathlib import Path

import numpy as np
from bpy_extras.object_utils import world_to_camera_view

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK
from geometry_probe import GeometryProbe

from blender_ae import animation, camera_solve, engine, shot, structure, tracking
from blender_ae import feature_track as ft

w, h = 384, 216
n = 26
p = GeometryProbe("camera", w, h, 3)
s = p.scene
rng = np.random.default_rng(97)
tex = rng.integers(1, 255, (h // 2, w // 2, 3), np.uint8).repeat(2, 1).repeat(2, 0)
# Textured objects on a foreground plate surrounded by distant features.
y, x = np.mgrid[:h, :w]
xy = np.c_[x.ravel(), y.ravel()] + 0.5


def sample(source, points):
    return np.stack([ft.sample(src, points).reshape(h, w) for src in source.transpose(2, 0, 1)], axis=2)


def photo(time):
    offset = np.array([time * 25, 4.0 * np.sin(4.0 * time)])
    near_xy = xy + offset / 0.7
    far_xy = xy + offset / 1.45
    front = sample(255 - tex, near_xy)
    back = sample(tex, far_xy)
    visible = (np.sum((near_xy - [w * 0.65, h * 0.51]) ** 2, axis=1) < 76**2) | (near_xy[:, 0] < 82)
    return np.where(visible.reshape(h, w, 1), front, back).clip(0, 255).astype(np.uint8)


frames = [photo(i / (n - 1)) for i in range(n)]
path = write_video(WORK / "depth.avi", frames, fps=30)
p.row = engine.load(s, path)
base = p.frame("camera-base", 20)
m = p.effect("E15.00", 详细分析=True)
result = tracking.analyze(s, p.row, m)
info = result.data
print("estimated", info["solve"], len(info["xyz"]), np.quantile(info["xyz"][:, 2], [0.2, 0.8]), flush=True)
assert info["solve"][0] == 2
assert info["solve"][2] < 1.0 and len(info["xyz"]) > 30
assert np.quantile(info["xyz"][:, 2], 0.8) > np.quantile(info["xyz"][:, 2], 0.2) * 1.5
old = s.camera
src = p.row.obj
out = camera_solve.export(s, p.row, m, "camera")
cam = out.obj
uid = out.name
assert cam == s.camera and cam != old
assert len(animation.channels(out)["P"].times()) == n
assert len(animation.channels(out)["R"].times()) == n
rendered = p.frame("camera-export", 20)
err = np.abs(rendered - base).mean()
print("backplate error", err, tuple(cam.location), tuple(src.matrix_world.translation), flush=True)
assert err < 0.004 and src.matrix_world.translation.z < -10
p.set(定位点=(1.1, -0.3))
landmark = camera_solve.export(s, p.row, m, "landmark")
assert landmark.kind == "NULL"
pos = landmark.obj.matrix_world.translation
idx = np.flatnonzero(info["solved_ids"] == landmark.obj["bae_feature"])[0]
for frame in [0, 5, 11, 16, 24]:
    s.frame_set(frame)
    projected = camera_solve.projected(result, frame)[idx]
    restored = np.array(world_to_camera_view(s, cam, pos)[:2]) * [w, h]
    print("projection", frame, projected, restored, flush=True)
    assert np.linalg.norm(projected - restored) < 0.005
assert sum(r.kind == "CAMERA" for r in s.bae.layers) == 2
s.bae.layers[uid].enabled = False
engine.refresh(s)
assert s.camera == old
assert np.abs(p.frame("camera-off", 20) - base).mean() < 0.004
s.bae.layers[uid].enabled = True
engine.refresh(s)
assert s.camera == cam
engine.delete(s, s.bae.layers[uid])
assert not any(c.name.startswith(camera_solve.FOLLOW) for c in src.constraints)
assert np.abs(p.frame("camera-removed", 20) - base).mean() < 0.004
shot.CACHE.clear()
restored = shot.get(m.node_group)
assert np.allclose(restored.data["xyz"], info["xyz"])

from blender_ae import feature_edits as edits

# Three points drawn from both depth groups exercise a genuinely tilted plane.
chosen = []
world_points = restored.data["xyz"]
near = np.flatnonzero(world_points[:, 2] < np.percentile(world_points[:, 2], 25))
far = np.flatnonzero(world_points[:, 2] > np.percentile(world_points[:, 2], 75))
tri = [near[0], far[np.argmax(world_points[far, 0])], far[np.argmin(world_points[far, 0])]]
chosen = tuple(int(info["solved_ids"][i]) for i in tri)
edits.select(m.node_group, chosen)
ground = edits.change(s, p.row, m, "ground")
assert tuple(ground.data["ground"]) == chosen
camera = camera_solve.export(s, p.row, m, "camera")
cam = camera.obj
uid = camera.name
axes = np.array(cam["bae_axes"]).reshape(3, 3)
plane = np.array(cam["bae_origin"]) + world_points[tri] @ axes.T
print("ground", plane.round(5), flush=True)
assert np.max(np.abs(plane[:, 2])) < 0.0001 and np.max(np.abs(plane.mean(axis=0))) < 0.0001
assert np.abs(p.frame("ground-plate", 20) - base).mean() < 0.006
for f in (1, 13, 24):
    from mathutils import Vector

    s.frame_set(f)
    screen = np.array([world_to_camera_view(s, cam, Vector(v))[:2] for v in plane]) * [w, h]
    expected = camera_solve.projected(ground, f)[tri]
    print("match", f, np.abs(expected - screen).max(), flush=True)
    assert np.max(abs(expected - screen)) < 0.005
marker = camera_solve.export(s, p.row, m, "landmark")
assert np.linalg.norm(marker.obj.location) < 0.0001
assert tuple(marker.obj["bae_features"]) == chosen
engine.delete(s, marker)
engine.delete(s, s.bae.layers[uid])
assert np.abs(p.frame("ground-removed", 20) - base).mean() < 0.005
edits.change(s, p.row, m, "clear_ground")
assert "ground" not in shot.get(m.node_group).data
s.frame_set(9)
raw = shot.get(m.node_group)
ident = next(i for i in raw.data["solved_ids"] if i in raw.samples(9)[:, 0])
edits.select(m.node_group, (ident,))
p.set(跨时间自动删除点=False)
one = edits.change(s, p.row, m, "drop")
assert ident not in one.samples(9)[:, 0] and ident in one.samples(0)[:, 0]
assert ident not in one.data["solved_ids"][edits.visible(one, 9)]
edits.select(m.node_group, (ident,))
p.set(跨时间自动删除点=True)
removed = edits.change(s, p.row, m, "drop")
assert ident not in removed.data["points"][:, 0]
assert len(removed.data["xyz"]) > 20
edits.select(m.node_group, removed.data["points"][:, 0].astype(int))
try:
    edits.change(s, p.row, m, "drop")
    raise AssertionError("refit should fail")
except ValueError:
    assert shot.get(m.node_group) is removed
edits.select(m.node_group, ())
print("point edits ok", flush=True)

p.set(水平视角=57.0)
revised = camera_solve.export(s, p.row, m, "solve")
assert abs(revised.data["solve"][3] - 57.0) < 0.0001 and info["solve"][3] != 57.0

# Re-evaluate scale-free intrinsics and rotation on known, noisy observations.
for method in (2, 3, 4):
    count = 36
    f = w * 0.8
    pts = structure.rays(rng.uniform(-0.4, 0.4, (120, 2)) * [1, h / w])
    if method == 2:
        pts *= rng.uniform(0.65, 1.71, (len(pts), 1))
    time = np.linspace(0, 1, count)
    R = structure.exp_rotation(np.c_[np.cos(time * 4) - 1, time, time * 2] * [0.023, 0.082, 0.015])
    t = -np.einsum("nij,nj->ni", R, np.c_[0.13 * time, 0.02 * np.sin(4 * time), -0.03 * time]) * (
        method != 4
    )
    display = structure.reprojection(pts, R, t, f, (w, h)) + rng.normal(0, 0.12, (count, len(pts), 2))
    display[:, 0:12] += time[:, None, None] * rng.normal(0, 38, (12, 2))
    K = np.array([[f, 0, w * 0.5], [0, f, h * 0.5], [0, 0, 1]])
    g = R.copy()
    g[:, :, 2] += t
    job = shot.Analysis((w, h), 0, count - 1, 0, depth=True)
    job.path[:, 3] = K @ g @ np.linalg.inv(K)
    for i, data in enumerate(display):
        job.samples[i] = np.c_[np.arange(len(data)), data][: 114 if i > 9 else 120]
    measured = structure.solve(job.finish(), mode=1)
    print("intrinsics", method, measured["solve"], flush=True)
    assert int(measured["solve"][0]) == method and abs(f - measured["solve"][1]) < 0.02
    assert np.max(abs(R - measured["rotation"])) < 0.012

# Zoom with a fixed tripod. The source stays in place and the lens is animated.
s.frame_set(0)
p.row.enabled = False
engine.refresh(s)
center = np.array((w * 0.5, h * 0.5))
clip = [sample(tex, (xy - center) / (1.0 + 0.31 * i / 17) + center).astype(np.uint8) for i in range(18)]
p.row = engine.load(s, write_video(WORK / "zoom.avi", clip, fps=30))
p.row.obj.scale = (0.85, 0.85, 0.85)
p.row.obj.location = (0.58, 0.24, 0.0)
base = p.frame("camera-zoom-reference", 15)
m = p.effect("E15.00", 镜头类型="变焦")
zoom_result = tracking.analyze(s, p.row, m)
print("zoom", zoom_result.data["solve"], zoom_result.data["zoom"][-1], flush=True)
assert abs(zoom_result.data["zoom"][-1] - 1.31) < 0.018
out = camera_solve.export(s, p.row, m, "camera")
assert len(animation.channels(out)["T"].times()) == 18
rendered = p.frame("camera-zoom-tracked", 15)
print("zoom plate", np.abs(rendered - base).mean(), s.camera.data.lens, flush=True)
assert np.abs(rendered - base).mean() < 0.004
p.finish("camera")
