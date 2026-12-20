# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack local Blender test renders for the library. Use with bake_samples.py.

Run e.g. python -B tools/pack_previews.py presets effects. Last bake wins.
Every record consists of one byte per sample time followed by bottom-up RGBA8.
The data file has a JSON line then independent deflate streams of RGB8 rows.
"""

import csv
import json
import sys
import zlib
from pathlib import Path
from zipfile import ZipFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 96, 54
COLS, ROWS = 16, 4
BASE = ROOT / "blender_ae"
Y, X = np.mgrid[: HEIGHT * 2, : WIDTH * 2]
CHECKER = (((Y // 10 + X // 10) % 2) * 14 + 41)[None, :, :, None].astype("f")


def frames(code, raw):
    # The source uses Blender render percentage 20 at 960 x 540.
    count, extra = divmod(len(raw), 1 + WIDTH * HEIGHT * 16)
    if extra or not 1 <= count <= 4:
        raise ValueError(code)
    times = list(raw[:count])
    src = (
        np.frombuffer(raw, dtype=np.uint8, offset=count)
        .reshape(count, HEIGHT * 2, WIDTH * 2, 4)[:, ::-1]
        .astype("f")
    )
    alpha = src[:, :, :, 3:] / 255
    rgb = (src[:, :, :, :3] - CHECKER) * alpha + CHECKER
    tiles = rgb.reshape(count, HEIGHT, 2, WIDTH, 2, 3).mean((2, 4)).round().astype(np.uint8)
    if count == 1 or (tiles == tiles[0]).all():
        return times[:1], tiles[:1], 0
    # Prefer a legible intermediate stage over a blank frame at either end.
    contrast = tiles.astype("f").std((1, 2)).mean(1)
    peak = contrast.max()
    weight = np.minimum(contrast / max(peak * 0.66, 0.5), 1.0)
    part = np.linspace(0.0, 1.0, count)
    if code.startswith(("P33.", "P34.", "P35.", "E20.")):
        opacity = alpha.mean((1, 2, 3))
        merit = weight * 0.5 + (1.0 - np.abs(opacity - 0.5)) - np.abs(part - 0.5) * 0.3
    else:
        merit = weight - np.abs(part - 0.58) * 0.7
    return times, tiles, int(merit.argmax())


def pack(names):
    with (BASE / "catalog.tsv").open(encoding="utf8") as fh:
        known = {r[0] for r in csv.reader(fh, delimiter="\t") if r}
    files, sources = {}, {}
    try:
        for name in names:
            if not name.isidentifier():
                raise ValueError("需要 .work 目录内的渲染包名称")
            files[name] = z = ZipFile(ROOT / ".work" / (name + ".zip"))
            sources.update({c: name for c in z.namelist() if c in known})
        if not sources:
            raise ValueError("缺少渲染样本")
        data = bytearray()
        pages = []
        index = {}
        page = np.zeros((ROWS * COLS, HEIGHT, WIDTH, 3), np.uint8)
        size = 0

        def flush():
            rows = (size + COLS - 1) // COLS
            rect = page[: rows * COLS].reshape(rows, COLS, HEIGHT, WIDTH, 3).transpose(0, 2, 1, 3, 4)
            # Horizontal prediction before compression saves most of the smooth gradients.
            coded = rect.copy()
            coded[:, :, :, 1:] -= rect[:, :, :, :-1]
            blob = zlib.compress(coded.tobytes(), 8)
            pages.append((len(data), len(blob), rows))
            data.extend(blob)
            page.fill(0)

        for code, name in sorted(sources.items()):
            times, tiles, poster = frames(code, files[name].read(code))
            if size + len(times) > len(page):
                flush()
                size = 0
            index[code] = (len(pages), size, poster, *times)
            page[size : size + len(times)] = tiles
            size += len(times)
        if size:
            flush()
        header = json.dumps({"version": 1, "index": index, "pages": pages}, separators=(",", ":")).encode(
            "ascii"
        )
        blob = header + b"\n" + data
        dst = BASE / "previews.dat"
        dst.write_bytes(blob)
        print(
            f"已打包 {len(index)} 项，共 {sum(len(v) - 3 for v in index.values())} 幅实渲，{len(pages)} 页，{len(blob)} 字节。"
        )
    finally:
        for z in files.values():
            z.close()


if __name__ == "__main__":
    pack(sys.argv[1:])
