"""Parse a synthetic C4D stream and verify the editable 3D result in EEVEE."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from c4d_fixture import fixture
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    c4d_mesh,
    c4d_reader,
    catalog,
    cineware,
    compositions,
    engine,
)
from blender_ae.timing import Span

for k in [5159, 5160, 5161, 5162, 5163, 5164, 5165, 5167, 5168, 5170, 5171]:
    item = c4d_reader.Item(
        "基础形状", k, (0, 0, 0), (1, 1, 1), (0, 0, 0), {1107: 1}, -1, None, None, True, None
    )
    mesh = c4d_mesh.primitive(item)
    assert len(mesh.vertices) > 2 and len(mesh.polygons) >= 1
    assert not mesh.validate()
    bpy.data.meshes.remove(mesh)
p = FrameProbe("cine", 160, 90, 4)
s = p.scene
base = s.camera
clip = fixture(WORK / "三维场景.c4d")
for raw in [
    b"not a scene",
    clip.read_bytes()[:-2],
    clip.read_bytes()[:18],
    b"QC4DC4D6" + bytes(10) + b"\x01" * 50,
]:
    try:
        c4d_reader.read(raw)
    except ValueError:
        pass
    else:
        raise AssertionError("damaged file accepted")
p.row = engine.load(s, clip)
src = p.row.source
assert catalog.status("E05.00") == "近似" and cineware.enabled(p.row)
assert catalog.apply(s, p.row, "E05.00").name == p.row.name
assert len(src.bae.layers) == 5
cam, parent, shape, cube, light = src.bae.layers
assert shape.obj.parent == parent.obj and cube.obj.parent == parent.obj
assert [len(v.vertices) for v in shape.obj.data.polygons] == [4, 3]
assert len(shape.obj.data.uv_layers[0].uv) == 7
assert shape.obj.color[0] > 0.81
assert s.camera != base and abs(s.camera.data.lens - 45.0) < 0.0001
assert animation.channels(parent)["P"].times() == [0.0, 30.0]


def frame(t, filename):
    s.render.filepath = str(WORK / ("cine-" + filename + ".png"))
    return p.render(t)


out = frame(0, "lit")
assert 0.05 < out[..., 3].mean() < 0.45
cineware.action(s, p.row, "pass")
c = frame(0, "color")
print("color", c[45, 62], out[45, 62], flush=True)
assert np.allclose(c[45, 62], [0.85, 0.1, 0.06, 1], atol=0.01)
for t in (0, 9, 20, 30):
    s.frame_set(t)
    x = cineware.proxy(s, p.row, shape.name).matrix_world.translation.x
    print("motion", t, x, flush=True)
    assert abs(x - (-0.9 + 0.06 * t)) < 0.0005
cineware.action(s, p.row, "pass")
normals = frame(15, "normals")
assert np.max(abs(normals - c)) > 0.5
cineware.action(s, p.row, "pass")
white = frame(15, "silhouette")
assert min(white[45, 80]) > 0.99
cineware.action(s, p.row, "hide", shape.name)
hidden = frame(15, "hidden")
assert hidden[..., 3].sum() < white[..., 3].sum() * 0.55 and shape.enabled
cineware.action(s, p.row, "camera")
assert s.camera == base
cineware.action(s, p.row, "hide", shape.name)
cineware.action(s, p.row, "sync")
other = engine.duplicate(s, p.row)
cineware.action(s, p.row, "pass")
assert other.obj["bae_cine_pass"] == 0 and p.row.obj["bae_cine_pass"] == 0
assert src.bae.layers[2].obj.active_material.get("lit")
engine.delete(s, other)
engine.change_span(s, p.row, Span.read(p.row).retime(200))
s.frame_set(30)
assert abs(cineware.proxy(s, p.row, shape.name).matrix_world.translation.x) < 0.001
located = cineware.action(s, p.row, "extract", shape.name)
assert located.kind == "NULL"
s.frame_set(45)
print("extracted", tuple(located.obj.location), flush=True)
assert abs(located.obj.location.x - 0.45) < 0.001
engine.delete(s, located)
recovered = cineware.action(s, p.row, "extract", cam.name)
assert recovered.kind == "CAMERA" and recovered.obj.data != cam.obj.data
engine.delete(s, recovered)
cineware.action(s, p.row, "refresh")
assert p.row.source != src and len(p.row.source.bae.layers) == 5
filename = WORK / "场景.blend"
s.frame_set(0)
bpy.ops.wm.save_as_mainfile(filepath=str(filename), check_existing=False)
uid = p.uid
bpy.ops.wm.open_mainfile(filepath=str(filename))
s = bpy.context.scene
row = s.bae.layers[uid]
assert len(compositions.proxy_objects(s, uid)) == 5
cineware.action(s, row, "camera")
assert s.camera and abs(s.camera.data.lens - 45.0) < 0.01
cineware.action(s, row, "remove")
assert not cineware.enabled(row) and len(compositions.proxy_objects(s, uid)) == 4
engine.delete(s, row)
assert len(compositions.proxy_objects(s, uid)) == 0
p.finish("cineware")
