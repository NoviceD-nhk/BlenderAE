# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure the actual composited input, including any earlier adjustment effects."""

import math

from . import filters, keylight, materials


class Composite(keylight.Composite):
    average = filters.Filter.average

    def __init__(self, t, kind, start, end, obj):
        super().__init__(t, kind, start, end)
        self.extent = tuple(obj.get("bae_size", (10, 5.625))) if obj else (10, 5.625)
        self.pixel_scale = self.combine(*self.size, 0)
        self.step = self.combine(*self.texel, 0)
        self.taps = {}

    def initial_point(self, name, i):
        # Distribute the boxes over the whole input even with few samples.
        pos = (
            (0.25, 0.5),
            (0.75, 0.5),
            (0.5, 0.22),
            (0.5, 0.78),
            (0.14, 0.24),
            (0.86, 0.76),
            (0.14, 0.76),
            (0.86, 0.24),
            (0.38, 0.55),
            (0.62, 0.45),
        )
        u, v = pos[i]
        self.t.interface.items_tree[name].default_value = (
            (u - 0.5) * self.extent[0],
            (v - 0.5) * self.extent[1],
            0,
        )
        return self.combine(u, v, 0)

    def offset(self, dx, dy):
        return self.vec("MULTIPLY_ADD", self.combine(dx, dy, 0), self.step, self.uv)

    def neighbor(self, dx, dy):
        key = (dx, dy)
        if key not in self.taps:
            self.taps[key] = self.sample(self.offset(dx, dy), repeat=True)
        return self.taps[key]

    def mean(self, image, channel="Red"):
        node = materials.node(self.t, "CompositorNodeLevels", 0)
        node.inputs["Channel"].default_value = channel
        self.wire(image, node.inputs[0])
        return node.outputs["Mean"]

    def measure(self, area, manual):
        # A diagonal difference cancels linear gradients. Ignore transparent
        # edges, damp strong scene detail for automatic samples, then bound
        # outliers by an initial estimate and measure once more.
        east, a = self.neighbor(1, 0)
        north, b = self.neighbor(0, 1)
        corner, c = self.neighbor(1, 1)
        alpha = self.minimum(self.minimum(a, b), self.minimum(c, self.opacity))
        valid = self.mul(area, self.op("GREATER_THAN", alpha, 0.94))
        d1 = self.vec("SUBTRACT", east, self.color)
        d2 = self.vec("SUBTRACT", corner, north)
        detail = self.scale(self.vec("ABSOLUTE", self.vec("SUBTRACT", d1, d2)), 0.5)
        drift = self.vec("DISTANCE", self.color, corner)
        soft = self.div(1, self.add(1, self.mul(6, self.mul(drift, drift))))
        weight = self.mul(valid, self.choose(manual, soft, 1))
        total = self.mean(self.make("CombineColor", weight, 0, 0).outputs[0])
        inv = self.div(math.sqrt(math.pi / 2), self.maximum(total, 1e-10))

        def estimate(v):
            raw = self.make("CombineColor", *self.parts(self.scale(v, weight))).outputs[0]
            channels = [self.mul(self.mean(raw, key), inv) for key in ("Red", "Green", "Blue")]
            return self.combine(*channels)

        start = estimate(detail)
        sigma = estimate(self.vec("MINIMUM", detail, self.scale(start, 2.8)))
        return self.vec("MINIMUM", (2, 2, 2), sigma)
