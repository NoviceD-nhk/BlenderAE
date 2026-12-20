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
