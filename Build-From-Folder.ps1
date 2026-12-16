[CmdletBinding()]
param(
    [string]$FolderPath,
    [string]$Name,
    [string]$Output,
    [string]$Python = 'C:\Users\pc\AppData\Local\VGAR-ShopFlow-demo-20261204\venv-policy\Scripts\python.exe',
    [switch]$NoOpen,
    [ValidateSet('Standard', 'Large')]
    [string]$Profile = 'Standard'
)
$ErrorActionPreference = 'Stop'
if (-not $FolderPath) {
    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object System.Windows.Forms.FolderBrowserDialog
    $picker.Description = 'Choose the Python repository root (contains source/config files)'
    $picker.ShowNewFolderButton = $false
    try {
        if ($picker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { return }
        $FolderPath = $picker.SelectedPath
    } finally { $picker.Dispose() }
}
if (-not (Test-Path -LiteralPath $FolderPath -PathType Container)) { throw 'Choose an existing source folder.' }
if (-not $Output) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $suffix = [Guid]::NewGuid().ToString('N').Substring(0,8)
    $Output = Join-Path $PSScriptRoot "snapshots\folder-$stamp-$suffix"
}
$arguments = @('-I', '-B', (Join-Path $PSScriptRoot 'repository_graph.py'), 'folder', '--folder', $FolderPath,
    '--output', $Output, '--python', $Python, '--profile', $Profile.ToLowerInvariant())
if ($Name) { $arguments += @('--name', $Name) }
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw "Graph build failed. Inspect output: $Output" }
Write-Host "Snapshot: $Output"
if (-not $NoOpen) { & (Join-Path $PSScriptRoot 'Open-Viewer.ps1') -Snapshot $Output }
