"""Render the ordinary-layer filter paths over a separate, coloured background."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import catalog, channels, engine, filters, materials, references

ba.register()
scene = engine.new_scene(width=120, height=96)
bpy.context.window.scene = scene
scene.eevee.taa_render_samples = 2
scene.render.dither_intensity = 0
scene.render.filepath = str(Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work"))) / "sample.png")
engine.create(scene, "SOLID", name="背景", color=(0.06, 0.12, 0.35, 1))
r = engine.create(scene, "RECT", size=(6, 5))
r.obj.location.z = -0.2
r.obj.color = (0.04, 0.04, 0.04, 1)
materials.add(r.obj, "CHECK")
control = r.name
img = bpy.data.images.new("前景测试卡", 72, 60, alpha=True, float_buffer=True)
yy, xx = np.mgrid[0:60, 0:72]
data = np.empty((60, 72, 4))
data[..., 0] = np.sin(xx * 0.2) ** 2
data[..., 1] = ((xx // 6 + yy // 6) % 2) * 0.96
data[..., 2] = (xx + 1) / 72
data[..., :3][(yy < 18) & (xx > 38)] = (0, 1, 0)
data[..., 3] = np.clip((np.hypot(xx - 36, yy - 30) - 9) * 0.4, 0, 1)
data[..., :3] *= data[..., 3:]
img.pixels[:] = data.flatten()
img.update()
r = engine.create(scene, "IMAGE", size=(6, 5), image=img)


def render():
    scene.frame_set(0)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    a = bpy.data.images.load(scene.render.filepath, check_existing=False)
    a.colorspace_settings.name = "Non-Color"
    result = np.array(a.pixels[:]).reshape(96, 120, 4)
    bpy.data.images.remove(a)
    assert np.isfinite(result).all()
    return result


base = render()
settings = {
    "BLUR": {"模糊度": 9},
    "LEGACY_BLUR": {"模糊度": 9},
    "BOX_BLUR": {"模糊半径": 6},
    "DIRECTIONAL": {"模糊长度": 9, "方向": 50},
    "CROSS": {"半径 X": 4, "半径 Y": 1},
    "INTERLACE": {"柔和度": 2},
    "SHARPEN": {"锐化量": 80},
    "CC_RADIAL_BLUR": {"数量": 20},
    "CHANNEL_BLUR": {"绿色模糊度": 7},
    "CHOKE_SIMPLE": {"阻塞遮罩": 3},
    "MINIMAX": {"半径": 2},
    "KEYLIGHT": {"屏幕颜色": (0, 1, 0, 1)},
    "UNPREMULT": {"背景颜色": (0.16, 0.12, 0.4, 1)},
    "SOFT_MATTE": {"羽化": 5},
    "SHADOW": {"距离": 8},
    "GLOW": {"发光阈值": 15},
}
fails = []
for code, kind in catalog.FX.items():
    if kind not in filters.KINDS:
        continue
    print("Testing", kind, flush=True)
    prior = materials.add(r.obj, "INVERT") if kind == "CC_COMPOSITE" else None
    n = catalog.apply(scene, r, code)
    if kind in channels.KINDS:
        if kind == "CC_COMPOSITE":
            n.inputs["不透明度"].default_value = 50
        else:
            references.choose(scene, r.obj, n, 0, control, 3)
        if kind == "SET_MATTE":
            n.inputs["用于遮罩"].default_value = 1
        elif kind == "DIFFERENCE_MATTE":
            n.inputs["匹配容差"].default_value = 40
    for key, val in settings.get(kind, {}).items():
        n.inputs[key].default_value = val
    tree = materials.tree_for(r.obj)
    assert not scene.compositor_effects[:]
    assert not materials.edited(n), kind
    assert all(link.is_valid for link in tree.links), kind
    assert all(link.is_valid for link in n.node_tree.links), kind
    result = render()
    delta = np.abs(base - result)[..., :3]
    print("Rendered", kind, "difference", float(delta.max()), "corner", delta[:3, :3].max(), flush=True)
    if delta.max() < 0.002 or delta[:3, :3].max() > 0.008 or delta[-3:, -3:].max() > 0.008:
        fails.append(kind)
    materials.change(r.obj, n["bae_fx"], "delete")
    if prior:
        materials.change(r.obj, prior["bae_fx"], "delete")
    assert not materials.effects(r.obj) and len(r.obj.modifiers) == 1, kind
print("FILTERS ERRORS", fails, flush=True)
assert not fails, fails
print("FILTERS PASS", flush=True)
ba.unregister()
