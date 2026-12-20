"""Row-wise rolling-shutter correction and a region with zero displacement."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK
from geometry_probe import GeometryProbe

from blender_ae import engine, tracking

w, h = 336, 192
p = GeometryProbe("rolling", w, h, 3)
s = p.scene
rng = np.random.default_rng(9)
texture = rng.integers(2, 254, (h // 3, w // 3, 3), np.uint8).repeat(3, 1).repeat(3, 0)
row = np.arange(h)[:, None]
column = np.arange(w)[None, :]
profile = np.sin(2.55 * np.pi * row / h) * np.clip((row - 24) / 30, 0.0, 1.0)
frames = [
    texture[row, (column - np.rint(profile * amp).astype(int)) % w]
    for amp in (0, 1, 2, 3, 4, 5, 4, 3, 2, 1, 0, -1, -2, -3, -4, -5)
]
path = write_video(WORK / "rollingrows.avi", frames, fps=30)
p.row = engine.load(s, path)
baseline = p.frame("rollingbase", 0)
m = p.effect("E07.35", 方法=3, 结果=2, 取景=1, 详细分析=True)
result = tracking.analyze(s, p.row, m)
print("residual", result.data["rows"][5, :, 0].round(2), flush=True)
for frame in (5, 15, 0):
    results = []
    for method, strength in [(1, 1), (3, 1), (3, 2), (4, 1), (4, 2)]:
        data = p.frame("rollingfix", frame, 方法=method, 果冻效应波纹=strength)
        delta = np.abs(data[..., 0:3] - baseline[..., 0:3])
        pair = (delta[30:-9, 14:-14].mean(), delta[4:22, 14:-14].mean())
        results.append(pair)
        print("rs", frame, method, strength, np.round(pair, 6), flush=True)
    if frame:
        normal, auto, enhanced, local, adjusted = results
        assert normal[0] > 0.18 and enhanced[0] < auto[0] * 0.55 < normal[0] * 0.55
        assert adjusted[0] < local[0] * 0.55 and max(adjusted[0], enhanced[0]) < 0.06
        assert max(adjusted[1], enhanced[1]) < 0.02
    else:
        assert np.max(results) < 0.002
p.finish("rolling")
