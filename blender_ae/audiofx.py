# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive layer audio stacks. Keep the dry reference and embed the
result of a parameter edit. Scrubbing needs no Python sample processing."""

import hashlib
import json
import math
import tempfile
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

import bpy

from . import animation, engine
from .timing import nearest, rate

STACK = "bae_audio_stack"
ORIGINAL = "bae_audio_original"
BAKED = "bae_audio_result"
TONE = "E01.09"
PRESETS = {f"P13.{k:02d}" for k in range(7)} | {"P08.16"}
RATE = 48000


def slider(label, default=0, lo=0, hi=100, unit="%", options=()):
    return label, default, lo, hi, unit, options


def flag(label, on=0):
    return slider(label, on, 0, 1, "bool")


def menu(label, *choices):
    return slider(label, 1, 1, len(choices), "", choices)


def hz(label, v, hi=20000):
    return slider(label, v, 0, hi, "Hz")


def ms(label, v, lo=0, hi=5000):
    return slider(label, v, lo, hi, "ms")


def db(label):
    return slider(label, 0, -24, 24, "dB")


def dry_wet(dry=50, wet=50):
    return {"dry": slider("干输出", dry), "wet": slider("湿输出", wet)}


PARAMETERS = {
    "E01.00": {"swap": flag("互换声道")},
    "E01.01": {"bass": db("低音"), "treble": db("高音")},
    "E01.02": {
        "delay": ms("延迟时间", 250, 1),
        "amount": slider("延迟量", 50),
        "feedback": slider("反馈", 30, 0, 100),
        "pan": slider("平移", 0, -100),
        **dry_wet(100, 100),
    },
    "E01.03": {
        "delay": ms("声音间隔时间", 2, 0, 100),
        "voices": slider("声音数", 2, 1, 12, "int"),
        "hz": hz("调制速率", 0.5, 30),
        "depth": slider("调制深度", 50),
        "angle": slider("声音相位变化", 90, -360, 360, "°"),
        "invert": flag("反转相位"),
        "stereo": flag("立体声"),
        **dry_wet(),
    },
    "E01.04": {"type": menu("滤镜选项", "高通", "低通"), "cutoff": hz("截止频率", 1000), **dry_wet(0, 100)},
    "E01.05": {
        "shape": menu("调制类型", "正弦", "三角形"),
        "hz": hz("调制速率", 5, 100),
        "depth": slider("调制深度", 20),
        "amplitude": slider("振幅变调", 30),
    },
    "E01.06": {},
    "E01.07": {
        "time": ms("混响时间", 28, 1, 500),
        "diffuse": slider("扩散", 70),
        "decay": slider("衰减", 1.4, 0.01, 30, "s"),
        "bright": slider("亮度", 60),
        **dry_wet(),
    },
    "E01.08": {
        "lpan": slider("左声道平移", -100, -100),
        "rpan": slider("右声道平移", 100, -100),
        "left": slider("左声道级别", 100, 0, 200),
        "right": slider("右声道级别", 100, 0, 200),
        "invert": flag("反转相位"),
    },
    TONE: {
        "shape": menu("波形选项", "正弦", "三角形", "锯齿波", "方波", "白噪波"),
        **{f"f{i}": hz(f"频率 {i}", 440 if i == 1 else 0) for i in range(1, 6)},
        "level": slider("级别", 20),
    },
}
for i, center in enumerate((150, 1000, 5500), 1):
    PARAMETERS["E01.06"].update(
        {
            f"on{i}": flag(f"启用频带 {i}", 1),
            f"hz{i}": hz(f"频率 {i}", center),
            f"width{i}": hz(f"带宽 {i}", center * 0.7),
            f"boost{i}": db(f"提升 / 衰减 {i}"),
        }
    )


def stack(obj):
    return json.loads(obj.get(STACK, "[]")) if obj else []


def store(obj, items):
    if items:
        obj[STACK] = json.dumps(items, separators=(",", ":"))
    elif STACK in obj:
        del obj[STACK]


def fields(obj, item):
    for key, (label, default, lo, hi, unit, opts) in PARAMETERS[item["code"]].items():
        attr = "bae_au_" + item["id"] + "_" + key
        if attr not in obj:
            continue
        integer = bool(opts) or unit in {"int", "bool"}
        step = 0.005 if hi < 40 else (0.5 if hi <= 500 else 1)
        ch = animation.Channel(
            obj,
            attr,
            label,
            lower=lo,
            upper=hi,
            custom=True,
            step=step,
            integer=integer,
            boolean=unit == "bool",
            choices=opts,
            unit="" if integer else unit,
        )
        yield key, ch


def controls(obj, item=None):
    for effect in [item] if item else stack(obj):
        for key, ch in fields(obj, effect):
            yield "au:" + effect["id"] + ":" + key, ch


def panels(obj):
    from .catalog import RECORDS

    for e in stack(obj):
        yield (
            "音频效果",
            "au:" + e["id"],
            RECORDS[e.get("preset", e["code"])].label,
            e["on"],
            "SOUND",
            False,
            False,
            list(controls(obj, e)),
        )


def signature(scene, row, items):
    # Hash the curve shape and fixed values, never the current sample of an
    # animated channel. Changing the playhead should not trigger a rebuild.
    record = [row.path, round(row.stretch, 5), rate(scene), row.origin, items]
    if not row.obj.get(ORIGINAL):
        record.append(row.end)
    for item in items:
        for key, ch in fields(row.obj, item):
            curves = ch.fcurves()
            if not curves:
                record.append((key, ch.values()))
            else:
                record.append(
                    (
                        key,
                        [
                            (tuple(k.co), k.interpolation, tuple(k.handle_left), tuple(k.handle_right))
                            for k in curves[0].keyframe_points
                        ],
                    )
                )
    return hashlib.blake2s(repr(record).encode(), digest_size=12).hexdigest()


def envelope(scene, row, ch, n):
    import numpy as np

    curves = ch.fcurves()
    if not curves:
        return ch.values()[0]
    curve = curves[0]
    step = rate(scene) * row.stretch / 100 / RATE
    # Sample the original f-curve at frames plus all subframe keys, then
    # interpolate continuously in sample time. Hold keys keep a hard edge.
    stop = row.origin + max(0, n - 1) * step
    lo, hi = sorted((row.origin, stop))
    pts = {lo, hi, *range(math.ceil(lo), math.floor(hi) + 1)}
    previous = None
    for point in curve.keyframe_points:
        t = point.co.x
        if lo <= t <= hi:
            pts.add(t)
            if previous == "CONSTANT" and t > lo:
                pts.add(max(lo, t - abs(step)))
        previous = point.interpolation
    times = np.array(sorted(pts, reverse=step < 0))
    samples = np.clip([curve.evaluate(t) for t in times], ch.lower, ch.upper)
    if ch.integer:
        samples = np.rint(samples)
    if np.ptp(samples) < 1e-7:
        return float(samples[0])
    locations = (times - row.origin) / step
    full = np.arange(n)
    if ch.integer:
        data = samples[np.maximum(0, np.searchsorted(locations, full, side="right") - 1)]
    else:
        data = np.interp(full, locations, samples)
    return data.astype(np.float32)


def decode(path):
    import aud

    try:
        clip = aud.Sound.file(path)
        if clip.specs[0] != RATE:
            clip = clip.resample(RATE, 2)
        if clip.specs[1] != aud.CHANNELS_STEREO:
            clip = clip.rechannel(aud.CHANNELS_STEREO)
        data = clip.data()
    except Exception as ex:
        raise ValueError("无法解码音频，请检查源文件是否可读") from ex
    if data is None or not len(data):
        raise ValueError("素材没有可读取的音轨")
    return data


def samples(sound):
    path = bpy.path.abspath(sound.filepath, library=sound.library)
    if sound.packed_file:
        with tempfile.TemporaryDirectory(prefix="bae-read-", dir=bpy.app.tempdir) as tmp:
            path = Path(tmp) / ("input" + (Path(path).suffix or ".wav"))
            path.write_bytes(sound.packed_file.data)
            return decode(str(path))
    return decode(path)


def generate(scene, row, items):
    import numpy as np

    from .audio_dsp import process

    original = row.obj.get(ORIGINAL)
    if original:
        data = samples(original)
    else:
        duration = (
            (row.end - row.origin if row.stretch > 0 else row.origin + 1 - row.first)
            / rate(scene)
            * 100
            / abs(row.stretch)
        )
        data = np.zeros((max(1, nearest(duration * RATE)), 2), dtype=np.float32)
    for e in items:
        if not e["on"]:
            continue
        params = {k: envelope(scene, row, ch, len(data)) for k, ch in fields(row.obj, e)}
        data = process(data, e["code"], params)
    return data


def drop(sound):
    from . import audio_time

    if not sound or sound.users:
        return
    if sound.get(audio_time.RESULT):
        source = sound.get(audio_time.SOURCE)
        bpy.data.sounds.remove(sound)
        drop(source)
    elif sound.get(BAKED):
        bpy.data.sounds.remove(sound)


def attach(scene, obj, sound, frame):
    """Share immutable PCM across precomps. The next edit replaces one sound."""
    from . import audio_time

    sound = audio_time.original(sound)
    with tempfile.TemporaryDirectory(prefix="bae-sync-", dir=bpy.app.tempdir) as tmp:
        if sound.packed_file:
            path = Path(tmp) / ("track" + (Path(sound.filepath).suffix or ".wav"))
            path.write_bytes(sound.packed_file.data)
            path = str(path)
        else:
            path = bpy.path.abspath(sound.filepath, library=sound.library)
        strip = engine.attach_audio(scene, obj, path, frame)
        placeholder = strip.sound
        if placeholder != sound:
            strip.sound = sound
            if not placeholder.users:
                bpy.data.sounds.remove(placeholder)
        return strip


@contextmanager
def file_from_blocks(blocks, digest):
    import numpy as np

    with tempfile.TemporaryDirectory(prefix="bae-audio-", dir=bpy.app.tempdir) as tmp:
        path = Path(tmp) / ("audio-" + digest + ".wav")
        with wave.open(str(path), "wb") as stream:
            stream.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            for block in blocks:
                pcm = np.rint(np.clip(block, -1, 1) * 32767).astype("<i2")
                stream.writeframesraw(pcm.tobytes())
        yield path


def install(scene, row, data, digest):

    strip = engine.sound_strip(scene, row)
    old = strip.sound if strip else None
    # Blender's sound loader takes a filename. Delete it after packing, only
    # switch the strip after the new sound has been read completely.
    with file_from_blocks((data[i : i + RATE] for i in range(0, len(data), RATE)), digest) as path:
        created = strip is None
        if created:
            strip = engine.attach_audio(scene, row.obj, str(path), nearest(row.origin))
            row.sound = strip.name
            sound = strip.sound
        else:
            sound = bpy.data.sounds.load(str(path), check_existing=False)
        try:
            sound[BAKED] = digest
            sound.name = "音频效果 · " + row.title
            sound.pack()
            if not sound.packed_file:
                raise ValueError("无法写入音频缓存")
            if not created:
                strip.sound = sound
            engine.update_media(scene, row)
        except Exception:
            if created:
                strip.driver_remove("volume")
                scene.sequence_editor.strips.remove(strip)
                row.sound = ""
            else:
                strip.sound = old
            drop(sound)
            raise
    drop(old)


def sync(scene, row):
    from . import audio_time

    items = stack(row.obj)
    strip = engine.sound_strip(scene, row)
    original = row.obj.get(ORIGINAL)
    enabled = any(e["on"] for e in items)
    if not enabled or (not original and not any(e["code"] == TONE and e["on"] for e in items)):
        if strip and audio_time.original(strip.sound).get(BAKED):
            old = strip.sound
            if original:
                strip.sound = original
                engine.update_media(scene, row)
            else:
                strip.driver_remove("volume")
                scene.sequence_editor.strips.remove(strip)
                row.sound = ""
            drop(old)
        if not items and ORIGINAL in row.obj:
            del row.obj[ORIGINAL]
        return
    digest = signature(scene, row, items)
    if strip and audio_time.original(strip.sound).get(BAKED) == digest:
        return
    data = generate(scene, row, items)
    install(scene, row, data, digest)


def preset(scene, row, e, code):
    # Dial patterns synthesize sound only. No telephone APIs or network I/O.
    fps = rate(scene)
    start = max(row.first, scene.frame_current)
    controls = dict(fields(row.obj, e))

    def fixed(k, v):
        controls[k].set(0, v)

    def key(k, t, v, hold=True):
        frame = start + nearest(t * fps)
        if frame >= row.end:
            return
        ch = controls[k]
        ch.set(0, v)
        ch.insert(frame)
        if hold:
            ch.ease(frame, "CONSTANT")

    if code in {"P08.16", "P13.03"}:
        fixed("f1", 350)
        fixed("f2", 440)
    elif code in {"P13.01", "P13.06"}:
        busy = code == "P13.01"
        fixed("f1", 620 if busy else 440)
        fixed("f2", 480)
        duration = 0.47 if busy else 2
        for j in range(4 if busy else 2):
            t = j * (1 if busy else 6)
            key("level", t, 20)
            key("level", t + duration, 0)
    elif code == "P13.00":
        for j, f in enumerate([1000, 3630, 230], 1):
            key(f"f{j}", 0, f, False)
            key(f"f{j}", 0.27 + 0.03 * j, 0, False)
    else:
        keys = "123456789*0#"
        digits = "1234567890" if code == "P13.04" else "14085366000"
        company = code == "P13.05"
        period = 0.19 if company else (0.75 if code == "P13.04" else 0.54)
        for j, digit in enumerate(digits * (2 if company else 1)):
            high, low = divmod(keys.index(digit), 3)
            t = j * period
            for k, hz in (("f1", (697, 770, 852, 941)[high]), ("f2", (1209, 1336, 1477)[low])):
                key(k, t, hz)
                key(k, t + period * 0.45, 0)
            if company:
                key("f3", t + period * 0.5, 1336)
                key("f3", t + period * 0.85, 0)
                key("f4", t + period * 0.65, (697, 770, 852, 941)[high])
                key("f4", t + period * 0.9, 0)
    row.expanded = "U"


def remove_controls(obj, item):
    animation.isolate(obj)
    for _, ch in fields(obj, item):
        channels = animation.bag(obj)
        if channels:
            for fc in ch.fcurves():
                channels.fcurves.remove(fc)
        del obj[ch.attr]


def add(scene, row, code):
    if not row or row.locked or not row.obj:
        raise ValueError("请先选择未锁定的图层")
    from . import audio_time

    is_preset = code in PRESETS
    kind = TONE if is_preset else code
    if is_preset and scene.frame_current >= row.end:
        raise ValueError("请先把播放头移到图层内")
    obj = row.obj
    strip = engine.sound_strip(scene, row)
    items = stack(obj)
    if kind != TONE and not strip and not any(e["code"] == TONE for e in items):
        raise ValueError("请先选择含声音的视频或音频图层，或添加「音调」")
    if strip and not audio_time.original(strip.sound).get(BAKED):
        obj[ORIGINAL] = audio_time.original(strip.sound)
    e = {"code": kind, "id": uuid.uuid4().hex[:12], "on": True}
    if is_preset:
        e["preset"] = code
    for k, (_, default, *_) in PARAMETERS[kind].items():
        obj["bae_au_" + e["id"] + "_" + k] = float(default)
    store(obj, items + [e])
    try:
        if is_preset:
            preset(scene, row, e, code)
        sync(scene, row)
    except Exception:
        remove_controls(obj, e)
        store(obj, items)
        if not items and ORIGINAL in obj:
            del obj[ORIGINAL]
        raise
    return e


def change(scene, row, uid, action):
    obj = row.obj
    initial = stack(obj)
    items = stack(obj)
    i = next((j for j, e in enumerate(items) if e["id"] == uid[3:]), None)
    if i is None:
        return
    e = items[i]
    if action == "toggle":
        e["on"] = not e["on"]
    elif action == "delete":
        items.pop(i)
    else:
        j = i + (1 if action == "down" else -1)
        if not 0 <= j < len(items):
            return
        items[i], items[j] = items[j], items[i]
    store(obj, items)
    try:
        sync(scene, row)
    except Exception:
        store(obj, initial)
        raise
    if action == "delete":
        remove_controls(obj, e)
