# SPDX-License-Identifier: GPL-3.0-or-later
"""Audio for arbitrary layer time curves, including reverse and nested clocks.

Ordinary stretches use Blender's strip timing. A non-linear source time map
needs actual sample positions, since a strip cannot represent a turn-around.
Keep the original sound referenced and cache only the affected occurrence.
"""

import hashlib

import bpy
import numpy as np

from . import animation, audiofx
from .timing import nearest, rate

SOURCE = "bae_time_source"
RESULT = "bae_time_result"
RATE = audiofx.RATE


def original(sound):
    return sound.get(SOURCE) or sound


def curve(row):
    if row.remap:
        items = animation.channels(row)["M"].fcurves()
        return items[0] if items else None


def describe(row, move=0):
    if not row.remap:
        return None
    f = curve(row)
    if not f:
        return float(row.obj.get("bae_seconds", 0.0))
    if f.modifiers or f.sampled_points:
        # Native modifier stacks are editable independently of the key data.
        return hashlib.blake2s(lookup(row)[1].tobytes(), digest_size=12).hexdigest()

    def position(p):
        return round(p[0] - move, 5), p[1]

    return (
        f.extrapolation,
        tuple(
            (
                position(k.co),
                k.interpolation,
                k.easing,
                position(k.handle_left),
                position(k.handle_right),
                k.amplitude,
                k.back,
                k.period,
            )
            for k in f.keyframe_points
        ),
    )


def linear(row):
    # Blender's native strip rate never reverses its sample order.
    if row.stretch < 0:
        return False
    if not row.remap:
        return True
    fc = curve(row)
    if not fc or len(fc.keyframe_points) < 2 or fc.modifiers:
        return False
    points = fc.keyframe_points
    if points[0].co.x > row.first or points[-1].co.x < row.end:
        return False
    scale = 100.0 / (rate(row.id_data) * row.stretch)
    return all(
        (k.interpolation == "LINEAR" or i == len(points) - 1)
        and abs(k.co.y - (k.co.x - row.origin) * scale) < 2.0e-6
        for i, k in enumerate(points)
    )


def lookup(row):
    """Linear keys are exact. Sample curved segments at subframe spacing,
    keeping both sides of a hold without interpolating across its jump."""
    f = curve(row)
    shift = 1 if row.stretch < 0 else 0
    start, end = row.first - shift, row.end - shift
    if f and (f.modifiers or f.sampled_points):
        x = np.linspace(start, end, max(2, (end - start) * 16 + 1))
        return x, np.fromiter((f.evaluate(t) for t in x), float, count=len(x))
    if not f or not f.keyframe_points:
        return np.array([0.0]), np.array([float(row.obj.get("bae_seconds", 0.0))])
    keys = list(f.keyframe_points)
    samples = {float(start): f.evaluate(start), float(end): f.evaluate(end)}
    for i, k in enumerate(keys):
        x, y = k.co
        if start <= x <= end:
            samples[x] = y
        if i + 1 == len(keys):
            break
        stop = keys[i + 1].co.x
        lo, hi = max(start, x), min(end, stop)
        if hi <= lo:
            continue
        if k.interpolation == "CONSTANT":
            if stop <= end:
                samples[np.nextafter(float(stop), -np.inf)] = y
        elif k.interpolation != "LINEAR":
            n = max(2, int(np.ceil((hi - lo) * 16)))
            for j in range(1, n):
                t = lo + j * (hi - lo) / n
                samples[t] = f.evaluate(t)
    times = sorted(samples)
    return np.array(times), np.array([samples[t] for t in times])


def positions(rows, frames):
    active = np.ones(len(frames), dtype=bool)
    for fps, first, end, origin, factor, mapping, start in rows:
        active &= (frames >= first) & (frames < end)
        # The image plays its final frame at end-1. Continuous audio at that
        # image starts at the far boundary of the frame and runs to its start.
        if factor < 0:
            frames = frames - 1
        if mapping is None:
            seconds = (frames - origin) * factor
        else:
            seconds = np.interp(frames, *mapping)
        frames = seconds * fps + start
    return seconds * RATE - 0.5, active


