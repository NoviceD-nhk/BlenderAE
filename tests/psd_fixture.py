# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate small, layered PSD fixtures entirely in the test directory."""

import struct
import zlib


def pack(fmt, *args):
    return struct.pack(">" + fmt, *args)


def chunk(data):
    return pack("I", len(data)) + data


def make_psd(path, val, alpha=255):
    header = pack("4sH6sHIIHH", b"8BPS", 1, b"", 3, 64, 96, 8, 3)
    records = bytearray()
    blocks = bytearray()
    for index, (w, h, x, y, rgb, mode) in enumerate(
        ((96, 64, 0, 0, (255, 0, 0), 1), (40, 40, 28, 12, (0, val, 0), 2))
    ):
        table = bytearray()
        for key, value in enumerate((*rgb, alpha, 255) if index else (*rgb, 255)):
            raw = bytes([value]) * w * h
            if key == 4:
                raw = bytes([0] * (w // 2) + [255] * (w // 2)) * h
            if mode == 1:
                payload = pack("H", 1) + pack("H", 2) * h + bytes([257 - w, value]) * h
            else:
                payload = pack("H", 2) + zlib.compress(raw)
            blocks.extend(payload)
            table.extend(pack("hI", key if key < 3 else 2 - key, len(payload)))
        name = ("手掌" if index else "背景").encode("utf-16-be")
        mask = pack("iiiiBBH", y, x, y + h, x + w, 0, 0, 0) if index else b""
        extra = chunk(mask) + chunk(b"") + bytes(4) + b"8BIMluni" + chunk(pack("I", 2) + name)
        extra += b"8BIMlyid" + chunk(pack("I", index + 1))
        records.extend(
            pack("iiiiH", y, x, y + h, x + w, len(table) // 6)
            + table
            + b"8BIMnorm"
            + bytes([255, 0, 0, 0])
            + chunk(extra)
        )
    info = pack("h", 2) + records + blocks
    path.write_bytes(header + chunk(b"") * 2 + chunk(chunk(info) + chunk(b"")) + bytes(2 + 96 * 64 * 3))


def encode_plane(plane, depth, mode, large):
    """Independent encoder for test ramps. The RLE fixture uses literal runs."""
    import numpy as np

    if depth == 32:
        raw = plane.astype(">f4")
    else:
        raw = np.rint(plane * (2**depth - 1)).astype(">u2" if depth == 16 else np.uint8)
    if mode == 3:
        from itertools import chain

        lines = bytearray()
        for line in raw:
            if depth == 32:
                data = line.tobytes()
                values = list(chain(*(data[k::4] for k in range(4))))
                precision = 8
            else:
                values = line.tolist()
                precision = depth
            prev = 0
            for x in values:
                lines.extend(((x - prev) % (1 << precision)).to_bytes(precision // 8, "big"))
                prev = x
        payload = zlib.compress(bytes(lines))
    elif mode == 1:
        counts = bytearray()
        payload = bytearray()
        for line in raw:
            buffer = line.tobytes()
            start = len(payload)
            for i in range(0, len(buffer), 128):
                part = buffer[i : i + 128]
                payload.append(len(part) - 1)
                payload.extend(part)
            counts.extend(pack("I" if large else "H", len(payload) - start))
        payload = counts + payload
    else:
        payload = raw.tobytes()
        if mode == 2:
            payload = zlib.compress(payload)
    return pack("H", mode) + payload


def deep_psd(
    path, planes, depth, *, mask=None, profile=None, gray=False, cmyk=False, large=False, main=False, uid=5
):
    h, w = planes.shape[:2]
    number = "Q" if large else "I"
    mode = 4 if cmyk else 1 if gray else 3
    header = pack("4sH6sHIIHH", b"8BPS", 1 + large, b"", mode, h, w, depth, mode)
    table = bytearray()
    payload = bytearray()
    keys = list(range(mode))
    keys.append(-1)
    if mask is not None:
        keys.append(-2)
    for key in keys:
        plane = mask if key == -2 else planes[..., key]
        compression = {0: 3, 1: 1, 2: 2, 3: 2, -1: 0, -2: 3}[key]
        raw = encode_plane(plane, depth, compression, large)
        table += pack("h" + number, key, len(raw))
        payload += raw
    mat = pack("iiiiBBH", 0, 0, h, w, 255, 0, 0) if mask is not None else b""
    extra = (
        chunk(mat) + chunk(b"") + bytes(4) + b"8BIMluni" + chunk(pack("I", 2) + "亮部".encode("utf-16-be"))
    )
    extra += b"8BIMlyid" + chunk(pack("I", uid))
    info = (
        pack("hiiiiH", -1, 0, 0, h, w, len(keys))
        + table
        + b"8BIMnorm"
        + bytes((255, 0, 0, 0))
        + chunk(extra)
        + payload
    )
    info += bytes(-len(info) % 2)
    if main:
        layer = pack(number, len(info)) + info + chunk(b"")
    else:
        tag = {8: b"Layr", 16: b"Lr16", 32: b"Lr32"}[depth]
        layer = (
            pack(number, 0)
            + chunk(b"")
            + b"8BIMtest"
            + chunk(b"abc")
            + b"\x00"
            + b"8BIM"
            + tag
            + pack(number, len(info))
            + info
        )
        layer += bytes(-len(layer) % 4)
    resources = (
        b"8BIM" + pack("H", 1039) + bytes(2) + chunk(profile) + bytes(len(profile) % 2) if profile else b""
    )
    path.write_bytes(
        header
        + chunk(b"")
        + chunk(resources)
        + pack(number, len(layer))
        + layer
        + bytes(2 + w * h * (depth // 8) * mode)
    )


def folders(path, *, inverse=False, hidden=False, nested=False, pass_through=False):
    from itertools import count

    import numpy as np

    w, h = 96, 64
    records = bytearray()
    channels = bytearray()
    line = bytes([0 if inverse else 255] * (w // 2) + [255 if inverse else 0] * (w // 2))
    counter = count(1)

    def layer(name, color=None, *, section=0, opacity=255, off=False, mask=False, mode=b"norm"):
        table = bytearray()

        def plane(label, arr):
            payload = encode_plane(arr, 8, 2, False)
            channels.extend(payload)
            table.extend(pack("hI", label, len(payload)))

        if color is not None:
            for i, x in enumerate(color):
                plane(i, np.full((h, w), x))
            plane(-1, np.ones((h, w)))
        if mask:
            plane(-2, np.frombuffer(line * h, np.uint8).reshape(h, w) / 255)
        bounds = pack("iiiiBBH", 0, 0, h, w, 0, 0, 0) if mask else b""
        extra = chunk(bounds) + chunk(b"") + bytes(4)
        extra += b"8BIMluni" + chunk(pack("I", len(name)) + name.encode("utf-16-be"))
        extra += b"8BIMlyid" + chunk(pack("I", next(counter)))
        if section:
            extra += b"8BIMlsct" + chunk(pack("I", section) + b"8BIM" + mode)
        rect = (0, 0, h, w) if color is not None else (0, 0, 0, 0)
        records.extend(
            pack("iiiiH", *rect, len(table) // 6)
            + table
            + b"8BIMnorm"
            + bytes((opacity, 0, 2 * off, 0))
            + chunk(extra)
        )

    layer("底板", (1, 0, 0))
    layer("边界", section=3)
    if nested:
        layer("边界", section=3)
    layer("手掌", (0, 0, 1))
    layer("手指", (0, 1, 0))
    layer("草稿", (1, 1, 0), off=True)
    if nested:
        layer("内层", section=1)
    layer(
        "手部",
        section=2,
        mode=b"pass" if pass_through else b"norm",
        off=hidden,
        mask=not pass_through,
        opacity=255 if pass_through else 128,
    )
    info = pack("h", next(counter) - 1) + records + channels
    header = pack("4sH6sHIIHH", b"8BPS", 1, b"", 3, h, w, 8, 3)
    path.write_bytes(header + chunk(b"") * 2 + chunk(chunk(info) + chunk(b"")) + bytes(2 + w * h * 3))


def vector_psd(path, *, dual=True, flags=0):
    """An offset layer with asymmetric and linked knots, plus a subtracted path."""
    import numpy as np

    w, h = 96, 64
    top, left = 8, 12
    width, height = w - 2 * left, h - 2 * top
    rect = (top, left, h - top, w - left)
    header = pack("4sH6sHIIHH", b"8BPS", 1, b"", 3, h, w, 8, 3)
    points = bytearray(pack("II", 3, flags) + pack("H24x", 6) + pack("HH22x", 8, 0))

    def shape(coords, op):
        points.extend(pack("HHh20x", 0, len(coords), op))
        for info in coords:
            tag = info[6] if len(info) > 6 else 1
            values = info[:6] if len(info) > 2 else info * 3
            fixed = [round(v * (1 << 24) / (w, h)[i % 2]) for i, v in enumerate(values)]
            points.extend(pack("H6i", tag, fixed[1], fixed[0], fixed[3], fixed[2], fixed[5], fixed[4]))

    shape([(16, 24, 24, 16, 28, 6, 2), (60, 16, 72, 16, 78, 16, 1), (72, 48), (24, 48)], 1)
    shape([(38, 25), (56, 25), (56, 39), (38, 39)], 2)
    # A baked, entirely empty raster proxy must be ignored when the vector
    # path is decoded. Keep the independent user mask on its right side.
    mask = pack("iiiiBB", *rect, 255, 8)
    if dual:
        mask += pack("BBiiii", 0, 255, *rect)
    else:
        mask += bytes(2)
    extra = (
        chunk(mask)
        + chunk(b"")
        + bytes(4)
        + b"8BIMvmsk"
        + chunk(points)
        + b"8BIMlyid"
        + chunk(pack("I", 6))
    )
    table = bytearray()
    channels = bytearray()
    for i, v in ((0, 1), (1, 0.8), (2, 0.2), (-1, 1), (-2, 0), (-3, 1)):
        if i == -3 and not dual:
            continue
        plane = np.full((height, width), v, np.float32)
        if i == -3:
            plane[:, width - 20 :] = 0
        data = encode_plane(plane, 8, 2, False)
        table.extend(pack("hI", i, len(data)))
        channels.extend(data)
    rec = (
        pack("hiiiiH", 1, *rect, len(table) // 6)
        + table
        + b"8BIMnorm"
        + bytes((255, 0, 0, 0))
        + chunk(extra)
    )
    path.write_bytes(
        header + chunk(b"") * 2 + chunk(chunk(rec + channels) + chunk(b"")) + bytes(2 + w * h * 3)
    )
