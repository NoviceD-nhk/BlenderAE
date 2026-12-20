# SPDX-License-Identifier: GPL-3.0-or-later
"""Animation dock operators. The same actions are used by the grid and favorites."""

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    StringProperty,
)

from . import canvas, dialogs, keys, model, trim
from . import motion_art as art
from . import motion_curves as curves
from . import motion_layers as layers
from . import motion_links as links
from . import motion_paths as paths

# Ordered by purpose. The English name is a secondary cue for people learning the panel.
TOOLS = {
    "excite": ("弹性", "Excite", "给选中的关键帧增加衰减摆动"),
    "jump": ("回弹", "Jump", "落点向来时的方向回弹"),
    "blend": ("平滑", "Blend", "平滑相邻关键帧的过渡"),
    "clone": ("克隆帧", "Clone", "复制到播放头，按 Alt 反向复制"),
    "dynamics": ("摇摆", "Dynamics", "按轴设置随机幅度、频率和种子"),
    "spin": ("旋转", "Spin", "按固定角速度持续旋转"),
    "animo": ("进度", "Animo", "把原始动画交给一个进度滑块"),
    "grab": ("同属性", "Grab", "选取其他图层上的同名属性"),
    "orbit": ("环绕", "Orbit", "围绕末选层或指定半径旋转"),
    "stare": ("朝向", "Stare", "朝向末选图层，按 Alt 反向"),
    "falloff": ("影响场", "Falloff", "移动范围控制器，改变场内属性"),
    "delay": ("延迟", "Delay", "跟随首选层的关键帧，可改延迟和幅度"),
    "null": ("空对象", "Null", "在选择中心创建空对象并设为父级"),
    "parent": ("父子级", "Parent", "按选择顺序连接，按 Alt 反向"),
    "pinplus": ("钉转空", "Pin+", "每个图钉创建一个可动画的空对象"),
    "cloth": ("布料", "Cloth", "沿至少两枚图钉添加布料摆动"),
    "burst": ("放射线", "Burst", "创建可调数量、半径及时间的放射线"),
    "vector": ("连线", "Vector", "用动态线条连接选中图层的锚点"),
    "trace": ("轨迹", "Trace", "采样位移动画，生成带长度的轨迹"),
    "trim": ("修剪", "Trim", "为形状路径添加描边入场动画"),
    "warp": ("液态", "Warp", "在图层上添加持续演化的湍流置换"),
    "vignette": ("暗角", "Vignette", "创建可调中心、半径与羽化的暗角层"),
    "texture": ("纹理", "Texture", "先选底图再选纹理，也可从文件添加"),
    "echo": ("残影", "Echo", "复制图层并逐个延迟，逐次降低透明度"),
    "fliph": ("水平翻转", "Flip H", "对选中图层水平镜像"),
    "flipv": ("垂直翻转", "Flip V", "对选中图层垂直镜像"),
    "reverse": ("反转顺序", "Reverse", "反转选中的图层，其他层位置不变"),
    "rename": ("重命名", "Rename", "批量改名，添加前后缀和编号"),
    "textbreak": ("拆文字", "Text Break", "按字符、单词或行拆为可编辑文字层"),
    "break": ("拆形状", "Break", "分离多路径形状，原图层会保留"),
    "sort": ("整理", "Sort", "把项目素材按类型归入文件夹"),
    "trash": ("清除", "Trash", "移除本工具的驱动，保留原始关键帧"),
}

DIALOGS = {
    "excite",
    "jump",
    "blend",
    "dynamics",
    "spin",
    "animo",
    "orbit",
    "falloff",
    "delay",
    "burst",
    "vector",
    "trace",
    "warp",
    "texture",
    "echo",
    "rename",
    "textbreak",
    "stagger",
}
EXTRA = {"stagger": ("错开图层", "Stagger", "按选择顺序调整入点和出点")}
ORDER = tuple(TOOLS)


def options(*labels):
    return [(tag, name, "") for tag, name in labels]


