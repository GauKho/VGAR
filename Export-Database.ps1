[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Database,
    [string]$GraphVersion,
    [string]$Name,
    [string]$Output,
    [string]$Python = 'C:\Users\pc\AppData\Local\VGAR-ShopFlow-demo-20261204\venv-policy\Scripts\python.exe',
    [switch]$ListVersions,
    [switch]$NoOpen
)
$ErrorActionPreference = 'Stop'
$cli = Join-Path $PSScriptRoot 'repository_graph.py'
if ($ListVersions) {
    & $Python -I -B $cli versions --database $Database
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read VGAR database versions' }
    return
}
if (-not $GraphVersion) { throw 'Specify -GraphVersion explicitly. Use -ListVersions first.' }
if (-not $Output) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $suffix = [Guid]::NewGuid().ToString('N').Substring(0,8)
    $Output = Join-Path $PSScriptRoot "snapshots\database-$stamp-$suffix"
}
$arguments = @('-I', '-B', $cli, 'database', '--database', $Database, '--graph-version', $GraphVersion, '--output', $Output)
if ($Name) { $arguments += @('--name', $Name) }
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw "Database export failed. Inspect output: $Output" }
Write-Host "Snapshot: $Output"
if (-not $NoOpen) { & (Join-Path $PSScriptRoot 'Open-Viewer.ps1') -Snapshot $Output }
