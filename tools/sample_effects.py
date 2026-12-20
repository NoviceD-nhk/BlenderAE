# SPDX-License-Identifier: GPL-3.0-or-later
"""Illustrative settings for offline renders. Never imported by the extension."""

import bpy

from blender_ae import catalog, engine, materials

# Values are expressed in the same units as the inspector, not the underlying
# shader parameters. Never change effect defaults just to illustrate a row.
EXAMPLE = {
    "E00.00": {"白点": 20},
    "E00.03": {"焦平面": 1, "最大半径": 14},
    "E00.05": {"雾起始深度": 3, "雾结束深度": 18},
    "E00.07": {"选择 ID": 3},
    "E02.00": {"半径": 50, "阈值": 80},
    "E02.01": {"模糊半径": 22},
    "E02.03": {"半径 X": 41, "半径 Y": 10},
    "E02.04": {"数量": 32},
    "E02.06": {"数量": 34},
    "E02.07": {"红色模糊度": 70, "蓝色模糊度": 25},
    "E02.08": {"最大模糊": 65},
    "E02.09": {"模糊长度": 91, "方向": 60},
    "E02.10": {"模糊半径": 25},
    "E02.11": {"模糊度": 38},
    "E02.12": {"数量": 22},
    "E02.13": {"锐化量": 100},
    "E02.14": {"半径": 25, "阈值": 135},
    "E02.15": {"数量": 135, "半径": 17},
    "E04.01": {"与原始图像混合": 54},
    "E04.02": {"混合模式": 7},
    "E04.03": {"不透明度": 45},
    "E04.05": {"运算符": 5},
    "E04.07": {"半径": 18},
    "E04.09": {"将源 1 设置为红色": 3, "将源 2 设置为绿色": 1},
    "E04.08": {"背景颜色": (0.045, 0.18, 0.88, 1)},
    "E06.04": {"亮度": -19, "对比度": -16},
    "E06.05": {"亮度上限": 0.47, "色度上限": 0.28},
    "E06.06": {"阴影 · 蓝色": 46, "中间调 · 绿色": 15, "高光 · 红色": -32},
    "E06.08": {"1 - 第 2 行": -4, "2 - 第 2 行": 0, "3 - 第 2 行": 4, "绝对值": True},
    "E06.20": {"曝光度": 1.5},
    "E06.22": {"主色相": 118},
    "E06.24": {"输入黑色": 0.13, "输入白色": 0.79, "灰度系数": 0.93},
    "E06.25": {"蓝色输出黑色": 0.23, "红色灰度系数": 0.62, "绿色灰度系数": 1.25},
    "E06.26": {"色温": -68, "色调": -13, "对比度": 28, "饱和度": 135, "数量": -1.4},
    "E06.28": {"相位": 102},
    "E06.34": {"黑电平": 0.17, "白电平": 0.65},
    "E07.00": {
        "上左切点": (-1.7, -0.7),
        "上右切点": (1.7, 4.3),
        "下左切点": (-1.8, -0.3),
        "下右切点": (2.5, -3.6),
    },
    "E07.05": {"数量 1": 9, "数量 2": -6},
    "E07.08": {"折叠位置": (1.32, -0.68)},
    "E07.09": {"左上": (-3.4, 2.3), "右上": (2.8, 2.3), "左下": (-4.6, -1.9), "右下": (4.8, -1.9)},
    "E07.16": {"左上": (-4.8, 2.5), "右上": (4.0, 1.5), "左下": (-3.3, -2.55), "右下": (4.1, -1.3)},
    "E07.17": {"缩放": 167},
    "E07.18": {"最大水平置换": 110, "最大垂直置换": 75, "像素回绕": True},
    "E07.19": {"画笔大小": 303, "工具": 1},
    "E07.26": {"百分比": 95},
    "E07.29": {"百分比": 100, "蒙版位移": (3.6, 1.0)},
    "E07.31": {"旋转": 18, "缩放 X": 0.61, "缩放 Y": 0.61},
    "E07.35": {"结果": 2, "方法": 1, "取景": 1},
    "E09.01": {"核心半径": 5, "发光半径": 42},
    "E09.02": {"厚度": 12, "频带数": 32, "最大高度": 486, "结束频率": 1450},
    "E09.03": {"厚度": 8},
    "E09.05": {"描边宽度": 45},
    "E09.09": {"宽度": 33, "高度": 28},
    "E09.14": {"采样点": (1.42, 0.88)},
    "E09.18": {"线宽": 0.115},
    "E09.20": {"填充点": (-2.18, -0.92)},
    "E09.22": {"描边宽度": 10, "间距": 20},
    "E09.23": {"画笔大小": 11, "结束": 85},
    "E09.24": {"宽度": 14, "段数": 10},
    "E09.25": {"绘画样式": 2, "画笔大小": 17},
    "E10.00": {"模糊度": 8},
    "E10.01": {"红色色差": -15, "蓝色色差": 18},
    "E10.04": {"半径": 12, "杂色级别": 0.9},
    "E10.05": {"主振幅": 55},
    "E10.07": {"发光半径": 28, "发光强度": 2},
    "E10.08": {"缩放角度": 126},
    "E10.09": {"平移 Y": 90},
    "E11.01": {"厚度": 40},
    "E12.00": {"几何柔和度 1": 19},
    "E12.04": {"阻塞遮罩": 24},
    "E13.00": {"查看模式": 3, "强度": 10, "大小": 3},
    "E13.01": {"半径": 15},
    "E13.03": {"查看模式": 5, "强度": 3.5, "大小": 3},
    "E13.04": {"半径": 28},
    "E13.05": {"半径": 18},
    "E13.06": {"数量": 0.61},
    "E13.08": {"密度": 111, "亮度": 0.4},
    "E13.09": {"杂色": 3, "色相": 45, "亮度": 33, "颗粒大小": 2.2},
    "E13.10": {"查看模式": 4, "杂色深度减低": 2.1, "半径": 6},
    "E14.00": {"旋转": 29, "倾斜": 21, "与图像的距离": 25, "镜面高光": True},
    "E14.01": {"文字大小": 1.9},
    "E14.03": {"模糊度": 52},
    "E14.06": {
        "文字大小": 1.2,
        "顶点 1": (-3.1, -1.0),
        "顶点 2": (3.1, -1.0),
        "切点 1": (-1.6, 2.25),
        "切点 2": (1.6, 2.25),
    },
    "E14.07": {"柔和度": 3},
    "E15.01": {"垂直对齐": 8},
    "E15.02": {"边缘厚度": 18},
    "E15.03": {"边缘厚度": 23},
    "E15.04": {"旋转 X": 15, "旋转 Z": -14, "半径": 82},
    "E15.08": {"距离": 57, "不透明度": 94, "柔和度": 13},
    "E16.00": {"X 旋转来源": 2, "Y 旋转偏移": 31, "X 旋转倍增": 110, "行": 7, "列": 12, "明暗": 60},
    "E16.02": {"网格间距": 23},
    "E16.03": {"气泡大小": 68, "气泡数量": 218},
    "E16.06": {"出生大小": 0.36, "死亡大小": 0.54, "半径 X": 1.82, "出生率": 62},
    "E16.07": {"出生大小": 0.24, "死亡大小": 0.08, "速度": 4.15},
    "E16.08": {"出生大小": 0.25, "死亡大小": 0.08, "速度": 4.1, "半径 X": 1.12},
    "E16.13": {"大小": 71},
    "E16.14": {"大小": 0.25, "生成率": 5},
    "E16.15": {"粒子半径": 11, "每秒粒子数": 160, "方向随机范围": 80, "速度": 504, "炮口位置": (0, -0.94)},
    "E16.05": {"长度": 47, "粗细": 2.4, "密度": 8},
    "E16.09": {"网格间距": 30},
    "E16.10": {"大小": 5, "雨滴数量": 590, "不透明度": 94},
    "E16.12": {"大小": 11, "雪花数量": 210},
    "E16.16": {"重复次数": 10},
    "E16.17": {"视图": 2},
    "E17.00": {"画笔大小": 11, "描边长度": 19},
    "E17.02": {"完成度": 48},
    "E17.03": {"灼烧": 31},
    "E17.07": {"平滑度": 28, "相位": 38},
    "E17.16": {"发光阈值": 35, "发光半径": 40, "发光强度": 1.35},
    "E17.17": {"水平块数": 20, "垂直块数": 12},
    "E17.20": {"边界": 43},
    "E17.21": {"密度": 126, "散布": 0.1},
    "E17.23": {"纹理对比度": 10},
    "E20.02": {"属性": 7, "置换量": 85},
    "E20.04": {"属性": 3, "反转渐变": True, "边缘柔和度": 24},
    "E19.00": {"快门角度": 600},
    "E19.02": {"残影时间": -0.09, "残影数量": 4, "衰减": 0.69},
    "E19.03": {"快门控制": 2, "快门角度": 550},
    "E19.05": {"时间偏移量": -0.15},
    "E19.06": {"最大移位时间": 0.27},
    "E21.01": {"阈值": 0.35},
    "E21.04": {"像素": 90},
    "E21.05": {"阈值": 0.28},
    "E21.06": {"阈值": 0.36, "压缩": 2.5},
    "E18.00": {"文字大小": 2.35, "数值 / 位移 / 随机最大": 2026},
    "E18.01": {"文字大小": 1.24, "文本位置": (0, -1.4)},
    "E15.09": {"投影距离": 27, "不透明度": 92, "柔和度": 19},
}
ALPHA = {"E04.08", "E04.12", "E07.04", "E15.02", "E15.08", "E15.09"}
ALPHA.update(
    {
        "E09.06",
        "E09.08",
        "E09.14",
        "E09.15",
        "E09.24",
        "E11.07",
        "E12.00",
        "E12.02",
        "E12.03",
        "E12.04",
        "E13.07",
    }
)
KEY = {"E11.00", "E11.02", "E11.03", "E11.06", "E11.08", "E11.09", "E14.02", "E14.08"}
VIDEO = {"E02.02", "E06.16", "E07.28"}
VIDEO.update(catalog.TRACK)
VIDEO.update(k for k in catalog.FX if k.startswith("E19."))
ALPHA.update({"E16.03", "E16.06", "E17.20"})
GUIDE = {"E13.03", "E11.04", "E02.08", "E04.01", "E04.02", "E04.05", "E04.10", "E07.18"}