def action(ctx, t, alt=False, op=None):
    s = ctx.scene
    if t == "clone":
        keys.paste(s, alt, source=keys.snapshot(s)[0])
    elif t == "grab":
        layers.grab(s)
        return
    elif t == "trash":
        curves.trash(s)
    elif t == "fliph":
        layers.flip(s, 0)
    elif t == "flipv":
        layers.flip(s, 1)
    elif t == "reverse":
        layers.reverse(s)
    elif t == "parent":
        layers.parent(s, alt)
    elif t == "null":
        from . import viewer

        selection = model.picked(s)
        row = layers.null(s, selection=selection)
        viewer.prepare_null(ctx, row, place=not selection)
    elif t == "sort":
        layers.sort_project(s, alt)
    elif t == "stare":
        links.stare(s, reverse=alt)
    elif t == "pinplus":
        links.pinplus(s)
    elif t == "cloth":
        from . import puppet_ui

        puppet_ui.start(ctx, "CLOTH")
        s.bae.motion_page = "BIND"
        return
    elif t == "trim":
        items = layers.rows(s)
        if not all(r.kind in {"SHAPE", "SOLID"} and r.obj and "bae_size" in r.obj for r in items):
            raise ValueError("请选择平面形状或纯色层")
        for r in items:
            trim.apply(s, r, "P04.15" if alt else "P04.14")
            r.expanded = "E"
        s.bae.tab = "FX"
    elif t == "vignette":
        art.vignette(s)
    elif t == "break":
        art.split_shape(s)
    elif op is not None:
        op.apply(s)
    else:
        raise ValueError("工具需要参数")
    dialogs.finish(ctx)


def start(ctx, t, alt=False, ctrl=False):
    p = ctx.scene.bae
    if ctrl and t in TOOLS:
        fav = p.motion_fast.split() if p.motion_fast else []
        if t in fav:
            fav.remove(t)
        else:
            fav.append(t)
            fav = fav[-6:]
        p.motion_fast = " ".join(fav)
        canvas.status["text"] = "已添加到常用工具" if t in fav else "已从常用工具移除"
        return True
    if t in DIALOGS:
        bpy.ops.bae.motion_tool("INVOKE_DEFAULT", tool=t, reverse=alt)
        return False
    action(ctx, t, alt)
    return t != "grab"


