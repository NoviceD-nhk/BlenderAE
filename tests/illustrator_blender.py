# SPDX-License-Identifier: GPL-3.0-or-later
"""Import PDF-compatible vector paths at the active frame and check their pixels."""

import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
from frame_probe import WORK, FrameProbe

from blender_ae import ai_paths, animation, canvas, engine, model, trim


def stream(payload, tags=b""):
    data = zlib.compress(payload)
    return (
        b"<<" + tags + b" /Length %d /Filter/FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream"
    )


def document():
    body = b"""q
1 0 0 rg 10 15 60 60 re f
q 1 0 0 1 115 20 cm /Fo Do Q
0 0 1 RG 4 w 12 86 m 60 94 110 94 145 86 c S
Q"""
    page = b"<</Type/Page/Parent 2 0 R /Resources<</XObject<</Fo 5 0 R>>/ExtGState<</Opacity 6 0 R>>>>/Contents[4 0 R]>>"
    objects = {
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[3 0 R]/MediaBox[0 0 160 100]/Count 1>>",
        4: stream(body),
        5: stream(
            b"/Opacity gs 0 1 0 rg 0 0 40 48 re f",
            b"/Type/XObject/Subtype/Form/Matrix[1 0 0 1 -15 0]/BBox[0 0 40 48]",
        ),
        6: b"<</Type/ExtGState/ca 0.55/CA 1>>",
        7: stream(b"3 0 " + page, b"/Type/ObjStm/First 4/N 1"),
    }
    return (
        b"%PDF-1.6\n"
        + b"".join((b"%d 0 obj\n" % i) + data + b"\nendobj\n" for i, data in objects.items())
        + b"%%EOF"
    )


src = WORK / "图标.ai"
src.write_bytes(document())
page = ai_paths.read(src)
assert len(page.paths) == 3 and page.box == (0.0, 0.0, 160.0, 100.0)
assert page.paths[1].paths[0][0] == (100, 20) and page.paths[1].alpha == 0.55
assert page.paths[2].width == 4
p = FrameProbe("illustrator", 320, 200, 8)
s = p.scene
s.frame_set(5)
r = engine.load(s, src)
print("AI", canvas.status.get("text"))
layers = model.picked(s)
assert len(layers) == 3 and all(
    x.first == 5 and x.obj.type == "CURVE" and x.kind == "SHAPE" for x in layers
)
assert animation.channels(r)["A"]
blue, green, red = layers
assert blue.obj.data.splines[0].bezier_points[0].handle_right_type == "FREE"
a = p.render(5)
print("RGBA", a[90, 80], a[90, 240], a[176:195, :, 2].sum(), flush=True)
assert np.allclose(a[90, 80], [1, 0, 0, 1], atol=0.03)
assert a[86:96, 225:238, 1].mean() > 0.1 and 0.36 < a[86:96, 225:238, 3].mean() < 0.76
assert a[168:195, :, 2].sum() > 180
trim.apply(s, red, "P04.14")
trim.apply(s, blue, "P04.14")
early = p.render(7)
half = p.render(20)
late = p.render(34)
print("修剪", early[:, :150, 3].sum(), late[:, :150, 3].sum(), flush=True)
assert early[90, 80, 3] < 0.05 and late[:, :150, 3].sum() > early[:, :150, 3].sum() + 250
blue_lengths = [img[168:195, :, 2].sum() for img in (a, early, half, late)]
print("曲线描边", blue_lengths, flush=True)
original, start, mid, end = blue_lengths
assert 0 < start < original * 0.1 and 0.35 * original < mid < 0.65 * original and end > original * 0.9
assert half[168:195, :143, 2].sum() > original * 0.27 and half[168:195, 215:, 2].sum() < 1
src.unlink()
p.finish("illustrator")