def settings(n, values):
    params = (
        materials.mod_controls(n) if isinstance(n, bpy.types.NodesModifier) else materials.fx_controls(n)
    )
    controls = {c.label: c for _, c in params}
    for key, value in values.items():
        ch = controls[key]
        for i, v in enumerate(value if isinstance(value, tuple) else (value,)):
            ch.set(ch.indices[i], v)


def customize(scene, row, code, n, guide):
    if code in EXAMPLE:
        settings(n, EXAMPLE[code])
    if guide:
        from blender_ae import references

        references.choose(scene, row.obj, n, 0, guide, 1)
    if code in {"E06.28", "E21.00"}:
        import numpy as np

        from blender_ae import color_tables

        if code == "E06.28":
            table = np.ones((4, 256, 4), np.float32)
            x = np.linspace(0, 1, 256)
            table[:3, :, :3] = np.stack([x**0.55, x**2, 1 - x])[..., None]
        else:
            size = color_tables.SIZE
            g, b, r = np.meshgrid(*(np.linspace(0, 1, size),) * 3, indexing="ij")
            table = (
                np.stack((g, b, r, np.ones_like(g)), axis=-1)
                .reshape(size, size * size, 4)
                .astype(np.float32)
            )
        color_tables.apply(n, "通道示例", table)
    if code == "E21.03":
        from blender_ae import icc_fx

        icc_fx.update(n, {"src": "srgb", "dst": "linear"})
    if code == "E21.04":
        row.obj.scale = (0.7,) * 3
        settings(
            catalog.apply(scene, row, "E15.08"), {"方向": 128, "距离": 76, "柔和度": 19, "不透明度": 88}
        )
    if code.startswith("E20."):
        field = "过渡完成度" if code == "E20.01" else "缩放" if code == "E20.09" else "完成度"
        ctrl = next(c for _, c in materials.fx_controls(n) if c.label == field)
        for t, v in ((0, 1), (21, 6)) if code == "E20.09" else ((0, 0), (21, 100)):
            ctrl.set(0, v)
            ctrl.insert(t)
    if code in catalog.TRACK:
        from blender_ae import tracking

        scene.frame_set(11)
        result = tracking.analyze(scene, row, n)
        assert result is not None
        if code in {"E03.00", "E12.01"}:
            tracking.export_mask(scene, row, n)
    if code == "E06.18":
        from blender_ae import tonality

        tonality.set_points(n.node_tree, 0, [(0, 0), (0.26, 0.1), (0.55, 0.86), (1, 1)])
        tonality.set_points(n.node_tree, 3, [(0, 0.15), (1, 0.78)])
    if code == "E07.19":
        from blender_ae import liquify

        tool = liquify.Stroke(n, (-1.65, 0.05))
        for i in range(1, 15):
            tool.move((-1.65 + 0.13 * i, 0.05 + 0.077 * i))
    if code == "E07.21":
        from blender_ae import warp

        ch = warp.channel(n, 60)
        ch.set(0, -1.61)
        ch.set(1, 0.91)
        warp.channel(n, 62).set(1, -1.07)

    if code in {"E14.01", "E14.06"}:
        font = n.node_group.nodes["BA.Letters"].inputs["Font"].default_value.name
        assert bpy.ops.bae.lettering(uid=row.name, modifier=n.name, font=font, body="夏日 海岸") == {
            "FINISHED"
        }
    if code in {"E09.05", "E09.25"}:
        from blender_ae import paintdata

        brush = paintdata.channels(n)["画笔位置"]
        for t, x, y in (
            (0, -3.5, -0.6),
            (8, -2.0, 1.2),
            (16, -0.51, -0.98),
            (24, 1.3, 1.1),
            (32, 3.58, -0.5),
        ):
            brush.set(0, x)
            brush.set(1, y)
            brush.insert(t)
    if code in KEY and code not in {"E11.00", "E11.06", "E14.08"}:
        from blender_ae import looks

        settings(n, {"屏幕颜色" if code == "E11.08" else "键控颜色": looks.linear("02dd16")})


