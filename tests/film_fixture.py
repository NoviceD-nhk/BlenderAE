"""Build an uncompressed local test clip, no system codec or executable required."""

import struct

import numpy as np


def write_video(path, frames, fps=24):
    """Frames are bottom-to-top RGB in Blender coordinates."""

    def chunk(tag, content):
        return tag + struct.pack("<I", len(content)) + content + b"\0" * (len(content) % 2)

    h, w = frames[0].shape[:2]
    n = len(frames)
    size = ((w * 3 + 3) // 4) * 4 * h
    avih = struct.pack("<14I", round(1000000 / fps), size * fps, 0, 16, n, 0, 1, size, w, h, 0, 0, 0, 0)
    strh = struct.pack(
        "<4s4sIHH8I4h", b"vids", b"DIB ", 0, 0, 0, 0, 1, fps, 0, n, size, 0xFFFFFFFF, 0, 0, 0, w, h
    )
    strf = struct.pack("<IiiHH6I", 40, w, h, 1, 24, 0, size, 0, 0, 0, 0)
    stream = chunk(b"LIST", b"strl" + chunk(b"strh", strh) + chunk(b"strf", strf))
    head = chunk(b"LIST", b"hdrl" + chunk(b"avih", avih) + stream)
    body = bytearray(b"movi")
    index = bytearray()
    for frame in frames:
        raw = np.zeros((h, size // h), np.uint8)
        raw[:, : w * 3] = frame[..., :3][..., ::-1].reshape(h, -1)
        index.extend(struct.pack("<4sIII", b"00db", 16, len(body), size))
        body.extend(chunk(b"00db", raw.tobytes()))
    path.write_bytes(chunk(b"RIFF", b"AVI " + head + chunk(b"LIST", body) + chunk(b"idx1", index)))
    return path
