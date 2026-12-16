[CmdletBinding()]
param(
    [string]$ZipPath,
    [string]$Name,
    [string]$Output,
    [string]$Python = 'C:\Users\pc\AppData\Local\VGAR-ShopFlow-demo-20261204\venv-policy\Scripts\python.exe',
    [switch]$NoOpen,
    [ValidateSet('Standard', 'Large')]
    [string]$Profile = 'Standard'
)
$ErrorActionPreference = 'Stop'
if (-not $ZipPath) {
    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    $picker.Title = 'Choose a Python repository ZIP'
    $picker.Filter = 'ZIP source archive (*.zip)|*.zip'
    try {
        if ($picker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { return }
        $ZipPath = $picker.FileName
    } finally { $picker.Dispose() }
}
if (-not $Output) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $suffix = [Guid]::NewGuid().ToString('N').Substring(0,8)
    $Output = Join-Path $PSScriptRoot "snapshots\zip-$stamp-$suffix"
}
$arguments = @('-I', '-B', (Join-Path $PSScriptRoot 'repository_graph.py'), 'zip', '--zip', $ZipPath, '--output', $Output, '--python', $Python)
$arguments += @('--profile', $Profile.ToLowerInvariant())
# -I prevents the caller's PYTHONPATH/working directory from loading target code.
# The CLI itself inserts only its own trusted tool directory.
if ($Name) { $arguments += @('--name', $Name) }
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw "Graph build failed. Inspect output: $Output" }
Write-Host "Snapshot: $Output"
if (-not $NoOpen) { & (Join-Path $PSScriptRoot 'Open-Viewer.ps1') -Snapshot $Output }
