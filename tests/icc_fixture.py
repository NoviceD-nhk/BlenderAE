# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal test profiles with explicit ICC primaries and transfer curves."""

from struct import pack

from blender_ae import icc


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
