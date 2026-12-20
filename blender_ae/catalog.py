# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline product-name index, linked only to explicit native implementations.
Identifiers refer to this snapshot, never to a user's installation. Sources and
scope are in README.md. The list contains no plug-in code or preset data.
"""

import csv
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .recipes import MASK_PRESETS, SHADER_PRESETS, TRANSITIONS
from .text_recipes import TEXT_PRESETS


@dataclass(frozen=True)
class Item:
    code: str
    category: str
    label: str
    alias: str


with Path(__file__).with_name("catalog.tsv").open(encoding="utf8", newline="") as stream:
    RECORDS = {
        r["id"]: Item(r["id"], r["category"], r["label"], r["alias"])
        for r in csv.DictReader(stream, delimiter="\t")
    }

# Adobe publishes two language tables. Keep common editor labels searchable
# alongside alternate translations and a few spellings in the English table.
# The English public list transposes two letters in the Cycore effect name.
OFFICIAL_EN = {"E17.03": "CC Burn Flim"}
OFFICIAL_ZH = {
    "E00.01": "Cryptomatte",
    "E00.03": "场深度",
    "E02.15": "钝化蒙版",
    "E03.00": "Mocha AE",
    "E05.00": "CINEWARE",
    "E06.21": "灰度系数/基值/增益",
    "E07.03": "CC 变调器",
    "E09.11": "棋盘",
    "E11.08": "Keylight (1.2)",
    "E16.08": "CC 粒子仿真环境",
    "P01.01": "Bob 电波循环",
    "P08.24": "Frenzv",
    "P09.07": "DNA Helix",
    "P31.07": "Dot.Com",
}

ALIASES = {
    "E00.04": "EXtractoR",
    "E01.00": "反向播放 音频倒放",
    "E02.15": "USM 锐化",
    "E04.10": "设置遮罩 设置蒙版",
    "E06.26": "Lumetri 调色",
    "E07.09": "超级边角定位",
    "E07.16": "四角定位 四角钉 角点定位",
    "E07.21": "网格扭曲",
    "E07.35": "扭曲稳定器 Warp Stabilizer VFX",
    "E09.11": "棋盘格",
    "E09.17": "渐变 渐变斜坡 Ramp",
    "E11.08": "绿幕 蓝幕",
    "E13.02": "分型杂色 分形噪波 分形噪声",
    "E13.10": "移除杂色 降噪 去噪",
    "E15.08": "阴影 投射阴影",
    "E16.07": "CC Particle Systems II",
    "E16.08": "CC 粒子仿真世界",
    "E21.00": "应用颜色查找表",
    "P04.02": "闪烁的不透明度",
    "P04.14": "图层修剪路径进入",
    "P04.15": "图层修剪路径离开 修剪路径出场 Trim Paths at Layer Out",
    "P05.13": "对比度 明亮度",
    "P05.14": "对比度 饱和度",
    "P05.31": "堆叠阴影",
    "P08.23": "Fly to Inset",
    "P08.24": "Frenzy",
    "P16.06": "淡化上升字符",
    "P16.07": "淡化上升线",
    "P16.08": "单词淡化上升",
    "P21.05": "发光",
    "P23.00": "蓝色闪光",
    "P23.05": "闪光",
    "P23.13": "剪影",
    "P23.16": "文字闪烁",
    "P30.01": "子弹头列车",
    "P30.05": "运输车",
    "P34.04": "幻灯片 掉落",
    "P34.05": "幻灯片 直接",
    "P34.06": "幻灯片 俯冲",
    "P34.07": "幻灯片 可变",
    "P34.14": "伸缩覆盖 水平",
    "P34.15": "伸缩覆盖 垂直",
}

# A mapping means that the named operation actually runs, not that binary
# interchange or a pixel-identical renderer exists. Keep unsupported rows inert.
FX = {
    "E13.02": "NOISE",
    "E21.00": "LUT",
    "E21.02": "CINEON",
    "E21.04": "GROW_BOUNDS",
    "E06.28": "AMP",
    "E09.14": "EYEDROPPER",
    "E13.04": "MEDIAN",
    "E13.05": "MEDIAN_OLD",
    "E13.09": "HLS_AUTO",
    "E17.20": "ROUGHEN",
    "E17.22": "STROBE",
    "E07.00": "BEZIER_WARP",
    "E07.21": "MESH_WARP",
    "E07.19": "LIQUIFY",
    "E09.02": "SPECTRUM",
    "E09.03": "WAVEFORM",
    "E09.11": "CHECK",
    "E06.04": "BRIGHT_TONE",
    "E06.22": "HUE_BANDS",
    "E06.03": "BW_MIX",
    "E04.06": "CHANNEL_INVERT",
    "E06.20": "EXPOSURE",
}
FX.update(
    {
        "E04.00": "ARITHMETIC",
        "E02.08": "COMPOUND_BLUR",
        "E04.01": "BLEND_LAYERS",
        "E04.02": "CALCULATIONS",
        "E04.03": "CC_COMPOSITE",
        "E04.04": "COMBINER",
        "E04.05": "COMPOUND_MATH",
        "E04.09": "SET_CHANNELS",
        "E04.10": "SET_MATTE",
        "E07.18": "DISPLACE",
        "E11.04": "DIFFERENCE_MATTE",
        "E17.23": "TEXTURE",
        "E04.11": "SHIFT_CHANNELS",
        "E04.12": "SOLID_COMP",
        "E06.05": "BROADCAST",
        "E06.07": "OFFSET_RGB",
        "E06.09": "TONER",
        "E06.10": "RECOLOR",
        "E06.11": "REPLACE",
        "E06.12": "CHANNEL_MIX",
        "E06.13": "BALANCE",
        "E06.14": "HLS",
        "E06.17": "COLORAMA",
        "E06.18": "CURVES",
        "E06.21": "GAIN",
        "E06.23": "LEAVE",
        "E06.24": "LEVELS",
        "E06.25": "LEVELS_RGB",
        "E06.27": "FILTER",
        "E06.29": "SELECTIVE",
        "E06.30": "SHADOW_HIGHLIGHT",
        "E06.31": "TINT",
        "E06.32": "TRITONE",
        "E06.33": "VIBRANCE",
        "E06.34": "LIMITER",
        "E09.00": "FOUR",
        "E09.04": "BEAM",
        "E09.08": "SWEEP",
        "E09.10": "CELL",
        "E09.12": "CIRCLE",
        "E09.13": "ELLIPSE",
        "E09.15": "FILL",
        "E09.17": "RAMP",
        "E09.18": "GRID",
        "E09.19": "FLARE",
        "E09.21": "WAVES",
        "E11.00": "SPILL",
        "E11.02": "KEY_DIFF",
        "E11.03": "KEY_RANGE",
        "E11.05": "EXTRACT",
        "E11.09": "KEY_LINEAR",
        "E13.06": "RANDOM",
        "E13.07": "RANDOM_ALPHA",
        "E13.08": "RANDOM_HLS",
        "E13.11": "TURBULENCE",
        "E14.02": "KEY",
        "E14.05": "LUMA_KEY",
        "E14.08": "SPILL_SIMPLE",
        "E15.07": "SPOT",
        "E17.10": "CC_THRESHOLD",
        "E17.11": "THRESHOLD_RGB",
        "E17.12": "VIGNETTE",
        "E17.19": "POSTERIZE",
        "E17.24": "THRESHOLD",
        "E20.00": "BLOCK",
        "E20.03": "WIPE_GRID",
        "E20.05": "JAWS",
        "E20.06": "WIPE_LIGHT",
        "E20.07": "WIPE_LINES",
        "E20.12": "GRADIENT_WIPE",
        "E20.13": "IRIS",
        "E20.14": "LINEAR_WIPE",
        "E20.15": "RADIAL",
        "E20.16": "BLINDS",
        "E21.01": "OVERBRIGHT",
        "E21.05": "COMPAND",
        "E21.06": "HIGHLIGHTS",
    }
)
SPATIAL = {
    "E07.01": "BULGE",
    "E07.02": "BEND_IT",
    "E07.03": "BENDER",
    "E07.06": "GRIDDER",
    "E07.07": "LENS",
    "E07.10": "PULSE",
    "E07.11": "SLANT",
    "E07.13": "SPLIT",
    "E07.14": "SPLIT_2",
    "E07.15": "TILER",
    "E07.20": "MAGNIFY",
    "E07.22": "MIRROR",
    "E07.23": "OFFSET",
    "E07.24": "OPTICS",
    "E07.25": "POLAR",
    "E07.27": "RIPPLE",
    "E07.30": "SPHERE",
    "E07.31": "TRANSFORM",
    "E07.32": "TURBULENT_DISPLACE",
    "E07.33": "TWIRL",
    "E07.34": "WARP",
    "E07.36": "WAVE",
    "E17.05": "HEX",
    "E17.06": "KALEIDO",
    "E17.09": "RETILE",
    "E17.17": "MOSAIC",
    "E17.18": "MOTION_TILE",
    "E17.21": "SCATTER",
    "E16.11": "SCATTERIZE",
}
FX.update(SPATIAL)
SIMULATION = {
    "E16.00": "CARD_DANCE",
    "E16.02": "BALL_ACTION",
    "E16.05": "HAIR",
    "E16.06": "MERCURY",
    "E16.07": "PARTICLE_SYSTEM",
    "E16.08": "PARTICLE_WORLD",
    "E16.09": "PIXEL_POLLY",
    "E16.14": "FOAM",
    "E16.15": "PLAYGROUND",
    "E16.16": "SHATTER",
}
FX.update(SIMULATION)
TRACK = {"E15.00": "CAMERA_TRACK", "E07.35": "STABILIZE", "E03.00": "PLANAR", "E12.01": "MOCHA_SHAPE"}
FX.update(TRACK)
COMPOSITOR = {
    "E02.00": "BILATERAL",
    "E02.01": "LENS_BLUR",
    "E02.03": "CROSS",
    "E02.04": "CC_RADIAL_BLUR",
    "E02.05": "FAST_RADIAL",
    "E02.07": "CHANNEL_BLUR",
    "E02.09": "DIRECTIONAL",
    "E02.10": "BOX_BLUR",
    "E02.12": "RADIAL_BLUR",
    "E02.13": "SHARPEN",
    "E02.14": "SMART_BLUR",
    "E02.15": "UNSHARP",
    "E04.07": "MINIMAX",
    "E04.08": "UNPREMULT",
    "E07.09": "POWER_PIN",
    "E07.16": "CORNER_PIN",
    "E11.07": "KEY_CLEAN",
    "E11.08": "KEYLIGHT",
    "E12.00": "CHOKE",
    "E12.02": "HARD_MATTE",
    "E12.03": "SOFT_MATTE",
    "E12.04": "CHOKE_SIMPLE",
    "E13.01": "DESPECKLE",
    "E13.10": "DENOISE",
    "E14.03": "LEGACY_BLUR",
    "E14.07": "INTERLACE",
    "E15.08": "SHADOW",
    "E15.09": "RADIAL_SHADOW",
    "E17.00": "BRUSH",
    "E17.01": "TOON",
    "E17.13": "COLOR_EMBOSS",
    "E17.14": "EMBOSS",
    "E17.15": "EDGES",
    "E21.03": "SPACE",
}
# An adjustment layer is an optional target. The catalogue always points
# to the ordinary layer implementation.
FX.update({"E02.11": "BLUR", "E17.16": "GLOW"})
FX.update(COMPOSITOR)
LETTER_FX = {"E14.01": "BASIC_TEXT", "E14.06": "PATH_TEXT", "E18.00": "NUMBERS", "E18.01": "TIME_CODE"}
LETTER_PRESETS = {
    "P20.00",
    "P20.01",
    "P20.02",
    "P20.03",
    "P20.04",
    "P20.07",
    "P32.00",
    "P32.01",
    "P32.02",
    "P32.03",
}
FX.update(LETTER_FX)

# These use the same layer-local, re-sampleable shader as the other filters.
# Keep this registry importable by the offline catalog without importing bpy.
FILTERS = {
    "water": {"E16.01": "CAUSTICS", "E16.17": "WAVE_WORLD"},
    "weather": {
        "E16.03": "CC_BUBBLES",
        "E16.04": "DRIZZLE",
        "E16.13": "STAR_BURST",
        "E16.10": "RAINFALL",
        "E16.12": "SNOWFALL",
    },
    "exrfx": {
        "E00.00": "EXR_PASS",
        "E00.01": "EXR_CRYPTO",
        "E00.02": "EXR_MATTE",
        "E00.03": "EXR_DOF",
        "E00.04": "EXR_CHANNEL",
        "E00.05": "EXR_FOG",
        "E00.06": "EXR_ID",
        "E00.07": "EXR_IDENTIFIER",
    },
    "enhance": {"E07.17": "UPSCALE"},
    "grain": {"E13.00": "GRAIN", "E13.03": "MATCH_GRAIN"},
    "fill": {"E09.20": "PAINT_BUCKET"},
    "ink": {"E09.05": "GLUE", "E09.25": "WRITE_ON"},
    "maskfx": {
        "E09.22": "SCRIBBLE",
        "E09.23": "PATH_STROKE",
        "E09.24": "VEGAS",
        "E07.26": "RESHAPE",
        "E07.29": "SMEAR",
        "E11.06": "INNER_OUTER",
    },
    "wipes": {
        "E20.01": "CARD_WIPE",
        "E20.02": "GLASS_WIPE",
        "E20.04": "IMAGE_WIPE",
        "E20.08": "RADIAL_SCALE",
        "E20.09": "SCALE_WIPE",
        "E20.10": "TWISTER",
        "E20.11": "WARPOMATIC",
    },
    "flowfx": {
        "E02.06": "VECTOR_BLUR",
        "E07.04": "BLOBS",
        "E07.05": "FLO",
        "E07.08": "PAGE_TURN",
        "E07.12": "SMEAR_CC",
        "E11.01": "REMOVE_WIRE",
        "E17.02": "BLOCK_LOAD",
        "E17.03": "BURN_FILM",
        "E17.07": "SMOOTHIE",
    },
    "generators": {
        "E09.01": "ADV_LIGHTNING",
        "E14.04": "LIGHTNING",
        "E09.06": "LIGHT_BURST",
        "E09.07": "LIGHT_RAYS",
        "E09.09": "THREADS",
        "E09.16": "MANDELBROT",
    },
    "immersive": {
        "E10.00": "VR_BLUR",
        "E10.01": "VR_ABERRATION",
        "E10.02": "VR_GRADIENT",
        "E10.03": "VR_CONVERTER",
        "E10.04": "VR_DENOISE",
        "E10.05": "VR_GLITCH",
        "E10.06": "VR_FRACTAL",
        "E10.07": "VR_GLOW",
        "E10.08": "VR_TO_SPHERE",
        "E10.09": "VR_ROTATE",
        "E10.10": "VR_SHARPEN",
        "E10.11": "VR_TO_PLANE",
    },
    "colorfx": {
        "E06.00": "AUTO_COLOR",
        "E06.01": "AUTO_CONTRAST",
        "E06.02": "AUTO_LEVELS",
        "E06.06": "NEUTRALIZE",
        "E06.08": "CC_KERNEL",
        "E06.15": "COLOR_LINK",
        "E06.19": "EQUALIZE",
        "E06.26": "LUMETRI",
    },
    "timefx": {
        "E02.02": "DEBLUR_CAMERA",
        "E06.16": "STABILIZE_COLOR",
        "E07.28": "ROLLING_REPAIR",
        "E19.00": "FORCE_BLUR",
        "E19.01": "WIDE_TIME",
        "E19.02": "ECHO",
        "E19.03": "PIXEL_MOTION",
        "E19.04": "POSTERIZE_TIME",
        "E19.05": "TIME_DIFF",
        "E19.06": "DISPLACE_TIME",
        "E19.07": "TIMEWARP",
    },
    "perspective": {
        "E14.00": "BASIC_3D",
        "E15.01": "GLASSES",
        "E15.02": "BEVEL_ALPHA",
        "E15.03": "BEVEL_EDGES",
        "E15.04": "CC_CYLINDER",
        "E15.05": "ENVIRONMENT",
        "E15.06": "CC_SPHERE",
        "E17.04": "CC_GLASS",
        "E17.08": "CC_PLASTIC",
    },
}
FILTER_MODULE = {kind: module for module, mapping in FILTERS.items() for kind in mapping.values()}
for mapping in FILTERS.values():
    FX.update(mapping)
# Standalone controls inside a composite preset do not count as extra effects.
PRESET_FILTERS = {
    "SHADOW_STACK": "P05.31",
    "HALO_SHADOW": "P05.16",
    "HAND_DRAWN": "P05.18",
    "FRAME_INSET": "P05.19",
    "TORN_INSET": "P05.20",
    "SCOOP": "P05.21",
    "LOWER_SATURATION": "P05.26",
}
FILTER_MODULE.update(dict.fromkeys(PRESET_FILTERS, "creative"))
MOTION_PRESETS = {
    "P04.03": "DRIFT_TIME",
    "P04.11": "SPIN_TIME",
    "P04.13": "RANDOM_BOUNCE",
    "P04.16": "JELLY",
    "P04.17": "WIGGLE_POS",
    "P04.18": "WIGGLE_ROT",
    "P04.19": "WIGGLE_SCALE",
    "P04.21": "WIGGLERAMA",
}

BEHAVIOR = {
    "P04.00": "SCROLL_HORIZONTAL",
    "P04.01": "SCROLL_VERTICAL",
    "P04.02": "BLINK_LAYER",
    "P04.05": "FADE_FRAMES",
    "P04.06": "FADE_MSEC",
    "P04.10": "RANDOM_FLASH",
    "P04.23": "RANDOM_SWITCH",
    "P04.22": "RANDOM_COLOR",
    "P04.04": "BELOW_IN",
    "P04.07": "BELOW_OUT",
    "P04.09": "MARK_OPACITY",
    "P04.12": "MARK_SCALE",
    "P04.20": "WIGGLE_SHEAR",
    "P06.05": "MARK_LIGHT",
}
PRESET_FILTERS.update({kind: code for code, kind in BEHAVIOR.items()})
FILTER_MODULE.update(dict.fromkeys(BEHAVIOR.values(), "behavior"))
AUDIO = {f"E01.{i:02d}" for i in range(10)} | {f"P13.{i:02d}" for i in range(7)} | {"P08.16"}
VECTORS = {k for k in RECORDS if k[:3] in {"P09", "P10", "P11", "P12"}}
CONTROLLERS = {k for k in RECORDS if k.startswith("E08.")} | {
    "P04.08",
    "P04.24",
    "P04.25",
    "P04.26",
    "P07.13",
    "P08.54",
}
TRIM = {"P04.14", "P04.15"}
ANIM = {}
for i, mode in enumerate(("bungee", "fade", "flicker", "grow", "pop", "shrink", "slide", "spin", "tumble")):
    ANIM[f"P00.{i:02}"] = (mode, "in")
    ANIM[f"P02.{i:02}"] = (mode, "out")
for i, mode in enumerate(
    ("blink", "bob", "breathe", "flicker", "jitter", "pulse", "spin", "wiggle", "yoyo")
):
    ANIM[f"P01.{i:02}"] = (mode, "loop")
for i, mode in {
    3: "inset",
    4: "drop",
    5: "slide",
    6: "swoop",
    7: "drift_in",
    9: "stretch_slide",
    10: "diagonal_down",
    11: "diagonal_up",
    12: "stretch_x",
    13: "stretch_y",
    14: "over_x",
    15: "over_y",
    16: "zoom_spin",
    17: "zoom_flip",
    18: "pop",
    19: "spiral",
    20: "wobble",
}.items():
    ANIM[f"P34.{i:02}"] = (mode, "in")
ANIM.update(
    {
        "P08.15": ("squeeze", "in"),
        "P08.18": ("bungee", "in"),
        "P08.23": ("inset", "in"),
        "P07.03": ("flip_x", "static"),
        "P07.04": ("flip_xy", "static"),
        "P07.05": ("flip_y", "static"),
    }
)


# Meaningful limitations shown before application, including implementations
# which deliberately implement only a subset of the original controls.
PARTIAL = {
    "E03.00": "支持双向平面跟踪和四角数据。无法读写 Mocha 工程。",
    "E05.00": "读取部分未压缩 C4D6 场景，用 Blender 渲染。复杂材质和生成器有限制。",
    "E06.26": "支持双 LUT、白平衡、创意、RGB 和五条选色曲线、三色轮、HSL 辅助与晕影。未含原厂外观库及自动匹配。",
    "E07.28": "变形跟踪稀疏特征点，像素运动按区域校正。平面预合成可按图层变换或相邻画面分析，复杂特效会有误差。",
    "E07.35": "支持四种取景、波纹减小和边缘合成。子空间变形使用局部网格，边缘最多借用三帧。",
    "E11.08": "普通层和调整层均支持 11 种视图、内外蒙版、颜色校正和源裁剪。边缘使用局部取样，去斑、偏差和颜色替换与原厂算法有差别。",
    "E12.01": "支持从视频跟踪区域生成蒙版。无法读写 Mocha 工程。",
    "E12.02": "支持羽化、对比度、移动边缘、净化颜色和查看地图。视频与独立预合成用相邻帧近似减震和快门。",
    "E12.03": "分析局部前景和背景，显示边缘区域，净化边缘颜色。减震和运动模糊仅对视频与独立预合成取邻帧。",
    "E13.10": "普通层与调整层均可自动或手动取样，按通道降噪并控制纹理。调整层分析当前合成结果，时间滤波用于视频与独立预合成。",
    "E15.00": "支持常规、近似平面和三脚架场景，可编辑跟踪点、设置地面和原点。解算需要清晰且连续的跟踪点。",
    "E19.03": "视频和平面预合成可分析相邻帧运动。快门最多 9 个采样，大面积遮挡可能重影。",
    "E19.07": "支持全帧、帧混合、像素运动、遮罩、变形图层、快门与裁剪。独立平面预合成支持图层和视频运动，复杂特效可能产生重影。",
    "E21.03": "可嵌入 RGB 和灰度 ICC 文件，支持场景参照补偿、黑场补偿与四种意图。复杂查找表、超范围颜色为近似。",
}

TIPS = {
    "P04.05": "淡入和淡出分别从图层的入点和出点计算，默认各 15 帧。",
    "P04.06": "淡入和淡出分别从图层的入点和出点计算，默认各 500 毫秒。",
    "P04.00": "水平滚动并循环平铺图层内容，速度以像素每秒计算。",
    "P04.01": "垂直滚动并循环平铺图层内容，速度以像素每秒计算。",
    "P20.01": "使用当前合成的时间码，与「显示合成时间」共用时间函数。",
    "P20.02": "按空格分词。修改词典和选中词颜色，设置文字中需要高亮的词。",
    "P20.03": "用当前合成的帧率显示时间码，与「当前时间格式」共用计算方式。",
    "P07.13": "取样中心和半径均可打帧。支持视频、独立平面预合成、图层蒙版和部分调色。空间滤镜、变形和自制节点尚不参与取色。",
    "P07.09": "先用 Keylight 的吸管点幕布。需要去除边缘色时再开启高级溢出抑制器。极致模式可以取消关联后另选颜色。",
    "E11.00": "标准模式参考前面的 Keylight，没有幕布颜色时逐像素识别蓝、绿。极致模式可指定抠像颜色、校正范围和亮度。",
    "E11.07": "根据附近像素的颜色和透明度恢复边缘。减少震颤对视频和独立预合成的前后帧有效。",
    "E04.06": "按 RGB、HLS、YIQ 或 Alpha 选择要反相的通道。与原图混合到 100% 时保留原像。",
    "E06.03": "按六个色域分别控制灰度，勾选淡色可以给黑白画面着色。",
    "E06.04": "同时调节整个图层的亮度和对比度。默认两项均为 0。",
    "E06.18": "点击加点，右键删点。曲线支持逐点动画，铅笔支持 256 级映射。可读写 ACV 或 AMP，自动调整按直方图估算。",
    "E06.20": "按档位调节线性曝光。可切换到单个通道调节偏移与灰度系数。",
    "E06.24": "在直方图下拖动输入、灰度和输出滑块，切换通道分别处理 RGB 与 Alpha。",
    "E06.25": "展开 RGB、红、绿、蓝与 Alpha，独立设置五组色阶参数或关联表达式控件。",
    "E06.22": "先选择主通道或单个色域，可分别调节色相、饱和度、亮度和通道范围。",
    "E07.16": "选择平面图层，拖动预览中的四个角。可在效果控件里给四个点分别打帧。",
    "E07.09": "拖动四个控制点改变透视，也可在效果控件里调整位置。",
    "E07.21": "在预览里拖动网格点。提高网格密度可细化形变。",
    "E15.08": "由所选图层的透明度生成阴影，调方向、距离和柔和度。勾选「仅阴影」可隐藏原图。",
    "E15.09": "阴影方向由光源点决定。平面图层按自身轮廓计算。",
    "E13.00": "预设内可选 13 种胶片的近似颗粒。默认在 200 × 200 像素区域预览，确认后切到最终输出。",
    "E13.03": "先选杂色源图层。查看源与目标上的取样方框，调整补偿现有杂色和通道强度，再切换最终输出。",
    "E13.02": "在纯色或素材层上生成纹理。给演化打帧，纹理会随图层缩放。",
    "E01.00": "仅倒放声音，画面时间不变。",
    "E01.09": "在无声图层上合成音调。已有声音时替换输入音频。",
    "E09.02": "选择带声音的图层作为采样源，调节频率范围与显示方式。",
    "E09.03": "从合成内带声音的图层读取实际采样，显示振幅随时间的变化。",
    "E09.20": "按源像素寻找与填充点相连的区域。采样不含上游特效。",
    "E19.01": "在视频或独立画面的预合成上使用，前后各最多采样五帧。",
    "E19.02": "最多八个残影。要对位置动画取样，请先将动画放入独立画面的预合成。",
    "E19.06": "选择另一图层作时间置换图，由九个时间位置插值。",
    "E21.00": "选择本地颜色查找表文件。查找表会保存在工程中。",
}


@lru_cache(maxsize=None)
def hint(code):
    if code in PARTIAL:
        return PARTIAL[code]
    if code in TIPS:
        return TIPS[code]
    if code.startswith("E00."):
        return "选择含对应通道的 EXR 图像或序列。保持源文件可读。"
    if code in VECTORS:
        return "创建独立的形状图层，进入合成后可继续调整形状和动画。"
    if code in TRIM:
        return "选择有路径的平面形状层，在图层的入点或出点生成修剪动画。"
    if code in CONTROLLERS:
        return "在效果控件中创建可绑定的控制参数。"
    if code in AUDIO:
        return "在音轨上处理立体声。改变参数后会重新计算这条音轨。"
    if code in LETTER_FX:
        return "在合成里生成可编辑的文字。"
    if code.startswith("P") and 15 <= int(code[1:3]) <= 32:
        return "选中文字层，以当前时间为起点应用动画预设。"
    if code in LETTER_PRESETS or code in TEXT_PRESETS:
        return "在文字图层上使用。文字内容和动画可以继续编辑。"
    if code in SIMULATION:
        return "在图层上生成模拟效果。调整后可在时间轴里预览。"
    if code.startswith("P"):
        return "应用到选中的图层，可在时间轴和效果控件中调整。"
    if code.startswith("E19."):
        return "使用视频或有内部动画的独立预合成，音轨保持原有时间。"
    if code.startswith("E10."):
        return "在全景图像或视频上使用。"
    if code in SPATIAL:
        return "选择平面图层，调整纹理坐标以改变画面。"
    return "应用到选中的图层。可在效果控件中修改参数、添加关键帧。"


@lru_cache(maxsize=2)
def statistics(prefix):
    states = [status(code) for code in RECORDS if code.startswith(prefix)]
    return {s: states.count(s) for s in ("可用", "近似", "部分", "待实现")}


@lru_cache(maxsize=None)
def search_text(code):
    item = RECORDS[code]
    category = item.category
    if code[:3] in {"P00", "P01", "P02"}:
        category += " Adobe Express"
    return normalize(
        " ".join(
            [
                category,
                item.label,
                item.alias,
                OFFICIAL_EN.get(code, ""),
                OFFICIAL_ZH.get(code, ""),
                ALIASES.get(code, ""),
                code,
            ]
        )
    )


def status(code):
    if code in PARTIAL and (code in FX or code == "E05.00"):
        return "部分"
    if code in TRIM:
        return "近似"
    if (
        code in VECTORS
        or code in CONTROLLERS
        or code in LETTER_PRESETS
        or code in BEHAVIOR
        or code in MOTION_PRESETS
    ):
        return "近似"
    if code in AUDIO:
        return "可用" if code == "E01.00" else "近似"
    if code in FX:
        return "近似"
    if any(code in d for d in (ANIM, SHADER_PRESETS, MASK_PRESETS, TRANSITIONS, TEXT_PRESETS)):
        return "近似"
    return "待实现"


@lru_cache(maxsize=2)
def coverage(prefix):
    records = [key for key in RECORDS if key.startswith(prefix)]
    return sum(status(code) != "待实现" for code in records), len(records)


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


@lru_cache(maxsize=80)
def search(tab, query="", all_items=False):
    terms = [word for word in map(normalize, query.split()) if word]
    for_preset = tab == "PRESET"
    result = []
    for code, item in RECORDS.items():
        if code.startswith("P") != for_preset:
            continue
        if not all_items and not query and status(code) == "待实现":
            continue
        if terms and not all(term in search_text(code) for term in terms):
            continue
        result.append(item)
    return tuple(result)


def apply(scene, row, code):
    from . import materials

    if code == "E05.00":
        from . import cineware

        return cineware.apply(scene, row, False)
    if status(code) == "待实现":
        raise ValueError("该项目仍待实现")
    if code in TRIM:
        from . import trim

        return trim.apply(scene, row, code)
    if code in MOTION_PRESETS:
        if not row or not row.obj or row.locked:
            raise ValueError("请先选中未锁定的画面图层")
        from . import time_motion

        return time_motion.apply(scene, row, code)
    if code in BEHAVIOR:
        from . import markers

        return markers.apply(scene, row, code)
    if code in LETTER_PRESETS or code in LETTER_FX:
        from . import lettering

        return lettering.apply(scene, row, code)
    if code in CONTROLLERS:
        from . import expressions

        return expressions.apply(scene, row, code)
    if code in VECTORS:
        from . import vector_art

        return vector_art.apply(scene, row, code)
    if code in AUDIO:
        from . import audiofx

        return audiofx.add(scene, row, code)
    if code in FX:
        kind = FX[code]
        return materials.add(row.obj, kind)
    if code in TEXT_PRESETS:
        from . import text_motion

        return text_motion.apply(scene, row, code)
    if code in ANIM:
        from . import presets

        return presets.apply(scene, row, code)
    if code in MASK_PRESETS:
        from . import scoop

        return scoop.apply(scene, row, code)
    if code in SHADER_PRESETS or code in TRANSITIONS:
        from . import looks

        return looks.apply(scene, row, code)
    raise ValueError("当前图层不支持这个预设")
