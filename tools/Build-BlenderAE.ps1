[CmdletBinding()]
param([string]$Executable)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\Blender.ps1"
$blender = Get-BlenderAEExecutable -Executable $Executable
$root = Split-Path -Path $PSScriptRoot -Parent
$source = Join-Path $root 'blender_ae'
$outDir = Join-Path $root 'dist'
$null = New-Item -ItemType Directory -Path $outDir -Force
$line = Select-String -LiteralPath (Join-Path $source 'blender_manifest.toml') -Pattern '^version = "(\d+\.\d+\.\d+(?:\+\d+)?)"$'
if ($line.Count -ne 1) { throw '扩展清单需要一个三段版本号，可附加数字构建号' }
# Blender 接受 0.1.2+1，公开的标签和下载文件使用 0.1.2.1。
$version = $line.Matches[0].Groups[1].Value.Replace('+', '.')
$zip = Join-Path $outDir "blender_ae-$version.zip"
& $blender -b --factory-startup --command extension build --source-dir $source --output-filepath $zip
if ($LASTEXITCODE -ne 0) { throw '扩展打包失败' }
& $blender -b --factory-startup --command extension validate $zip
if ($LASTEXITCODE -ne 0) { throw '扩展校验失败' }
Write-Host "已生成 $zip"