def masked(row, code):
    import math

    from blender_ae import deform, paths

    def polygon(points):
        n = deform.mask(row, points)
        paths.socket(n, paths.selected(n), "模式").default_value = 1

    def rect(a, b, c, d):
        polygon([(a, b), (c, b), (c, d), (a, d)])

    def ring(f):
        polygon(
            [
                (-0.2 + f * math.cos(i * math.pi / 6), 0.06 + f * math.sin(i * math.pi / 6))
                for i in range(12)
            ]
        )

    if code == "E11.06":
        ring(1.92)
        ring(2.65)
    elif code in {"E03.00", "E12.01"}:
        if code == "E03.00":
            rect(-3.66, -2.33, -0.57, 0.79)
        else:
            ring(2.39)
    elif code in {"E07.26", "E07.29"}:
        rect(-4.8, -2.68, 4.8, 2.68)
        rect(-3.21, -2.13, -0.65, 0.54)
        if code == "E07.26":
            rect(-0.7, -1.91, 3.26, 1.93)
    elif code in {"E09.22", "E09.23"}:
        ring(2.3)


def example(scene, code, photo, film, work):
    times = (0,)
    guide = None
    if code in GUIDE:
        base = photo("grain" if code == "E13.03" else "alpha")
        base.enabled = False
        guide = base.name
    if code.startswith("E00"):
        from swatch_scene import channel_example

        row = engine.load(scene, channel_example(work))
    elif code == "E05.00":
        from c4d_fixture import fixture

        row = engine.load(scene, fixture(work / "demo_scene.c4d"))
        times = (0, 8, 17, 28)
    elif code in VIDEO:
        row = film()
        times = (4, 11, 18, 25)
    else:
        source = "alpha" if code in ALPHA else "key" if code in KEY else "image"
        if code in {"E13.01", "E13.10", "E10.04"}:
            source = "grain"
        elif code == "E04.08":
            source = "fringe"
        row = photo(source)
    masked(row, code)
    if code in {"E09.02", "E09.03"}:
        from blender_ae import audiofx

        tone = catalog.apply(scene, row, "E01.09")
        ctrl = dict(audiofx.fields(row.obj, tone))
        for j, freq in enumerate((174, 294, 392, 554, 782), 1):
            ch = ctrl["f" + str(j)]
            ch.set(0, freq)
            ch.insert(0)
            ch.set(0, round(freq * 1.72))
            ch.insert(32)
        ctrl["level"].set(0, 46)
        audiofx.sync(scene, row)
        times = (1, 7, 15, 26)
    if code in {"E09.05", "E09.25"}:
        times = (5, 13, 22, 32)
    if code in {"E14.04", "E13.09", "E18.01"}:
        times = (2, 16, 38, 61)
    if code.startswith("E16.") and code not in {"E16.00", "E16.01", "E16.02", "E16.05", "E16.11"}:
        times = (3, 10, 22, 38) if code in {"E16.09", "E16.16"} else (8, 24, 48, 84)
    if code.startswith("E20."):
        times = (3, 8, 13, 18)
    if code == "E17.22":
        times = (2, 21, 32, 51)
    if code == "E04.03":
        settings(catalog.apply(scene, row, "E06.22"), {"主色相": 174})
    effect = catalog.apply(scene, row, code)
    customize(scene, row, code, effect, guide)
    return row, times
