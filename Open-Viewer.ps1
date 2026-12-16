[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Snapshot)
$ErrorActionPreference = 'Stop'
$folder = (Resolve-Path -LiteralPath $Snapshot).Path
$checksums = Get-Content -LiteralPath (Join-Path $folder 'checksums.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$manifest = Get-Content -LiteralPath (Join-Path $folder 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($manifest.status -ne 'READY') { throw 'Snapshot is not READY' }
$html = Join-Path $folder 'index.html'
$actual = (Get-FileHash -LiteralPath $html -Algorithm SHA256).Hash.ToLowerInvariant()
if (-not $checksums.'index.html' -or $actual -ne $checksums.'index.html') { throw 'HTML checksum mismatch; refusing to open' }
Write-Host "Opening frozen snapshot: $($manifest.display_name) / $($manifest.graph_version)"
Start-Process -FilePath $html