def read(data, pos, active):
    # Map sample centres. Freeze holds the picture and emits silence, never
    # the DC level of an arbitrary sample. Backwards motion keeps stereo.
    # Use the smaller one-sided derivative. A discontinuous key is a cut,
    # not a burst of high-speed sound at the boundary of two holds.
    diff = np.abs(np.diff(pos))
    speed = np.minimum(np.r_[diff[0], diff], np.r_[diff, diff[-1]])
    active &= (pos >= -0.5) & (pos < len(data) - 0.5) & (speed > 1.0e-7)
    result = np.zeros((len(pos), 2), np.float32)
    if not np.any(active):
        return result
    coords = pos[active]
    i = np.floor(coords).astype(np.int64)
    fraction = (coords - i).astype(np.float32)
    limit = len(data) - 1
    left = data[np.clip(i, 0, limit)]
    right = data[np.clip(i + 1, 0, limit)]
    values = left + fraction[:, None] * (right - left)
    # Low-pass accelerated sections before decimation. Use a windowed
    # sinc kernel and normalise at the edges of short sources.
    fast = speed[active] > 1.0001
    if np.any(fast):
        cutoff = (1.0 / speed[active][fast]).astype(np.float32)
        base = i[fast]
        offset = fraction[fast]
        mixed = np.zeros((len(base), 2), np.float32)
        total = np.zeros(len(base), np.float32)
        for shift in range(-9, 11):
            j = base + shift
            d = shift - offset
            weights = np.sinc(d * cutoff) * np.sinc(d / 10)
            weights *= (j >= 0) & (j <= limit)
            mixed += data[np.clip(j, 0, limit)] * weights[:, None]
            total += weights
        values[fast] = mixed / np.maximum(total, 1.0e-6)[:, None]
    result[active] = values
    return result


def blocks(chain, sound):
    data = audiofx.samples(sound)
    root, layer = chain[0]
    step = rate(root) / RATE
    size = max(1, nearest((layer.end - layer.first) / step))
    rows = []
    for sc, row in chain:
        mapping = lookup(row) if row.remap else None
        src = row.source
        rows.append(
            (
                rate(src) if src else 1.0,
                row.first,
                row.end,
                row.origin,
                100.0 / (rate(sc) * row.stretch),
                mapping,
                src.frame_start if src else 0,
            )
        )
    for i in range(0, size, RATE):
        # One adjacent sample at both ends keeps speed continuous across blocks.
        time = layer.first + (np.arange(i - 1, min(size, i + RATE) + 1) + 0.5) * step
        pos, active = positions(rows, time)
        yield read(data, pos, active)[1:-1]


def baked(chain, source):
    record = [source.filepath]
    for j, (scene, row) in enumerate(chain):
        move = row.first if j == 0 else 0.0
        record.append(
            (
                rate(scene),
                row.first - move,
                row.end - move,
                round(row.origin - move, 5),
                row.stretch,
                scene.frame_start,
                describe(row, move),
            )
        )
    digest = hashlib.blake2s(repr(record).encode(), digest_size=12).hexdigest()
    for sound in bpy.data.sounds:
        if sound.get(RESULT) == digest and sound.get(SOURCE) == source:
            return sound
    with audiofx.file_from_blocks(blocks(chain, source), digest) as path:
        sound = bpy.data.sounds.load(str(path), check_existing=False)
        try:
            sound.name = "时间重映射 · " + chain[0][1].title
            sound[RESULT] = digest
            sound[SOURCE] = source
            sound.pack()
            if not sound.packed_file:
                raise ValueError("无法将变速后的声音写入项目")
        except Exception:
            bpy.data.sounds.remove(sound)
            raise
    return sound


def sync(strip, chain):
    """Return True when the strip represents one already retimed interval."""
    old = strip.sound
    source = original(old)
    if all(linear(r) for _, r in chain):
        if old != source:
            strip.sound = source
            audiofx.drop(old)
        return False
    from . import canvas

    layer = chain[0][1]
    if canvas.drag.get("timing"):
        layer.obj["bae_time_pending"] = True
        return True
    sound = baked(chain, source)
    if sound != old:
        strip.sound = sound
        audiofx.drop(old)
    strip.retiming_keys.reset()
    strip.content_start = layer.first
    strip.right_handle = layer.end
    strip.left_handle = layer.first
    return True
