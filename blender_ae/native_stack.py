# SPDX-License-Identifier: GPL-3.0-or-later
"""Feed camera-space overlays from the native viewport's Combined image.

Only an unmodified flat image or a rectangular adjustment can be represented
by the affine UV nodes below. The saved render graph is never rewired.
"""
import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

from . import adjustment, animation, deform, layer_space, layer_stack, live_cards, workspace

_active = None


def in_use(scene):
    return _active is not None and _active[0] == scene


def plain_quad(part):
    row = part.row
    obj = row.obj
    if (not obj or obj.type != "MESH" or len(part.rows) != 1 or part.path or part.blur
            or part.atop or part.matte or part.clips or part.only or row.is_matte or row.matte_id
            or obj.parent or obj.data.shape_keys or len(obj.data.vertices) != 4
            or len(obj.data.polygons) != 1 or deform.mask_node(obj)):
        return False
    if obj.constraints and not (part.canvas and len(obj.constraints) == 1
                                and layer_space.constraint(obj, layer_space.transform(row))):
        return False
    if any(m.type != "NODES" or not m.node_group or not m.node_group.get("bae_anchor")
           for m in obj.modifiers):
        return False
    anchor, key = animation.anchor_info(obj)
    if anchor and any(getattr(anchor.properties.inputs, key).value):
        return False
    anim = obj.animation_data
    if anim and (anim.action or anim.nla_tracks or any(
            fc.data_path not in {"hide_render", "hide_viewport"} for fc in anim.drivers)):
        return False
    if part.mode == "ADJUST":
        tree = obj.active_material.node_tree if obj.active_material else None
        coverage = tree.nodes.get("BA.Coverage") if tree else None
        return bool(part.index and not part.canvas and part.effect
                    and not part.effect.get("bae_adjust_paths") and coverage
                    and coverage.outputs[0].default_value == 1 and not tree.animation_data)
    if not (part.canvas and row.kind in {"IMAGE", "PSD"} and part.mode in {"NORMAL", "SCREEN"}
            and live_cards.supported(row) and obj.color[3] == 1):
        return False
    uv = obj.data.uv_layers.active
    corners = ((0, 0), (1, 0), (1, 1), (0, 1))
    return uv and all(tuple(uv.data[l.index].uv) == corners[l.vertex_index] for l in obj.data.loops)


def axes(scene, graph, part):
    """Map camera-frame coordinates back to the actual plane, including camera shift."""
    obj = part.row.obj.evaluated_get(graph) if part.canvas else part.row.obj
    camera = scene["bae_2d_canvas"].camera if part.canvas else scene.camera.evaluated_get(graph)
    view = camera.matrix_world.normalized().inverted() @ obj.matrix_world
    render = scene.render
    proj = camera.calc_matrix_camera(graph, x=render.resolution_x, y=render.resolution_y,
                                     scale_x=render.pixel_aspect_x, scale_y=render.pixel_aspect_y)
    points = []
    for vertex in obj.data.vertices:
        local = view @ vertex.co
        if not camera.data.clip_start <= -local.z <= camera.data.clip_end:
            # An entirely clipped, parallel plane has zero coverage.
            if view[2][0] or view[2][1]:
                raise ValueError("Clipped non-parallel plane")
            return ((0, 0, -1), (0, 0, -1))
        co = proj @ local.to_4d()
        points.append(Vector((co.x/co.w*.5+.5, co.y/co.w*.5+.5, 1)))
    if (points[0]+points[2]-points[1]-points[3]).length > 1e-4:
        raise ValueError("Perspective distortion requires the original render pass")
    inverse = Matrix([points[i] for i in (0, 1, 3)]).transposed().inverted()
    return tuple(inverse[1]), tuple(inverse[2])


