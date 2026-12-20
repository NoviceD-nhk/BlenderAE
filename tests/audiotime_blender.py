"""Time curves act on actual PCM, with independent audio, nested clips and editing."""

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
from blender_ae import (
    animation,
    audio_time,
    audiofx,
    catalog,
    compositions,
    engine,
    flat,
    materials,
    model,
)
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
    path = WORK / "time-mix.wav"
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


def freq(x):
    return np.argmax(np.abs(np.fft.rfft(x))) * R / len(x)


def remove(row, uid):
    audiofx.change(s, row, uid, "delete")


def loaded(row):
    return engine.sound_strip(s, row).sound


pulse = np.zeros((R * 2, 2))
pulse[9600, 0] = 0.5
path = WORK / "time-original.wav"
write(path, pulse)
original = path.read_bytes()
row = engine.load(s, str(path))
dry = loaded(row)
assert np.max(abs(mix() - pulse)) < 0.001
from blender_ae.timing import Span


def peak(a, want, delta=0):
    sample = np.argmax(np.abs(a[:, 0]))
    print("pulse", sample, want, float(a[sample, 0]), flush=True)
    assert abs(sample - want) <= delta and a[sample, 0] > 0.08 and np.max(abs(a[:, 1])) < 0.001


def clock(row, *pairs):
    if not row.remap:
        engine.remap(s, row)
    ch = animation.channels(row)["M"]
    ch.disable()
    for t, v in pairs:
        ch.set(0, v)
        ch.insert(t)
    finish(c)
    return ch


def clean():
    assert not any(x.get(audio_time.RESULT) for x in bpy.data.sounds)


uid = row.name
engine.remap(s, row)
assert loaded(row) == dry
peak(mix(), 9600)
clock(row, (0, 2), (60, 0))
result = loaded(row)
assert result.packed_file and audio_time.original(result) == dry
peak(mix(), 2 * R - 1 - 9600)
s.frame_set(15)
finish(c)
assert result == loaded(row)
peak(mix(), 2 * R - 1 - 9600)
s.frame_set(0)
# A reversed effect inside a reversed time curve should undo the reversal.
uidfx, ctrl = apply(row, "E01.00")
peak(mix(), 9600)
assert row.obj[audiofx.ORIGINAL] == dry
audiofx.change(s, row, uidfx, "toggle")
peak(mix(), 2 * R - 1 - 9600)
remove(row, uidfx)
assert audio_time.original(loaded(row)) == dry
peak(mix(), 2 * R - 1 - 9600)
copy = engine.duplicate(s, row)
assert loaded(s.bae.layers[uid]) == loaded(copy)
clock(copy, (0, 0), (60, 2))
assert loaded(copy) == dry
out = mix()
assert min(out[9600, 0], out[2 * R - 1 - 9600, 0]) > 0.49
engine.delete(s, copy)
row = s.bae.layers[uid]
peak(mix(), 2 * R - 1 - 9600)
curve = clock(row, (0, 0), (15, 1), (30, 1), (60, 0))
out = mix()
peak(out[: R // 2], 4800, 1)
peak(out[R:], R - 1 - 9600)
assert np.max(abs(out[R // 2 : R])) < 0.001
engine.remap(s, row)
assert loaded(row) == dry
clean()
peak(mix(), 9600)
clock(row, (0, 2), (60, 0))
asset = WORK / "time-remap.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(asset))
bpy.ops.wm.open_mainfile(filepath=str(asset))
s = c.scene
row = s.bae.layers[uid]
assert loaded(row).packed_file
peak(mix(), 2 * R - 1 - 9600)
engine.remap(s, row)
peak(mix(), 9600)
clean()
engine.delete(s, row)
# Check pitch against a known 240 Hz signal, decimate an ultrasonic overtone.
t = (np.arange(R * 2) + 0.5) / R
chord = WORK / "time-tone.wav"
left = 0.3 * np.sin(2 * np.pi * 240 * t)
write(chord, np.column_stack((left, 0.3 * np.sin(2 * np.pi * 18000 * t))))
row = engine.load(s, str(chord))
ch = clock(row, (0, 0), (15, 1), (30, 1), (60, 0))
out = mix()
print("frequency", freq(out[: R // 2, 0]), freq(out[R:, 0]), np.std(out[32 : R // 2 - 32, 1]), flush=True)
assert freq(out[: R // 2, 0]) == 480 and freq(out[R:, 0]) == 240
assert np.std(out[32 : R // 2 - 32, 1]) < 0.01
assert np.max(abs(out[R // 2 + 4 : R - 4])) < 0.001
# Freeze to another frame, without a click on either side of the jump.
k = ch.fcurves()[0].keyframe_points[0]
k.interpolation = "CONSTANT"
ch.fcurves()[0].update()
finish(c)
assert np.max(abs(mix()[: R - 4])) < 0.001
# Bezier time sampling actually follows Blender's own F-curve.
ch = clock(row, (0, 0), (30, 1.5), (60, 2))
f = ch.fcurves()[0]
for k in f.keyframe_points:
    k.interpolation = "BEZIER"
    k.handle_left_type = k.handle_right_type = "AUTO_CLAMPED"
f.update()
finish(c)
out = mix()
x, y = audio_time.lookup(row)
for at in (0.1, 0.6, 1.1, 1.9):
    assert abs(np.interp(30 * at, x, y) - f.evaluate(30 * at)) < 0.00001
    i = int(R * at)
    pitch = 240 * (f.evaluate((at + 0.05) * 30) - f.evaluate((at - 0.05) * 30)) / 0.1
    # Count upward crossings. An FFT peak is unstable on a steep chirp.
    window = out[i - R // 20 : i + R // 20, 0]
    measured = np.count_nonzero((window[:-1] <= 0) & (window[1:] > 0)) * 10
    print("bezier", measured, pitch, flush=True)
    assert abs(measured - pitch) < 20
engine.delete(s, row)
clean()
# Time curves compose with inner shifts and stretches.
row = engine.load(s, str(path))
key = row.name
solid = engine.create(s, "SOLID")
model.select(s, s.bae.layers[key], toggle=True, sync=False)
inner = compositions.nest(s, "内层")
engine.change_span(s, inner, Span.read(inner).retime(200))
peak(mix(), 19200, 2)
outer = compositions.nest(s, "外层")
clock(outer, (0, 2), (60, 0), (120, 4))
peak(mix(), 76800, 2)
for mode in ("FLAT", "COMP"):
    flat.toggle(s, outer)
    assert outer.kind == mode
    peak(mix(), 76800, 2)
engine.change_span(s, outer, Span.read(outer).shift(3))
peak(mix(), 81600, 2)
engine.remap(s, outer)
peak(mix(), 24000, 2)
clean()
engine.delete(s, outer)
assert original == path.read_bytes()
assert np.max(abs(mix())) < 0.001
print("AUDIOTIME PASS", flush=True)
ba.unregister()
