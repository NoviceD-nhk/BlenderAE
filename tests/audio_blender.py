"""Check individual effects, actual VSE mixdown, editing, persistence and presets."""

import sys
import wave
from os import environ
from pathlib import Path

import aud
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, audiofx, catalog, engine, materials, timeline
from blender_ae.audio_dsp import RATE as R
from blender_ae.dialogs import finish

WORK = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=96, height=64, duration=60)
c = bpy.context
c.window.scene = s
s.frame_set(0)


def write(path, data):
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 2, R, 0, "NONE", "not compressed"))
        w.writeframes((data * 32767).round().astype("<i2").tobytes())


def mix():
    path = WORK / "audio-mix.wav"
    bpy.ops.sound.mixdown(
        filepath=str(path),
        container="WAV",
        format="S16",
        codec="PCM",
        channels="STEREO",
        mixrate=R,
        accuracy=256,
    )
    return aud.Sound.file(str(path)).data()[: 2 * R]


def apply(row, code):
    e = catalog.apply(s, row, code)
    fx = dict(audiofx.fields(row.obj, e))
    assert fx and list(audiofx.panels(row.obj)) and len(dict(materials.controls(row.obj))) >= len(fx)
    tag, ch = next(audiofx.controls(row.obj, e))
    assert animation.resolve(row, tag).path == ch.path
    return "au:" + e["id"], fx


def change(row, ctrl, **values):
    for k, v in values.items():
        ctrl[k].set(0, v)
    audiofx.sync(s, row)


def freq(x):
    return np.argmax(np.abs(np.fft.rfft(x))) * R / len(x)


def peak(x, hz):
    return np.abs(np.fft.rfft(x))[round(hz * len(x) / R)] * 2 / len(x)


def remove(row, uid):
    audiofx.change(s, row, uid, "delete")


def loaded(row):
    return engine.sound_strip(s, row).sound


pulse = np.zeros((R * 2, 2))
pulse[9600, 0] = 0.5
path = WORK / "audio-source.wav"
write(path, pulse)
original = path.read_bytes()
row = engine.load(s, str(path))
dry = loaded(row)
assert np.max(abs(mix() - pulse)) < 0.001
uid, ctrl = apply(row, "E01.00")
assert loaded(row).packed_file
a = mix()
print("BACKWARD", np.argmax(abs(a[:, 0])), np.max(np.abs(a[:, 1])), flush=True)
assert np.argmax(abs(a[:, 0])) == 2 * R - 1 - 9600 and np.max(abs(a[:, 1])) < 0.001
change(row, ctrl, swap=1)
a = mix()
assert np.argmax(abs(a[:, 1])) == 2 * R - 1 - 9600 and np.max(abs(a[:, 0])) < 0.001
audiofx.change(s, row, uid, "toggle")
assert loaded(row) == dry
audiofx.change(s, row, uid, "toggle")
assert loaded(row) != dry
remove(row, uid)
assert loaded(row) == dry and not audiofx.stack(row.obj)
uid, ctrl = apply(row, "E01.02")
change(row, ctrl, delay=100, feedback=50, amount=60, wet=100, dry=100)
a = mix()
print("DELAY", a[[9600, 14400, 19200], 0], flush=True)
assert np.allclose(a[[9600, 14400, 19200], 0], [0.5, 0.3, 0.15], atol=0.001)
rev, _ = apply(row, "E01.00")
assert mix()[2 * R - 1 - 14400, 0] > 0.29
audiofx.change(s, row, rev, "up")
assert mix()[2 * R - 1 - 14400, 0] < 0.001
remove(row, rev)
remove(row, uid)
uid, ctrl = apply(row, "E01.07")
assert np.max(abs(mix()[9800:])) > 0.01
remove(row, uid)
assert original == path.read_bytes()
engine.delete(s, row)
print("PULSE PASS", flush=True)
t = np.arange(R * 2) / R
l = 0.16 * (np.sin(2 * np.pi * 128 * t) + np.sin(2 * np.pi * 6000 * t))
wavefile = WORK / "audio-chord.wav"
write(wavefile, np.column_stack((l, l * 0.3)))
row = engine.load(s, str(wavefile))
baseline = mix()
for code in ("E01.01", "E01.03", "E01.04", "E01.05", "E01.06", "E01.08", "E01.09"):
    uid, ctrl = apply(row, code)
    if code == "E01.01":
        change(row, ctrl, bass=6, treble=-6)
    if code == "E01.06":
        change(row, ctrl, hz1=128, width1=70, boost1=-16)
    if code == "E01.08":
        change(row, ctrl, invert=1, left=50, rpan=100)
    a = mix()
    assert np.isfinite(a).all() and a.std() > 0.001
    x = a[:, 0]
    print(code, "CHANGE", abs(a - baseline).mean(), "POWER", peak(x, 128), peak(x, 6000), flush=True)
    assert abs(a - baseline).mean() > 0.001, code
    if code == "E01.01":
        assert peak(x, 128) > 0.28 and peak(x, 6000) < 0.1
    if code == "E01.04":
        assert peak(x, 128) < 0.001 and peak(x, 6000) > 0.15
        change(row, ctrl, type=2)
        x = mix()[:, 0]
        assert peak(x, 128) > 0.15 and peak(x, 6000) < 0.001
    if code == "E01.06":
        assert peak(x, 128) < 0.05 and peak(x, 6000) > 0.15
    if code == "E01.08":
        assert np.max(np.abs(x + 0.5 * baseline[:, 0])) < 0.0003
    if code == "E01.09":
        assert freq(x) == 440 and peak(x, 6000) < 0.001
    remove(row, uid)
    assert np.allclose(mix(), baseline, atol=0.0003)
