# SPDX-License-Identifier: GPL-3.0-or-later
"""A hidden, linear time input that travels with the layer's own action."""

from . import references
from .deform import new_socket
from .timing import rate

NAME = "图层时间（秒）"


def seconds(g):
    if not g.start.outputs.get(NAME):
        new_socket(g.t, NAME).hide_value = True
        g.t["bae_clock"] = True
    return g.start.outputs[NAME]


def initialize(obj, fx):
    from . import animation

    scene = references.scene_of(obj)
    if not scene:
        return
    row = scene.bae.layers[obj.get("bae_id")]
    socket = fx.inputs[NAME]
    channel = animation.Channel(socket, "default_value", NAME)
    for frame, seconds in [(row.origin, 0.0), (row.origin + rate(scene) * row.stretch / 100, 1.0)]:
        socket.default_value = seconds
        channel.insert(frame)
    fc = channel.fcurves()[0]
    fc.extrapolation = "LINEAR"
    fc.update()
    socket.default_value = fc.evaluate(scene.frame_current_final)
