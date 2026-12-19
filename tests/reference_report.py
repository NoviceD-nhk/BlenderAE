"""Generate a single offline comparison sheet from unmodified AE and EEVEE PNGs."""

import base64
import csv
import html
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHOTS = {
    "start": ("原始图层", "蓝色背景上有一块 120 × 80 的橙色前景。合成为 320 × 180。"),
    "pin": ("边角定位", "将左上角从 (0, 0) 移至 (30, 15)，另外三个角保持原位。"),
    "cut": ("镂空蒙版", "从前景中减去 (40, 24) 到 (78, 54) 的矩形。"),
    "default": ("默认投影", "黑色，50% 不透明度，方向 135°，距离 5 像素，柔和度 0。"),
    "shadow": ("横向投影", "黑色，100% 不透明度，方向 90°，距离 16 像素。观察镂空处和外侧。"),
    "only": ("仅阴影", "保持投影参数，隐藏原图。"),
    "soft": ("柔和投影", "保持仅阴影，柔和度改为 12 像素。"),
    "blur": ("高斯模糊", "移除阴影，保留蒙版。模糊度 10，水平和垂直，重复边缘像素开启。"),
}


def prepare(work):
    with zipfile.ZipFile(HERE / "ae23_reference.zip") as source:
        for name in SHOTS:
            key = f"ref_{name}.png"
            (work / key).write_bytes(source.read(key))


def write(work, stats, version):
    buffer = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blender AE · 图层效果实测</title>
<style>
:root{font:15px/1.7 "Microsoft YaHei UI",sans-serif;background:#222;color:#d3d3d3;color-scheme:dark}
body{max-width:820px;margin:36px auto 64px;padding:0 18px}h1{margin:0;color:#fff;font-size:24px}h2{font-size:17px;margin:0 0 4px;color:#eee;font-weight:550}
header,section{border-bottom:1px solid #484848;padding:18px 0 22px}
p{margin:6px 0 12px;color:#bebebe}small{color:#a1a1a1;font-size:13px}
.row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
figure{margin:0}figcaption{margin:0 0 5px;color:#b8b8b8}img{display:block;width:100%;height:auto}
b{font-variant-numeric:tabular-nums;color:#77c0ff;font-weight:400}
details{margin-top:25px}summary{font-size:17px;color:#77c0ff;cursor:pointer}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{vertical-align:top;padding:8px 10px;text-align:left;border-bottom:1px solid #444}td:first-child{width:24%}code{color:#a6a6a6;overflow-wrap:anywhere}
</style><header><small>Blender AE　/　普通图层</small><h1>同一组参数，两边的实际输出</h1>
<p>左侧来自本机 After Effects 23.6 的临时工程，右侧由 Blender """
        + version
        + """ 使用 EEVEE 渲染。每组都只处理橙色前景。这里保留原始 PNG，可放大检查。</p>
<small>平均绝对差取 320 × 180 全图的 RGBA 通道。按 PNG 码值计算，范围为 0 到 1。背景面积大，平均值不能代表局部误差。两种引擎的抗锯齿、透明度混合和滤波细节会有差别。</small></header>"""
    ]
    for key, (title, note) in SHOTS.items():
        buffer.append(f"<section><h2>{title}</h2><p>{note}</p><div class='row'>")
        for prefix, program in (("ref", "After Effects"), ("layer", "Blender AE")):
            data = base64.b64encode((work / f"{prefix}_{key}.png").read_bytes()).decode("ascii")
            buffer.append(
                f"<figure><figcaption>{program}</figcaption><img width='320' height='180' alt='{program} {title}' src='data:image/png;base64,{data}'></figure>"
            )
        mean, high = stats[key]
        buffer.append(
            f"</div><small>平均绝对差 <b>{mean:.5f}</b>　单通道最大差 <b>{high:.4f}</b></small></section>"
        )
    buffer.append("""<details><summary>本机 AE 普通图层上的 36 项参数记录</summary>
<p>其中 35 项来自原先受限的效果，另含分形杂色。测试脚本逐项将效果添加到同一块普通纯色层，读取到的调整图层开关均为关闭。下表是脚本接口返回的原始数值，部分量纲和菜单序号与界面不同。例如投影的 127.5 对应 50%。这些记录用于核对参数和作用对象，未逐帧比对全部效果。</p>
<p>另一个待匹配项是颜色配置文件转换器。安装目录里的 ProfileToProfile.aex 标识为 ADBE ProfileToProfile，Adobe 文档确认它作用于图层。这次参数探测未取得它的值。</p>
<table><tr><th>效果</th><th>参数初值</th></tr>""")
    with (HERE / "ae23.tsv").open(encoding="utf8") as stream:
        rows = csv.reader(stream, delimiter="\t")
        next(rows)
        for code, name, identifier, adjust, params in rows:
            assert adjust == "false"
            buffer.append(
                f"<tr><td>{html.escape(name)}<br><code>{html.escape(identifier)}</code></td><td>{html.escape(params)}</td></tr>"
            )
    buffer.append("</table></details></html>")
    (work / "reference.html").write_text("\n".join(buffer), encoding="utf8")
