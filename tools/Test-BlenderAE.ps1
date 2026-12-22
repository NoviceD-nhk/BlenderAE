[CmdletBinding()]
param([string]$Executable, [switch]$SkipUI, [switch]$Capture)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\Blender.ps1"
$blender = Get-BlenderAEExecutable -Executable $Executable
$root = (Resolve-Path -LiteralPath (Split-Path -Path $PSScriptRoot -Parent)).Path
$base = Join-Path $root '.work'
$null = New-Item -ItemType Directory -Force -Path $base
$work = (New-Item -ItemType Directory -Path (Join-Path $base ('verify-' + [guid]::NewGuid().ToString('N')))).FullName
$env:BAE_TEST_DIR = $work
$env:BLENDER_USER_RESOURCES = Join-Path $work 'profile'
$env:BLENDER_USER_CONFIG = Join-Path $work 'profile\config'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TEMP = $work
$env:TMP = $work
$null = New-Item -ItemType Directory -Force -Path $env:BLENDER_USER_CONFIG
Push-Location -LiteralPath $root

function Invoke-BlenderAECheck {
    param([string]$Name, [string]$Expected, [switch]$Interactive)
    Write-Host "检查 $Name"
    $stdout = Join-Path $work "$Name.log"
    $stderr = Join-Path $work "$Name.err"
    $options = @('--factory-startup','--disable-autoexec','--python-exit-code','1','-t','6')
    if ($Name -eq 'entry') {
        # No simulated cursor or preset geometry. Use the same startup sequence
        # as the desktop launcher, including loading a saved workspace.
        $options += @('--no-window-focus','--python','tools/launch.py')
    } elseif ($Interactive) {
        $size = if ($Name -eq 'workspace') { @('1510', '930') } else { @('2546', '1461') }
        $options += @('--no-window-focus','--window-geometry','0','0') + $size + @('--enable-event-simulate')
    } else {
        $options += '-b'
    }
    $options += @('-P',"tests/${Name}_blender.py")
    if ($Name -eq 'entry') { $options += '--' }
    $proc = Start-Process -FilePath $blender -ArgumentList $options -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    # Cold shader compilation varies by GPU. Allow a running suite to report
    # further frames without spending the next test's timeout on earlier frames.
    $maxIdle = if ($Name -eq 'catalog') { 420 } else { 180 }
    $elapsed = [System.Diagnostics.Stopwatch]::StartNew()
    $lastProgress = 0
    $bytes = -1
    while (-not $proc.WaitForExit(5000)) {
        $length = (Get-Item -LiteralPath $stdout).Length
        if ($length -gt $bytes) {
            $lastProgress = $elapsed.Elapsed.TotalSeconds
            $bytes = $length
        }
        if ($elapsed.Elapsed.TotalSeconds -lt 900 -and $elapsed.Elapsed.TotalSeconds - $lastProgress -lt $maxIdle) {
            continue
        }
        # Only stop the isolated test process we just launched.
        $proc.Kill()
        $proc.WaitForExit()
        Write-Host (Get-Content -LiteralPath $stdout -Tail 16 | Out-String)
        Write-Host (Get-Content -LiteralPath $stderr -Tail 16 | Out-String)
        throw "验证超时 $Name"
    }
    $proc.WaitForExit()
    $log = [string](Get-Content -LiteralPath $stdout -Raw) + [string](Get-Content -LiteralPath $stderr -Raw)
    if ($proc.ExitCode -ne 0 -or -not $log.Contains($Expected) -or $log.Contains('Traceback (most recent call last)')) {
        Write-Host $log
        throw "检查未通过 $Name"
    }
    Write-Host "通过 $Name"
}

