# SPDX-License-Identifier: GPL-3.0-or-later
"""A reversed layer keeps its cuts, mirrors its animated values and plays whole audio samples."""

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
    catalog,
    compositions,
    engine,
    flat,
    materials,
    model,
)
from blender_ae.audio_dsp import RATE as R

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
    path = WORK / "reverse-mix.wav"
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


from blender_ae.timing import Span

pulse = np.zeros((R * 2, 2))
pulse[0, 0] = 0.4
pulse[-1, 0] = 0.45
pulse[63500, 1] = 0.7
pulse[9600, 0] = 0.8
path = WORK / "reverse-source.wav"
write(path, pulse)
r = engine.load(s, str(path))
dry = mix()


def reverse(row):
    engine.change_span(s, row, Span.read(row).reverse())
    s.frame_set(0)


def sample(expected):
    x = mix()
    print("audio", np.argmax(abs(x), axis=0), np.max(abs(x - expected)), x[0], x[-1], flush=True)
    assert np.max(abs(x - expected)) < 0.0011


sample(pulse)
reverse(r)
sample(dry[::-1])
engine.remap(s, r)
sample(dry[::-1])
reverse(r)
sample(dry)
reverse(r)
sample(dry[::-1])
engine.remap(s, r)
sample(dry[::-1])
reverse(r)
sample(dry)
key = r.name
shape = engine.create(s, "SOLID")
model.select(s, s.bae.layers[key], toggle=True, sync=False)
inner = compositions.nest(s, "画面与声音")
reverse(inner)
sample(dry[::-1])
outer = compositions.nest(s, "嵌套")
sample(dry[::-1])
reverse(outer)
sample(dry)
for mode in ("FLAT", "COMP"):
    flat.toggle(s, outer)
    assert outer.kind == mode
    sample(dry)
reverse(outer)
sample(dry[::-1])
engine.delete(s, outer)
print("AUDIO REVERSE PASS", flush=True)

s = engine.new_scene(width=96, height=64, duration=60)
c.window.scene = s
r = engine.create(s, "SOLID", "卡片", first=13, duration=36, size=(2, 1))
from blender_ae import commands

m = catalog.apply(s, r, "E07.16")
n = catalog.apply(s, r, "E15.08")
tag, ctrl = next(materials.mod_controls(m))
distance = next(ch for _, ch in materials.fx_controls(n) if ch.label == "距离")
channels = [animation.channels(r)["P"], ctrl, distance]
for ch in channels:
    for t, v in [(15, 2), (22, 5), (41, 3)]:
        ch.set(0, v)
        ch.insert(t, 0)
    fc = ch.fcurves(0)[0]
    a, b, d = fc.keyframe_points
    a.interpolation = "BEZIER"
    a.handle_right_type = b.handle_left_type = "FREE"
    a.handle_right = (16, 2.7)
    b.handle_left = (20, 4.8)
    b.interpolation = "LINEAR"
    d.interpolation = "CONSTANT"
    fc.update()


def values(ch):
    fc = ch.fcurves(0)[0]
    return np.array([fc.evaluate(f) for f in np.linspace(13, 48, 211)])


old = {ch.label: values(ch) for ch in channels}
model.select(s, r)
for sign in (-1, 1):
    commands._run(c, ("reverse_layer",))
    for ch in channels:
        print(
            ch.label,
            ch.times(),
            [k.interpolation for k in ch.fcurves(0)[0].keyframe_points],
            np.max(abs(old[ch.label][::sign] - values(ch))),
            flush=True,
        )
        assert np.max(abs(old[ch.label][::sign] - values(ch))) < 1e-4
print("RETIME PASS", flush=True)
ba.unregister()