class BAE_OT_motion_tool(bpy.types.Operator):
    bl_idname = "bae.motion_tool"
    bl_label = "动画工具"
    bl_options = {"UNDO", "INTERNAL"}
    tool: StringProperty(options={"SKIP_SAVE"})
    reverse: BoolProperty(name="反向选择顺序")
    end: BoolProperty(name="按出点对齐")
    loop: BoolProperty(name="循环播放")
    hold: BoolProperty(name="保持到下一次变化")
    separate: BoolProperty(name="分别设置各轴")
    invert: BoolProperty(name="反向影响")
    speed: FloatProperty(name="角速度（度/秒）", default=90, min=-36000, max=36000)
    freq: FloatProperty(name="频率（次/秒）", default=3, min=0.01, max=120)
    amount: FloatProperty(name="幅度", default=20, soft_min=-100, soft_max=200)
    seconds: FloatProperty(name="时长（秒）", default=1, min=0.01, max=3600)
    radius: FloatProperty(name="半径（米）", default=1.0, min=0.001, max=10000)
    line: FloatProperty(name="线宽（米）", default=0.025, min=0.0001, max=100, precision=3)
    opacity: FloatProperty(name="不透明度 (%)", default=65, min=0, max=100)
    weight: FloatVectorProperty(name="轴向倍率", size=3, subtype="XYZ", default=(1, 1, 0))
    color: FloatVectorProperty(
        name="颜色", subtype="COLOR", size=3, default=(0.96, 0.98, 1.0), min=0, max=1
    )
    count: IntProperty(name="数量", default=4, min=1, max=256)
    seed: IntProperty(name="随机种子", default=1)
    frames: IntProperty(name="间隔（帧）", default=3, min=-10000, max=10000)
    interval: IntProperty(name="采样步长（帧）", default=1, min=1, max=100)
    ttl: FloatProperty(name="保留秒数（0 为全部）", default=0.75, min=0, max=36000)
    label: StringProperty(name="名称", default="")
    prefix: StringProperty(name="前缀")
    suffix: StringProperty(name="后缀")
    separator: StringProperty(name="分隔符", default=" ")
    padding: IntProperty(name="编号位数", default=2, min=1, max=8)
    begin: IntProperty(name="起始编号", default=1, min=0)
    phase: FloatProperty(name="振动幅度（米）", default=0, min=0)
    filepath: StringProperty(name="纹理图片", subtype="FILE_PATH")
    axis: EnumProperty(name="旋转轴", items=options(("X", "X"), ("Y", "Y"), ("Z", "Z")), default="Z")
    prop_tag: EnumProperty(
        name="属性",
        items=options(("AUTO", "所选属性"), ("P", "位置"), ("R", "旋转"), ("S", "缩放"), ("T", "不透明度")),
    )
    serial: EnumProperty(
        name="添加编号",
        items=options(("NONE", "关闭"), ("BEFORE", "名称之前"), ("AFTER", "名称之后")),
        default="AFTER",
    )
    break_mode: EnumProperty(
        name="拆分方式", items=options(("CHAR", "字符"), ("WORD", "单词"), ("LINE", "行"))
    )
    network: EnumProperty(
        name="连接方式",
        items=options(
            ("CHAIN", "顺序连线"), ("CLOSED", "闭合"), ("STAR", "从第一层发散"), ("NETWORK", "全部互连")
        ),
    )
    spacing: EnumProperty(
        name="错开方式",
        items=options(
            ("FIRST", "等间隔"),
            ("RANGE", "分布在总时长内"),
            ("OFFSET", "保留相对时间"),
            ("QUEUE", "首尾相接"),
        ),
    )
    blend: EnumProperty(
        name="混合模式",
        items=options(
            ("MULTIPLY", "正片叠底"),
            ("OVERLAY", "叠加"),
            ("SOFT_LIGHT", "柔光"),
            ("SCREEN", "滤色"),
            ("NORMAL", "正常"),
        ),
    )

    def invoke(self, ctx, event):
        t = self.tool
        if t not in DIALOGS:
            return self.execute(ctx)
        s = ctx.scene
        if t in {"echo", "stagger", "delay"}:
            self.frames = s.bae.stagger
        if t == "delay":
            self.prop_tag = "P"
        if t == "falloff":
            self.prop_tag = "S"
            self.radius = 2.0
        if t in {"falloff", "delay"}:
            self.amount = 100.0
        if t == "animo":
            self.label = "动画进度"
        if t == "dynamics":
            self.amount = 0.1
        if t == "burst":
            self.count = 12
            self.seconds = 0.65
            self.line = 0.04
        if t == "warp":
            self.amount = 0.13
            self.freq = 1.0
        if t == "echo":
            self.opacity = 76.0
        if t == "blend":
            self.opacity = 33.0
        title = (TOOLS.get(t) or EXTRA[t])[0]
        return ctx.window_manager.invoke_props_dialog(self, title=title, width=320, confirm_text="应用")

    def draw(self, ctx):
        l = self.layout
        t = self.tool

        def fields(*names):
            for attr in names:
                if isinstance(attr, tuple):
                    l.prop(self, attr[0], text=attr[1])
                else:
                    l.prop(self, attr)

        l.use_property_split = True
        l.use_property_decorate = False
        if t in {"dynamics", "excite", "jump", "blend", "animo", "delay", "falloff"}:
            fields("prop_tag")
        if t in {"excite", "jump"}:
            fields(("amount", "幅度 (%)"), "freq", "seconds")
        if t == "blend":
            fields(("opacity", "平滑程度 (%)"))
        if t == "animo":
            fields("label", "loop")
        if t == "dynamics":
            fields("freq", "amount", "seed", "hold")
        if t == "falloff":
            fields("radius", "amount", "invert")
        if t in {"dynamics", "falloff"} and self.prop_tag != "T":
            fields("separate")
            if self.separate:
                fields("weight")
        if t == "orbit":
            if len(model.picked(ctx.scene)) == 1:
                fields("radius")
            else:
                fields("reverse")
            fields("speed")
        if t == "spin":
            fields("axis", "speed")
        if t == "stagger":
            fields("spacing", ("frames", "总帧数" if self.spacing == "RANGE" else "间隔（帧）"))
            if self.spacing not in {"QUEUE", "OFFSET"}:
                fields("end")
            fields("reverse")
        if t == "delay":
            fields("frames", ("amount", "幅度 (%)"))
        if t == "rename":
            fields(("label", "新名称（留空保留）"), "prefix", "suffix", "serial")
            if self.serial != "NONE":
                fields("separator", "padding", "begin")
        if t == "textbreak":
            fields("break_mode")
        if t == "echo":
            fields("count", "frames", ("opacity", "每次保留 (%)"))
        if t == "warp":
            fields("amount", ("freq", "演化速度"))
        if t == "texture":
            if len(model.picked(ctx.scene)) < 2:
                fields("filepath")
            fields("blend", "opacity", "phase")
            if self.phase > 0:
                fields("freq", "hold")
        if t == "burst":
            fields("count", "radius", "seconds")
        if t == "vector":
            fields("network")
        if t == "trace":
            fields("interval", "ttl")
        if t in {"burst", "vector", "trace"}:
            fields("line", "color", "label")

    def apply(self, s):
        t = self.tool
        tag = self.prop_tag
        if t == "spin":
            curves.spin(s, self.speed, "XYZ".index(self.axis))
        elif t == "dynamics":
            curves.dynamics(
                s,
                tag,
                self.amount,
                self.freq,
                self.seed,
                self.hold,
                self.weight[:] if self.separate else (1.0, 1.0, 0.0),
            )
        elif t in {"jump", "excite"}:
            curves.decay(s, t, tag, self.amount, self.freq, self.seconds)
        elif t == "blend":
            curves.smooth(s, tag, min(self.opacity, 100))
        elif t == "animo":
            curves.animo(s, tag, self.label, self.loop)
        elif t == "delay":
            curves.delay(s, tag if tag != "AUTO" else "P", self.frames, self.amount)
        elif t == "orbit":
            links.orbit(s, self.speed, self.radius, self.reverse)
        elif t == "falloff":
            prop = tag if tag != "AUTO" else "S"
            default = {"P": (1.0, 0.0, 0.0), "R": (0.0, 0.0, 1.0), "S": (1.0, 1.0, 1.0)}
            weights = self.weight[:] if self.separate else default.get(prop, (1.0, 1.0, 1.0))
            links.falloff(s, prop, self.radius, self.amount, self.invert, weights)
        elif t == "rename":
            layers.rename(
                s,
                self.label,
                self.prefix,
                self.suffix,
                self.separator,
                self.serial,
                self.begin,
                self.padding,
            )
        elif t == "echo":
            layers.echo(s, self.count, self.frames, self.opacity * 0.01)
        elif t == "stagger":
            layers.stagger(s, self.frames, self.spacing, self.end, self.reverse)
        elif t == "burst":
            paths.burst(
                s,
                self.count,
                self.radius,
                self.seconds,
                self.line,
                (*self.color, 1.0),
                self.label or "放射线",
            )
        elif t == "vector":
            paths.vector(s, self.network, self.line, (*self.color, 1.0), self.label or "连线")
        elif t == "trace":
            paths.trace(s, self.interval, self.ttl, self.line, (*self.color, 1.0), self.label or "运动轨迹")
        elif t == "warp":
            art.warp(s, self.amount, self.freq)
        elif t == "textbreak":
            art.split_text(s, self.break_mode)
        elif t == "texture":
            art.texture(
                s,
                bpy.path.abspath(self.filepath) if self.filepath else "",
                self.blend,
                self.opacity,
                self.phase,
                self.freq,
                self.hold,
            )
        else:
            raise ValueError("无法识别此工具")

    def execute(self, ctx):
        try:
            action(ctx, self.tool, self.reverse, self)
        except (ValueError, RuntimeError, KeyError, OSError) as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


CLASSES = [BAE_OT_motion_tool]
