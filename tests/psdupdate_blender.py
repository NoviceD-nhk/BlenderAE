# SPDX-License-Identifier: GPL-3.0-or-later
"""Reload one PSD through a pinned hand precomp without losing animation."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe
from psd_fixture import make_psd

from blender_ae import (
    animation,
    catalog,
    compositions,
    deform,
    engine,
    materials,
    project,
    psd,
)

p = FrameProbe("updates", 96, 64, 2)
s = p.scene
path = WORK / "同源人物.psd"
make_psd(path, 255)
hand = engine.load(s, str(path), 0)
asset = project.find(hand.asset_id)
original = asset.image
assert original and original.packed_file
channel = animation.channels(hand)["P"]
channel.insert(0)
channel.set(0, 0.18)
channel.insert(10)
s.frame_set(0)
group = compositions.nest(s, "手部")
assert group.kind == "FLAT"
deform.add_pin(group, (-1, 0), 0)
tag = deform.add_pin(group, (0.8, 0.2), 0)
pin = animation.channels(group)[tag]
pin.set(1, 0.86)
pin.insert(10)
parent = group.name
inner = group.source
before = p.render(0)
assert before[32, 56, 1] > 0.9
second = engine.new_scene(width=96, height=64)
other = engine.load(second, str(path), 0)
blur = catalog.apply(second, other, "E02.11")
blur.inputs["模糊度"].default_value = 2
key = other.name
make_psd(path, 127)
print("reload", flush=True)
assert psd.reload(second, other) == (4, 0)
hand = next(r for r in inner.bae.layers if r.title == "手掌")
for layer in (hand, other):
    assert materials.tree_for(layer.obj).nodes["BA.Image"].image == asset.image
assert animation.channels(hand)["P"].times() == [0, 10]
assert animation.channels(s.bae.layers[parent])[tag].times() == [0, 10]
assert abs(animation.channels(s.bae.layers[parent])[tag].fcurves()[-1].evaluate(10) - 0.86) < 0.002
out = p.render(0)
print("INNER", before[32, 56], out[32, 56], flush=True)
assert np.allclose(out[32, 56], [0, 0.212, 0, 1], atol=0.02)
assert np.allclose(out[32, 40], [1, 0, 0, 1], atol=0.02)
assert abs(p.render(10) - out).mean() > 0.003

# A corrupt replacement must not leave half-updated layers or orphan data.
with open(path, "rb") as stream:
    r = psd.Reader(stream)
    _, _, _, records = psd.records(r)
    marker = records[-1].pos
with open(path, "r+b") as stream:
    stream.seek(marker)
    stream.write(b"\xff\xff")
before = {i.session_uid for i in bpy.data.images}
try:
    psd.reload(second, second.bae.layers[key])
    raise AssertionError("invalid data accepted")
except ValueError:
    pass
assert before == {i.session_uid for i in bpy.data.images}
assert np.array_equal(out, p.render(0))
p.finish("psdupdate")
