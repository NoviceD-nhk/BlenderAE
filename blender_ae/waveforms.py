# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, in-memory stereo peaks shared by source and layer previews."""

import bpy

from . import canvas as ui

_cache = {}
_pending = set()


def reset():
    _pending.clear()
    _cache.clear()


def summarize(sound):
    import aud
    import numpy as np

    from . import audiofx

    if sound.packed_file:
        data = audiofx.samples(sound)
    else:
        stream = aud.Sound.file(bpy.path.abspath(sound.filepath, library=sound.library))
        if stream.specs[1] != aud.CHANNELS_STEREO:
            stream = stream.rechannel(aud.CHANNELS_STEREO)
        # Keep the disposable scratch bounded when previewing long recordings.
        if stream.length * stream.specs[0] > 12_000_000:
            target = max(1000, int(12_000_000 / max(1, stream.length)))
            stream = stream.resample(min(target, int(stream.specs[0])), 0)
        data = stream.data()
    if data is None or not len(data):
        raise ValueError("音轨为空")
    width = min(16384, len(data))
    indices = (np.arange(width) * len(data) // width).astype(int)
    return np.minimum.reduceat(data, indices, axis=0), np.maximum.reduceat(data, indices, axis=0)


def request(sound):
    if not sound:
        return
    from . import workspace

    key = (sound.session_uid, sound.filepath)
    if key in _cache:
        return _cache[key]
    if key in _pending:
        return
    _pending.add(key)

    def read():
        if key not in _pending:
            return
        _pending.discard(key)
        target = next((s for s in bpy.data.sounds if s.session_uid == key[0]), None)
        if not target:
            return
        while len(_cache) >= 24:
            _cache.pop(next(iter(_cache)))
        try:
            _cache[key] = summarize(target)
        except Exception as e:
            print("音频预览不可用", e, flush=True)
            _cache[key] = False
        workspace.redraw()

    workspace.later(read, 0.02)


def draw(c, sound, x, y, w, h, start=0.0, end=1.0, *, compact=False):
    if w < 2 or h < 3:
        return
    peaks = request(sound)
    if peaks is None or peaks is False:
        c.line(x, y + h / 2, x + w, y + h / 2, "555555", 0.65)
        if not compact:
            c.label(
                x + w / 2,
                y + h / 2 - 12,
                "正在读取音频…" if peaks is None else "没有可用的波形",
                ui.DIM,
                10,
                align="CENTER",
            )
        return
    import numpy as np

    low, high = peaks
    n = min(2048, max(2, round(w)))
    fraction = np.linspace(start, end, n + 1)
    edges = np.floor(fraction * len(low)).astype(int).clip(0, len(low) - 1)
    active = (fraction[:-1] >= 0) & (fraction[:-1] < 1.0)
    # reduceat includes a single sample for repeated indices (deep timeline zoom).
    left = np.minimum.reduceat(low, edges, axis=0)[:-1]
    right = np.maximum.reduceat(high, edges, axis=0)[:-1]
    if compact:
        left = left.min(axis=1, keepdims=True)
        right = right.max(axis=1, keepdims=True)
    for i in range(left.shape[1]):
        cy = y + h * (i + 0.5) / left.shape[1]
        radius = h * 0.48 / left.shape[1]
        c.rect(x, cy, w, 0.65, "50575c")
        if not compact:
            c.label(x - 5, cy, "左" if i == 0 else "右", ui.DIM, 9, 12, "RIGHT")
        for j in np.nonzero(active)[0]:
            lo = min(0.0, max(-1.0, left[j, i]))
            hi = max(0.0, min(1.0, right[j, i]))
            if hi - lo > 1.0e-5:
                c.rect(x + j * w / n, cy - hi * radius, w / n, max(0.8, (hi - lo) * radius), "8caebf")
