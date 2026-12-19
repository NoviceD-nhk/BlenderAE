"""Minimal data records for the scene importer. Contains no third-party project data."""

import struct
from pathlib import Path


def fixture(path):
    def chunk(tag, *records):
        return struct.pack(">BII", 1, tag, 0) + b"".join(records) + b"\x02"

    def i(val):
        return struct.pack(">Bi", 15, val)

    def f(val):
        return struct.pack(">Bd", 19, val)

    def v(*vals):
        return struct.pack(">B3d", 23, *vals)

    def t(x):
        return struct.pack(">Bdd", 22, x, 1.0)

    def bytestring(ident, data):
        return struct.pack(">BI", ident, len(data)) + data

    def b(data):
        return bytestring(128, data)

    def name(label):
        return bytestring(130, label.encode("utf-16-be"))

    def array(field, format, values):
        return bytestring(140, bytes([field]) + struct.pack(">" + format * len(values), *values))

    def entry(title, records=(), link=b""):
        props = [i(-1)]
        for k, value in records:
            props.extend([i(k), i(value[0]), value])
        return chunk(110050, i(0), i(0), chunk(132, *props), i(1), b(b"agoal1" + link), name(title))

    def members(kind, *nodes):
        return chunk(kind, chunk(110100, *nodes))

    def obj(title, kind, position, more=b"", records=()):
        return chunk(
            5154,
            entry(title, records),
            chunk(110064, i(kind), i(0), name("")),
            more,
            chunk(110052, v(*position), v(1, 1, 1), v(0, 0, 0), i(2), i(2)),
        )

    def key(at, value):
        return chunk(5352, chunk(110416, t(at), t(-0.05), t(0.05), f(value), f(0.0), f(0.0), i(2), i(0)))

    def animation(axis, p, q):
        curve = chunk(5351, members(110419, key(0.0, p), key(1.0, q)))
        return members(
            110417,
            chunk(
                5350,
                chunk(110418, curve),
                chunk(110414, chunk(1, i(2), i(903), i(23), i(5155), i(1000 + axis), i(19), i(23))),
            ),
        )

    identifier = b"material"
    vertices = chunk(
        5600,
        chunk(
            5600,
            i(5),
            array(6, "d", [-120, 120, 120, -120, 0]),
            array(6, "d", [-80, -80, 80, 80, 128]),
            array(6, "d", [0] * 5),
        ),
    )
    sides = chunk(
        5604,
        chunk(
            5604,
            i(2),
            array(3, "i", [0, 2]),
            array(3, "i", [3, 3]),
            array(3, "i", [2, 4]),
            array(3, "i", [1, 4]),
        ),
    )
    uv = chunk(5671, chunk(5671, i(2), array(3, "f", [0, 1, 0, 0, 1, 0, 1, 1, 1, 1, 0, 1, 0.5, 0, 0.5, 0])))
    tex = chunk(5616, entry("纹理", [(1010, b(b"alias2" + identifier))]))
    tags = members(110108, vertices, sides, uv, tex)
    model = obj("测试五边形", 5100, (0.0, 0.0, 0.0), tags)
    shape = obj("测试立方体", 5159, (0.0, 0.0, 300.0), records=[(1100, v(122.0, 122.0, 122.0))])
    parent = obj("跟随", 5140, (-90.0, 0.0, 0.0), animation(0, -90.0, 90.0) + chunk(110100, model, shape))
    cam = obj("原机位", 5103, (0.0, 0.0, -800.0), records=[(500, f(45.0)), (1006, f(36.0))])
    lamp = obj("本地灯", 5102, (80.0, 70.0, -200.0))
    mat = chunk(5703, entry("枫红", [(2100, v(0.85, 0.1, 0.06))], identifier))
    render = chunk(110304, entry("输出", [(5008, f(160.0)), (5009, f(90.0)), (5020, f(30.0))]))
    raw = (
        b"QC4DC4D6"
        + struct.pack(">IB", 20000, 0)
        + chunk(110059, members(110308, mat), members(110107, cam, parent, lamp), members(110106, render))
    )
    Path(path).write_bytes(raw)
    return path
