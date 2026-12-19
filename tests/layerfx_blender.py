"""Compare real layer-space operations against simple two-layer reference shots."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import reference_report

import blender_ae as ba
from blender_ae import animation, catalog, deform, engine, materials

ba.register()
s = engine.new_scene(width=320, height=180, duration=80)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 8
s.render.dither_intensity = 0
work = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
unit = s.bae.width / s.render.resolution_x
reference_report.prepare(work)
stats = {}


def linear(rgb):
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb) + (1,)


def render(name, frame=0):
    engine.refresh(s)
    s.frame_set(frame)
    bpy.context.view_layer.update()
    s.render.filepath = str(work / f"layer_{name}.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    data = np.asarray(img.pixels[:]).reshape(180, 320, 4)[::-1]
    bpy.data.images.remove(img)
    assert np.isfinite(data).all()
    assert not s.compositor_effects[:] and len(s.bae.layers) == 3
    assert np.allclose(data[20, 20], (0.2, 0.6, 0.8, 1), atol=0.012), data[20, 20]
    truth = work / f"ref_{name}.png"
    if truth.is_file():
        img = bpy.data.images.load(str(truth), check_existing=False)
        img.colorspace_settings.name = "Non-Color"
        ref = np.asarray(img.pixels[:]).reshape(180, 320, 4)[::-1]
        bpy.data.images.remove(img)
        delta = np.abs(ref - data)
        stats[name] = (float(delta.mean()), float(delta.max()))
        assert delta.mean() < 0.006, (name, delta.mean())
        assert delta[:10, :10].max() < 0.015 and delta[-10:, -10:].max() < 0.015
        print("REFERENCE", name, "mean", round(delta.mean(), 5), flush=True)
        if name == "soft":
            print("ref", ref[92, 226:246, 1].round(2), flush=True)
            print("got", data[92, 226:246, 1].round(2), flush=True)
    return data


def mod_channels(mod):
    return {ch.label: ch for _, ch in materials.mod_controls(mod)}


engine.create(s, "SOLID", name="背景", color=linear((0.2, 0.6, 0.8)))
r = engine.create(s, "SOLID", name="前景", size=(120 * unit, 80 * unit), color=linear((1, 0.55, 0.14)))
uid = r.name
obj = r.obj
base = render("start")
assert base[60, 110, 0] > 0.98
corner = catalog.apply(s, r, "E07.16")
ctrl = mod_channels(corner)
assert list(ctrl) == ["左上", "右上", "左下", "右下"]
assert np.allclose(ctrl["左上"].values(), (-60 * unit, 40 * unit))
assert np.allclose(ctrl["右下"].values(), (60 * unit, -40 * unit))
assert np.mean(abs(base - render("identity"))) < 0.0008
tag = next(iter(materials.mod_controls(corner)))[0]
assert animation.resolve(r, tag).label == "左上"
ch = ctrl["左上"]
ch.insert(0)
ch.set(0, -30 * unit)
ch.set(1, 25 * unit)
ch.insert(10)
pin = render("pin", 10)
assert pin[60, 110, 0] < 0.25 and pin[84, 171, 0] > 0.98
assert pin[125, 110, 0] > 0.98 and pin[54, 213, 0] > 0.98
assert np.abs(base[:, 230:] - pin[:, 230:]).max() < 0.01
mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
assert len(mesh.vertices) == 1089
assert min((v.co.x + 30 * unit) ** 2 + (v.co.y - 25 * unit) ** 2 for v in mesh.vertices) < 1e-8
assert np.mean(abs(base - render("back", 0))) < 0.0008
materials.change(obj, "m:" + corner.name, "delete")
assert not list(animation.curves(obj)) and not list(materials.modifiers(obj))
power = catalog.apply(s, r, "E07.09")
assert len(mod_channels(power)) >= 9
assert np.mean(abs(base - render("power"))) < 0.0008
materials.change(obj, "m:" + power.name, "delete")
print("CORNER PASS", flush=True)
mask = deform.mask(
    r, [((x - 60) * unit, (40 - y) * unit) for x, y in [(40, 24), (78, 24), (78, 54), (40, 54)]]
)
mask.inputs["反转"].default_value = 1
mask.inputs["羽化"].default_value = 0.00001
cut = render("cut")
shadow = catalog.apply(s, r, "E15.08")
ctrl = {ch.label: ch for _, ch in materials.fx_controls(shadow)}
assert list(ctrl) == ["阴影颜色", "不透明度", "方向", "距离", "柔和度", "仅阴影"]
assert [ctrl[k].values()[0] for k in list(ctrl)[1:]] == [50, 135, 5, 0, 0]
default = render("default")
ctrl["不透明度"].set(0, 100)
ctrl["方向"].set(0, 90)
ctrl["距离"].set(0, 16)
dark = render("shadow")
ctrl["仅阴影"].set(0, 1)
only = render("only")
ctrl["柔和度"].set(0, 12)
soft = render("soft")
for name, a in (("cut", cut), ("default", default), ("shadow", dark), ("only", only), ("soft", soft)):
    print(name, a[90, [105, 126, 142, 168, 182, 222, 228, 237], 1].round(3), flush=True)
assert np.allclose(dark[90, 145, :3], 0, atol=0.01) and dark[90, 165, 1] > 0.59
assert dark[90, 125, 0] > 0.98 and dark[90, 229, 0] < 0.01 and dark[90, 241, 1] > 0.59
assert abs(only[90, 105, 0] - 0.2) < 0.01 and only[90, 181, 1] > 0.59
assert abs(soft[90, 237, 1] - only[90, 237, 1]) > 0.1
materials.change(obj, shadow["bae_fx"], "delete")
assert "BA.ShadowBlend" not in materials.tree_for(obj).nodes
assert np.abs(render("restored") - cut).mean() < 0.001
print("SHADOW PASS", flush=True)
blur = catalog.apply(s, r, "E02.11")
print("controls", [ch.label for _, ch in materials.fx_controls(blur)], flush=True)
assert blur.inputs["模糊度"].default_value == 0
blur.inputs["模糊度"].default_value = 10
test = render("blur")
print("blur pixels", test[90, 135:150, 0].round(3), flush=True)
assert test[90, 141, 0] > 0.3 and test[90, 138, 0] < 0.97
assert abs(test[90, 160, 0] - 0.2) < 0.02
assert abs(test[90, 260, 0] - 0.2) < 0.02
reference_report.write(work, stats, bpy.app.version_string)
print("LAYERFX PASS", flush=True)
ba.unregister()
