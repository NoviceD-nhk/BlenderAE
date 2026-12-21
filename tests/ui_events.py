from os import environ
from pathlib import Path

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)
import bpy

from blender_ae import animation, canvas, materials, model, paint, workspace

C = bpy.context
ROOT = Path(__file__).resolve().parents[1]


def panel(role):
    area = next(
        a
        for a in C.screen.areas
        if (a.type == "VIEW_3D" if role == "PREVIEW" else workspace.role(a) == role)
    )
    return workspace.region(area), canvas.views[area.as_pointer()]


def hit(cmd, role="TIME"):
    reg, c = panel(role)
    rec = next(((l, t, r, b) for l, t, r, b, item in c.hits if item == cmd), None)
    if not rec:
        raise AssertionError((cmd, role, [x[-1] for x in c.hits if x[-1][0] == cmd[0]][:12]))
    l, t, r, b = rec
    return int(reg.x + (l + r) * 0.5 * c.scale), int(reg.y + reg.height - (t + b) * 0.5 * c.scale)


def wait_hit(cmd, role="TIME"):
    # Creating a large native modifier can delay Blender's next redraw until
    # after the mouse-release timer has fired.
    for _ in range(36):
        # Undo replaces the screen data and clears stale hits. Allow the
        # first redraw to repopulate this area's canvas before accessing it.
        area = next(
            (
                a
                for a in C.screen.areas
                if (a.type == "VIEW_3D" if role == "PREVIEW" else workspace.role(a) == role)
            ),
            None,
        )
        view = canvas.views.get(area.as_pointer()) if area else None
        if view and any(record[-1] == cmd for record in view.hits):
            return hit(cmd, role)
        if paint.errors:
            break
        workspace.redraw()
        yield 0.08
    return hit(cmd, role)


def event(key, xy, value="PRESS", **mods):
    C.window.event_simulate(type=key, value=value, x=xy[0], y=xy[1], **mods)


def press(key, xy, **mods):
    event(key, xy, **mods)
    yield 0.065
    event(key, xy, "RELEASE", **mods)
    yield 0.1


def type_text(xy, text):
    for ch in text:
        key = ch.upper() if ch.isascii() and ch.isalpha() else "SPACE" if ch == " " else "A"
        event(key, xy, unicode=ch)
        yield 0.04
        event(key, xy, "RELEASE")
        yield 0.06


def gesture(xy, end=None, escape=False):
    event("MOUSEMOVE", xy, "NOTHING")
    yield 0.09
    event("LEFTMOUSE", xy)
    yield 0.09
    if end:
        event("MOUSEMOVE", end, "NOTHING")
        yield 0.12
    if escape:
        yield from press("ESC", end or xy)
    event("LEFTMOUSE", end or xy, "RELEASE")
    yield 0.22


