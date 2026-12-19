# Blender AE 中文试用版

**0.1.0 · 仅适配 Blender 5.3.x**　用同一条图层时间轴编辑分层插画、图片、视频、音频和三维物体。预览使用 Blender 的真实三维视图，新合成默认采用 EEVEE、标准视图变换、透明背景和 0.75 像素滤镜宽度。位置沿用 Blender 的米制单位和 XYZ 坐标。

![Blender 5.3.1 中文界面，调整选中图层的四个角](docs/边角定位.png)

[空白合成](docs/空白合成.png) · [可编辑示例](docs/工作区.png) · [投影控件](docs/投影.png) · [AE 与 Blender 的实渲对照](docs/图层效果实测.html)

## 直接打开

在 Windows 上双击 [启动 Blender AE.cmd](启动%20Blender%20AE.cmd)。需要已安装的 Blender 5.3 和 PowerShell 7。本机已经具备这两项。启动器直接加载项目源码，在单独的 Blender 进程中启用简体中文，使用项目下的独立配置目录，不改平时的启动文件。

- 默认打开空白合成。点「打开示例」可以载入 6 秒的《引力之间》。按空格播放。选中「环形体」，按 P 展开位置，左右拖动蓝色数值，也可以点一下直接输入数字，按回车确认。
- 从「项目」中新建合成，或按 Ctrl + K 设置当前合成。建议在导入音视频之前设好帧率。直接从资源管理器把素材拖到时间轴或项目面板，或按 Ctrl + I 选择文件。每个素材从播放头所在帧开始，独占一行。
- 用 Ctrl + Shift + S 另存为 `.blend`，之后可把它拖到启动器上打开。普通图片、音频、视频仍引用原文件，请保留素材路径。示例使用 Windows 系统字体，换电脑时需有对应字体。
- 已有 Blender 工程也可以拖到启动器。普通工程只会打开，点顶栏「Blender AE → 使用当前场景」才会把已有物体纳入时间轴。此操作会给可用的可见性通道加驱动，建议先另存副本。移出这类原始图层时保留物体。

也可以直接安装 [扩展压缩包](dist/blender_ae-0.1.0.zip)。在 Blender 5.3 的「编辑 → 偏好设置」中选择「从磁盘安装」，选中 ZIP 并启用。回到布局工作区，点顶栏「Blender AE」，或按 F3 搜索「打开 Blender AE」。扩展自绘面板使用中文，Blender 自带的窗口、对话框按钮和节点编辑器沿用你的原生界面语言。要让这些区域也显示中文，可用上面的启动器，或在界面偏好中选择「简体中文」。

## 最常用的操作

| 想做什么 | 操作 |
| --- | --- |
| 预览与观察 | 空格播放或暂停。预览中按住中键环绕，按小键盘 0 或点「摄像机视图」回到相机。按 ~ 最大化或还原鼠标所在区域 |
| 移动、裁剪与排序 | 拖动色条中部平移整层和关键帧，拖边缘只改入点或出点。拖图层名调整顺序。真实三维遮挡由相机和空间位置决定 |
| 调节时长 | 点图层「伸缩」列的百分比，200% 会把时长变成两倍。右键视频或预合成可启用「时间重映射」 |
| 选择与设置 | Ctrl 单击增减选择，Shift 单击连续选择。右键「图层设置」更名、调整父级、混合模式或轨道遮罩 |
| 展开属性 | P 位置、S 缩放、R 旋转、A 锚点、T 不透明度。Shift 加属性键可同时展开。U 查看已打帧属性，E 查看效果，M 查看蒙版 |
| 调节参数 | 左右拖动，Shift 微调，Ctrl 加大步长。单击直接输入，回车确认，Esc 取消。控件过多时在面板内滚动 |
| 动画开关 | 点秒表开启整组动画，点 X、Y、Z 可单独开关。已有动画时改值会自动打帧。关闭秒表会清除对应动画，误操作可 Ctrl + Z 撤销 |
| 编辑关键帧 | 单击菱形在当前帧添加或移除关键帧。Shift 单击多选，拖动改时间，F9 缓动，右键可切换线性或保持 |
| 复制、分割、预合成 | Ctrl + D、Ctrl + Shift + D、Ctrl + Shift + C。复制后的普通图层可以独立修改。多个预合成副本共用内部内容，各有自己的外部时间和变换 |
| 定位时间 | 左右方向键逐帧，B 和 N 设置播放范围。方括号键对齐入点和末帧，加 Alt 则裁剪。时间轴内 Ctrl 加滚轮缩放，中键拖动平移，Home 适配 |
| 创建与编辑 | Ctrl + Y 新建纯色层，Ctrl + K 打开合成设置。「新建图层」里还有形状、文字、空对象、摄像机、灯光、力场、调整图层和几何节点 |

## 试一遍手部动画

