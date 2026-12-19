"""Check the displayed band, source selection, raw audio semantics and packed persistence."""

import sys
import wave
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import audiofx, catalog, engine, materials
from blender_ae.dialogs import finish

WORK = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=320, height=180, duration=60)
c = bpy.context
c.window.scene = s
s.eevee.taa_render_samples = 3
s.render.dither_intensity = 0


def sound(path, hz):
    n = 48000
    data = np.zeros((2 * n, 2))
    data[:n, 0] = np.sin(np.arange(n) * np.pi * 2 * hz / n) * 0.8
    data[:n, 1] = data[:n, 0]
    with wave.open(str(path), "wb") as f:
        f.setparams((2, 2, n, 0, "NONE", "not compressed"))
        f.writeframes((data * 32767).round().astype("<i2").tobytes())
    return engine.load(s, str(path), 0)


def render(t=6):
    s.frame_set(t)
    s.render.filepath = str(WORK / "audio-view.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    image = bpy.data.images.load(s.render.filepath, check_existing=False)
    value = np.asarray(image.pixels[:]).reshape(180, 320, 4)
    bpy.data.images.remove(image)
    assert np.isfinite(value).all()
    return value


def param(n, name, v):
    ch = next(ch for _, ch in materials.fx_controls(n) if ch.label == name)
    ch.set(0, v)
    finish(c)


def peak(x):
    a = x[:, :, 3].sum(axis=0)
    return a.argmax(), a.max()


sound(WORK / "low.wav", 440)
high = sound(WORK / "high.wav", 1320).name
r = engine.create(s, "SOLID", "显示")
uid = r.name
fx = catalog.apply(s, r, "E09.02")
assert all(link.is_valid for link in fx.node_tree.links)
assert not materials.edited(fx)
ref = render()
print("BAND", peak(ref), flush=True)
assert abs(peak(ref)[0] - 32 - 256 * (1320 - 20) / 1980) < 5
assert peak(render(46))[1] < 4
# Applying a tone replaces the audible result but should not change the source analysis.
audiofx.add(s, s.bae.layers[high], "P13.03")
finish(c)
assert np.allclose(ref, render(), atol=0.01)
param(fx, "音频图层", 2)
second = render()
print("NEW BAND", peak(second), flush=True)
assert abs(peak(second)[0] - 32 - 256 * (440 - 20) / 1980) < 5
param(fx, "音频偏移", 1000)
assert peak(render())[1] < 4
param(fx, "音频偏移", 0)
param(fx, "在原始图像上合成", 1)
assert render()[14, 14, 3] > 0.98
materials.change(r.obj, fx["bae_fx"], "delete")
fx = catalog.apply(s, r, "E09.03")
param(fx, "音频图层", 2)
line = render()
dots = []
for mode in [1, 3]:
    param(fx, "显示选项", mode)
    dots.append(render())
assert line[:, :, 3].sum() > dots[-1][:, :, 3].sum() * 2
assert np.mean(abs(dots[0] - dots[1])) > 0.001
param(fx, "显示选项", 2)
assert np.array_equal(line, render())
path = WORK / "audio-view.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
s = c.scene
assert np.allclose(line, render(), atol=0.02)
assert np.mean(abs(line - render(45))) > 0.01
from blender_ae import compositions, model

model.select(s, s.bae.layers[high], sync=False)
pre = compositions.nest(s, "混音")
other = s.bae.layers[uid]
n = materials.effects(other.obj)[0]
materials.change(other.obj, n["bae_fx"], "delete")
fx = catalog.apply(s, other, "E09.02")
selection = next(ch for _, ch in materials.fx_controls(fx) if ch.label == "音频图层")
param(fx, "音频图层", selection.choices.index(pre.title) + 1)
print("PRECOMP BAND", peak(render()), flush=True)
assert peak(render())[0] < 96
print("SIGNAL PASS", flush=True)
ba.unregister()
