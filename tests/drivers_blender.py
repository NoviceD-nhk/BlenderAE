"""Layer clocks, duration units, transform independence and translated source pixels."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import (
    animation,
    catalog,
    engine,
    fx_clip,
    fx_geometry,
    layerfx,
    markers,
    materials,
)
from blender_ae.timing import Span

p = FrameProbe("drivers", 160, 96, 16)
s = p.scene
r = p.image()
obj = r.obj


def alpha(f):
    return p.render(f)[8:-8, 8:-8, 3].mean()


for code in ("P04.05", "P04.06"):
    n = p.add(code)
    controls = {ch.label for _, ch in materials.fx_controls(n)}
    assert "淡入时长" in controls and "淡出时长" in controls
    assert not {markers.FPS, markers.SINCE, markers.UNTIL} & controls
    for fps in (24, 60):
        s.render.fps = fps
        markers.refresh(s)
        engine.change_span(s, r, Span.read(r).trim("in", 10).trim("out", 106))
        t = 15 if code == "P04.05" else fps // 2
        a, b, c, d = [alpha(frame) for frame in (10, 16, 10 + t, 100)]
        print("fade", code, fps, a, b, c, d, flush=True)
        assert np.allclose((a, b, c, d), (0, 6 / t, 1, 6 / t), atol=0.055)
        engine.change_span(s, r, Span.read(r).trim("out", 84))
        assert abs(alpha(78) - 6 / t) < 0.055
        n.inputs["淡入时长"].default_value = 0
        assert alpha(10) > 0.97
        n.inputs["淡入时长"].default_value = 15 if code == "P04.05" else 500
    p.clear()

s.render.fps = 24
s.eevee.taa_render_samples = 4
base = p.render(10)
for code, axis, sign, size in (("P04.00", 1, 1, 160), ("P04.01", 0, -1, 96)):
    n = p.add(code, 滚动速度=size)
    first = p.render(10)
    moved = p.render(16)
    again = p.render(34)
    full = np.roll(base, sign * size // 4, axis=axis)
    print("roll", code, np.abs(full - moved).mean(), np.abs(first - again).mean(), flush=True)
    assert np.abs(first - base).mean() < 0.009 and np.abs(first - again).mean() < 0.009
    assert np.abs(moved - full).mean() < 0.012
    p.clear()

for code in ("P04.02", "P04.10", "P04.23"):
    n = p.add(code)
    data = np.array([alpha(f) for f in range(10, 37, 3)])
    print("blink", code, data, flush=True)
    assert np.ptp(data) > 0.1
    p.clear()

obj.location.y = 0.4
obj.keyframe_insert("location", index=1, frame=10)
obj.location.y = 1
obj.keyframe_insert("location", index=1, frame=34)
old = animation.channels(r)["P"].times()
original = tuple(obj.scale)


def vertices(t):
    s.frame_set(t)
    bpy.context.view_layer.update()
    ob = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return np.array([tuple(v.co) for v in ob.data.vertices])


before = vertices(10)
for code in catalog.MOTION_PRESETS:
    s.frame_set(10)
    m = catalog.apply(s, r, code)
    assert m.node_group.get("bae_time_motion")
    controls = {c.label: c for _, c in materials.mod_controls(m)}
    assert "距入点" not in controls and controls
    if code == "P04.13":
        controls["回弹概率"].set(0, 100)
    data = [vertices(t) for t in (10, 14, 23, 34)]
    print("motion", code, np.max(np.ptp(data, axis=0)), flush=True)
    assert np.ptp(data, axis=0).max() > 0.001, code
    assert np.isclose(obj.location.y, 1) and tuple(obj.scale) == original
    assert animation.channels(r)["P"].times() == old
    if code == "P04.11":
        assert np.allclose(data[0], before)
        engine.change_span(s, r, Span.read(r).trim("in", 19))
        assert np.allclose(vertices(19), before)
        assert np.allclose(vertices(23), data[1])
        engine.change_span(s, r, Span.read(r).trim("in", 10))
    materials.change(obj, "m:" + m.name, "delete")
    assert np.allclose(vertices(10), before)
assert not any("modifiers[" in c.data_path for c in animation.curves(obj))
s.frame_set(10)
fx_clip.copy(s, r, [catalog.apply(s, r, c) for c in ("P04.03", "P04.05")])
target = engine.create(s, "SOLID", "新入点", size=(4, 3))
engine.change_span(s, target, Span.read(target).trim("in", 32))
fx_clip.insert(s, [target], fx_clip.clipboard)
mod, fade = fx_geometry.entries(target.obj)
assert np.isclose(
    mod.node_group.nodes["BA.PixelSize"].outputs[0].default_value, layerfx.pixel_size(target.obj)
)
for t in (32, 40):
    s.frame_set(t)
    bpy.context.view_layer.update()
    age = (t - 32) / s.render.fps
    assert np.isclose(fade.inputs[markers.SINCE].default_value, age)
    clock = next(q for q in mod.node_group.interface.items_tree if q.name == "距入点")
    assert np.isclose(getattr(mod.properties.inputs, clock.identifier).value, age)
fx_clip.clear()
p.finish("drivers")
