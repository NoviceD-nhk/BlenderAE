# SPDX-License-Identifier: GPL-3.0-or-later
"""ICC conversion and packed profile data must survive file reload."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from struct import pack

import bpy
import numpy as np
from frame_probe import WORK, FrameProbe

from blender_ae import catalog, engine, fx_clip, icc, icc_fx, materials


def file(tags, pcs=b"XYZ "):
    data = bytearray(132 + 12 * len(tags))
    data[8] = 4
    data[12:24] = b"mntrRGB " + pcs
    data[36:40] = b"acsp"
    data[128:132] = pack(">I", len(tags))
    for i, (k, tag) in enumerate(tags.items()):
        data[132 + 12 * i : 144 + 12 * i] = pack(">4sII", k, len(data), len(tag))
        data.extend(tag)
        data.extend(bytes(-len(data) % 4))
    data[0:4] = pack(">I", len(data))
    return bytes(data)


def matrix_file(gamma):
    m = icc.builtin("linear").matrix

    def xyz(a):
        return b"XYZ " + bytes(4) + pack(">iii", *(round(t * 65536) for t in a))

    tags = {b"wtpt": xyz(icc.D50)}
    for key, col in zip((b"r", b"g", b"b"), m.T):
        tags[key + b"XYZ"] = xyz(col)
        tags[key + b"TRC"] = b"para" + bytes(8) + pack(">i", round(gamma * 65536))
    return file(tags)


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
