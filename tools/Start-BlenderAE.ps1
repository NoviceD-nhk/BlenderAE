[CmdletBinding()]
param([Parameter(Position=0)][string]$Project, [switch]$Blank, [switch]$Demo, [string]$Executable, [ValidateSet('Orbit','Duet','Beacon')][string]$Example)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\Blender.ps1"
$blender = Get-BlenderAEExecutable -Executable $Executable
$root = Split-Path -Path $PSScriptRoot -Parent
$env:BLENDER_USER_CONFIG = Join-Path $root '.local\config'
$env:PYTHONDONTWRITEBYTECODE = '1'
$launchArgs = @('--factory-startup','--disable-autoexec','--python-exit-code','1','--python',"$PSScriptRoot\launch.py",'--')
if ($Project) {
    $launchArgs += (Resolve-Path -LiteralPath $Project).Path
} elseif ($Example) {
    $launchArgs += '--' + $Example.ToLowerInvariant()
} elseif ($Blank) {
    $launchArgs += '--blank'
} elseif ($Demo) {
    $launchArgs += '--demo'
}
& $blender @launchArgs
exit $LASTEXITCODE
