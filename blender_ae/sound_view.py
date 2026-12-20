# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-local sound visualizers. A small floating point image stores measured
min/max samples or FFT magnitudes, never a rendered frame. Display controls
remain native material sockets, including colour, thickness and endpoints."""

import hashlib
import math
import tempfile
from pathlib import Path

import bpy

from . import animation, audio_time, audiofx, engine, layerfx, materials
from .deform import new_socket
from .shaderfx import Shader
from .timing import rate

KINDS = {"SPECTRUM", "WAVEFORM"}
WIDTH = 1024
TILE = 4096
ALIAS = {"SPECTRUM": "音频频谱", "WAVEFORM": "音频波形"}
STATIC = {
    "音频图层",
    "音频持续时间",
    "音频偏移",
    "起始频率",
    "结束频率",
    "频带数",
    "显示的样本",
    "波形选项",
    "平均音频频率",
}


def tracks(scene):
    for row in scene.bae.layers:
        if (
            row.source
            and row.source.sequence_editor
            and any(q.type == "SOUND" for q in row.source.sequence_editor.strips)
        ):
            yield row, row.source
            continue
        if row.obj and row.sound:
            strip = engine.sound_strip(scene, row)
            if strip and strip.sound:
                yield row, row.obj.get(audiofx.ORIGINAL) or audio_time.original(strip.sound)


def sound_id(sound):
    if isinstance(sound, bpy.types.Scene):
        tracks = [
            (q.name, q.content_start, q.left_handle, q.right_handle, q.mute, sound_id(q.sound))
            for q in sound.sequence_editor.strips
            if q.type == "SOUND" and q.sound
        ]
        gains = [
            (
                r.name,
                r.obj.color[3]
                if not animation.Channel(r.obj, "color", "", (3,)).fcurves()
                else [
                    tuple(q.co)
                    for fc in animation.Channel(r.obj, "color", "", (3,)).fcurves()
                    for q in fc.keyframe_points
                ],
            )
            for r in sound.bae.layers
            if r.obj and r.kind == "SOUND"
        ]
        return sound.name, tracks, gains, sound.frame_start, sound.frame_end
    return sound.filepath, sound.get(audiofx.BAKED)


def read_source(sound):
    if not isinstance(sound, bpy.types.Scene):
        return audiofx.samples(sound)
    # A precomposition supplies its mix, including the child's own volume,
    # retiming and effects. Keep the current window on the parent composition.
    with tempfile.TemporaryDirectory(prefix="bae-mix-", dir=bpy.app.tempdir) as tmp:
        target = str(Path(tmp) / "track.wav")
        with bpy.context.temp_override(scene=sound):
            bpy.ops.sound.mixdown(
                filepath=target,
                container="WAV",
                format="S16",
                codec="PCM",
                channels="STEREO",
                mixrate=audiofx.RATE,
            )
        return audiofx.decode(target)


def decorate(ch):
    if ch.indexed and not ch.is_color:
        ch.indices = (0, 1)
        ch.step, ch.unit = 0.5, "px"
    elif ch.label in {"起始频率", "结束频率"}:
        ch.step, ch.unit = 1, "Hz"
    elif ch.label in {"最大高度", "厚度"}:
        ch.step, ch.unit = 0.5, "px"
    elif ch.label in {"音频持续时间", "音频偏移"}:
        ch.step, ch.unit = 0.5, "ms"
    elif ch.label == "柔和度":
        ch.step, ch.unit = 0.5, "%"


def measurements(data, at, count, settings, spectrum):
    import numpy as np

    values = np.zeros((count, 2), np.float32)
    if data is None:
        return values
    start = at + round(settings["音频偏移"] * audiofx.RATE / 1000)
    duration = max(2, round(settings["音频持续时间"] * audiofx.RATE / 1000))
    if start + duration <= 0 or start >= len(data):
        return values
    if start < 0 or start + duration > len(data):
        seg = np.zeros((duration, 2), np.float32)
        a, b = max(start, 0), min(start + duration, len(data))
        seg[a - start : b - start] = data[a:b]
    else:
        seg = data[start : start + duration]
    mode = round(settings.get("波形选项", 1))
    x = seg.mean(1) if mode == 1 else seg[:, mode - 2]
    if spectrum:
        window = np.hanning(duration)
        nfft = 1 << max(10, (duration - 1).bit_length())
        amps = abs(np.fft.rfft(x * window, nfft)) * (2 / max(0.1, window.sum()))
        edges = np.linspace(settings["起始频率"], settings["结束频率"], count + 1) * nfft / audiofx.RATE
        edges = np.round(edges).astype(int).clip(0, len(amps) - 1)
        idx = np.minimum(edges[:-1], edges[1:])
        ends = np.maximum(idx + 1, np.maximum(edges[1:], edges[:-1]))
        if settings["平均音频频率"] > 0.5:
            total = np.r_[0, np.cumsum(amps)]
            values[:, 1] = (total[ends] - total[idx]) / (ends - idx)
        else:
            pairs = np.column_stack((idx, ends)).ravel().clip(0, len(amps) - 1)
            values[:, 1] = np.maximum.reduceat(amps, pairs)[::2]
        values[:, 0] = -values[:, 1]
    else:
        boundaries = np.linspace(0, len(x), count, endpoint=False).astype(int)
        values[:, 0] = np.minimum.reduceat(x, boundaries)
        values[:, 1] = np.maximum.reduceat(x, boundaries)
    return values


def update(scene, row, n):
    import numpy as np

    t = n.node_tree
    bank = t.nodes.get("BA.Measurements")
    clock = t.nodes.get("BA.SampleFrame")
    if not bank or not clock:
        return
    spectrum = n.get("kind") == "SPECTRUM"
    choices = {r.name: (r, snd) for r, snd in tracks(scene)}
    ids = t["bae_tracks"].split("|")
    for k in choices:
        if k not in ids:
            ids.append(k)
    t["bae_tracks"] = "|".join(ids)
    sock = next(s for s in t.interface.items_tree if s.name == "音频图层")
    names = "|".join(choices[k][0].title.replace("|", "丨") if k in choices else "已移除" for k in ids)
    if t.get("bae_options_" + sock.identifier) != names:
        t["bae_options_" + sock.identifier] = names
    if sock.max_value != len(ids):
        sock.max_value = len(ids)
    config = {ch.label: ch for _, ch in materials.fx_controls(n) if ch.label in STATIC}
    if "音频图层" not in config:
        return
    first, last = max(row.first, scene.frame_start), min(row.end - 1, scene.frame_end)
    frames = max(1, last - first + 1)
    fps = rate(scene)
    key = [
        first,
        frames,
        fps,
        [
            (r.name, r.origin, r.first, r.end, r.stretch < 0, sound_id(sound))
            for r, sound in choices.values()
        ],
    ]
    curves = {}
    for name, ch in config.items():
        fc = ch.fcurves()
        if fc:
            key.append(
                (
                    name,
                    [
                        (tuple(q.co), q.interpolation, tuple(q.handle_left), tuple(q.handle_right))
                        for q in fc[0].keyframe_points
                    ],
                )
            )
            curves[name] = fc[0]
        else:
            key.append((name, ch.values()[0]))
    digest = hashlib.blake2s(repr(key).encode(), digest_size=12).hexdigest()
    old = bank.image
    if old and old.get("bae_samples") == digest:
        return
    frame_step = max(1, math.ceil(frames / (TILE * 2)))
    samples = (frames + frame_step - 1) // frame_step
    # Tile the timeline horizontally so a long layer stays within image limits.
    tiles = math.ceil(samples / TILE)
    high = min(TILE, samples)
    pix = np.zeros((high, tiles * WIDTH, 4), dtype=np.float32)
    pix[:, :, 3] = 1
    decoded = {}
    for i in range(samples):
        frame = first + i * frame_step
        settings = {
            name: max(ch.lower, min(ch.upper, curves[name].evaluate(frame)))
            if name in curves
            else ch.values()[0]
            for name, ch in config.items()
        }
        track = ids[round(settings["音频图层"]) - 1]
        count = round(settings["频带数" if spectrum else "显示的样本"])
        if track not in choices:
            continue
        src, sound = choices[track]
        if not src.first <= frame < src.end:
            continue
        if track not in decoded:
            decoded[track] = read_source(sound)
        # Spectrum and Waveform sample the original, unretimed recording.
        origin = src.origin if src.stretch > 0 else src.first + src.end - 1 - src.origin
        start = round((frame - origin) * audiofx.RATE / fps)
        val = measurements(decoded[track], start, count, settings, spectrum)
        base = (i // TILE) * WIDTH
        pix[i % TILE, base : base + count, :2] = val
    atlas = bpy.data.images.new(
        "音频采样 · " + row.title,
        width=tiles * WIDTH,
        height=high,
        alpha=True,
        float_buffer=True,
        is_data=True,
    )
    try:
        atlas["bae_samples"] = digest
        atlas.pixels.foreach_set(pix.ravel())
        atlas.update()
        atlas.pack()
        bank.image = atlas
        t.nodes["BA.Neighbour"].image = atlas
    except Exception:
        bpy.data.images.remove(atlas)
        raise
    if old and not old.users and old.get("bae_samples"):
        bpy.data.images.remove(old)
    t.nodes["BA.Columns"].outputs[0].default_value = tiles
    t.nodes["BA.Rows"].outputs[0].default_value = high
    ch = animation.Channel(clock.outputs[0], "default_value", "声音位置")
    ch.disable()
    for f, v in ((first, 0), (first + max(1, samples - 1) * frame_step, max(1, samples - 1))):
        ch.set(0, v)
        ch.insert(f)
    clock.outputs[0].default_value = max(0, min(samples - 1, (scene.frame_current - first) / frame_step))
    t.update_tag()


class Display(Shader):
    def point(self, name, x, y):
        socket = new_socket(self.t, name, "NodeSocketVector")
        socket.default_value = (x, y, 0)
        return self.start.outputs[name]

    def lookup(self, sample, atlas, key):
        node = self.make("TexImage")
        node.name = key
        node.label = "音频采样"
        node.interpolation = "Closest"
        node.extension = "CLIP"
        clock, tiles, height = atlas
        f = self.op("ROUND", clock)
        u = self.div(
            self.add(self.op("FLOOR", self.div(f, TILE)), self.div(self.add(sample, 0.5), WIDTH)), tiles
        )
        v = self.div(self.add(0.5, self.op("MODULO", f, TILE)), height)
        self.wire(self.combine(u, v), node.inputs["Vector"])
        return self.parts(node.outputs["Color"])[:2]

    def draw(self, scene, row, source):
        spectrum = self.kind == "SPECTRUM"
        pixel = layerfx.pixel_size(row.obj)
        w, h = row.obj.get("bae_size", (scene.bae.width, scene.bae.width * engine.aspect(scene)))
        w, h = max(1, round(w / pixel)), max(1, round(h / pixel))
        p = self.parameter
        self.t["bae_tracks"] = "|".join(r.name for r, _ in source)
        self.option(
            "音频图层",
            next((i + 1 for i, (r, _) in enumerate(source) if r == row), 1),
            tuple(r.title.replace("|", "丨") for r, _ in source),
        )
        a = self.point("起点", w * 0.1, h * 0.5)
        b = self.point("终点", w * 0.9, h * 0.5)
        if spectrum:
            p("起始频率", 20, 0, 24000)
            p("结束频率", 2000, 0, 24000)
        count = new_socket(self.t, "频带数" if spectrum else "显示的样本", "NodeSocketInt")
        count.min_value, count.max_value, count.default_value = 2, WIDTH, 64 if spectrum else 128
        total = self.start.outputs[count.name]
        amp = p("最大高度", max(12, round(0.56 * h)), 0, 100000)
        p("音频持续时间", 90 if spectrum else 30, 1, 2000)
        p("音频偏移", 0, -300000, 300000)
        thick = p("厚度", max(1, min(4, w / 180)), 0.1, 200)
        soft = p("柔和度", 35, 0, 100)
        core = p("内部颜色", (1, 0.52, 0.12) if spectrum else (0.28, 0.88, 1))
        outer = p("外部颜色", (0.88, 0.02, 0.31) if spectrum else (0.14, 0.16, 1))
        if not spectrum:
            self.option("波形选项", 1, ("单声道", "左声道", "右声道"))
        style = self.option("显示选项", 1 if spectrum else 2, ("数字", "模拟线条", "模拟点"))
        side = self.option("侧选项", 3, ("A 面", "B 面", "A 和 B 面")) if spectrum else None
        if spectrum:
            self.checkbox("平均音频频率")
        overlay = self.checkbox("在原始图像上合成")
        # Rotate sampling coordinates into the user-defined baseline.
        pt = self.vec("MULTIPLY_ADD", self.uv, (w, -h, 0), (0, h, 0))
        dx, dy = self.parts(self.vec("SUBTRACT", b, a))[:2]
        x, y = self.parts(self.vec("SUBTRACT", pt, a))[:2]
        length = self.maximum(1, self.radius(dx, dy))
        along = self.div(self.add(self.mul(x, dx), self.mul(y, dy)), length)
        height = self.div(self.minus(self.mul(x, dy), self.mul(y, dx)), length)
        last = self.minus(total, 1)
        stride = self.div(length, last)
        at = self.div(along, stride)
        sample = self.minimum(self.maximum(0, self.op("ROUND", at)), last)
        delta = self.minus(along, self.mul(sample, stride))
        vals = [
            materials.node(self.t, "ShaderNodeValue", -700, 0, k).outputs[0]
            for k in ("SampleFrame", "Columns", "Rows")
        ]
        lo, hi = self.lookup(sample, vals, "BA.Measurements")
        # A second, aligned lookup at the neighbour produces connected lines.
        neighbour = self.minimum(
            last,
            self.maximum(
                0, self.add(sample, self.minus(self.mul(2, self.op("GREATER_THAN", delta, 0)), 1))
            ),
        )
        second = self.lookup(neighbour, vals, "BA.Neighbour")
        lo, hi, lo2, hi2 = [self.mul(v, amp) for v in (lo, hi, *second)]
        if spectrum:
            lo = self.mul(lo, self.inv(self.test(side, 1)))
            hi = self.mul(hi, self.inv(self.test(side, 2)))
        dist = self.radius(
            delta, self.maximum(0, self.maximum(self.minus(lo, height), self.minus(height, hi)))
        )

        def analog(start, end):
            rise = self.minus(end, start)
            # Distance to the nearest segment on a piecewise linear curve.
            v = self.minus(height, start)
            denom = self.add(self.mul(stride, stride), self.mul(rise, rise))
            u = self.clip(self.div(self.add(self.mul(self.abs(delta), stride), self.mul(v, rise)), denom))
            line = self.radius(
                self.minus(self.abs(delta), self.mul(stride, u)), self.minus(v, self.mul(rise, u))
            )
            return self.choose(self.test(style, 3), line, self.radius(delta, v))

        if spectrum:
            pos = analog(hi, hi2)
            neg = analog(lo, lo2)
            analog_dist = self.choose(
                self.test(side, 3), self.choose(self.test(side, 1), neg, pos), self.minimum(pos, neg)
            )
        else:
            analog_dist = analog(self.mul(0.5, self.add(hi, lo)), self.mul(0.5, self.add(hi2, lo2)))
        distance = self.choose(self.test(style, 1), analog_dist, dist)
        radius = self.maximum(0.5, self.mul(0.5, thick))
        feather = self.add(0.5, self.mul(self.mul(0.01, soft), radius))
        alpha = self.clip(self.add(0.5, self.div(self.minus(radius, distance), feather)))
        ink = self.mix(self.clip(self.div(distance, radius)), core, outer)
        base = self.mul(overlay, self.opacity)
        self.opacity = self.add(alpha, self.mul(base, self.inv(alpha)))
        return self.mix(self.div(alpha, self.maximum(0.00001, self.opacity)), self.color, ink)


def build(obj, kind):
    scene = next((s for s in obj.users_scene if s.bae.layers.get(obj.get("bae_id", ""))), bpy.context.scene)
    row = next(r for r in scene.bae.layers if r.obj == obj)
    source = list(tracks(scene))
    if not source:
        raise ValueError("先导入一段带声音的素材，或在图层上添加「音调」")
    t = bpy.data.node_groups.new(ALIAS[kind], "ShaderNodeTree")
    try:
        g = Display(t, "EXTRACT")
        g.kind = kind
        t["bae_signal"] = True
        g.finish(g.draw(scene, row, source))
    except Exception:
        bpy.data.node_groups.remove(t)
        raise
    return t
