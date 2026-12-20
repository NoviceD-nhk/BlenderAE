"""Chinese mixed text and multi-line glyph presets in Blender, including real pixels."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, catalog, engine, materials, text_motion

WORK = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=360, height=168, duration=130)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 4
s.render.dither_intensity = 0
r = engine.create(s, "TEXT", "示例文字", text="热爱设计 abc\n动画 AE", color=(0.95, 0.66, 0.14, 1))
uid = r.name
obj = r.obj


def sample(ob, frame, include_ink=False):
    s.frame_set(frame)
    bpy.context.view_layer.update()
    evaluated = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        assert mesh and mesh.vertices
        pts = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", pts)
        alpha = np.ones(len(mesh.vertices), dtype=np.float32)
        if text_motion.ALPHA in mesh.attributes:
            mesh.attributes[text_motion.ALPHA].data.foreach_get("value", alpha)
        assert np.isfinite(pts).all() and np.isfinite(alpha).all()
        if include_ink and "bae_art_ink" in mesh.attributes:
            ink = mesh.attributes["bae_art_ink"]
            values = np.empty(len(ink.data) * 4, np.float32)
            ink.data.foreach_get("color", values)
            assert np.isfinite(values).all()
            alpha = np.concatenate([alpha, values])
        return pts.reshape(-1, 3), alpha
    finally:
        evaluated.to_mesh_clear()


def render(frame, name):
    s.frame_set(frame)
    s.render.filepath = str(WORK / ("文字" + name + ".png"))
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    data = np.asarray(img.pixels[:]).reshape(168, 360, 4)
    bpy.data.images.remove(img)
    return data


def motion(code):
    s.frame_set(10)
    m = catalog.apply(s, r, code)
    assert m.node_group["bae_preset"] == code
    assert all(link.is_valid for link in m.node_group.links)
    fields = list(materials.mod_controls(m))
    assert fields[0][1].label == "进度" and len(fields[0][1].times()) == 2
    assert animation.resolve(r, fields[0][0]).times()[0] == 10
    return m


initial = render(0, "原图")
mod = motion("P16.27")
assert len(s.bae.layers) == 2
assert len(list(materials.modifiers(obj))) == 1
before = render(10, "开头")
mid = render(28, "中间")
last = render(46, "完成")
print("GLYPH PIXELS", before[..., 3].sum(), mid[..., 3].sum(), last[..., 3].sum(), flush=True)
assert before[..., 3].sum() < 0.1 and 0 < mid[..., 3].sum() < last[..., 3].sum()
assert abs(last[..., 3].sum() / initial[..., 3].sum() - 1) < 0.08
base = sample(obj, 46)
other = engine.duplicate(s, r)
r = s.bae.layers[uid]
other.obj.data.body = "新的一行"
text_motion.sync(other.obj)
b = sample(other.obj, 46)
assert len(base[0]) != len(b[0])
assert obj.data.body.startswith("热爱设计")
assert (
    text_motion.part(other.obj, text_motion.FINISH)
    .node_group.nodes["BA.TextMaterial"]
    .inputs["Material"]
    .default_value
    == other.obj.active_material
)
other.obj.data.size = 1.5
assert np.ptp(sample(other.obj, 46)[0][:, 0]) > np.ptp(b[0][:, 0]) * 1.4
assert np.array_equal(sample(obj, 46)[0], base[0])
engine.delete(s, other)
r = s.bae.layers[uid]
name = mod.name
m2 = motion("P15.02")
three, alpha = sample(obj, 24)
assert np.ptp(three[:, 2]) > 0.09
materials.change(obj, "m:" + m2.name, "delete")
assert list(materials.modifiers(obj)) == [mod]
materials.change(obj, "m:" + name, "delete")
assert not obj.modifiers[:] and not list(animation.curves(obj))
assert "BA.TextFade" not in materials.tree_for(obj).nodes
print("GLYPH EDIT PASS", flush=True)
for code in ("P16.02", "P16.03", "P16.06", "P16.07", "P16.08"):
    mod = motion(code)
    start, opacity = sample(obj, 10)
    end, end_alpha = sample(obj, 46)
    assert np.allclose(base[0], end, atol=0.0001) and np.allclose(end_alpha, 1), code
    if code == "P16.03":
        assert np.allclose(opacity, 1) and np.allclose(
            start[:, 1] - end[:, 1], 291 * s.bae.width / s.render.resolution_x
        )
    elif code == "P16.02":
        assert len(start) != len(end)
        assert np.abs(render(46, "解码完成") - last).mean() < 0.001
    else:
        assert np.allclose(start, end) and np.max(opacity) < 0.001
    if code == "P16.07":
        points, v = sample(obj, 19)
        assert np.allclose(v[points[:, 1] > 0.15], 0.5, atol=0.001)
        assert np.allclose(v[points[:, 1] < -0.15], 0, atol=0.001)
    materials.change(obj, "m:" + mod.name, "delete")
print("GLYPH SCOPE PASS", flush=True)
assert not set(catalog.TEXT_PRESETS).intersection(
    set(catalog.ANIM) | set(catalog.SHADER_PRESETS) | set(catalog.TRANSITIONS)
)
for code in catalog.TEXT_PRESETS:
    try:
        mod = motion(code)
        t = next(materials.mod_controls(mod))[1].times()
        a1, v1 = sample(obj, int(t[0]), True)
        a2, v2 = sample(obj, int(t[0] + (t[1] - t[0]) * 0.43), True)
        a3, v3 = sample(obj, int(t[1]), True)
        assert (
            len({len(a1), len(a2), len(a3)}) > 1
            or np.ptp(np.stack([a1, a2, a3]), axis=0).max() > 0.0001
            or np.ptp(np.stack([v1, v2, v3]), axis=0).max() > 0.01
        ), code
        materials.change(obj, "m:" + mod.name, "delete")
    except Exception:
        print("Failed", code, catalog.RECORDS[code], flush=True)
        raise
# Word spacing accumulates within each line, and follows the live font size.
obj.data.body = "ABCD\nAb"
obj.data.size = 1
m = motion("P29.03")


def line_extent(frame):
    pts, _ = sample(obj, frame)
    return np.array(
        [[group[:, 0].min(), group[:, 0].max()] for group in (pts[pts[:, 1] > 0], pts[pts[:, 1] < 0])]
    )


span = line_extent(70) - line_extent(10)
print("spacing", span, flush=True)
assert np.allclose(span, [[-0.06, 0.06], [-0.02, 0.02]], atol=0.002)
obj.data.size = 1.75
assert np.allclose(line_extent(70) - line_extent(10), span * 1.75, atol=0.002)
materials.change(obj, "m:" + m.name, "delete")

original_scale = tuple(obj.scale)
for code, reverse in (("P27.05", False), ("P27.08", True)):
    m = motion(code)
    start, op0 = sample(obj, 10)
    end, op1 = sample(obj, 46)
    assert np.ptp(start[:, 0]) < np.ptp(end[:, 0])
    assert op0.min() > 0.99 and (op1.max() < 0.01 if reverse else op1.min() > 0.99)
    assert tuple(obj.scale) == original_scale
    materials.change(obj, "m:" + m.name, "delete")
print("TEXT PASS", len(catalog.TEXT_PRESETS), flush=True)
ba.unregister()
