# SPDX-License-Identifier: GPL-3.0-or-later
"""Use native view-layer motion blur for renders. Preview only in the GPU viewport."""

from array import array
from math import isfinite

from mathutils import Euler, Matrix, Quaternion, Vector

from . import animation, compositions

TAG = "bae_layer_shutter"
STEPS = 8
SAMPLES = 13
UV = tuple(Vector(p) for p in ((0, 1, 1), (1, 1, 1), (0, 0, 1), (1, 0, 1)))


def supported(row):
    return bool(row and row.obj and row.kind not in {"CAMERA", "LIGHT", "NULL", "FIELD", "SOUND", "ADJUST"})


def enabled(scene, row, path):
    return (
        row.motion_blur and scene.bae.motion_blur_master and supported(row)
        and row.id_data.bae.motion_blur_master and all(r.id_data.bae.motion_blur_master for r in path)
    )


def configure(scene, parts=()):
    """Keep the original global setting and any user-defined EEVEE sampling."""
    render = scene.render
    blurred = [p for p in parts if p.blur]
    master = scene.bae.motion_blur_master
    if TAG not in scene and not blurred and (master or not render.use_motion_blur):
        return
    if TAG not in scene:
        scene[TAG] = {"global": render.use_motion_blur}
    state = scene[TAG]
    wanted = master and (bool(blurred) or state["global"])
    if render.use_motion_blur != wanted:
        render.use_motion_blur = wanted
    # EEVEE's single-step post process skips Blended surfaces such as the
    # transparent cards in the stack. Use native temporal sampling for them.
    temporal = render.engine == "BLENDER_EEVEE" and any(
        obj.active_material and obj.active_material.surface_render_method == "BLENDED"
        for part in blurred for obj in part.objects
    )
    if temporal and scene.eevee.motion_blur_steps == 1:
        state["steps"] = 1
        scene.eevee.motion_blur_steps = STEPS
    elif not temporal and "steps" in state:
        if scene.eevee.motion_blur_steps == STEPS:
            scene.eevee.motion_blur_steps = state["steps"]
        del state["steps"]
    if not blurred and (master or not state["global"]):
        del scene[TAG]


def curves(owner):
    bag = animation.bag(owner)
    return {
        (f.data_path, f.array_index): f for f in bag.fcurves if not f.mute and f.is_valid
    } if bag else {}


def transform(obj):
    """Sample only this action slot. Never seek the scene from a draw callback."""
    fc = curves(obj)
    parent = transform(obj.parent) if obj.parent else None
    basis = obj.matrix_basis.copy()
    inverse = obj.matrix_parent_inverse.copy()
    mode = obj.rotation_mode
    rotation = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}.get(
        mode, "rotation_euler"
    )
    paths = ("location", rotation, "scale")
    channels = [
        (i, axis, curve) for i, path in enumerate(paths)
        for (key, axis), curve in fc.items() if key == path
    ]
    values = [list(getattr(obj, path)) for path in paths]

    def read(t):
        local = basis
        if channels:
            for index, axis, curve in channels:
                values[index][axis] = curve.evaluate(t)
            loc, rot, scale = values
            if mode == "QUATERNION":
                q = obj.delta_rotation_quaternion @ Quaternion(rot).normalized()
            elif mode == "AXIS_ANGLE":
                q = Quaternion(rot[1:], rot[0])
            else:
                q = obj.delta_rotation_euler.to_quaternion() @ Euler(rot, mode).to_quaternion()
            local = Matrix.LocRotScale(
                Vector(loc) + obj.delta_location, q, Vector(scale) * obj.delta_scale
            )
        return parent(t) @ inverse @ local if parent else local

    return read


def projector(scene):
    """Map camera space to normalized image coordinates, including lens shift."""
    camera = scene.camera
    view = transform(camera)
    data = camera.data
    frame = data.view_frame(scene=scene)
    left, right = min(p.x for p in frame), max(p.x for p in frame)
    bottom, top = min(p.y for p in frame), max(p.y for p in frame)
    w, h = right - left, top - bottom
    ortho = data.type == "ORTHO"
    zoom = curves(data).get(("ortho_scale" if ortho else "lens", 0))
    z = 1 if ortho else abs(frame[0].z)

    def at(t):
        factor = z
        if zoom:
            val = max(1e-6, zoom.evaluate(t))
            factor *= data.ortho_scale / val if ortho else val / data.lens
        proj = Matrix.Identity(4)
        proj[0][0], proj[1][1] = factor / w, factor / h
        if ortho:
            proj[0][3], proj[1][3] = -left / w, -bottom / h
        else:
            proj[0][2], proj[1][2] = left / w, bottom / h
            proj[3] = (0, 0, -1, 0)
        return proj @ view(t).normalized().inverted_safe()

    return at