1. 导入含手掌、手指或袖口的分层 RGB PSD。选中要一起动的图层，按 Ctrl + Shift + C。对话框提示「独立画面，可直接打图钉」时，可以按下列步骤操作。
2. 选中预合成，点时间轴上方「图钉」，在预览里依次点击手腕和指尖。把播放头向后移，拖动指尖的图钉，手腕保留在原位。按 Esc 退出工具，空格播放。
3. 双击预合成进入内部，改完点「上级合成」返回。需要单独修图时，可右键 PSD 图层，选「从原 PSD 更新同源图层」。只替换能匹配且边界没变的图层像素，保留动画。
4. 需要裁出一块图像时，选「钢笔蒙版」。单击落下角点，按住拖动拉出贝塞尔曲线手柄。画好至少三个点后按回车或点击起点闭合。拖顶点或金色手柄修改轮廓，按 M 展开顶点、手柄、羽化、扩张和反转参数。需要动画时点对应秒表。
5. 钢笔模式下按住 Shift 单击另起一条路径。Shift + 回车完成开放路径，只保留轮廓，不裁切图像。按 M 后在「当前蒙版」切换，右键图层可移除当前或全部蒙版。「模式」支持无、相加、相减、交集、变亮、变暗和差值。

## 直接对图层加效果

打开右侧「效果和预设」，搜索中文名或英文名。双击加到选中层，或把效果拖到时间轴的目标层。左侧「效果控件」中点秒表可打帧。调节数量时可以左右拖动数值，点选框切换开关，带三角的参数点开选择。

- **边角定位**　把效果拖到图片、视频、PSD 图层、纯色层、平面形状或独立画面预合成。在合成预览里拖动四个方块。回车完成，按 Esc 退出，拖动时按 Esc 撤回这一次移动。在左侧点「调整四角」重新进入。四角以原始图层为范围，坐标以图层中心为原点，沿用 Blender 的米和 Y 轴向上。每个角有独立的 X、Y 和秒表。
- **投影**　按所选层的透明轮廓和蒙版生成阴影。默认黑色、不透明度 50%、方向 135°、距离 5 像素、柔和度 0。「仅阴影」保留阴影并隐藏原图。不会多出时间轴图层。矩形素材的投影会在需要时扩展可见范围。非矩形物体另用几何节点生成阴影。
- **高斯模糊**　在左侧增大「模糊度」，可以只模糊所选图层。初始值是 0。默认「重复边缘像素」开启。模糊、锐化、抠像等使用材质节点在原图层上计算。只有明确选择「调整图层」时才使用场景合成器。

[实测报告](docs/图层效果实测.html)包括两套程序输出的八组原始 PNG、差值、参数以及测试条件。可下载或从本地直接打开。AE 23.6 安装目录里的 `Corner_Pin.aex` 和 `Drop_Shadow.aex` 是已编译文件。项目使用普通图层的 API 观测结果、原始测试画面和 [Adobe 的扭曲效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/distort-effects.html)、[透视效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/perspective-effects.html)、[模糊和锐化说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/blur-sharpen-effects.html)做独立实现。运行插件、构建和回归测试都不启动 AE。

## 颜色查找表与滤镜

