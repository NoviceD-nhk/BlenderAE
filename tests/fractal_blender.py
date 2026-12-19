"""Check that fractal controls work on the layer at rest and under animation."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import catalog, engine, materials

WORK = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=320, height=180, duration=90)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 4
s.render.dither_intensity = 0
r = engine.create(s, "SOLID", "底色", color=(0.3, 0.14, 0.65, 1))
fx = catalog.apply(s, r, "E13.02")
tags = {ch.label: ch for _, ch in materials.fx_controls(fx)}
print("NOISE CONTROLS", len(fx.node_tree.nodes), {k: ch.values() for k, ch in tags.items()}, flush=True)
assert len(tags) == 25
assert len(tags["分形类型"].choices) == len(tags["混合模式"].choices) == 17
assert tags["偏移（湍流）"].values() == [160, 90]
assert tags["缩放"].values() == [100] and tags["复杂度"].values() == [6]
assert not materials.edited(fx)
assert all(link.is_valid for link in fx.node_tree.links)


def render(frame=0):
    s.frame_set(frame)
    s.render.filepath = str(WORK / "fractal.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    a = np.asarray(img.pixels[:]).reshape(180, 320, 4)
    bpy.data.images.remove(img)
    assert np.isfinite(a).all()
    return a


def diff(x, y):
    return np.abs(x[3:-3, 3:-3, :3] - y[3:-3, 3:-3, :3]).mean()


def set_control(name, v):
    tags[name].set(0, v)
    tags[name].owner.update_tag()


original = render()
assert original[..., 0].std() > 0.02
set_control("演化", 360)
one = render()
set_control("循环演化", 1)
loop = render()
set_control("演化", 180)
half = render()
print("CYCLE", diff(original, one), diff(original, loop), diff(original, half), flush=True)
assert diff(original, one) > 0.02 and diff(original, loop) < 0.0003 and diff(original, half) > 0.02
set_control("演化", 0)
set_control("循环演化", 0)
r.obj.scale[0] = 0.5
r.obj.scale[1] = 0.5
small = render()
reduced = original.reshape(90, 2, 160, 2, 4).mean(axis=(1, 3))
exact = diff(small[45:-45, 80:-80], reduced)
slip = diff(small[45:-45, 80:-80], original[45:-45, 80:-80])
print("SCALE", exact, slip, flush=True)
assert small[20, 120, 3] < 0.001 and exact < slip * 0.22 and exact < 0.015
r.obj.scale = (1, 1, 1)
set_control("偏移（湍流）", 180)
shift = render()
assert diff(shift[:, 20:], original[:, :-20]) < 0.005
set_control("偏移（湍流）", 160)
for key, val in (
    ("对比度", 50),
    ("亮度", -35),
    ("反转", 1),
    ("随机植入", 15),
    ("旋转", -47),
    ("缩放", 36),
    ("杂色类型", 1),
    ("复杂度", 1),
    ("子影响", 35),
    ("子旋转", 34),
    ("子位移", 50),
    ("中心辅助比例", 1),
    ("分形类型", 4),
    ("不透明度", 0),
    ("混合模式", 4),
):
    old = tags[key].values()[0]
    set_control(key, val)
    result = render()
    difference = diff(result, original)
    print("SETTING", key, difference, flush=True)
    assert difference > 0.004, key
    set_control(key, old)
set_control("演化", 0)
tags["演化"].insert(0)
set_control("演化", 360)
tags["演化"].insert(30)
assert diff(render(30), one) < 0.0001 and diff(render(0), original) < 0.0001
print("FRACTAL PASS", flush=True)
ba.unregister()