engine.delete(s, row)
print("AUDIO EFFECTS PASS", flush=True)
r = engine.create(s, "SOLID", "电话")
for code in sorted(audiofx.PRESETS):
    uid, ctrl = apply(r, code)
    assert r.sound and len(s.bae.layers) == 2
    x = mix()[:, 0]
    print(code, np.max(np.abs(x)), flush=True)
    assert np.max(np.abs(x)) > 0.12
    if code == "P13.01":
        assert np.max(abs(x[int(0.6 * R) : int(0.9 * R)])) < 0.001
        assert timeline.property_rows(r)
    if code == "P13.03":
        assert peak(x, 350) > 0.19 and peak(x, 440) > 0.19
    remove(r, uid)
    assert not r.sound and not list(animation.curves(r.obj))
uid, ctrl = apply(r, "E01.09")
for k, hz in [(0, 240), (30, 880)]:
    ctrl["f1"].set(0, hz)
    ctrl["f1"].insert(k)
finish(c)
a = mix()
assert 245 < freq(a[: R // 8, 0]) < 350 and freq(a[-R:, 0]) == 880
saved = loaded(r)
s.frame_set(15)
finish(c)
assert saved == loaded(r)
source = r.name
other = engine.duplicate(s, r)
r = s.bae.layers[source]
assert loaded(other) == loaded(r)
change(other, dict(audiofx.fields(other.obj, audiofx.stack(other.obj)[0])), level=10)
assert loaded(other) != loaded(r)
engine.delete(s, other)
r = s.bae.layers[source]
path = WORK / "soundfx.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
s = c.scene
r = s.bae.layers[source]
assert loaded(r).packed_file
assert np.allclose(mix(), a, atol=0.0003)
remove(r, uid)
assert not r.sound
assert not [k for k in bpy.data.sounds if k.get(audiofx.BAKED)]
from blender_ae import compositions, flat, model

s.frame_set(0)
uid, ctrl = apply(r, "P13.03")
baseline = mix()
model.select(s, r, sync=False)
comp = compositions.nest(s, "带音调的画面")
assert comp.kind == "FLAT"
assert np.allclose(mix(), baseline, atol=0.0003)
for mode in ("COMP", "FLAT"):
    flat.toggle(s, comp)
    assert comp.kind == mode and np.allclose(mix(), baseline, atol=0.0003)
other = engine.duplicate(s, comp)
assert np.allclose(mix(), baseline * 2, atol=0.001)
engine.delete(s, other)
comp = next(q for q in s.bae.layers if q.source)
assert np.allclose(mix(), baseline, atol=0.001)
engine.delete(s, comp)
assert np.max(abs(mix())) < 0.001
solid = engine.create(s, "SOLID")
key = solid.name
layer = engine.load(s, str(wavefile))
uid, ctrl = apply(layer, "E01.00")
baseline = mix()
model.select(s, layer, sync=False)
model.select(s, s.bae.layers[key], toggle=True, sync=False)
comp = compositions.nest(s, "声音和画面")
assert comp.kind == "FLAT" and np.allclose(baseline, mix(), atol=0.0003)
model.select(s, comp, sync=False)
parent = compositions.nest(s, "两重预合成")
assert np.allclose(baseline, mix(), atol=0.0004)
for kind in ("FLAT", "COMP"):
    flat.toggle(s, parent)
    assert parent.kind == kind and np.allclose(baseline, mix(), atol=0.0004)
parent_uid = parent.name
second = engine.duplicate(s, parent)
assert np.allclose(2 * baseline, mix(), atol=0.001)
s.bae.layers[parent_uid].enabled = False
engine.refresh(s)
assert np.allclose(baseline, mix(), atol=0.0004)
engine.delete(s, second)
assert np.max(abs(mix())) < 0.001
engine.delete(s, s.bae.layers[parent_uid])
assert not s.sequence_editor.strips[:]
from blender_ae.timing import Span

# A sharp impulse must keep the same sample location as the animation.
layer = engine.load(s, str(WORK / "audio-source.wav"))
uid = layer.name
solid = engine.create(s, "SOLID")
model.select(s, s.bae.layers[uid], toggle=True, sync=False)
inner = compositions.nest(s, "内层")
engine.change_span(s, inner, Span.read(inner).retime(200))
assert abs(np.argmax(abs(mix()[:, 0])) - 19200) <= 2
outer = compositions.nest(s, "外层")
engine.change_span(s, outer, Span.read(outer).retime(200))
assert abs(np.argmax(abs(mix()[:, 0])) - 38400) <= 2
flat.toggle(s, outer)
engine.change_span(s, outer, Span.read(outer).shift(6))
assert abs(np.argmax(abs(mix()[:, 0])) - 48000) <= 2
print("AUDIO NEST PASS", flush=True)
print("AUDIO PASS", flush=True)
ba.unregister()
