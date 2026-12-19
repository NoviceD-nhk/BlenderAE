"""Multiple Bézier masks with stable channel paths, open contours and undo-safe rewire."""

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    deform,
    engine,
    paths,
    point_tools,
    timeline,
)

p = FrameProbe("paths", 144, 96, 3)
s = p.scene
p.image()
w, h = p.row.obj["bae_size"]


def rect(x, y, scale):
    return [((x + i * scale) * w, (y + j * scale) * h) for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]]


def get(key):
    return animation.channels(p.row)[key]


def sample(t, *coords):
    a = p.render(t)
    return [round(float(a[int(y * p.h), int(x * p.w), 3]), 2) for x, y in coords]


n = deform.mask(p.row, rect(-0.2, 0, 0.19))
ch = get("mask:0")
ch.insert(0)
ch.set(0, -w * 0.19)
ch.insert(30, 0)
a, b, c = (0.30, 0.5), (0.68, 0.5), (0.40, 0.5)
assert sample(0, a, b, c) == [1, 0, 1]
n = deform.mask(p.row, rect(0.18, 0, 0.17))
assert paths.indices(n) == (0, 1) and paths.selected(n) == 1
assert sample(0, a, b, c) == [1, 1, 1]
assert get("mask:0").times() == [0, 30]
assert len(point_tools.mask_geometry(n)[0]) == 4
assert set(k for k, _ in timeline.property_rows(p.row)) == {
    k for k in animation.channels(p.row) if k == "mask:select" or k.startswith("mask:p1:")
}
get("mask:select").set(0, 1)
assert paths.selected(n) == 0
get("mask:select").set(0, 2)
get("mask:p1:opacity").set(0, 0)
assert sample(0, a, b) == [1, 0]
get("mask:p1:opacity").set(0, 100)
deform.mask(p.row, rect(-0.2, 0, 0.06))
get("mask:p2:mode").set(0, 3)
assert sample(0, a, b, c) == [0, 1, 1]
deform.mask(p.row, [(-0.2 * w, 0), (0.3 * w, 0.1 * h)], [(0, 0.2 * h), (0, -0.1 * h)], closed=False)
assert sample(0, a, b, c) == [0, 1, 1]
assert len(point_tools.mask_geometry(n)[0]) == 2
get("mask:p3:handle:0").insert(13)
deform.remove(p.row, "PEN")
assert paths.indices(n) == (0, 1, 2) and get("mask:0").times() == [0, 30]
get("mask:select").set(0, 2)
deform.remove(p.row, "PEN")
assert paths.indices(n) == (0, 2) and sample(0, a, b, c) == [0, 0, 1]
n = deform.mask(p.row, rect(0.18, 0, 0.12))
assert paths.indices(n) == (0, 2, 4) and sample(0, a, b, c) == [0, 1, 1]
uid = p.uid
clone = engine.duplicate(s, p.row)
p.row = clone
assert deform.mask_node(p.row.obj).node_tree != n.node_tree
deform.remove(p.row, "ALL_MASKS")
assert not deform.mask_node(p.row.obj) and deform.mask_node(s.bae.layers[uid].obj)
engine.delete(s, p.row)
p.row = s.bae.layers[uid]
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "masks.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "masks.blend"))
p.scene = bpy.context.scene
assert paths.indices(deform.mask_node(p.row.obj)) == (0, 2, 4)
assert sample(0, a, b, c) == [0, 1, 1] and get("mask:0").times() == [0, 30]
p.finish("paths")
