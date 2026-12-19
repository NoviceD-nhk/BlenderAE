function Get-BlenderAEExecutable {
    [CmdletBinding()]
    param([string]$Executable)
    $candidates = @($Executable, $env:BLENDER_AE_EXE,
        'D:\steam\steamapps\common\Blender\blender.exe',
        "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe",
        "${env:ProgramFiles(x86)}\Steam\steamapps\common\Blender\blender.exe",
        (Get-Command blender.exe -ErrorAction SilentlyContinue).Source)
    foreach ($file in $candidates) {
        if ($file -and (Test-Path -LiteralPath $file -PathType Leaf)) {
            $full = (Resolve-Path -LiteralPath $file).Path
            $version = & $full --version | Select-Object -First 1
            if ($version -match '^Blender 5\.3\.') { return $full }
        }
    }
    throw '未找到 Blender 5.3.x。请将 BLENDER_AE_EXE 指向 5.3 的 blender.exe。'
}
