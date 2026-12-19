"""Render multilayer EXR controls, including partial Cryptomatte coverage and real Cycles output."""

import sys
from pathlib import Path

import bpy
import numpy as np
import OpenImageIO as oi

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import engine, exr, materials, paintdata


def real_exr():
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.resolution_percentage = 100
    scene.render.resolution_x = 128
    scene.render.resolution_y = 80
    scene.render.image_settings.media_type = "MULTI_LAYER_IMAGE"
    scene.render.image_settings.color_depth = "32"
    scene.render.film_transparent = True
    scene.render.filepath = str(WORK / "物体标识.exr")
    view = scene.view_layers[0]
    view.use_pass_z = True
    view.use_pass_object_index = True
    view.use_pass_material_index = True
    view.use_pass_normal = True
    view.use_pass_uv = True
    view.use_pass_cryptomatte_object = True
    view.use_pass_cryptomatte_material = True
    bpy.data.objects["Cube"].pass_index = 13
    bpy.ops.render.render(write_still=True)
    return scene.render.filepath


def fixture():
    path = str(WORK / "测试通道.exr")
    h, w = 80, 128
    names = [
        "R",
        "G",
        "B",
        "A",
        "Z",
        "ViewLayer.IndexOB.X",
        "ViewLayer.IndexMA.X",
        "ViewLayer.Normal.X",
        "ViewLayer.Normal.Y",
        "ViewLayer.Normal.Z",
        *["ViewLayer.CryptoObject0" + str(i) + "." + k for i in range(2) for k in "rgba"],
    ]
    spec = oi.ImageSpec(w, h, len(names), oi.FLOAT)
    spec.channelnames = names
    spec.attribute("cryptomatte/ab12345/name", "ViewLayer.CryptoObject")
    spec.attribute(
        "cryptomatte/ab12345/manifest", '{"Box":"3f800000","Sphere":"40000000","Other":"40400000"}'
    )
    spec.alpha_channel = 3
    spec.z_channel = 4
    out = oi.ImageOutput.create(path)
    assert out.open(path, spec)
    y, x = np.mgrid[:h, :w]
    rgba = np.ones((h, w, len(names)), np.float32)
    left = x < 64
    rgba[..., 0] = 0.2
    rgba[..., 1] = np.where(y < h // 2, 0.8, 0.3)
    rgba[..., 2] = x // 3 % 2
    rgba[..., 4] = np.where(left, 2, 12)
    rgba[..., 5] = np.where(left, 8, 17)
    rgba[..., 6] = 42
    rgba[..., 7:10] = [1.0, 0.3, 0.25]
    rgba[..., 10] = np.where(left, 1, 2)
    rgba[..., 11] = 1.0
    rgba[..., 12:18] = 0
    rgba[30:50, 90:110, 10:16] = [2.0, 0.5, 3.0, 0.2, 1.0, 0.3]
    assert out.write_image(rgba)
    out.close()
    return path


path = real_exr()
with exr.Book(path) as b:
    assert b.z and len(b.crypto) == 2 and b.mattes and "Cube" in b.labels
    assert b.read(exr.rgba(b.groups[b.mattes[0]])[0])[40, 64] == 13
p = FrameProbe("exr", 128, 80, 4)
s = p.scene


def load(path):
    if p.row:
        engine.delete(p.scene, p.row)
    p.row = engine.load(p.scene, path, 0)
    p.fx = None
    assert p.row.kind == "IMAGE"


def choice(label, key):
    return next(ch.choices.index(key) + 1 for _, ch in materials.fx_controls(p.fx) if ch.label == label)


load(path)
n = p.add("E00.01")
pic = p.render()
print("crypto real", n.node_tree["bae_selected"], pic[40, 64], flush=True)
assert n.node_tree["bae_selected"] == "Cube"
assert pic[40, 64, 3] > 0.97 and pic[5, 8, 3] < 0.03
p.clear()
load(fixture())
raw = p.render()
assert raw[65, 18, 1] > 0.75 and 0.26 < raw[12, 18, 1] < 0.35
n = p.add("E00.00", 白点=20)
out = p.render()
print("depth", out[40, 32], out[40, 98], flush=True)
assert np.allclose(out[40, [32, 98], 0], [0.1, 0.6], atol=0.03)
assert p.render(反转深度图=True)[40, 32, 1] > 0.88
normal = choice("3D 通道", "法线")
norm = p.render(**{"3D 通道": normal, "反转深度图": False, "白点": 1})
assert np.allclose(norm[40, 32, :3], [1, 0.3, 0.25], atol=0.025)
p.clear()
n = p.add("E00.02", 深度=5)
m = p.render()
assert m[40, 32, 3] < 0.02 and m[40, 98, 3] > 0.98
m = p.render(反转=True)
assert m[40, 32, 3] > 0.98 and m[40, 98, 3] < 0.02
p.clear()
p.add("E00.03", 焦平面=2, 最大半径=12)
sharp = p.render()
far = p.render(焦平面=12, 焦点偏差=5)


def contrast(a):
    return [a[10:70, i : i + 45, 2].std() for i in (10, 72)]


a, b = contrast(sharp), contrast(far)
print("focus", a, b, flush=True)
assert a[0] > a[1] * 1.5 and b[0] * 1.5 < b[1]
p.clear()
p.add("E00.04")
n = p.render(
    **{
        "红色通道": choice("红色通道", "G"),
        "绿色通道": 2,
        "蓝色通道": choice("蓝色通道", "R"),
        "Alpha 通道": 3,
    }
)
assert np.allclose(n[65, 25], [0.8, 0, 0.2, 1], atol=0.03), n[65, 25]
p.clear()
p.add("E00.05", 雾起始深度=2, 雾结束深度=12, 雾颜色=(1, 1, 1, 1))
fog = p.render()
assert np.allclose(fog[50, 24], raw[50, 24], atol=0.03)
assert fog[50, 92, :3].min() > 0.97
p.clear()
p.add("E00.06", **{"选择 ID": 8})
m = p.render()
assert m[40, 32, 3] > 0.98 and m[40, 98, 3] < 0.02
m = p.render(从画面拾取=True, 拾取位置=(1, 0, 0))
assert m[40, 32, 3] < 0.02 and m[40, 98, 3] > 0.98
p.clear()
p.add("E00.07")
c = p.render()
assert np.linalg.norm(c[40, 32] - c[40, 98]) > 0.035
c = p.render(**{"辅助通道": choice("辅助通道", "材质 ID"), "选择 ID": 42, "查看": 2})
assert c[40, 32, 0] > 0.97 and c[40, 98, 0] > 0.97
p.clear()
n = p.add("E00.01", 查看=2)
box = choice("选取", "Box")
sphere = choice("添加到选取", "Sphere")
m = p.render(选取=box)
print("mixed", m[40, 32], m[40, 98], m[40, 116], flush=True)
assert np.allclose(m[40, [32, 98, 116], 0], [1, 0.3, 0], atol=0.03)
m = p.render(添加到选取=sphere)
assert np.allclose(m[40, [32, 98, 116], 0], [1, 0.8, 1], atol=0.03)
m = p.render(从选取减去=box)
assert np.allclose(m[40, [32, 98, 116], 0], [0, 0.5, 1], atol=0.03)
clone = engine.duplicate(s, p.row)
assert paintdata.bank(materials.effects(clone.obj)[0].node_tree) != paintdata.bank(n.node_tree)
engine.delete(s, clone)
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "exr.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "exr.blend"))
p.scene = bpy.context.scene
p.fx = materials.effects(p.row.obj)[0]
assert np.abs(m - p.render()).mean() < 0.01
p.clear()
p.image()
try:
    p.add("E00.02")
except ValueError as exc:
    assert "EXR" in str(exc)
else:
    raise AssertionError("需要真实深度通道")
assert not materials.effects(p.row.obj)
from blender_ae.timing import Span

engine.delete(p.scene, p.row)
p.fx = None
s = p.scene
for i in range(4):
    sp = oi.ImageSpec(128, 80, 5, oi.FLOAT)
    sp.channelnames = ["R", "G", "B", "A", "Z"]
    sp.alpha_channel = 3
    sp.z_channel = 4
    path = str(WORK / f"运动.{i + 3:04d}.exr")
    out = oi.ImageOutput.create(path)
    assert out.open(path, sp)
    assert out.write_image(np.full((80, 128, 5), [0.2 * i, 0.4, 0.3, 1.0, i + 1], np.float32))
    out.close()
s.frame_set(0)
path = str(WORK / "运动.0003.exr")
assert exr.filenames([path, str(WORK / "运动.0004.exr")])[1] == 2
p.row = exr.sequence(s, [path], 0)
print("sequence", p.row.end, p.row.path, flush=True)
assert p.row.end == 4
assert abs(p.render(3)[32, 45, 0] - 0.6) < 0.01
assert abs(p.render(0)[32, 45, 0]) < 0.01
n = p.add("E00.00", 白点=5)
for t in (2, 3, 0, 1):
    depth = p.render(t)[32, 40, 0]
    assert abs(depth - (t + 1) / 5) < 0.02, (t, depth)
other = engine.duplicate(s, p.row)
other_id = other.name
engine.change_span(s, other, Span.read(other).retime(200))
other.enabled = False
engine.refresh(s)
s.frame_set(3)
for uid, want in ((p.uid, 0.6), (other_id, 0.2)):
    im = materials.tree_for(s.bae.layers[uid].obj).nodes["BA.Image"].image
    assert abs(im.pixels[0] - want) < 0.02, (uid, im.pixels[0])
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "序列.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "序列.blend"))
p.scene = s = bpy.context.scene
p.fx = materials.effects(p.row.obj)[0]
assert abs(p.render(3)[32, 40, 0] - 0.8) < 0.02
p.clear()
assert abs(p.render(3)[32, 40, 0] - 0.6) < 0.02
p.finish("exr")
