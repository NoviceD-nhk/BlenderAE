"""Every advertised entry must construct an editable Blender result."""

import os
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, catalog, engine, materials, paths, property_groups


def drop_sample(row, code):
    engine.delete(s, row)
    # This isolated factory scene builds hundreds of unrelated samples.
    # Keep their zero-user meshes and node trees out of later depsgraphs.
    if int(code[-2:]) % 16 == 0:
        bpy.data.orphans_purge(do_recursive=True)
        print("CHECK", code, flush=True)


def check_timeline(row, code):
    property_groups.expand(row)
    tags = {
        item[0]
        for item in property_groups.display(row)
        if isinstance(item, tuple) and property_groups.item_id(item[0])
    }
    expected = {tag for tag, ch in materials.controls(row.obj, shown=True)}
    assert tags == expected, (code, expected - tags, tags - expected)
    for mode in "QXU":
        row.expanded = mode
        list(property_groups.display(row))


ba.register()
s = engine.new_scene(width=96, height=64, duration=72)
bpy.context.window.scene = s
print("Catalog", catalog.coverage("E"), catalog.coverage("P"), flush=True)
assert len(catalog.RECORDS) == 977
for code in catalog.ANIM:
    row = engine.create(s, "TEXT", text="中文")
    s.frame_set(10)
    count = catalog.apply(s, row, code)
    assert count and any(animation.curves(row.obj)), code
    if code == "P00.01":
        assert abs(row.obj.color[3]) < 0.001
        s.frame_set(35)
        assert abs(row.obj.color[3] - 1) < 0.001
        assert min(animation.channels(row)["T"].times()) == 10
    check_timeline(row, code)
    drop_sample(row, code)
print("ANIM", len(catalog.ANIM), flush=True)
sys.path.insert(0, str(ROOT / "tests"))
import numpy as np
from exr_fixture import fixture
from film_fixture import write_video

clip = write_video(
    Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work")) / "tracking.avi",
    [np.zeros((64, 96, 3), np.uint8)] * 3,
)

exrfile = fixture(Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work")))
for code, kind in catalog.FX.items():
    r = (
        engine.load(s, clip)
        if code in catalog.TRACK
        else (engine.load(s, exrfile) if kind.startswith("EXR_") else engine.create(s, "SOLID"))
    )
    if kind in {"SPECTRUM", "WAVEFORM"}:
        catalog.apply(s, r, "E01.09")
    try:
        n = catalog.apply(s, r, code)
    except Exception:
        print("Failed", code, kind, flush=True)
        raise
    if isinstance(n, bpy.types.NodesModifier):
        assert n.node_group and n.node_group.get("bae_layerfx") == kind, code
        assert list(materials.mod_controls(n)), code
        tree = n.node_group
    else:
        assert n and materials.effects(r.obj) and n.node_tree, code
        list(materials.fx_controls(n))
        tree = n.node_tree
    assert all(link.is_valid for link in tree.links), code
    assert not s.compositor_effects, code
    check_timeline(r, code)
    drop_sample(r, code)
for code in [*catalog.TRANSITIONS, *catalog.SHADER_PRESETS]:
    r = engine.create(s, "TEXT" if 15 <= int(code[1:3]) <= 32 else "SOLID")
    s.frame_set(3)
    try:
        n = catalog.apply(s, r, code)
    except Exception:
        print("Failed", code, catalog.RECORDS[code], flush=True)
        raise
    assert n and n.node_tree and n["bae_preset"] == code
    for fx in materials.effects(r.obj):
        assert all(link.is_valid for link in fx.node_tree.links), code
        assert not materials.edited(fx), code
    if code in catalog.TRANSITIONS:
        socket = n.inputs["完成度"]
        assert abs(socket.default_value - 100) < 0.01, code
        s.frame_set(50)
        assert abs(socket.default_value) < 0.01, code
    check_timeline(r, code)
    drop_sample(r, code)
for code in catalog.MASK_PRESETS:
    r = engine.create(s, "SOLID")
    s.frame_set(3)
    n = catalog.apply(s, r, code)
    assert paths.indices(n) == (0, 1, 2, 3)
    ch = dict(paths.channels(r.obj))
    assert all(paths.count(n, i) == 4 for i in paths.indices(n))
    assert ch["mask:p2:0"].times()[0] == 3
    assert ch["mask:p3:opacity"].values() == [95]
    assert all(link.is_valid for link in n.node_tree.links)
    check_timeline(r, code)
    drop_sample(r, code)
print("LOOKS", len(catalog.SHADER_PRESETS), len(catalog.TRANSITIONS), flush=True)
print("CATALOG PASS", flush=True)
ba.unregister()