try {
    & "$PSScriptRoot\Build-BlenderAE.ps1" -Executable $blender
    python -B -m unittest discover -s tests -p 'test_*.py' -v
    if ($LASTEXITCODE -ne 0) { throw '时间换算未通过' }
    foreach ($name in @('core','nesting','media','depth','cmyk','psdpath','arms','pen','precision','folders','psdupdate','deform','puppet','dock','motionvalues','motionpresets','motionlinks','motionpaths','motionart','dockfocus','dockcolor','blending','modes','clipping','matte','native','lights','cameraplane','adjustment','adjuststack','physics','catalog','looks','layerfx','filters','stack','stackperf','text','fractal','audio','signal','vector','expressions','warp','references','photo','lettering','perspective','creative','temporal','optical','artmotion','framemix','colorfx','pixels','photometry','artstats','immersive','generators','flowfx','wipes','paths','maskfx','smear','flatmedia','flatstack','ink','fill','enhance','grain','exr','markers','trim','behavior','drivers','text_art','text_blur','text_ranges','text_tracks','weather','water','fragments','shatter','hair','particles','foam','playground','tracking','borders','rolling','objective','camera','cineware','projected','collapsed','multistage','audiotime','retime','mapclock','project','levels','keys','layers','effectmask','adfx','graph','basic_color','tonal','curves','lumetri','grade','secondary','multi','geomclip','cliptest','profiles','keylight','keymasks','spill','refine','denoise','adjustgrain')) {
        $expected = if ($name -eq 'blending') { 'BLEND PASS' } elseif ($name -eq 'adjustment') { 'ADJUST PASS' } else { $name.ToUpperInvariant()+' PASS' }
        Invoke-BlenderAECheck -Name $name -Expected $expected
    }
    Invoke-BlenderAECheck -Name 'shotrender' -Expected 'SHOTRENDER PASS'
    Invoke-BlenderAECheck -Name 'instances' -Expected 'INSTANCES PASS'
    Invoke-BlenderAECheck -Name 'scope' -Expected 'SCOPE PASS'
    Invoke-BlenderAECheck -Name 'shotgap' -Expected 'SHOTGAP PASS'
    Invoke-BlenderAECheck -Name 'beacon' -Expected 'BEACON PASS'
    Invoke-BlenderAECheck -Name 'shots' -Expected 'SHOTS PASS'
    Invoke-BlenderAECheck -Name 'nativegroups' -Expected 'NATIVEGROUPS PASS'
    Invoke-BlenderAECheck -Name 'shutter' -Expected 'SHUTTER PASS'
    Invoke-BlenderAECheck -Name 'layerspace' -Expected 'LAYERSPACE PASS'
    Invoke-BlenderAECheck -Name 'righelpers' -Expected 'RIGHELPERS PASS'
    Invoke-BlenderAECheck -Name 'receivelight' -Expected 'RECEIVELIGHT PASS'
    Invoke-BlenderAECheck -Name 'agent' -Expected 'AGENT PASS'
    Invoke-BlenderAECheck -Name 'nativepost_render' -Expected 'NATIVE_POST_RENDER PASS'
    if (-not $SkipUI) {
        Invoke-BlenderAECheck -Name 'selection3d' -Expected 'SELECTION3D PASS' -Interactive
        Invoke-BlenderAECheck -Name 'cameraui' -Expected 'CAMERAUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'shotui' -Expected 'SHOTUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'nativepost_ui' -Expected 'NATIVE_POST_UI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'nativepost_split' -Expected 'NATIVE_POST_SPLIT PASS' -Interactive
        Invoke-BlenderAECheck -Name 'entry' -Expected 'ENTRY PASS' -Interactive
        Invoke-BlenderAECheck -Name 'workspace' -Expected 'WORKSPACE PASS' -Interactive
        Invoke-BlenderAECheck -Name 'startup' -Expected 'STARTUP PASS' -Interactive
        Invoke-BlenderAECheck -Name 'viewer' -Expected 'VIEWER PASS' -Interactive
        Invoke-BlenderAECheck -Name 'mixui' -Expected 'MIXUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'cardcache' -Expected 'CARDCACHE PASS' -Interactive
        Invoke-BlenderAECheck -Name 'projectui' -Expected 'PROJECTUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'docktools' -Expected 'DOCKTOOLS PASS' -Interactive
        Invoke-BlenderAECheck -Name 'dockui' -Expected 'DOCKUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'puppetui' -Expected 'PUPPETUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'layoutsync' -Expected 'LAYOUTSYNC PASS' -Interactive
        Invoke-BlenderAECheck -Name 'nativegroupsui' -Expected 'NATIVEGROUPSUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'parentwire' -Expected 'PARENTWIRE PASS' -Interactive
        Invoke-BlenderAECheck -Name 'axisview' -Expected 'AXISVIEW PASS' -Interactive
        Invoke-BlenderAECheck -Name 'cameratoggle' -Expected 'CAMERA_TOGGLE PASS' -Interactive
        Invoke-BlenderAECheck -Name 'nullview' -Expected 'NULLVIEW PASS' -Interactive
        Invoke-BlenderAECheck -Name 'viewshading' -Expected 'VIEWSHADING PASS' -Interactive
        Invoke-BlenderAECheck -Name 'lightui' -Expected 'LIGHTUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'agentui' -Expected 'AGENTUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'pinrig' -Expected 'PINRIG PASS' -Interactive
        Invoke-BlenderAECheck -Name 'penui' -Expected 'PENUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'smearui' -Expected 'SMEARUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'maskui' -Expected 'MASKUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'keyview' -Expected 'KEYVIEW PASS' -Interactive
        Invoke-BlenderAECheck -Name 'trackui' -Expected 'TRACKUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'motionui' -Expected 'MOTIONUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'motionlayout' -Expected 'MOTIONLAYOUT PASS' -Interactive
        Invoke-BlenderAECheck -Name 'playbackui' -Expected 'PLAYBACKUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'nativeui_perf' -Expected 'NATIVE_UI_PERFORMANCE_PASS' -Interactive
        Invoke-BlenderAECheck -Name 'grainui' -Expected 'GRAINUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'tonalui' -Expected 'TONALUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'curvesui' -Expected 'CURVESUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'gradeui' -Expected 'GRADEUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'lumetriui' -Expected 'LUMETRIUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'hueui' -Expected 'HUEUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'presetsui' -Expected 'PRESETSUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'multiui' -Expected 'MULTIUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'propsui' -Expected 'PROPSUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'geomui' -Expected 'GEOMUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'stackui' -Expected 'STACKUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'profileui' -Expected 'PROFILEUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'eyedropper' -Expected 'EYEDROPPER PASS' -Interactive
        Invoke-BlenderAECheck -Name 'graphui' -Expected 'GRAPHUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'keysui' -Expected 'KEYSUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'inlineui' -Expected 'INLINEUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'quickfxui' -Expected 'QUICKFXUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'typeui' -Expected 'TYPEUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'characterui' -Expected 'CHARACTERUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'shutterui' -Expected 'SHUTTERUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'layerspaceui' -Expected 'LAYERSPACEUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'layersui' -Expected 'LAYERSUI PASS' -Interactive
        Invoke-BlenderAECheck -Name 'demo' -Expected 'DEMO PASS' -Interactive
        if ($Capture) {
            $null = New-Item -ItemType Directory -Force -Path "$root\docs"
            Copy-Item -LiteralPath "$work\demo.png" -Destination "$root\docs\工作区.png" -Force
            Copy-Item -LiteralPath "$work\desktop-launch.png" -Destination "$root\docs\桌面启动.png" -Force
            Copy-Item -LiteralPath "$work\start.png" -Destination "$root\docs\空白合成.png" -Force
            Copy-Item -LiteralPath "$work\nodes.png" -Destination "$root\docs\节点编辑.png" -Force
            Copy-Item -LiteralPath "$work\edited.png" -Destination "$root\docs\效果控件.png" -Force
            Copy-Item -LiteralPath "$work\branches.png" -Destination "$root\docs\时间轴效果.png" -Force
            Copy-Item -LiteralPath "$work\corner.png" -Destination "$root\docs\边角定位.png" -Force
            Copy-Item -LiteralPath "$work\penui.png" -Destination "$root\docs\钢笔蒙版.png" -Force
            Copy-Item -LiteralPath "$work\smearui.png" -Destination "$root\docs\涂抹.png" -Force
            Copy-Item -LiteralPath "$work\grid.png" -Destination "$root\docs\网格变形.png" -Force
            Copy-Item -LiteralPath "$work\shadow.png" -Destination "$root\docs\投影.png" -Force
            Copy-Item -LiteralPath "$work\listenfx.png" -Destination "$root\docs\音频试听.png" -Force
            Copy-Item -LiteralPath "$work\presetfx.png" -Destination "$root\docs\预设预览.png" -Force
            Copy-Item -LiteralPath "$work\vectors.png" -Destination "$root\docs\形状预设.png" -Force
            Copy-Item -LiteralPath "$work\mttools.png" -Destination "$root\docs\动画工具.png" -Force
            Copy-Item -LiteralPath "$work\mteases.png" -Destination "$root\docs\缓动预设.png" -Force
            Copy-Item -LiteralPath "$work\mtcolor.png" -Destination "$root\docs\动画配色.png" -Force
            Copy-Item -LiteralPath "$work\levelsw.png" -Destination "$root\docs\色阶.png" -Force
            Copy-Item -LiteralPath "$work\wheels.png" -Destination "$root\docs\三色轮.png" -Force
            Copy-Item -LiteralPath "$work\hsldemo.png" -Destination "$root\docs\辅助选色.png" -Force
            Copy-Item -LiteralPath "$work\lumetri-ui.png" -Destination "$root\docs\选色曲线.png" -Force
            Copy-Item -LiteralPath "$work\curves.png" -Destination "$root\docs\曲线.png" -Force
            Copy-Item -LiteralPath "$work\hue.png" -Destination "$root\docs\色相和饱和度.png" -Force
            Copy-Item -LiteralPath "$work\speed.png" -Destination "$root\docs\速度图.png" -Force
            Copy-Item -LiteralPath "$work\position.png" -Destination "$root\docs\值图.png" -Force
            Copy-Item -LiteralPath "$work\clock.png" -Destination "$root\docs\模拟时钟.png" -Force
            Copy-Item -LiteralPath "$work\reference.html" -Destination "$root\docs\图层效果实测.html" -Force
        }
    }
    Invoke-BlenderAECheck -Name 'install' -Expected 'ZIP INSTALL PASS'
    Write-Host 'Blender AE 验证全部通过'
} finally {
    Pop-Location
    $absolute = (Resolve-Path -LiteralPath $work).Path
    if ((Split-Path -Path $absolute -Parent) -eq $base -and (Split-Path -Path $absolute -Leaf) -match '^verify-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $absolute -Recurse -Force
    }
    if (-not (Get-ChildItem -LiteralPath $base -Force)) { Remove-Item -LiteralPath $base }
}
