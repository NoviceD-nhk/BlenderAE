# SPDX-License-Identifier: GPL-3.0-or-later
"""ICC conversion and packed profile data must survive file reload."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from struct import pack

import bpy
import numpy as np
from frame_probe import WORK, FrameProbe
from icc_fixture import file, matrix_file

from blender_ae import catalog, engine, fx_clip, icc, icc_fx, materials


def table4(forward, order=(0, 1, 2)):
    head = b"mAB " if forward else b"mBA "
    curves = (b"curv" + bytes(8)) * 3
    grid = bytes(255 * q[i] for q in product((0, 1), repeat=3) for i in order)
    table = bytes((2, 2, 2)) + bytes(13) + bytes([1, 0, 0, 0]) + grid
    return head + bytes(4) + bytes((3, 3, 0, 0)) + pack(">5I", 32, 0, 0, 68, 112) + curves + table + curves


def table2():
    matrix = pack(">9i", *(round(v * 65536) for v in np.eye(3).ravel()))
    mapping = pack(">HH", 0, 65535) * 3
    grid = pack(">24H", *(65535 * i for q in product((0, 1), repeat=3) for i in q))
    return b"mft2" + bytes(4) + bytes((3, 3, 2, 0)) + matrix + pack(">HH", 2, 2) + mapping + grid + mapping


from itertools import product


def math_test():
    v = np.array([[0.18, 0.55, 0.65], [0.3, 0.2, 0.1], [0.5, 0.5, 0.5]])
    xyz = icc.builtin("linear")
    assert np.allclose(icc.convert(v, icc.read(matrix_file(2)), xyz), v**2, atol=0.0001)
    assert np.allclose(icc.convert(v, xyz, icc.read(matrix_file(2))), np.sqrt(v), atol=0.0001)
    assert np.allclose(icc.convert(v, icc.builtin("srgb"), xyz)[2], 0.2140411, atol=1e-6)
    for code in (b"scoe", b"sape", b"fpce", b"rhoc"):
        blob = file({b"A2B0": table4(True), b"ciis": b"sig " + bytes(4) + code})
        assert icc.read(blob).scene == (code != b"rhoc")
    gray = icc.read(file({b"kTRC": b"para" + bytes(8) + pack(">i", 2 * 65536)}).replace(b"RGB ", b"GRAY"))
    expected = v @ np.array([0.2126, 0.7152, 0.0722])
    assert np.allclose(icc.convert(v, gray, xyz), expected[:, None] ** 2, atol=0.0001)
    assert np.allclose(icc.convert(v, xyz, gray), np.sqrt((v @ xyz.matrix.T)[:, 1:2]), atol=0.0001)
    scene = icc.builtin("rec709")
    assert scene.scene
    graded = icc.convert(v, scene, xyz, lin_src=True, scene_compensation=True)
    assert np.allclose(graded, v * ((v @ xyz.matrix.T)[:, 1:2] ** (2.2 / 1.9 - 1)))
    assert np.allclose(icc.convert(graded, xyz, scene, lin_dst=True, scene_compensation=True), v)
    for key in icc.PRESETS:
        b = icc.builtin(key)
        assert np.allclose(icc.convert(v, b, b), v, atol=0.0001)
    profile = icc.read(
        file({b"A2B0": table4(True), b"A2B2": table4(True, (2, 1, 0)), b"B2A0": table4(False)})
    )
    assert np.allclose(icc.convert(v, profile, profile), v)
    assert np.allclose(icc.convert(v, profile, profile, "saturation"), v[:, ::-1])
    legacy = icc.read(file({b"A2B0": table2(), b"B2A0": table2()}, b"Lab "))
    assert np.allclose(icc.convert(v, legacy, legacy), v, atol=0.0001)
    for blob in (
        bytes(131),
        matrix_file(1)[:-3],
        matrix_file(1).replace(b"RGB ", b"CMYK"),
        file({b"A2B0": table4(True)[:-1]}),
    ):
        try:
            icc.convert(v, icc.read(blob), xyz)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted damaged ICC")


math_test()

p = FrameProbe("profiles", 96, 64, 2)
s = p.scene
color = np.array([0.2, 0.36, 0.68])
alpha = 0.7
r = p.image(*(color * alpha), alpha)


def check(rgb):
    pixel = p.render(1)[28, 45]
    print("EXPECTED", rgb, "GOT", pixel, flush=True)
    assert np.allclose(pixel, [*rgb, alpha], atol=0.016), pixel
    assert not materials.edited(p.fx)


for adj in (False, True):
    print("ADJUST", adj, flush=True)
    r = engine.create(s, "ADJUST") if adj else p.row
    n = p.fx = catalog.apply(s, r, "E21.03")
    a = icc.builtin("linear")
    b = icc.builtin("srgb")
    check(icc.convert(color, a, b))
    icc_fx.update(n, {"src": "srgb", "dst": "linear"})
    check(icc.convert(color, b, a))
    icc_fx.update(n, {"lin_src": True})
    check(color)
    icc_fx.update(n, {"lin_src": False, "dst": "p3", "intent": "absolute"})
    check(icc.convert(color, b, icc.builtin("p3"), "absolute"))
    scene = icc.builtin("rec709")
    assert icc_fx.project_compensation()
    icc_fx.update(n, {"src": "rec709", "lin_src": False, "dst": "linear", "intent": "relative"})
    adjusted = icc.convert(color, scene, a, scene_compensation=True)
    plain = icc.convert(color, scene, a)
    check(adjusted)
    icc_fx.set_compensation(False)
    check(plain)
    icc_fx.update(n, {"scene_ref": "on"})
    check(adjusted)
    other = engine.new_scene("子合成", width=96, height=64)
    assert not other.bae.scene_profiles
    inner = engine.create(other, "SOLID")
    sub = catalog.apply(other, inner, "E21.03")
    icc_fx.update(sub, {"src": "rec709", "dst": "linear"})
    from blender_ae import color_tables

    def lut(sub):
        return color_tables.taps_for(sub.node_tree, "")[0].image.session_uid

    before, orig = lut(sub), lut(n)
    icc_fx.set_compensation(True)
    assert lut(sub) != before and lut(n) == orig and other.bae.scene_profiles
    check(adjusted)
    icc_fx.update(n, {"scene_ref": "off"})
    check(plain)
    bpy.data.scenes.remove(other)
    icc_fx.reset(n)
    path = Path("C:/Windows/System32/spool/drivers/color/sRGB Color Space Profile.icm")
    if path.exists():
        icc_fx.update(
            n, {"src": "linear", "intent": "relative"}, data={"dst": (path.name, path.read_bytes())}
        )
        check(icc.convert(color, a, b))
    fx_clip.reset(n)
    check(icc.convert(color, a, b))
    materials.change(r.obj, n["bae_fx"], "delete")
    if adj:
        engine.delete(s, r)

n = p.add("E21.03")
tmp = WORK / "local.icc"
tmp.write_bytes(matrix_file(2.0))
assert bpy.ops.bae.profile(
    "EXEC_DEFAULT", uid=p.row.name, fx=n["bae_fx"], side="dst", filepath=str(tmp)
) == {"FINISHED"}
check(np.sqrt(color))
assert icc_fx.settings(n.node_tree)["dst"] == "icc"
tmp.write_bytes(bytes(400))
assert bpy.ops.bae.profile(
    "EXEC_DEFAULT", uid=p.row.name, fx=n["bae_fx"], side="dst", filepath=str(tmp)
) == {"CANCELLED"}
tmp.unlink()
check(np.sqrt(color))
blend = WORK / "profiles.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend))
s = p.scene = bpy.context.scene
n = p.fx = materials.effects(p.row.obj)[0]
check(np.sqrt(color))
icc_fx.update(n, {"lin_dst": True})
check(color)
icc_fx.update(n, {"lin_dst": False})
check(np.sqrt(color))
p.clear()
assert not any(i.get("bae_table") and i.users == 0 for i in bpy.data.images)
from psd_fixture import make_psd

engine.delete(s, p.row)
source = WORK / "半透明图层.psd"
make_psd(source, 157, alpha=159)
p.row = engine.load(s, str(source), 0)
n = p.add("E21.03")
icc_fx.update(n, {"dst": "g22"})
expected = p.render(0)
source.unlink()
print("BLEND PSD", expected[32, 56], flush=True)
assert 0.17 < expected[32, 56, 0] < 0.5 and 0.29 < expected[32, 56, 1] < 0.50
blend = WORK / "packed.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend))
p.scene = bpy.context.scene
assert np.allclose(p.render(0), expected, atol=0.02)
p.finish("profiles")
