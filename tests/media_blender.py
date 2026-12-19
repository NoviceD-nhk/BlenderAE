"""Round-trip a tiny layered PSD, render it, then test actual movie sampling."""

import struct
import sys
import zlib
from os import environ
from pathlib import Path

import bpy
import numpy as np

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, catalog, engine, materials, psd
from blender_ae.timing import Span

ba.register()
C = bpy.context
folder = WORK
folder.mkdir(exist_ok=True)


def pack(fmt, *args):
    return struct.pack(">" + fmt, *args)


def chunk(data):
    return pack("I", len(data)) + data


def make_psd(path, val):
    header = pack("4sH6sHIIHH", b"8BPS", 1, b"", 3, 64, 96, 8, 3)
    records = bytearray()
    blocks = bytearray()
    for index, (w, h, x, y, rgb, mode) in enumerate(
        ((96, 64, 0, 0, (255, 0, 0), 1), (40, 40, 28, 12, (0, val, 0), 2))
    ):
        table = bytearray()
        for key, value in enumerate((*rgb, 255, 255) if index else (*rgb, 255)):
            raw = bytes([value]) * w * h
            if key == 4:
                raw = bytes([0] * (w // 2) + [255] * (w // 2)) * h
            if mode == 1:
                payload = pack("H", 1) + pack("H", 2) * h + bytes([257 - w, value]) * h
            else:
                payload = pack("H", 2) + zlib.compress(raw)
            blocks.extend(payload)
            table.extend(pack("hI", key if key < 3 else 2 - key, len(payload)))
        name = ("手掌" if index else "背景").encode("utf-16-be")
        mask = pack("iiiiBBH", y, x, y + h, x + w, 0, 0, 0) if index else b""
        extra = chunk(mask) + chunk(b"") + bytes(4) + b"8BIMluni" + chunk(pack("I", 2) + name)
        extra += b"8BIMlyid" + chunk(pack("I", index + 1))
        records.extend(
            pack("iiiiH", y, x, y + h, x + w, len(table) // 6)
            + table
            + b"8BIMnorm"
            + bytes([255, 0, 0, 0])
            + chunk(extra)
        )
    info = pack("h", 2) + records + blocks
    path.write_bytes(header + chunk(b"") * 2 + chunk(chunk(info) + chunk(b"")) + bytes(2 + 96 * 64 * 3))


def make_scene():
    s = engine.new_scene(width=96, height=64, fps=12, duration=6)
    C.window.scene = s
    s.eevee.taa_render_samples = 2
    s.render.dither_intensity = 0
    return s


def take(s, frame):
    s.frame_set(frame)
    path = str(folder / "actual.png")
    s.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(path, check_existing=False)
    pixels = np.asarray(img.pixels[:]).reshape((64, 96, 4))
    bpy.data.images.remove(img)
    return pixels


path = folder / "分层.psd"
make_psd(path, 255)
s = make_scene()
r = engine.load(s, str(path), 0)
assert r.title == "手掌", r.title
assert len(s.bae.layers) == 3
assert r.obj.active_material.node_tree.nodes["BA.Image"].image.packed_file
ch = animation.channels(r)["P"]
ch.insert(0)
ch.set(0, 1)
ch.insert(4)
s.frame_set(0)
image = take(s, 0)
print("PSD rendered", image[32, 40], image[32, 56], flush=True)
assert image[32, 40, 0] > 0.9 and image[32, 56, 1] > 0.9
make_psd(path, 128)
filter_node = catalog.apply(s, r, "E02.11")
filter_node.inputs["模糊度"].default_value = 5
assert psd.reload(s, r) == (2, 0)
assert ch.times() == [0, 4]
assert abs(take(s, 0)[32, 56, 1] - 0.5) < 0.06
materials.change(r.obj, filter_node["bae_fx"], "delete")
print("PSD PASS", flush=True)
from blender_ae import compositions, deform, flat

group = compositions.nest(s, "手部预合成")
uid = group.name
assert group.kind == "FLAT", group.kind
image = take(s, 0)
print("precomp pixels", image[32, 40], image[32, 56], flush=True)
assert image[32, 40, 0] > 0.9 and abs(image[32, 56, 1] - 0.5) < 0.06
more = take(s, 4)
assert more[32, 52, 0] > 0.85
flat.toggle(s, group)
assert group.kind == "COMP" and len(compositions.proxy_objects(s, uid)) == 2
flat.toggle(s, group)
assert group.kind == "FLAT" and not compositions.proxy_objects(s, uid)
deform.add_pin(group, (-1, 0), 0)
j = deform.add_pin(group, (1, 0), 0)
control = animation.channels(group)[j]
control.set(1, 1.2)
control.insert(3)
s.frame_set(2)
compositions.enter(C, group)
assert C.scene.frame_current == 2
compositions.back(C)
s.frame_set(3)
assert abs(animation.channels(s.bae.layers[uid])[j].values()[1] - 1.2) < 0.001
clone = engine.duplicate(s, s.bae.layers[uid])
engine.change_span(s, clone, Span.read(clone).retime(200))
assert clone.source == s.bae.layers[uid].source
print("ARTWORK PRECOMP PASS", flush=True)
s = make_scene()
r = engine.create(s, "SOLID", color=(1, 0, 0, 1))
for f, color in ((0, (1, 0, 0, 1)), (5, (0, 0, 1, 1))):
    r.obj.color = color
    r.obj.keyframe_insert("color", frame=f)
s.render.image_settings.media_type = "VIDEO"
s.render.image_settings.file_format = "FFMPEG"
s.render.ffmpeg.format = "MPEG4"
s.render.ffmpeg.codec = "H264"
s.render.ffmpeg.audio_codec = "NONE"
s.render.filepath = str(folder / "testmovie")
bpy.ops.render.render(animation=True, scene=s.name)
path = next(folder.glob("testmovie*.mp4"))
s = make_scene()
r = engine.load(s, str(path), 0)
print("MOVIE loaded", r.end, r.media_fps, r.sound, flush=True)
assert r.end == 6 and r.media_fps == 12
filter_node = catalog.apply(s, r, "E02.09")
filter_node.inputs["模糊长度"].default_value = 8
engine.change_span(s, r, Span.read(r).retime(200))
a = take(s, 0)[32, 48]
b = take(s, 10)[32, 48]
print("MOVIE rendered", a, b, flush=True)
assert a[0] > 0.8 and b[2] > 0.8
engine.remap(s, r)
ch = animation.channels(r)["M"]
ch.set(0, 5 / 12)
ch.insert(1)
d = take(s, 1)[32, 48]
assert d[2] > 0.8, d
print("MEDIA PASS", flush=True)
ba.unregister()
