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


def columns(peaks, n, start, end):
    """Reduce just the visible interval, preserving single-sample peaks."""
    import numpy as np

    low, high = peaks
    positions = np.linspace(start, end, n + 1)
    inside = (positions[:-1] < 1) & (positions[1:] > 0)
    idx = np.floor(positions * len(low)).astype(int).clip(0, len(low) - 1)
    # A final boundary equal to len(data) would exceed reduceat's range.
    # The unbounded final bucket must include the last physical sample.
    if end >= 1:
        idx = idx[:-1]
    a = np.minimum.reduceat(low, idx, axis=0)[:n]
    b = np.maximum.reduceat(high, idx, axis=0)[:n]
    a[~inside] = b[~inside] = 0
    return a, b


def paint(c, a, b, x, y, w, h, *, labels=True, color="8caebf"):
    import numpy as np

    n, channels = a.shape
    a = a.clip(-1.0, 0.0)
    b = b.clip(0.0, 1.0)
    for i in range(channels):
        cy = y + h * (i + 0.5) / channels
        radius = h * 0.47 / channels
        c.rect(x, cy, w, 0.65, "50575c")
        if labels:
            c.label(x - 5, cy, "左" if i == 0 else "右", ui.DIM, 9, 12, "RIGHT")
        for j in np.flatnonzero(b[:, i] - a[:, i] > 1e-5):
            hi, lo = float(b[j, i]), float(a[j, i])
            c.rect(x + j * w / n, cy - hi * radius, w / n, max(0.8, (hi - lo) * radius), color)


def draw(c, sound, x, y, w, h):
    if w < 2 or h < 3:
        return
    peaks = request(sound)
    if not peaks:
        c.line(x, y + h / 2, x + w, y + h / 2, "555555", 0.65)
        c.label(
            x + w / 2,
            y + h / 2 - 12,
            "正在读取音频…" if peaks is None else "没有可用的波形",
            ui.DIM,
            10,
            align="CENTER",
        )
        return
    a, b = columns(peaks, min(2048, max(2, round(w * c.scale))), 0.0, 1.0)
    paint(c, a, b, x, y, w, h)


def interval(row, track):
    """Intersect handles with the exposure. Handles already include the
    native strip stretch or the re-sampled time-remapped PCM interval."""
    start = max(track.left, track.x(row.first))
    stop = min(track.right, track.x(row.end))
    return start, stop


def envelope(row, track, n):
    import numpy as np

    from . import levels

    x, right = interval(row, track)
    low = np.zeros((n, 2), dtype=np.float32)
    high = low.copy()
    for strip in levels.strips(row):
        peaks = request(strip.sound)
        if not peaks:
            continue
        first = track.x(strip.left_handle)
        last = track.x(strip.right_handle)
        if first >= right or last <= x:
            continue
        # Use one global pixel grid across all nested strips.
        px = (right - x) / n
        if px <= 0:
            break
        i = max(0, int((first - x) / px))
        j = min(n, int(np.ceil((last - x) / px)))
        if i >= j:
            continue
        origin = track.x(strip.content_start)
        size = max(1.0e-6, strip.content_duration * track.px)
        a, b = columns(
            peaks, j - i, (max(x + i * px, first) - origin) / size, (min(x + j * px, last) - origin) / size
        )
        low[i:j] = np.minimum(low[i:j], a)
        high[i:j] = np.maximum(high[i:j], b)
    return low, high


def timeline(c, row, tr, y, h):
    from . import levels

    x, right = interval(row, tr)
    w = right - x
    c.rect(0, y, tr.left, h, "303030" if row.selected else "262626")
    c.rect(0, y + h - 0.7, tr.right, 0.7, "181818")
    c.icon(58, y + 10, "UI_SPEAKER", ui.DIM, 12)
    c.label(72, y + 10, "波形", ui.TEXT, 10.4)
    c.hit(48, y, 95, 19, "hide_waveform", row.name)
    for i, channel in enumerate(("左", "右")):
        c.label(tr.left - 14, y + h * (0.25 + i * 0.5), channel, ui.DIM, 9.5, 16, "RIGHT")
    c.hit(tr.left, y, tr.right - tr.left, h, "scrub")
    if w < 1:
        return
    low, high = envelope(row, tr, min(2048, max(2, round(w * c.scale))))
    c.rect(x, y, w, h - 1, "242729")
    paint(
        c, low, high, x, y + 1, w, h - 3, labels=False, color="a1c4bf" if levels.enabled(row) else "747a79"
    )