def trajectory(scene, row, path=()):
    """Map the current layer plane to each shutter sample, in camera UVs."""
    camera = scene.camera
    shutter = scene.render.motion_blur_shutter
    if not camera or shutter <= 0 or camera.data.type not in {"PERSP", "ORTHO"}:
        return ()
    now = scene.frame_current_final
    from . import layer_space

    camera_scene = scene.get(layer_space.STAGE) if row.is_2d else scene
    project = projector(camera_scene or scene)
    source = transform(layer_space.transform(row))
    parents = [(p, None if row.is_2d else transform(p.obj)) for p in path]

    def plane(t):
        m = project(t)
        for layer, sample in parents:
            if sample:
                m = m @ sample(t)
            t = compositions.sample(layer.id_data, layer, t)
        m = m @ source(t)
        return Matrix(tuple((m[i][0], m[i][1], m[i][3]) for i in (0, 1, 3)))

    try:
        inverse = plane(now).inverted()
    except ValueError:
        return ()
    start = {"START": 0, "CENTER": -0.5, "END": -1}[scene.render.motion_blur_position]
    result = []
    moving = False
    for i in range(SAMPLES):
        delta = shutter * (start + (i + 0.5) / SAMPLES)
        m = plane(now + delta) @ inverse if delta else Matrix.Identity(3)
        # A plane turned edge-on or crossing the camera cannot be reprojected.
        # Avoid sending singular matrices or a folded quad to the shader.
        points = [m @ uv for uv in UV]
        if any(q.z < 1e-5 or not all(isfinite(x) for x in q) for q in points) or abs(m.determinant()) < 1e-8:
            m = Matrix.Identity(3)
        elif not moving:
            moving = any((q / q.z - uv).length > 1e-6 for q, uv in zip(points, UV))
        result.append(m)
    return result if moving else ()


def samples(scene, row, path=()):
    # std140 vec4 rows work on both Metal and OpenGL. A uniform block keeps
    # the sample count independent of the backend's push-constant limit.
    data = array("f")
    for matrix in trajectory(scene, row, path):
        for row in matrix.inverted_safe():
            data.extend(row)
            data.append(0)
    return data.tobytes()


def preview(screen, scene, part, *held):
    import gpu

    from . import live_mix

    data = screen.cards.shutters.get(part.row.name)
    if data is None:
        data = samples(scene, part.row, part.path)
    if not data:
        return None
    block = gpu.types.GPUUniformBuf(data)
    handle, batch = live_mix.shader(
        "MOTION_BLUR",
        """
        void main(){
            vec3 uv = vec3(uvBAE, 1.0);
            vec4 total = vec4(0.0);
            for(int i = 0; i < SAMPLE_COUNT; ++i){
                int j = 3 * i;
                vec2 point = vec2(dot(trajectoryBAE.rows[j].xyz, uv),
                                  dot(trajectoryBAE.rows[j+1].xyz, uv)) /
                             dot(trajectoryBAE.rows[j+2].xyz, uv);
                if (all(greaterThanEqual(point, vec2(0.0))) && all(lessThanEqual(point, vec2(1.0)))){
                    total += texture(pixelsBAE, point);
                }
            }
            imageBAE = total / float(SAMPLE_COUNT);
        }
        """.replace("SAMPLE_COUNT", str(SAMPLES)),
        textures=(("FLOAT_2D", "pixelsBAE"),),
        uniform_block=("BAEShutter", "trajectoryBAE", f"vec4 rows[{SAMPLES * 3}];"),
    )
    handle.bind()
    handle.uniform_block("trajectoryBAE", block)
    handle.uniform_sampler("pixelsBAE", screen.target.texture_color)
    return screen.execute(handle, batch, screen.index, *held)
