"""Evaluate all stock shape names with actual geometry and inspect real pixels."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import (
    animation,
    catalog,
    commands,
    engine,
    materials,
    model,
    vector_art,
)

WORK = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=1280, height=1280, duration=92)
c = bpy.context
c.window.scene = s
s.eevee.taa_render_samples = 8
s.render.dither_intensity = 0
s.frame_set(0)
model.select(s, None, sync=False)
assert commands._run(c, ("add", "P10.11")) == commands.OK
row = model.active(s)
assert row.kind == "SHAPE"
other = engine.duplicate(s, row)
m = next(materials.modifiers(other.obj))
assert m.node_group.nodes["BA.ArtMaterial"].inputs["Material"].default_value == other.obj.active_material
materials.change(other.obj, "m:" + m.name, "delete")
assert not materials.tree_for(other.obj).nodes.get("BA.ArtSource")
engine.delete(s, other)
engine.delete(s, next(r for r in s.bae.layers if r.kind == "SHAPE"))
print("ART COPY PASS", flush=True)
rows = []
for i, code in enumerate(sorted(catalog.VECTORS)):
    try:
        m = catalog.apply(s, None, code)
        r = model.active(s)
        o = r.obj
        assert m.id_data == o
        if code[:3] != "P12":
            zoom = 0.49
        else:
            zoom = 0.215 if code == "P12.06" else 0.265
        if code == "P11.05":
            zoom = 0.439
        o.scale = (zoom, zoom, 1)
        o.location = ((i % 8 - 3.5) * 1.25, (3.5 - i // 8) * 1.25, 0)
        assert m.node_group["bae_preset"] == code
        assert all(k.is_valid for k in m.node_group.links)
        assert all(animation.resolve(r, k) for k, ch in materials.mod_controls(m))
        if code in vector_art.ANIMATED:
            assert any(animation.curves(o))
        rows.append((code, o))
    except Exception:
        print("Failed", code, flush=True)
        raise
print("ART STRUCTURE", len(rows), flush=True)


def geometry():
    c.view_layer.update()
    values = {}
    graph = c.evaluated_depsgraph_get()
    for code, o in rows:
        obj = o.evaluated_get(graph)
        m = obj.to_mesh()
        try:
            assert len(m.polygons) and len(m.vertices) and m.uv_layers[:], code
            assert m.attributes.get(vector_art.INK), code
            v = np.empty(len(m.vertices) * 3, dtype=np.float32)
            m.vertices.foreach_get("co", v)
            assert np.isfinite(v).all()
            assert sum(p.area for p in m.polygons) > 0.0001, code
            values[code] = v
        finally:
            obj.to_mesh_clear()
    return values


s.frame_set(17)
start = geometry()
s.frame_set(38)
mid = geometry()
for code in vector_art.ANIMATED:
    assert start[code].shape != mid[code].shape or np.max(abs(start[code] - mid[code])) > 0.0001, code
s.render.filepath = str(WORK / "vectors.png")
bpy.ops.render.render(write_still=True, scene=s.name)
img = bpy.data.images.load(s.render.filepath, check_existing=False)
a = np.zeros(1280 * 1280 * 4, dtype=np.float32)
img.pixels.foreach_get(a)
pic = a.reshape(1280, 1280, 4)[::-1]
for i, (code, o) in enumerate(rows):
    x, y = (i % 8) * 160, (i // 8) * 160
    block = pic[y : y + 160, x : x + 160]
    assert block[..., 3].sum() > 42, code
    assert np.ptp(block[..., 0]) > 0.14, code
import zlib

# Pack a small square thumbnail for each item in the right-hand preset list.
# The first row is the top row, matching the direction of the UI icon atlas.
thumbs = []
for i, (code, _) in enumerate(rows):
    x, y = (i % 8) * 160, (i // 8) * 160
    cell = pic[y : y + 160, x : x + 160].copy()
    cell[:, :, :3] *= cell[:, :, 3:4]
    tex = cell.reshape(20, 8, 20, 8, 4).mean((1, 3))
    tex[:, :, :3] /= np.maximum(0.0001, tex[:, :, 3:4])
    tex[:, :, 3] = np.sqrt(tex[:, :, 3])
    thumbs.append((np.clip(tex, 0, 1) * 255).round().astype(np.uint8))
names = " ".join(code for code, _ in rows).encode("ascii")
(WORK / "vectors.dat").write_bytes(names + b"\n" + zlib.compress(np.stack(thumbs).tobytes(), 9))
print("VECTOR PASS", len(rows), flush=True)
ba.unregister()
