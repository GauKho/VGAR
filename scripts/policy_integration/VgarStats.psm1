# Import once in any PowerShell window; no activation or profile edits required.
function vgarstat {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][Alias('Profile')][string]$ProfileDirectory,
        [string]$SessionId,
        [switch]$Watch,
        [switch]$Details,
        [switch]$Json
    )
    $ErrorActionPreference='Stop'
    $policy=Get-Content -LiteralPath (Join-Path $ProfileDirectory 'policy.json') -Raw | ConvertFrom-Json
    $taskSourceRoot=Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
    $taskOldPythonPath=$env:PYTHONPATH
    $taskOldUtf8=$env:PYTHONUTF8
    try {
        $env:PYTHONPATH=(Join-Path $taskSourceRoot 'src')+[IO.Path]::PathSeparator+$taskSourceRoot
        $env:PYTHONUTF8='1'
        $taskArgs=@('-B','-m','vgar_policy.stats_cli','--profile',$ProfileDirectory)
        if ($SessionId) { $taskArgs+=@('--session-id',$SessionId) }
        if ($Watch) { $taskArgs+='--watch' }
        if ($Details) { $taskArgs+='--details' }
        if ($Json) { $taskArgs+='--json' }
        & $policy.mcp_python @taskArgs
    } finally {
        $env:PYTHONPATH=$taskOldPythonPath
        $env:PYTHONUTF8=$taskOldUtf8
    }
}
Export-ModuleMember -Function vgarstat
