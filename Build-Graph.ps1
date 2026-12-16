[CmdletBinding()]
param(
    [string]$InputPath,
    [string]$Name,
    [string]$Output,
    [string]$Python = 'C:\Users\pc\AppData\Local\VGAR-ShopFlow-demo-20261204\venv-policy\Scripts\python.exe',
    [switch]$NoOpen,
    [ValidateSet('Standard', 'Large')]
    [string]$Profile = 'Standard'
)
$ErrorActionPreference = 'Stop'
$kind = $null
if ($InputPath) {
    if (Test-Path -LiteralPath $InputPath -PathType Container) { $kind = 'folder' }
    elseif ((Test-Path -LiteralPath $InputPath -PathType Leaf) -and [IO.Path]::GetExtension($InputPath) -ieq '.zip') { $kind = 'zip' }
    else { throw 'Input must be an existing ZIP file or source folder.' }
} else {
    Add-Type -AssemblyName System.Windows.Forms
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'Repository Graph - choose input'
    $form.ClientSize = New-Object System.Drawing.Size(350,125)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $label = New-Object System.Windows.Forms.Label
    $label.Text = 'Build a graph from a ZIP file or an existing folder.'
    $label.Location = New-Object System.Drawing.Point(15,15)
    $label.AutoSize = $true
    $zipButton = New-Object System.Windows.Forms.Button
    $zipButton.Text = 'Choose ZIP...'
    $zipButton.Location = New-Object System.Drawing.Point(15,55)
    $zipButton.Size = New-Object System.Drawing.Size(150,40)
    $zipButton.Add_Click({ $form.Tag = 'zip'; $form.DialogResult = [System.Windows.Forms.DialogResult]::OK; $form.Close() })
    $folderButton = New-Object System.Windows.Forms.Button
    $folderButton.Text = 'Choose folder...'
    $folderButton.Location = New-Object System.Drawing.Point(180,55)
    $folderButton.Size = New-Object System.Drawing.Size(150,40)
    $folderButton.Add_Click({ $form.Tag = 'folder'; $form.DialogResult = [System.Windows.Forms.DialogResult]::OK; $form.Close() })
    $form.Controls.AddRange(@($label, $zipButton, $folderButton))
    try {
        if ($form.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { return }
        $kind = [string]$form.Tag
    } finally { $form.Dispose() }
}
$options = @{Python=$Python; Profile=$Profile; NoOpen=$NoOpen}
if ($Name) { $options.Name = $Name }
if ($Output) { $options.Output = $Output }
if ($kind -eq 'zip') {
    if ($InputPath) { $options.ZipPath = $InputPath }
    & (Join-Path $PSScriptRoot 'Build-From-Zip.ps1') @options
} else {
    if ($InputPath) { $options.FolderPath = $InputPath }
    & (Join-Path $PSScriptRoot 'Build-From-Folder.ps1') @options
}
