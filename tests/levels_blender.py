"""Audio level, instance clocks and the waveform view against PCM samples."""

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
    compositions,
    engine,
    flat,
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
    path = WORK / "level-mix.wav"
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


from math import log10

from blender_ae import levels, waveforms
from blender_ae.timeline import Track
from blender_ae.timing import Span

SPLIT = -20 * log10(2)
tt = np.arange(2 * R) / R
data = np.column_stack((np.sin(tt * 440 * 2 * np.pi), np.sin(tt * 220 * 2 * np.pi))) * 0.5
path = WORK / "音频电平.wav"
write(path, data)
layer = engine.load(s, str(path))


def check(want, lo=0.3, hi=1.7):
    s.frame_set(round(lo * 30))
    out = mix()
    region = out[int(lo * R) : int(hi * R)]
    val = np.max(abs(region), axis=0)
    print("levels", want, val, flush=True)
    assert abs(val - want).max() < 0.002, val


def change(row, db):
    ch = animation.channels(row)["D"]
    ch.set(0, db)
    finish(c)
    return ch


assert levels.present(layer)
check(0.5)
change(layer, SPLIT)
check(0.25)
change(layer, -96)
check(0.0)
change(layer, 0)
ch = animation.channels(layer)["D"]
for t, v in [(2, 0), (8, 0), (10, SPLIT), (58, SPLIT)]:
    ch.set(0, v)
    ch.insert(t)
finish(c)
check(0.25, 0.5, 1.65)
check(0.5, 0.09, 0.23)
ch.disable()
change(layer, 0)
visual = engine.create(s, "SOLID")
layer = next(r for r in s.bae.layers if r.kind == "SOUND")
model.select(s, layer, toggle=True, sync=False)
inner = compositions.nest(s, "音画")

assert levels.present(inner)
change(inner, SPLIT)
check(0.25)
levels.toggle(inner, "enabled")
engine.refresh(s)
assert not inner.enabled and levels.enabled(inner)
check(0.25)
levels.toggle(inner, "enabled")
levels.toggle(inner, "audio_switch")
engine.refresh(s)
check(0.0)
levels.toggle(inner, "audio_switch")
engine.refresh(s)
check(0.25)
outer = compositions.nest(s, "音量嵌套")
change(outer, SPLIT)
check(0.125)
for _ in range(2):
    flat.toggle(s, outer)
    check(0.125)
copy = engine.duplicate(s, outer)
check(0.25)
change(copy, 0)
check(0.375)
engine.delete(s, copy)
outer = next(x for x in s.bae.layers if x.source)
assert levels.present(outer)
check(0.125)
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "levels.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "levels.blend"))
s = c.scene
check(0.125)
for row in list(s.bae.layers):
    if row.source:
        engine.delete(s, row)
        break
pulse = WORK / "level-impulse.wav"
x = np.zeros((R * 2, 2))
x[9600, 0] = 0.5
write(pulse, x)
row = engine.load(s, str(pulse), 0)


def expect(row, timeline, expected, n=600):
    for strip in levels.strips(row):
        sound = strip.sound
        waveforms._cache[sound.session_uid, sound.filepath] = waveforms.summarize(sound)
    low, high = waveforms.envelope(row, timeline, n)
    print("waveform", expected, np.argmax(high[:, 0]), np.max(high[:, 0]), flush=True)
    assert abs(np.argmax(high[:, 0]) - expected) <= 1 and abs(high[:, 0].max() - 0.5) < 0.03
    assert not high[:, 1].any()


span = Track(0, 600, 0, 10)
expect(row, span, 60)
engine.change_span(s, row, Span.read(row).retime(200))
expect(row, span, 120)
expect(row, Track(0, 600, 10, 30), 60)
b = engine.sound_strip(s, row)
assert b.content_duration == 120
nested = compositions.nest(s, "波形")
expect(nested, span, 120)
print("LEVELS PASS", flush=True)
ba.unregister()
