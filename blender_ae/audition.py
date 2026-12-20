# SPDX-License-Identifier: GPL-3.0-or-later
"""Short offline audio examples. No output device until an explicit click."""

import json
import zlib
from functools import lru_cache
from pathlib import Path

import bpy
import numpy as np

PATH = Path(__file__).with_name("audition.dat")
playing = {}


@lru_cache(maxsize=1)
def header():
    if not PATH.is_file():
        return 0, 0, {}
    with PATH.open("rb") as f:
        line = f.readline()
    data = json.loads(line)
    return (
        data["rate"],
        data["seconds"],
        {
            k: (offset + len(line), length, bytes.fromhex(peaks))
            for k, (offset, length, peaks) in data["index"].items()
        },
    )


def sound(key):
    import aud

    rate, seconds, records = header()
    offset, length, _ = records[key]
    with PATH.open("rb") as f:
        f.seek(offset)
        raw = zlib.decompress(f.read(length))
    data = np.frombuffer(raw, dtype="<i2").reshape((rate * seconds, 2)).astype(np.float32)
    data /= 32767
    return aud.Sound.buffer(data, rate)


def stop(timer=False):
    if not timer and bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    handle = playing.get("handle")
    if handle is not None:
        try:
            handle.stop()
        except (RuntimeError, ReferenceError):
            pass
    playing.clear()


def tick():
    import aud

    from . import workspace

    h = playing.get("handle")
    if h is not None and h.status == aud.STATUS_PLAYING:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if workspace.role(area) == "RIGHT":
                    area.tag_redraw()
        return 0.05
    stop(timer=True)
    workspace.redraw()
    return None


def toggle(key):
    import aud

    same = playing.get("key") == key
    stop()
    if same:
        return
    try:
        source = sound(key)
        device = aud.Device()
        handle = device.play(source)
        playing.update(key=key, device=device, handle=handle)
        bpy.app.timers.register(tick, first_interval=0.05)
    except (aud.error, OSError, RuntimeError, TypeError, ValueError, KeyError, zlib.error) as ex:
        stop()
        raise ValueError("无法播放试听音频，请检查输出设备和扩展安装包") from ex


def shutdown():
    stop()
    header.cache_clear()


def waveform(c, x, y, key, small=True):
    from .canvas import BLUE, FIELD

    _, seconds, records = header()
    if key not in records:
        c.icon(x, y, "SOUND")
        return
    active = playing.get("key") == key
    if small:
        c.rect(x - 12, y - 6.8, 24, 13.6, FIELD)
    else:
        c.rect(x - 48, y - 27, 96, 54, "171c21")
    peaks = records[key][-1]
    # Separate channel contours at full size, combined peak at icon scale.
    for side in range(1 if small else 2):
        center = y if small else y - 12 + side * 24
        width = 24 if small else 96
        c.rect(x - width / 2, center, width, 0.65, "44505b" if small else "354453")
        for i in range(0, 96, 4 if small else 1):
            v = max(peaks[i : i + 4] + peaks[96 + i : 100 + i]) if small else peaks[i + 96 * side]
            if v < 3:
                continue
            h = v * (5.8 if small else 11.1) / 255
            c.rect(
                x - width / 2 + i * width / 96, center - h, 1, max(0.7, 2 * h), BLUE if active else "8eb2c6"
            )
    if active and not small:
        at = max(0, min(1, playing["handle"].position / seconds))
        c.rect(x - 48 + 95 * at, y - 27, 0.8, 54, "f0f0f0")


def detail(c, y, key):
    from .canvas import BLUE, DIM, TEXT

    seconds = header()[1]
    dry = key.startswith("E01.") and key != "E01.09"
    waveform(c, 57, y + 32, key, False)
    for i, code in enumerate([key, "dry"] if dry else [key]):
        x = 114 + i * 45
        active = playing.get("key") == code
        cmd = ("audition", code)
        if c.hover == cmd:
            c.rect(x - 2, y + 39, 42, 17, "343434")
        color = BLUE if active or c.hover == cmd else TEXT
        label = "停止" if active else "原声" if i else "试听"
        if active:
            c.rect(x + 1, y + 44, 7, 7, color)
        else:
            c.arrow(x + 4, y + 48, False, color)
        c.label(x + 12, y + 48, label, color, 10)
        c.hit(x - 2, y + 39, 42, 17, *cmd)
    if c.width >= 236 or not dry:
        c.label(c.width - 8, y + 48, f"{seconds} 秒", DIM, 9.65, align="RIGHT")
