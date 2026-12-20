# SPDX-License-Identifier: GPL-3.0-or-later
"""Build offline audio examples with the real layer DSP. No playback device."""

import json
import os
import sys
import tempfile
import wave
import zlib
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as addon
from blender_ae import audiofx, catalog, engine
from blender_ae.audio_dsp import RATE

assert bpy.app.background and tuple(bpy.app.version[:2]) == (5, 3)
assert Path(os.environ["BLENDER_USER_RESOURCES"]).resolve().is_relative_to(ROOT / ".work")
DURATION = 3
PEAKS = 96
# Examples for effects that depend on a wet mix or EQ. User defaults are unchanged.
TUNE = {
    "E01.01": {"bass": 10, "treble": -9},
    "E01.03": {"delay": 9, "depth": 72, "hz": 2.2, "voices": 4, "stereo": 1},
    "E01.05": {"depth": 55, "amplitude": 67},
    "E01.06": {"hz1": 139, "boost1": -10, "hz2": 552, "width2": 240, "boost2": 9},
    "E01.08": {"lpan": 90, "rpan": -92, "left": 47},
}


def chime():
    """A short original stereo arpeggio with low and high partials."""
    t = np.arange(RATE * DURATION, dtype=np.float64) / RATE
    wave = np.zeros((len(t), 2), np.float64)
    for beat, note, pan in (
        (0.04, 49, 0.26),
        (0.12, 61, 0.62),
        (0.43, 68, 0.32),
        (0.72, 71, 0.59),
        (1.03, 76, 0.74),
        (1.39, 68, 0.18),
        (1.68, 73, 0.82),
    ):
        span = np.maximum(t - beat, 0)
        angle = 2 * np.pi * 440 * 2 ** ((note - 69) / 12) * span
        tone = (
            np.sin(angle)
            + 0.46 * np.sin(angle * 1.999)
            + 0.34 * np.sin(angle * 3)
            + 0.24 * np.sin(angle * 6.01)
        )
        tone *= np.minimum(span * 220, 1) * np.exp(-span * (2.5 if note < 60 else 4.7))
        wave += tone[:, None] * np.sqrt([1 - pan, pan])
    return (0.36 * wave / np.max(np.abs(wave))).astype(np.float32)


def clip(scene, path, code):
    row = (
        engine.load(scene, str(path))
        if code.startswith("E01") and code != "E01.09"
        else engine.create(scene, "SOLID", duration=DURATION * 30)
    )
    try:
        fx = catalog.apply(scene, row, code)
        if code in TUNE:
            channels = dict(audiofx.fields(row.obj, fx))
            for key, value in TUNE[code].items():
                channels[key].set(0, value)
        return audiofx.generate(scene, row, audiofx.stack(row.obj))
    finally:
        engine.delete(scene, row)


def encode(data):
    # Retain stereo for the mixer and chorus examples. Half-rate PCM with a
    # band-limited decimator reduces the installation size and avoids extra codecs.
    assert data.shape == (DURATION * RATE, 2) and np.isfinite(data).all()
    kernel = np.sinc(np.arange(-40, 41) * 0.44) * np.blackman(81)
    pcm = np.stack([np.convolve(ch, kernel / kernel.sum(), mode="same")[::2] for ch in data.T], axis=-1)
    edges = np.linspace(0.0, 1.0, RATE // 200)
    pcm[: len(edges)] *= edges[:, None]
    pcm[-len(edges) :] *= edges[::-1, None]
    peak = np.abs(pcm).max()
    assert peak > 0.0001
    peaks = np.rint(np.abs(pcm.reshape(PEAKS, -1, 2)).max(1).T / peak * 255).astype("u1")
    # Cap examples below -14dBFS. Do not raise quiet effects to full output.
    pcm = np.rint(pcm * 32767 * min(0.65, 0.19 / peak)).astype("<i2")
    return peaks.tobytes().hex(), zlib.compress(pcm.tobytes(), 8)


def run():
    scene = engine.new_scene(width=96, height=54, duration=DURATION * 30)
    bpy.context.window.scene = scene
    scene.frame_set(0)
    idx = {}
    blob = bytearray()
    with tempfile.TemporaryDirectory(dir=ROOT / ".work") as scratch:
        path = Path(scratch) / "原声.wav"
        with wave.open(str(path), "wb") as file:
            file.setparams((2, 2, RATE, 0, "NONE", "raw"))
            file.writeframes(np.rint(chime() * 32767).astype("<i2").tobytes())
        for code in ["dry", *sorted(catalog.AUDIO)]:
            samples = chime() if code == "dry" else clip(scene, path, code)
            peaks, raw = encode(samples)
            idx[code] = [len(blob), len(raw), peaks]
            blob.extend(raw)
            print(code, len(raw), flush=True)
    header = json.dumps(
        {"rate": RATE // 2, "seconds": DURATION, "index": idx}, separators=(",", ":")
    ).encode("ascii")
    (ROOT / "blender_ae" / "audition.dat").write_bytes(header + b"\n" + blob)
    print("AUDIO SAMPLES PASS", len(blob), flush=True)


addon.register()
try:
    run()
finally:
    addon.unregister()
