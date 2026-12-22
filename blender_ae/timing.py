# SPDX-License-Identifier: GPL-3.0-or-later
"""Frame math shared by the editor, media sampling and nested compositions.

All intervals are [start, end). A trim never changes the source origin. Keep
subframes until sampling discrete media or quantizing a mouse gesture.
"""

from dataclasses import dataclass
from math import ceil, floor, isfinite


def timeline_bounds(scene):
    """Absolute, half-open bounds of the timeline being edited."""
    p = scene.bae
    row = p.layers.get(p.scope) if p.scope else None
    return (row.first, row.end) if row else (scene.frame_start, scene.frame_end + 1)


def timeline_offset(scene):
    # Keep native Blender frame numbers at root, rebase nested rulers only.
    return timeline_bounds(scene)[0] if scene.bae.scope else 0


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
        if self.first >= self.end or not isfinite(self.origin):
            raise ValueError("图层至少需要一帧")
        if not 0.00999999 <= abs(self.stretch) <= 10000:
            raise ValueError("伸缩比例的绝对值应在 0.01% 到 10000% 之间，负数为倒放")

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

    def reverse(self):
        # The last displayed frame is end-1, while the audio interval ends at end.
        return Span(self.first, self.end, self.first + self.end - 1 - self.origin, -self.stretch)

    def retime(self, percent, hold="in", current=None):
        """Expand the underlying forward interval, then reflect the visible samples.

        Reversing twice is exactly involutive even after trimming. Anchor the
        audio boundary separately to avoid losing one frame of sound at the cut.
        """
        if percent == self.stretch:
            return self
        if not isfinite(percent):
            raise ValueError("伸缩比例必须是有效数字")
        start = self if self.stretch > 0 else self.reverse()
        k = abs(percent / self.stretch)
        size = max(1, nearest((self.end - self.first) * k))
        origin = self.first + (start.origin - self.first) * k
        new = Span(self.first, self.first + size, origin, abs(percent))
        if percent < 0:
            new = new.reverse()
        if hold == "out":
            return new.shift(self.end - new.end)
        if hold == "current":
            if current is None:
                raise ValueError("需要当前帧")
            delta = current - (new.origin + (current - self.origin) * percent / self.stretch)
            shift = nearest(delta)
            return Span(new.first + shift, new.end + shift, new.origin + delta, percent)
        return new

    def stretch_edge(self, side, frame):
        duration = self.end - frame if side == "in" else frame + 1 - self.first
        if duration < 1:
            raise ValueError("入点不能晚于出点")
        return self.retime(
            self.stretch * duration / (self.end - self.first), "out" if side == "in" else "in"
        )

    def bounds(self, duration):
        if duration <= 0:
            return None
        if self.stretch < 0:
            return floor(self.origin + duration * self.stretch / 100 + 1e-5) + 1, floor(
                self.origin + 1e-5
            ) + 1
        return (ceil(self.origin - 1e-5), ceil(self.origin + duration * self.stretch / 100 - 1e-5))


def ticks(px_frame, fps):
    """Minor time labels are spaced at least 72 screen pixels apart."""
    fps = max(1, round(fps))
    steps = sorted(
        {1, 2, 5, 10, 15, *[s * fps for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600)]}
    )
    return next((n for n in steps if n * px_frame >= 72), steps[-1])