def exercise(uid):
    def row():
        return C.scene.bae.layers[uid]

    def position():
        return animation.channels(row())["P"]

    assert not paint.errors, paint.errors
    print("UI input start", flush=True)
    yield from gesture(hit(("clock", uid, "R")))
    assert animation.channels(row())["R"].times() == [30], animation.channels(row())["R"].times()
    print("OK stopwatch", flush=True)
    xy = hit(("value", uid, "P", 0))
    start = position().values()[0]
    end = (xy[0] + 65, xy[1])
    yield from gesture(xy, end)
    print("VALUE", start, position().values(), position().times(), flush=True)
    assert abs(position().values()[0] - start) > 0.2
    assert 30 in position().times()
    previous = position().values()[0]
    yield from gesture(xy, end, True)
    assert abs(position().values()[0] - previous) < 0.0001
    print("OK value drag and cancel", flush=True)
    yield 0.36
    xy = hit(("value", uid, "P", 0))
    yield from gesture(xy)
    assert canvas.typing
    for key in ["MINUS", "ONE", "PERIOD", "TWO", "FIVE", "RET"]:
        yield from press(key, xy)
    assert abs(position().values()[0] + 1.25) < 0.001, position().values()
    print("OK numeric entry", flush=True)
    xy = hit(("key", uid, "P", 90.0))
    _, c = panel("TIME")
    fpx = c.track.px * c.scale
    yield from gesture(xy, (int(xy[0] + round(fpx * 15)), xy[1]))
    assert 105 in position().times(), position().times()
    print("OK move key", flush=True)
    yield from press("T", xy)
    assert row().expanded == "T", row().expanded
    yield from press("P", xy)
    assert row().expanded == "P"
    print("OK shortcut", flush=True)
    dest = hit(("bar", uid))
    start = hit(("effect", "NOISE"), "RIGHT")
    yield from gesture(start, dest)
    assert len(materials.effects(row().obj)) == 1, materials.effects(row().obj)
    print("OK effect drag", flush=True)
    bpy.ops.screen.screenshot(filepath=str(WORK / "edited.png"))
    yield 0.25
    yield from press("D", dest, ctrl=True)
    assert len(C.scene.bae.layers) == 5, len(C.scene.bae.layers)
    yield from press("Z", dest, ctrl=True)
    yield 0.28
    assert len(C.scene.bae.layers) == 4, len(C.scene.bae.layers)
    print("OK duplicate and undo", flush=True)
    assert not paint.errors, paint.errors

    fx = materials.effects(row().obj)[0]
    nodes_pos = yield from wait_hit(("nodes", fx["bae_fx"]), "LEFT")
    yield from gesture(nodes_pos)
    yield 0.4
    area = workspace.node_area(C)
    assert area and area.spaces.active.edit_tree == fx.node_tree, (
        area,
        area.spaces.active.edit_tree if area else None,
    )
    print("OK open node group", flush=True)
    from blender_ae import nodes

    items = nodes.library(area.spaces.active)
    print("NODE COUNT", len(items), flush=True)
    assert len(items) > 35
    assert "ShaderNodeGamma" in items
    bpy.ops.screen.screenshot(filepath=str(WORK / "nodes.png"))
    nodes.add(C, "ShaderNodeGamma")
    assert materials.edited(fx)
    added = [ch for tag, ch in materials.fx_controls(fx) if ch.added]
    assert len(added) == 1 and all(c.holder.node.bl_idname == "ShaderNodeGamma" for c in added), [
        ch.label for ch in added
    ]
    yield 0.2
    yield from gesture(hit(("leave_nodes",)))
    assert not workspace.node_area(C)
    assert not paint.errors, paint.errors
    print("OK edit and return", flush=True)

    from blender_ae import deform, engine, point_tools

    s = C.scene
    panel_row = engine.create(s, "SOLID", "图钉测试", size=(5, 4))
    panel_row.obj.location.z = 2
    s.frame_set(0)
    model.sync_view(s)
    workspace.redraw()
    yield 0.3
    yield from gesture(hit(("viewer", "PIN"), "TOOLS"))
    assert C.scene.bae.tool == "PIN", C.scene.bae.tool
    area = next(a for a in C.screen.areas if a.type == "VIEW_3D")
    reg = workspace.region(area)

    def view_pt(x, y):
        with C.temp_override(area=area, region=reg):
            xy = point_tools.project(C, panel_row.obj, (x, y))
            return (int(reg.x + xy.x), int(reg.y + xy.y))

    a, b = view_pt(-1, 0), view_pt(1, 0)
    yield from gesture(a)
    yield from gesture(b)
    assert len(list(deform.pin_channels(panel_row.obj))) == 2, list(deform.pin_channels(panel_row.obj))
    C.scene.frame_set(20)
    yield 0.12
    yield from gesture(a, view_pt(-1, 1))
    ch = list(deform.pin_channels(panel_row.obj))[0][1]
    assert ch.times() == [0, 20], ch.times()
    assert abs(ch.values()[1] - 1) < 0.02, ch.values()
    print("OK click and drag pins", flush=True)

    def pins():
        return dict(deform.pin_channels(panel_row.obj))

    first, second = pins()
    q = view_pt(0, -1)
    yield from gesture(q)
    third = list(pins())[-1]
    assert len(pins()) == 3 and point_tools.pin_selection(panel_row) == {third}
    yield from press("LEFTMOUSE", b, shift=True)
    assert point_tools.pin_selection(panel_row) == {second, third}
    s.frame_set(30)
    yield 0.2
    yield from gesture(b, view_pt(1, 0.5), True)
    assert pins()[second].times() == [0] and pins()[third].times() == [20]
    assert abs(pins()[third].values()[1] + 1) < 0.03
    yield from gesture(b, view_pt(1, 0.5))
    assert pins()[second].times() == [0, 30] and pins()[third].times() == [20, 30]
    assert abs(pins()[third].values()[1] + 0.5) < 0.03 and abs(pins()[second].values()[1] - 0.5) < 0.03
    canvas.key_selection.clear()
    canvas.key_selection.add((panel_row.name, second, 30))
    yield from press("DEL", b)
    assert len(pins()) == 3 and pins()[second].times() == [0]
    yield from press("DEL", b)
    assert (
        set(pins()) == {first, third}
        and pins()[first].times() == [0, 20]
        and pins()[third].times() == [20, 30]
    )
    yield from press("DEL", b)
    assert len(pins()) == 2 and panel_row.obj and s.bae.tool == "PIN"
    yield from gesture(view_pt(0, -0.5))
    assert point_tools.pin_selection(panel_row) == {third}
    yield from press("BACK_SPACE", b)
    assert list(pins()) == [first]
    s.frame_set(20)
    print("OK group, cancel and delete pins", flush=True)
    yield from gesture(b)
    yield from press("ESC", a)
    assert s.bae.tool == ""
    yield from gesture(hit(("viewer", "PEN"), "TOOLS"))
    with C.temp_override(area=area, region=reg):
        surface = point_tools.mask_surface(C, panel_row.obj)
        displaced = surface.convert((-1, 0))
        assert displaced.y > 0.9, displaced
        reverse = surface.convert(displaced, reverse=True)
        assert abs(reverse.x + 1) < 0.01 and abs(reverse.y) < 0.01, reverse
    yield from gesture(view_pt(-1, -1), view_pt(-0.4, -1.4))
    assert abs(point_tools.state["tangents"][0][0] - 0.6) < 0.02
    for pos in ((1, -1), (1, 1), (-1, 1)):
        yield from gesture(view_pt(*pos))
    yield from press("RET", a)
    assert deform.mask_node(panel_row.obj)
    hand = animation.channels(panel_row)["mask:handle:0"]
    assert abs(hand.values()[0] - 0.6) < 0.02
    yield from gesture(view_pt(-0.4, -1.4), view_pt(-0.2, -1.0))
    assert abs(hand.values()[0] - 0.8) < 0.025, hand.values()
    old = hand.values()
    yield from gesture(view_pt(-0.2, -1.0), view_pt(-0.4, -1.1), True)
    assert all(abs(u - v) < 0.001 for u, v in zip(old, hand.values()))
    # Split one tangent on the pinned surface. Cancel must restore the
    # previous node interface, then a committed drag must preserve its twin.
    for cancel in (True, False):
        start = view_pt(-1.8, -1.0)
        target = view_pt(-1.5, -0.42)
        event("MOUSEMOVE", start, "NOTHING")
        yield 0.15
        event("LEFTMOUSE", start, alt=True)
        yield 0.25
        event("MOUSEMOVE", target, "NOTHING", alt=True)
        yield 0.25
        if cancel:
            yield from press("ESC", target)
        event("LEFTMOUSE", target, "RELEASE")
        yield 0.38
        split = animation.resolve(panel_row, "mask:handle:in:0")
        assert bool(split) == (not cancel), (split, cancel)
        original = animation.resolve(panel_row, "mask:handle:0")
        assert abs(original.values()[0] - 0.8) < 0.025
        if split:
            assert all(abs(u - v) < 0.03 for u, v in zip(split.values(), [-0.5, 0.58])), split.values()
    bpy.ops.screen.screenshot(filepath=str(WORK / "pen.png"))
    print("OK draw mask", flush=True)
    yield from press("ESC", a)
    assert not paint.errors, paint.errors
    yield 0.15
    xy = hit(("bar", panel_row.name))
    fpx = panel("TIME")[1].track.px * panel("TIME")[1].scale
    yield from gesture(xy, (xy[0] + round(10 * fpx), xy[1]))
    assert panel_row.first == 10 and panel_row.end == 310, (panel_row.first, panel_row.end)
    assert list(deform.pin_channels(panel_row.obj))[0][1].times() == [10, 30]
    xy = hit(("trim", panel_row.name, "in"))
    yield from gesture(xy, (xy[0] + round(13 * fpx), xy[1]))
    assert panel_row.first == 23 and list(deform.pin_channels(panel_row.obj))[0][1].times() == [10, 30]
    print("OK timeline move and trim", flush=True)
    xy = hit(("scrub",))
    yield from gesture(xy)
    assert 140 < s.frame_current < 160, s.frame_current
    yield from press("SPACE", xy)
    yield 0.35
    assert C.screen.is_animation_playing
    yield from press("SPACE", xy)
    assert not C.screen.is_animation_playing
    print("OK scrub and playback", flush=True)