双击「应用颜色 LUT」会打开文件选择器。支持 .cube、.3dl、.look 和 .csp。重新选择时点效果控件里的「选择 LUT」。使用 Blender 5.3 自带的 OpenColorIO 读取文件，在 0 到 1 的区间生成 64³ 个浮点采样并打包进 .blend。可以选 sRGB 或线性取样，超范围输入和突变曲线可能与原始查找表有差别。「PS 任意映射」读取 1、3、4 通道的 8 位 .amp，支持相位和 Alpha。Cineon 采用 [10 位对数转换](https://colour.readthedocs.io/en/latest/generated/colour.models.log_encoding_Cineon.html)，默认黑场 95，白场 685。

参照 [Adobe 实用工具](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/utility-effects.html)、[颜色校正](https://helpx.adobe.com/after-effects/desktop/adjust-colors/work-with-color-correction-effects/color-correction-effects.html)和[风格化效果](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/stylize-effects.html)。「范围扩散」放在模糊前面，给矩形素材的滤镜增加透明边界。「中间值」和旧版按九个采样点近似，半径大时与完整邻域计算有差别。「吸管填充」以图层中心为原点取样。「杂色 HLS 自动」和「闪光灯」跟随图层时间。

## 引用另一图层

例如把「设置遮罩」加在前景上，在「从图层获取遮罩」选择另一张图片，再选 Alpha、明亮度或其他通道。引用普通图层不会移动、隐藏或重新排序它。图层不在画面内也能提供遮罩。按 [Adobe 的输入说明](https://helpx.adobe.com/after-effects/desktop/work-with-compositions/precomposing-and-nesting/precomposing-nesting-pre-rendering.html)，可以选择「源」「蒙版」或「效果和蒙版」。源指变换前的画面，控制层自身的位置、缩放和不透明度不参与取样。

参考 [通道效果](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/channel-effects.html)、[差值遮罩](https://helpx.adobe.com/after-effects/desktop/animate-in-after-effects/work-with-keying-effects/keying-effects.html)、[纹理化](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/stylize-effects.html)和 [CC Composite](https://cycorefx.com/downloads/cfx_hd_std/CycoreFX%201.6%20Manual.pdf#page=9) 独立实现。「设置通道」允许四个来源独立选择。置换图、复合模糊等支持图片、视频、分层素材、纯色和独立画面预合成作为来源。几何变形、三维灯光及最终合成结果未包含在跨层取样中。部分模式和色彩运算为近似。

## 变形和切点

搜索「贝塞尔曲线变形」或「网格变形」。在合成窗口拖动蓝色顶点和黄色切点，按住 Shift 可以多选顶点。按回车结束，点效果控件里的「调整曲线」或「调整网格」继续。左侧可单独给顶点或切线打关键帧。

参照 [Adobe 扭曲效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/distort-effects.html)，用几何节点实现三次 Coons 曲面。贝塞尔曲线变形有 4 个顶点、8 个独立切点。网格变形默认 4 × 4，点 [行列数](docs/网格变形.png) 可以调整至 31 × 31。切线值是相对顶点的偏移。改行列数会重新采样曲面，动画按原关键帧时刻重新线性插值，细节和缓动可能变化。品质控制网格细分，弹性为独立近似。

「液化」支持向前推、湍流、顺时针和逆时针旋转、凹陷、膨胀、转移、反射、仿制和重建。Alt 单击为仿制取样，Esc 取消当前笔触。已有闭合蒙版时可选择「冻结区域蒙版」。形变存储为 129 × 129 个位移样本，用「扭曲百分比」及「扭曲网格位移」打帧。画笔设置影响下一笔，重建目前支持恢复原状。

## 表达式控制

新建空对象，搜索「滑块控制」并添加。右键单击其他图层的数值，选择「空对象 · 滑块控制」。紫色数值表示已关联，点它可改选或解除。同一滑块可以带动多层，滑块打关键帧后各层随动。旋转输入度数，缩放和不透明度输入百分数。右键 XYZ 中的一个值仅关联该轴，右键秒表则关联整组。

[八种表达式控制](https://helpx.adobe.com/after-effects/desktop/work-with-expressions/expression-controls/expression-controls.html)通过 Blender 驱动实现。控件右上角的设置按钮可以重命名、编辑下拉菜单项。「图层控制」用来跟随选定层的同种变换。可在动画预设里搜索「随机整数」「波形值生成器」「分离 XYZ 比例」「分离 XYZ 位置」。不执行 AE 脚本，不支持粘贴任意 AE 表达式。声音离线处理参数、时间重映射与图层选择器暂不支持关联。

## 形状预设

选择「动画预设」，搜索「形状」，可以按缩略图查找 [62 个可编辑图案](docs/形状预设.png)。无选择时双击「模拟时钟」可创建一个形状层，见[实际操作界面](docs/模拟时钟.png)。选中已有的平面形状层或纯色层时，第一次应用会用几何节点生成该层的新外观，关闭效果可查看原始形状。已经带有这类形状内容时再次应用会新建一层。

[形状路径、填充和描边](https://helpx.adobe.com/uk/after-effects/desktop/drawing-painting-and-paths/vector-graphics-and-raster-images/overview-shape-layers-paths-vector.html)用 Blender 几何节点重新绘制。动画图案用「进度」控制，时钟用「时间（秒）」控制。图表可逐项改数值，齿轮可改齿数和内孔。文字框可改尺寸，目前需手动与文字对齐。

## 文字动画

- 「基本文本」「路径文本」「数字」「时间码」可以直接加在普通画面图层上。点「编辑文字」修改内容与字体。路径支持贝塞尔曲线、直线和圆形。点「调整路径」后可直接拖动顶点与切点。选择「在原始图像上合成」可以保留下方图像。
- 在文字层搜索「计数器」或「时间码」等预设。图层时间跟随移动和伸缩，合成时间始终跟随合成。参照 [Adobe 文字效果说明](https://helpx.adobe.com/after-effects/desktop/add-text/text-effects/text-effects.html)和[旧版效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/obsolete-effects.html)实现。日期按天数计算，不读取系统实时时钟和视频内嵌时间码。路径排版、文字材质和不同语言的日期样式存在差异。

在「新建图层 → 文字图层」输入文字，选中它并把播放头放到动画开始处。在右侧切换到「动画预设」，搜索「打字机」「字符落入」或「解码淡入」，双击或拖到文字层。按 U 可拖开两个「进度」关键帧来调节时长。动画仍在同一层上，改文字时保留排版和动画。

文字动画在几何节点里按字形、词或行处理。依据 [Adobe 文字动画器和范围选择器说明](https://helpx.adobe.com/after-effects/desktop/animating-text/text-animation/animating-text.html) 与随附预设中可读取的参数，区分了「打字机」计入空格、「字符落入」忽略空格并移动位置、「字符淡化上升」仅改变透明度等行为。复杂路径、变化曲线、字符替换和分词使用独立的近似实现。解码时使用英文和数字作为过渡字符。支持普通横排文字，暂不保留逐字符字体样式、挤出与倒角。

## 音频效果

导入音频或带声音的视频，搜索「倒放」「延迟」「参数均衡」「混响」等，在「效果控件」里切换、排序和调参。按 E 展开参数，按 U 查看动画。「音调」可以直接加到无声图层。选择「动画预设」中的「忙音」或「拨号音」，即可生成可调的声音。合成双音只播放音频。

这 10 个效果按 [Adobe 音频效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/audio-effects.html) 独立实现。使用 48 kHz 立体声，处理结果以 16 位 PCM 装入工程，删除最后一个效果可恢复原声。生成音调时替换原声，视频画面顺序不受倒放音频影响。参数编辑结束时重新计算该音轨，长音频会增加等待时间、内存和工程体积。均衡、混响和调制的算法及音色与 AE 存在差异。

在画面图层上添加「音频频谱」或「音频波形」后，选择「音频图层」。按 [Adobe 生成效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/generate-effects.html)，引用普通音频、视频时分析原声。要显示处理后的声音，先把声音预合成，再选择该预合成。当前支持直线起终点、数字、模拟线条和模拟点，未支持沿任意蒙版路径绘制。每帧最多显示 1024 个频带或样本，超过 8192 帧的图层按间隔取样。

## 斜面、透视和表面光照

在带透明轮廓的素材上，「斜面 Alpha」沿轮廓打光，「边缘斜面」只处理素材的矩形边界。「3D 眼镜」分别选择左、右视图，支持并排、上下、交错和分色。参照 [Adobe 透视效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/perspective-effects.html)。

「CC 球体」和「CC 圆柱体」使用经纬和圆柱投影，可选择完整、外侧或内侧。「CC 环境」支持球面、光照探针和垂直十字。「CC 玻璃」「CC 塑料」可以另选凹凸源图层。参照 [CycoreFX HD 手册](https://www.cycorefx.com/downloads/cfx_hd_std/CycoreFX%20HD%201.8.9%20Manual.pdf)的功能说明，在素材平面内独立实现。球体和圆柱采用正交投影和内置光源，环境跟随相机旋转，水平视角独立设置。不会自动改动物体网格与全局灯光。

## 图像预设

「开花」「抠像」「降低 DV 色块阻塞量」等会添加可单独编辑的效果。「插入视频」还会修改图层的位置和缩放，使用前请留意已有的变换动画。堆叠投影保留三组颜色、方向、距离和独立不透明度，在同一节点组内计算，避免多次嵌套模糊。「汲取蒙版」用四道可调的动态透明边界近似，未生成四条钢笔路径。手绘的变化按图层时间分步更新。

## 残影、时间和运动

「残影」直接读取视频的前后帧，可调正负时间、数量、起始强度、衰减和七种运算。若动画来自图层的位置，请先把动画放进独立画面的预合成，再给外层加残影。普通静帧自身没有帧间运动。这样可以分别控制物体运动和它的残影。详见 [Adobe 时间效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/time-effects.html)。

- 视频使用多个独立的图像时间偏移，独立画面预合成使用各自的动画时间曲线。图层上的时钟参数可以直接拖动、输入和打帧。预合成内部的位置和颜色可以跨帧取样，外层先前效果的动画按当前时刻计算。时间效果不会改变音轨。
- 「残影」最多 8 个，「CC 宽泛时间」前后各最多 5 帧，时间置换使用 9 个时间位置插值。颜色稳定器可手动设置参考帧。「像素运动模糊」「时间扭曲」的像素运动、果冻效应修复和摄像机抖动消除使用局部亮度梯度估计，适合小位移。高速运动、遮挡或镜头切换时可能出现重影。参照 [Adobe 模糊和锐化](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/blur-sharpen-effects.html)及[颜色校正说明](https://helpx.adobe.com/after-effects/desktop/adjust-colors/work-with-color-correction-effects/color-correction-effects.html)。

## 取色与颜色校正

图片、PSD 或纯色层搜索「样本图像表达式」，给中心点和半径打帧，再把其他颜色参数关联到它。按像素覆盖面积和透明度计算平均颜色，读取原始图像，暂不包含视频、蒙版和上游效果。希望用另一层的整体色调时，可改用「颜色链接」。

「自动颜色」「自动对比度」「自动色阶」「色调均化」与「颜色链接」按[颜色校正效果说明](https://helpx.adobe.com/after-effects/desktop/adjust-colors/work-with-color-correction-effects/color-correction-effects.html)实现。为保持动态预览，使用 16 至 30 个分布采样点估计颜色统计，细小色块可能漏采。视频的瞬时平滑增加前后两个时间样本。「CC 内核」可编辑九个系数和除数。「Lumetri 颜色」覆盖基本校正、创意、曲线、分区色彩、HSL 辅助和晕影。RGB 曲线在节点编辑器内调整，原厂外观库和自动匹配尚未接入。

## 沉浸式视频

12 种 VR 效果参照 [Adobe 沉浸式视频说明](https://helpx.adobe.com/after-effects/desktop/immersive-video-and-vr/immersive-video-effects/vr-effects.html)实现。先选单眼、上下或并排布局，再调整水平、垂直视场。模糊、降噪、发光、锐化在球面方向上邻域取样。球面旋转可反转，平面投影区分源旋转和投影旋转。

为避免左右眼在经度接缝处混色，VR 素材图像取样使用最近邻，放大时可能出现锯齿。转换器支持等距柱状、全天幕鱼眼、球形贴图、水平与垂直十字立方体、透视平面。输出仍占当前图层范围，需自己指定目标合成的宽高比。

## 闪电、纹理和分形

- 选普通图层添加「高级闪电」，调整「源点」和「方向」，给「传导率状态」打帧。默认只输出闪电，可勾选「在原始图像上合成」。旧版「闪电」会随图层时间自动跳动。放电分支和 Alpha 障碍使用局部近似，分叉数量有限。
- 「分形」用可编辑的复数迭代节点生成曼德布罗特和朱莉娅图形，支持二次、三次和反向映射，最多 48 次。「CC 光线缩放 2.5」与「CC 光束」用 18 个位置取样，「CC 线状穿梭」按经纬交叠模拟。
- 「背景」分类和「合成纹理」分类的预设均有独立实现。幻影、电路、扭曲闪电等会写入分形杂色、颜色和关键帧。小图层会按尺寸缩小纹理。电路对程序纹理用相邻差分提取边缘，部分预设省略二次模糊或辉光，纹理和配色无法逐像素一致。

## 贴图扭曲和局部修补

在图层上使用「CC 矢量模糊」「CC 融化」「CC 像素溶解」可选择另一层提供矢量、轮廓或颜色分布。贴图柔和度用九点估计，放得很大时会显出离散采样。「CC 翻页」按卷曲纸张反算前后两面，支持纸色或其他图层。范围受本层矩形限制。「CC 简单去除钢丝」沿两点间的线段淡出、取其他帧或从两侧插值。静止图片没有其他可借用的帧。

## 过渡和背面图层

「卡片擦除」「CC 玻璃擦除」「CC 扭曲」和「CC 溶解」可选「无」来露出时间轴下层，也可选本图层或另一图层。删除被引用的图层后回到「无」。卡片擦除在图层内投影每个小格，格子之间不作三维碰撞或投影，也不调用全局灯光。三种卡片预设可调行列、翻转顺序和抖动。CC 图像擦除用指定通道及手动柔和度，不估计自适应运动模糊。

## 在蒙版路径上绘制和变形

- 「描边」按路径弧长处理开始、结束及笔刷间距。选择单条路径、全部蒙版或依次绘制。钢笔路径可在添加效果前后绘制。选择「在透明背景上」只保留笔迹，「显示原始图像」让图层沿笔迹出现。涂写根据路径和角度生成手绘排线。勾画用路径弧长制作跑灯，选图像轮廓时用局部阈值和极角估算，凹形物体、孔洞及多轮廓的灯距可能不均匀。
- [涂抹和改变形状](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/distort-effects.html)用闭合路径控制变形。先画边界、再画源、最后画目标，按 M 逐条把蒙版模式设为「无」。改变形状也可只画源和目标。两条路径从对应位置起笔并按相同方向画，效果更稳定。按 12 个轮廓点拟合，未提供逐点手动对应。
- [内部/外部键](https://helpx.adobe.com/after-effects/desktop/animate-in-after-effects/work-with-keying-effects/keying-effects.html)可用单圈和半径，或内外两圈。蒙版模式同样设为「无」。对边界两侧取样，估算前景颜色及透明度，细发丝和半透明物体有局限。
- 「效果控件」里以米为单位的平面定位参数可点右侧十字图标，直接在预览中单击或拖动，秒表开启后会按帧记录。回车完成，拖动期间按 Esc 撤销该次变化。

## 绘画与填充

在图层的效果控件里给“画笔位置”打关键帧，写入和 CC 喷胶枪会按图层时间留下笔迹。可以倒放、跳帧或只保留最近几秒，复制后单独修改。写入可选择保留落笔时的颜色和大小。笔迹采用最多 28 段的曲线采样，转折特别密集时会简化。

油漆桶在图片、PSD 分层、视频或纯色层的原始像素上，以填充点为起点按上下左右查找相连区域。可以用“查看阈值”检查匹配范围，再调整描边、扩展或羽化。视频取样遵循图层伸缩和时间重映射，不包含上游特效。参数对照 [Adobe 生成效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/generate-effects.html)。

## 放大与颗粒匹配

“保留细节放大”在当前图层的像素网格上重建细节，可用“适合宽度”“适合高度”设置缩放并保留对象的三维变换。放大时可以减噪，选择双线性或双三次 Alpha 插值。重建方式为预乘颜色的双三次插值和高频增强。

“匹配颗粒”选择时间轴中的杂色源图层，在目标入点读取双方原始图片或视频帧，估计 36 个区域的噪声强度和通道相关性。补偿已有颗粒后只增加缺少的部分，不做降噪。样本采用固定网格，源图层在目标入点尚未开始、已经结束或采样区域透明时跳过采样。可查看杂色样本、补偿样本和局部预览。算法为独立实现，参数对照 [Adobe 扭曲效果](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/distort-effects.html)和[杂色与颗粒](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/noise-grain-effects.html)。

视频像素分析通过 [FFmpeg libavfilter](https://ffmpeg.org/doxygen/8.0/group__lavfi.html) 读取 Blender 5.3 安装目录自带的动态库，使用本地文件解码，保留两个解码器，回拖时从片头重新定位。实测平台为 Windows 上的 Blender 5.3.1。没有单独提供这些动态库的发行版无法使用视频像素分析，图片处理不依赖它。

## EXR 素材与 3D 通道

导入多通道或多部分 EXR 会读取合成图。导入文件时勾选“EXR 序列”并选首帧，从该帧连续读取到编号中断为止。多选首尾两张可指定区间。序列按合成帧率导入，支持独立的图层伸缩和时间重映射，需保留原目录及文件名。

在素材图层上添加 3D 通道提取、提取器、深度遮罩、景深、雾 3D、ID 遮罩、标识符或加密遮罩（Cryptomatte）。按文件内容列出通道，缺少相应渲染通道时会提示。ID 可按数值指定或在画面上拾取。加密遮罩可通过内嵌清单中的名字选择、追加和排除，保留交界像素的覆盖率。预览中“拾取位置”旁的十字按钮用于点选。操作对照 [Adobe 3D 通道说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/3d-channel-effects.html)。

支持常规 OpenEXR 和 Blender 多层渲染结果，暂不读取深度采样 Deep EXR、外部清单、RLA 或 RPF。切换通道或切换序列帧需从源文件读取数据。序列请保持分辨率和通道结构一致。

## 图层标记与合成标记

选择一层或多层，按小键盘 `*` 添加图层标记。没有选择时在标尺添加合成标记。也可以用图层右键菜单。按 `Alt + *`、双击标记或右击标记可填注释、位置、持续时间和标签颜色。单击定位，横拖移动，Esc 撤回当前拖动，Ctrl 单击删除。图层标记跟随移动和时间伸缩，复制图层后各自编辑。快捷键对照 [Adobe 键盘快捷键](https://helpx.adobe.com/after-effects/desktop/get-started/keyboard-shortcuts/keyboard-shortcuts-reference.html)。

不透明闪烁、缩放回弹、漏光的图层标记版按最近的标记触发，效果旁可直接添加标记。下层淡入从本图层入点到紧邻下层出点，下层淡出从紧邻下层入点到本层出点。修改层顺序和裁剪位置会重新计算。摆动斜切在普通图层效果内改变局部坐标，不改物体本身的三维旋转。

## 形状修剪与行为控件

在平面形状上使用“修剪路径”入场或离场预设，可以同时设置入场时长、离场时长和反向。默认只画描边，也可保留填充。形状按每条外轮廓单独修剪。合并移动和时间伸缩时，关键帧按源时间一起变换。

“强制锚点”按图层边界的九个位置驱动锚点 X 和 Y。形状和图片使用原始长宽，文字和形状预设可改变取样时间来重新取样。移除控件恢复原有关键帧。随机颜色按指定基色调整色相、饱和度和明度，波形值生成器可选正弦、三角、上升锯齿、下降锯齿和方波。参考 [Adobe 团队的行为预设介绍](https://community.adobe.com/questions-534/33-new-presets-for-numbers-shapes-more-314389)。

## 文字填充与描边

给文字图层叠加填充颜色擦除、脉冲描边、按行或按字摆动描边宽度、闪烁、阴影等预设。每个字保留独立的轮廓、颜色和透明度，取字母或汉字的实际外轮廓和内孔生成描边。可在同一层继续编辑原文或叠加其他文字动画。颜色、灯光与描边预设均为独立的近似重建。

图形文字预设可按比例将部分字形替换成圆点、线条、星号等，原文始终可编辑。需要保留整行文字时，打开「保留原文」，图形会在文字背后运动。调节「随机种子」「变化次数」「图形颜色」等参数可更换分布和节奏。

「按词模糊」「子弹头列车」「蒸发」等按字形或单词改变清晰度。可分别设置横向和纵向模糊，叠加后续动画仍按原来的字序。模糊用多重字形采样，长文本会自动限制总采样量。模糊量特别大时可能看见重影，可提高「采样数」改善，预览会变慢。

「文本 · 路径」下的 40 项预设用可编辑曲线按弧长排字。可调整「起始边距」「字距比例」「基线偏移」「路径宽度」「路径高度」，也可以关闭「随路径旋转」保持字形朝上。把「路径影响」调到零可还原排版。在节点编辑器的「路径控制点」内可以修改路径的实际坐标。运动曲线和样式为独立近似，未复制随附预设文件。

## 雨雪、气泡和水面涟漪

「CC 下雨」「CC 下雪」默认叠在所选图层上。关闭「与原始图像合成」只输出带透明度的雨雪。可调节景深、风力、摆动、地面高度和嵌入深度。「CC 气泡」按源图反射，支持向内或向外淡化。用「CC 细雨」在图片上生成扩散水纹。「CC 星爆」从图层网格取色，速度为负时后退。按 [CycoreFX HD 手册](https://www.cycorefx.com/downloads/cfx_hd_std/CycoreFX%20HD%201.8.9%20Manual.pdf)中的行为独立实现。数量和体积由多个深度上的程序纹理近似，较大的颗粒可能互相遮盖。

## 波形环境与焦散

1. 给纯色层添加「波形环境」。切换「高度图」与「线框预览」。可以启用两个波源，分别调节位置、形状、相位和频率。在「地面图层」选择黑白图，明亮的部分形成浅滩或阻挡水流的岸线。视频地面读取首帧原始像素。
2. 给池底图片加「焦散」。将「水面」指定为波形环境所在层，把「水面 · 输入」切到「效果和蒙版」。可以关掉波形层的眼睛。「底部」默认取当前层的源图。「天空」可另选图层。折射率为 1 时池底没有折射变形。
3. 按 [Adobe 模拟效果说明](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/simulation-effects.html)处理取样范围。焦散忽略作用层自身的蒙版及源 Alpha。波形环境采用有限差分计算传播和反射，长边最多 384 个采样点。缓存仅在内存中，回拖或修改较早的关键帧可能触发重算。焦散通过波高的一阶和二阶变化估算折射和聚光。

## 卡片、滚珠和像素碎片

- 给图片、视频或纯色层加「卡片动画」，选择背面图层。可把一张灰度图设为「渐变图层 1」，将 X 旋转来源设为「强度 1」，给旋转倍增打帧。每张卡按中心像素取值，白色正转、灰色不转、黑色反转。可选两张控制图、各轴来源、倍增、偏移和变换顺序。
- 「CC 滚珠操作」只从完全不透明的区域取色生成球体。支持散射运动、扭曲、按颜色置换和球面化。球面化时置换值 100 表示完全包成球面。为控制几何开销，网格约有 2.4 万个球的上限。「CC 像素多边形」可在方块、三角碎片以及纹理和单色间切换，网格间距是初始参数。
- 三项均用几何节点，在合成相机下旋转和投影。使用原始图层颜色或图像像素，暂未纳入取色源的效果和蒙版。参考 [Adobe 卡片动画](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/simulation-effects.html)和 [Cycore FX HD 手册](https://www.cycorefx.com/downloads/cfx_hd_std/CycoreFX%20HD%201.8.9%20Manual.pdf)。

## 效果目录与实现范围

[官方效果列表](https://helpx.adobe.com/cn/after-effects/desktop/apply-effects-and-animation-presets/effects-and-animation-presets/effect-list.html)和[动画预设概述](https://helpx.adobe.com/cn/after-effects/desktop/apply-effects-and-animation-presets/effects-and-animation-presets/effects-animation-presets-overview.html)用于整理离线中英文索引。当前索引包含 290 个效果和 687 项动画预设。已接入 278 个效果、687 项动画预设。计数包括标为「近似」的实现。默认隐藏「待实现」，可搜索或点「显示待实现」查看。名称相同不代表能够导入原厂工程、插件或预设文件。

- 「近似」表示用 Blender 节点或关键帧实现主要行为。参数集、抗锯齿、色彩空间、柔和度和跨帧处理可能与 AE 有差异。色彩配置文件转换支持线性 sRGB、sRGB 和两种伽马曲线。Keylight、降噪、遮罩优化和 CC 效果只覆盖部分功能。
- 平面图像的滤镜按 UV 采样。模型材质按表面纹理坐标计算，不会把整个三维物体的渲染轮廓转成像素。边角定位使用几何节点，和材质类滤镜分阶段计算。多层大范围滤镜叠用会增加 EEVEE 的着色器编译开销。
- 右侧动画控制区提供锚点对齐、错开图层和缓动曲线等本地工具。宽窗口可见。界面没有加载已有 AE 扩展面板或本机第三方效果。

## 效果与节点

查看 [效果控件截图](docs/效果控件.png) 和 [原生节点编辑截图](docs/节点编辑.png)。

- 按 Ctrl + Y 新建纯色层，从「效果和预设」拖入「分形杂色」。直接缩放图层，纹理跟随图层。要单独改变纹理大小，展开「变换」调「缩放」。在「演化」上打 0° 到 360° 的关键帧，展开「演化选项」勾选「循环演化」，设为 1 圈即可首尾衔接。默认为持续演化。
- [分形杂色](https://helpx.adobe.com/after-effects/desktop/apply-effects-and-animation-presets/list-of-effects/noise-grain-effects.html)按实测的 25 个参数组织控件。位置偏移以素材像素表示。17 种分形类型和 4 种插值均为近似算法。基础纹理、子纹理分别计算，细小的子纹理由 Blender 的分形噪波合并计算。首次使用或切换模式可能需要等着色器编译。
- 同一层的普通效果顺序串联。用上下箭头改变顺序，用眼睛暂时关闭。修改器有独立分区，按修改器顺序先处理模型。
- 点「编辑节点」进入对应节点组，也可以直接点「添加自制效果」。右侧切换为当前节点类型的分类列表。点击或拖入节点，完成接线后点「返回合成」。结构改变会标记「已编辑」，下方列出未连接的常用数值、颜色和向量。点色块调色，拖向量分量改值。几何节点组公开的同类参数也会在修改器下方显示。
- 「编辑材质」进入 Blender 原生材质节点。图片和视频默认不受灯光影响。模型可添加倒角、实体化、阵列、线框、细分、几何节点及基础物理效果。建模和复杂物理设置继续使用 Blender 原生工作区。

## 当前边界

- 时间轴的 ☀ 亮起时，预合成共享上级三维空间、相机和灯光。关闭时，支持条件内的图片、PSD、视频、矩形和纯色层会实时合成为一张能打图钉的画面。视频的选帧写到内部动画曲线，多个实例可分别伸缩，内部蒙版先于效果，图层不透明度最后应用。较长视频的时间曲线会增加工程大小，跨图层引用和多重嵌套时间效果仍有限制。含立体模型、复杂变形或自定义接线时，目前仅支持共享三维空间。外层独立画面的图钉和效果在共享模式下暂停显示。摄像机、调整图层和未烘焙的物理模拟需要留在主合成。
- 调整层目前固定在顶部，作用于完整画面。普通图层实现正常、正片叠底、滤色和相加。三维模型的实时混合模式依赖 EEVEE。透视摄像机可用未变形的图片、PSD、纯色、矩形或椭圆作轨道遮罩，支持透明度、亮度及其反转。
- 钢笔支持同层多条开放或闭合路径，曲线用对称手柄，每段曲线以 12 小段近似。图钉基于网格变形。PSD 导入读取 8 位和 16 位 RGB 栅格内容，导入后为 8 位图层图像。文字、智能对象、样式、剪贴及复杂混合还原程度有限。解析依据见 [Adobe PSD 文件格式说明](https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/)。
- 音频支持线性时间伸缩。开启非线性时间重映射后，相应声音会暂时静音。预览直接走 Blender 视口，帧率取决于硬件和场景，最终输出使用 Blender 原生渲染。
- 本版已在本机 Blender 5.3.1 验证。复杂生产工程建议先在副本中试用。

## 本地开发

源码在 `blender_ae/`，测试在 `tests/`。原来的讨论稿保留在 `design/`。项目使用本地 Git 仓库，构建产物放在 `dist/`。若 Blender 不在默认安装位置，可设置环境变量 `BLENDER_AE_EXE` 指向 5.3 的可执行文件。

```powershell
# 直接启动空白合成，改用 -Demo 可直接打开示例
pwsh.exe -NoLogo -NoProfile -File .\tools\Start-BlenderAE.ps1 -Blank
# 用 Blender 自带工具打包和校验
pwsh.exe -NoLogo -NoProfile -File .\tools\Build-BlenderAE.ps1
# 运行时间计算、真实渲染、工作区交互和独立安装测试
pwsh.exe -NoLogo -NoProfile -File .\tools\Test-BlenderAE.ps1
```

测试需要本机 Python 3、Blender 5.3 和可用的图形环境。可加 `-SkipUI` 跳过窗口测试，或加 `-Capture` 更新本文截图。测试会在项目的 `.work/` 下新建独立目录，结束后自动清理。

## 开源信息

项目采用 [GPL-3.0-or-later](blender_ae/LICENSE.txt)。`blender_ae/icons.dat` 收录 Blender Authors 的 Blender 5.3 界面图标，生成程序见 [tools/bake_icons.py](tools/bake_icons.py)。效果缩略图由本项目程序绘制。
