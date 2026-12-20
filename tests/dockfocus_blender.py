# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import bpy
from frame_probe import FrameProbe

from blender_ae import engine, model, timeline
from blender_ae import motion_focus as mf

p = FrameProbe("dockfocus")
s = p.scene
a, b, c, d = [engine.create(s, "RECT").name for _ in range(4)]
ls = s.bae.layers
ls[c].solo = True
model.select_ids(s, [a, b])
uid = mf.create(s, "双手")


def op(k, arg=""):
    mf.action(bpy.context, k, arg)


op("time")
assert {r.name for _, r in timeline.listing(s.bae)} == {a, b}
op("view")
assert {r.name for r in ls if r.solo} == {a, b}
op("reset")
assert {r.name for r in ls if r.solo} == {c}
op("locked")
assert ls[b].obj.hide_select and ls[a].locked
op("locked")
op("enabled")
assert not ls[a].enabled
op("enabled")
op("shy")
op("hide")
assert not {a, b}.intersection(r.name for _, r in timeline.listing(s.bae))
op("reset")
model.select(s, ls[d])
op("add")
op("group", uid)
assert [r.name for r in model.picked(s)] == [a, b, d]
model.select(s, ls[a])
op("remove")
op("group", uid)
assert [r.name for r in model.picked(s)] == [b, d]
op("delete")
assert not mf.groups(s.bae) and len(ls) == 5
p.finish("dockfocus")
