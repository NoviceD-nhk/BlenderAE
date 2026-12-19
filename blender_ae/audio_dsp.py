# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample-domain processing for Blender AE. Signals have shape (frames, 2).
A parameter is a scalar or an envelope sampled at the stream rate. Keep headroom
until writing the final PCM stream. No audio device is opened.
"""

import math

import numpy as np

RATE = 48000
TAU = 2 * math.pi


def column(v):
    return v[:, None] if isinstance(v, np.ndarray) and v.ndim else v


def phase(f, n):
    if np.isscalar(f):
        return np.arange(n, dtype=np.float64) * (f / RATE)
    a = np.empty(n, dtype=np.float64)
    a[0] = 0
    np.cumsum(f[:-1], out=a[1:])
    a /= RATE
    return a


def osc(phase, shape, seed=0):
    if np.isscalar(shape):
        if shape == 1:
            return np.sin(TAU * phase)
        if shape == 2:
            return 1 - 4 * np.abs(np.remainder(phase + 0.25, 1) - 0.5)
        if shape == 3:
            return 2 * np.remainder(phase, 1) - 1
        if shape == 4:
            return np.where(np.remainder(phase, 1) < 0.5, 1.0, -1.0)
        return np.random.default_rng(91 + seed).uniform(-1, 1, len(phase))
    values = np.zeros(len(phase))
    for kind in np.unique(shape):
        mask = shape == kind
        values[mask] = osc(phase, kind, seed)[mask]
    return values


def tone(n, p):
    result = np.zeros(n, dtype=np.float32)
    for j in range(1, 6):
        f = p["f" + str(j)]
        if np.isscalar(f) and f == 0:
            continue
        result += osc(phase(f, n), p["shape"], j) * (f > 0)
    result *= p["level"] * 0.01
    return np.column_stack((result, result))


def sample(data, at):
    # Linear interpolation with silence outside the clip, never a wraparound.
    idx = np.floor(at).astype(np.int64)
    w = (at - idx).astype(np.float32)[:, None]
    idx = idx.clip(0, len(data) - 1)
    return (data[idx] * (1 - w) + data[(idx + 1).clip(0, len(data) - 1)] * w) * column(
        (at >= 0) & (at < len(data))
    )


def shift(data, delay):
    if np.isscalar(delay):
        k = max(0, int(round(delay)))
        if k == 0:
            return data.copy()
        out = np.zeros_like(data)
        if k < len(data):
            out[k:] = data[:-k]
        return out
    return sample(data, np.arange(len(data)) - delay)


def mix(original, wet, p):
    return original * column(p["dry"] * 0.01) + wet * column(p["wet"] * 0.01)


def echo(data, p):
    delay = p["delay"] * (RATE / 1000)
    feedback = p["feedback"] * 0.01
    first = shift(data, delay)
    if np.isscalar(delay) and np.isscalar(feedback):
        # y[k] = x[k-d] + f y[k-d]. Repeated squaring keeps short stereo
        # delays efficient even for minutes of audio.
        d = max(1, int(round(delay)))
        while d < len(data) and abs(feedback) > 1e-5:
            first[d:] += feedback * first[:-d]
            feedback *= feedback
            d *= 2
    else:
        # Time-dependent feedback requires following the evolving delay.
        last = first
        for _ in range(64):
            last = shift(last * column(feedback), delay)
            if np.max(np.abs(last)) < 1 / 65536:
                break
            first = first + last
    pan = p["pan"] * 0.01
    first[:, 0] *= 1 - np.maximum(0, pan)
    first[:, 1] *= 1 + np.minimum(0, pan)
    return mix(data, first * column(p["amount"] * 0.01), p)


def modulate(data, p):
    period = phase(p["hz"], len(data))
    signal = osc(period, p["shape"])
    at = np.arange(len(data)) + signal * (0.00005 * RATE * p["depth"])
    return sample(data, at) * column(1 - 0.005 * p["amplitude"] * (1 + signal))


def chorus(data, p):
    wet = np.zeros_like(data)
    voices = p["voices"]
    ph = phase(p["hz"], len(data))
    for j in range(int(np.max(voices))):
        wave = np.sin(TAU * (ph + j * p["angle"] / 360))
        delay = (j + 1) * p["delay"] * (RATE / 1000) * (1 + wave * p["depth"] * 0.01)
        part = shift(data, delay)
        part[:, 1 - j % 2] *= 1 - p["stereo"]
        wet += part * column((voices > j) / voices)
    return mix(data, wet * column(1 - 2 * p["invert"]), p)


def spectrum_effect(data, code, p):
    # Overlap-add, with a square-root Hann window on each side. Blocks share
    # the instantaneous cutoff/gain including animated changes in the timeline.
    size = 4096
    hop = size // 2
    freq = np.fft.rfftfreq(size, 1 / RATE)
    win = np.sin(math.pi * np.arange(size) / size).astype(np.float32)[:, None]
    x = np.pad(data, ((hop, size), (0, 0)))
    y = np.zeros_like(x)
    for i in range(0, len(data) + hop, hop):

        def v(k):
            a = p[k]
            return a if np.isscalar(a) else a[min(i, len(data) - 1)]

        if code == "E01.01":
            bass = 1 / (1 + (freq / 240) ** 4)
            treble = 1 - 1 / (1 + (freq / 4100) ** 4)
            gain = 10 ** ((v("bass") * bass + v("treble") * treble) / 20)
        elif code == "E01.04":
            ratio = freq / max(1, v("cutoff"))
            power = ratio**8
            gain = np.sqrt((power if v("type") == 1 else 1) / (1 + power))
        else:
            level = np.zeros_like(freq)
            for band in "123":
                if not v("on" + band):
                    continue
                dist = (freq - v("hz" + band)) / max(1, v("width" + band))
                level += v("boost" + band) * np.exp(-4 * math.log(2) * dist * dist)
            gain = 10 ** (level / 20)
        spec = np.fft.rfft(x[i : i + size] * win, axis=0)
        block = np.fft.irfft(spec * gain[:, None], n=size, axis=0)
        y[i : i + size] += block * win
    out = y[hop : hop + len(data)]
    return mix(data, out, p) if code == "E01.04" else out


def reverb(data, p):
    # Deterministic scattered early reflections and a diffuse stereo tail.
    # Each tap uses a progressively darker, quieter copy of the input.
    gen = np.random.default_rng(73)
    wet = np.zeros_like(data)
    scatter = p["diffuse"] * 0.01
    damp = 1 - p["bright"] * 0.01
    pre = p["time"] * 0.001
    tail = np.maximum(0.01, p["decay"])
    for j in range(42):
        spread = 1 + scatter * gen.uniform(-0.66, 0.66)
        age = (j + 0.5) * spread / 42
        delta = pre * spread + age * age * tail
        if np.min(delta) * RATE >= len(data):
            continue
        reflection = shift(data, delta * RATE)
        if j % 3 == 1:
            reflection = reflection[:, ::-1]
        tint = column(damp * min(0.95, 0.3 + j / 40))
        for _ in range(1 + j // 14):
            reflection[1:] = reflection[1:] * (
                1 - (tint[1:] if isinstance(tint, np.ndarray) else tint)
            ) + reflection[:-1] * (tint[1:] if isinstance(tint, np.ndarray) else tint)
        volume = np.exp(-6.91 * age * age) * 0.28
        wet += reflection * column(volume) * gen.choice([-1, 1], size=2)
    return mix(data, wet, p)


def process(data, code, p):
    if code == "E01.00":
        out = data[::-1]
        if np.isscalar(p["swap"]):
            return out[:, ::-1].copy() if p["swap"] else out.copy()
        return np.where(column(p["swap"]) > 0, out[:, ::-1], out)
    if code in {"E01.01", "E01.04", "E01.06"}:
        out = spectrum_effect(data, code, p)
    elif code == "E01.02":
        out = echo(data, p)
    elif code == "E01.03":
        out = chorus(data, p)
    elif code == "E01.05":
        out = modulate(data, p)
    elif code == "E01.07":
        out = reverb(data, p)
    elif code == "E01.08":
        left = data[:, 0] * (p["left"] * 0.01)
        right = data[:, 1] * (p["right"] * 0.01)
        a = (p["lpan"] + 100) * 0.005
        b = (p["rpan"] + 100) * 0.005
        out = np.column_stack((left * (1 - a) + right * (1 - b), left * a + right * b)) * column(
            1 - 2 * p["invert"]
        )
    elif code == "E01.09":
        out = tone(len(data), p)
    else:
        raise ValueError("未知的音频效果")
    return np.asarray(out, dtype=np.float32)
