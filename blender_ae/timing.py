# SPDX-License-Identifier: GPL-3.0-or-later
"""Frame math shared by the editor, media sampling and nested compositions.

All intervals are [start, end). A trim never changes the source origin. Keep
subframes until sampling discrete media or quantizing a mouse gesture.
"""

from dataclasses import dataclass
from math import ceil, floor, isfinite


def nearest(v):
    return floor(v + 0.5)


def rate(scene):
    return scene.render.fps / scene.render.fps_base


def frame_epsilon(frame):
    """Seconds stored as floats can lie one ULP below a frame boundary."""
    return max(1.0e-5, min(0.01, abs(frame) * 2**-23))


def snap_frame(t):
    f = nearest(t)
    return f if abs(t - f) <= frame_epsilon(t) else t


def clock(frame, fps):
    n = max(1, round(fps))
    seconds, ff = divmod(abs(nearest(frame)), n)
    mm, ss = divmod(seconds, 60)
    hh, mm = divmod(mm, 60)
    return ("-" if frame < 0 else "") + f"{hh:01d}:{mm:02d}:{ss:02d}:{ff:02d}"


@dataclass(frozen=True)
class Span:
    first: int
    end: int
    origin: float
    stretch: float = 100.0

    def __post_init__(self):
        if self.first >= self.end or not isfinite(self.stretch) or self.stretch <= 0:
            raise ValueError("图层至少需要一帧且伸缩须大于 0")

    @classmethod
    def read(cls, row):
        return cls(row.first, row.end, row.origin, row.stretch)

    def store(self, row):
        row.first, row.end, row.origin, row.stretch = self.first, self.end, self.origin, self.stretch

    def source(self, t, src_fps=1, fps=1):
        return (t - self.origin) * (100 / self.stretch) * (src_fps / fps)

    def contains(self, t):
        return self.first <= t < self.end

    def shift(self, d):
        return Span(self.first + d, self.end + d, self.origin + d, self.stretch)

    def trim(self, side, t, bounds=None):
        if bounds:
            t = min(max(t, bounds[0]), bounds[1])
        if side == "in":
            return Span(min(t, self.end - 1), self.end, self.origin, self.stretch)
        if side == "out":
            return Span(self.first, max(t, self.first + 1), self.origin, self.stretch)
        raise ValueError(side)

    def retime(self, percent):
        k = percent / self.stretch
        return Span(
            self.first,
            self.first + max(1, nearest((self.end - self.first) * k)),
            self.first + (self.origin - self.first) * k,
            percent,
        )

    def bounds(self, duration):
        if duration <= 0:
            return None
        return (ceil(self.origin - 1e-5), ceil(self.origin + duration * self.stretch / 100 - 1e-5))


def ticks(px_frame, fps):
    """Minor time labels are spaced at least 72 screen pixels apart."""
    fps = max(1, round(fps))
    steps = sorted(
        {1, 2, 5, 10, 15, *[s * fps for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600)]}
    )
    return next((n for n in steps if n * px_frame >= 72), steps[-1])