def populate(tree, src, out, parts):
    new, link = tree.nodes.new, tree.links.new
    g = deform.Graph(tree)
    back = src.outputs[0]
    coord = new("CompositorNodeImageCoordinates")
    link(back, coord.inputs[0])
    uv = g.vec("ADD", coord.outputs["Normalized"], (0, 0, 1))
    for part in parts:
        xy = []
        for i in range(2):
            value = g.vec("DOT_PRODUCT", uv, (0, 0, 0))
            value.node.name = f"axis{part.index}_{i}"
            xy.append(value)
        if part.mode == "ADJUST":
            group = new("CompositorNodeGroup")
            group.node_tree = part.effect
            link(back, group.inputs[0])
            mix = new("ShaderNodeMix")
            mix.data_type = "RGBA"
            inside = [g.op("LESS_THAN", g.op("ABSOLUTE", g.op("SUBTRACT", u, .5)), .5) for u in xy]
            link(g.op("MULTIPLY", *inside), mix.inputs[0])
            link(back, mix.inputs[6])
            link(group.outputs[0], mix.inputs[7])
            back = mix.outputs[2]
        else:
            pic = new("CompositorNodeImage")
            pic.image = part.row.obj.active_material.node_tree.nodes["BA.Image"].image
            xyz = new("ShaderNodeCombineXYZ")
            for i in range(2):
                link(xy[i], xyz.inputs[i])
            xyz.inputs[2].default_value = 1
            lookup = new("CompositorNodeMapUV")
            link(pic.outputs[0], lookup.inputs[0])
            link(xyz.outputs[0], lookup.inputs[1])
            if part.mode == "SCREEN":
                # Premultiplied source-over Screen reduces to a+b-a*b for
                # all four channels, including the union alpha.
                rgba = new("CompositorNodeCombineColor")
                for i, (a, b) in enumerate(zip(layer_stack.rgba(tree, back),
                                               layer_stack.rgba(tree, lookup.outputs[0]))):
                    link(g.op("ADD", a, g.op("MULTIPLY", b, g.op("SUBTRACT", 1, a))), rgba.inputs[i])
                back = rgba.outputs[0]
            else:
                back = new_alpha_over(tree, back, lookup.outputs[0])
    link(back, out.inputs[0])


def new_alpha_over(tree, back, front):
    node = tree.nodes.new("CompositorNodeAlphaOver")
    tree.links.new(back, node.inputs["Background"])
    tree.links.new(front, node.inputs["Foreground"])
    return node.outputs[0]


def signature(parts):
    return tuple((part.index, part.row.name, part.mode) for part in parts)


def update(scene, graph, parts):
    if not in_use(scene) or _active[1] != graph.view_layer:
        return False
    tree, keys = _active[2:4]
    if signature(parts) != keys:
        return False
    for part in parts:
        values = axes(scene, graph, part) if layer_stack.active(scene, part) else ((0, 0, -1),)*2
        for i, value in enumerate(values):
            socket = tree.nodes[f"axis{part.index}_{i}"].inputs[1]
            if tuple(socket.default_value) != value:
                socket.default_value = value
    return True


def split(parts):
    return next((i for i,p in enumerate(parts) if p.canvas or p.mode == "ADJUST"), len(parts))


def begin(ctx):
    global _active
    scene = ctx.scene
    if (_active or not scene or not workspace.here(ctx) or not scene.get("bae_2d_canvas")
            or not layer_stack.current(scene) or not scene.camera or bpy.app.is_job_running("RENDER")
            or any(e.enable_for_preview for e in scene.compositor_effects)
            or len(ctx.window_manager.windows) != 1):
        return
    cameras = [a.spaces.active for a in ctx.screen.areas if a.type == "VIEW_3D"]
    if (len(cameras) != 1 or cameras[0].shading.type != "RENDERED" or cameras[0].local_view
            or cameras[0].shading.use_compositor == "DISABLED"
            or cameras[0].region_3d.view_perspective != "CAMERA"):
        return
    parts = layer_stack.layout(scene, preview=True)
    index = split(parts)
    tail = parts[index:]
    from .live_mix import native_cards

    graph = ctx.evaluated_depsgraph_get()
    if (not tail or not all(map(plain_quad, tail)) or not native_cards(scene, graph, parts[:index])
            or any(p.canvas and p.row.obj.hide_get(view_layer=ctx.view_layer) for p in tail)):
        return
    tree, src, out = adjustment.make(".BlenderAE Viewport")
    hidden = []
    effects = scene.compositor_effects
    _active = scene, ctx.view_layer, tree, signature(tail), hidden, effects.active
    try:
        tree.allow_usage_in_scene_compositor_effect = True
        populate(tree, src, out, tail)
        update(scene, graph, tail)
        fx = effects.new(tree.name)
        fx.node_group = tree
        fx.enable_for_render = False
        fx.enable_for_preview = True
        for p in tail:
            if p.canvas:
                obj = p.row.obj
                hidden.append((obj, obj.select_get(view_layer=ctx.view_layer)))
                obj.hide_set(True, view_layer=ctx.view_layer)
    except (RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        end()


@persistent
def end(*_):
    global _active
    if not _active:
        return
    scene, layer, tree, _, hidden, previous = _active
    _active = None
    for obj, selected in hidden:
        if obj and obj.name in layer.objects:
            obj.hide_set(False, view_layer=layer)
            if selected:
                obj.select_set(True, view_layer=layer)
    effects = scene.compositor_effects
    fx = next((e for e in effects if e.node_group == tree), None)
    if fx:
        effects.remove(fx)
    if previous:
        effects.active = previous
    if not tree.users:
        bpy.data.node_groups.remove(tree)
