param([switch]$Launch)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$install=Join-Path $env:LOCALAPPDATA 'QuotaDeck\app'
if(!(Get-Command python -ErrorAction SilentlyContinue)){throw 'Python 3.11–3.13 is required for the source installer.'}
$venv=Join-Path $install '.venv'
$python=Join-Path $venv 'Scripts\python.exe'
if(!(Test-Path -LiteralPath $python)){
    New-Item -ItemType Directory -Force $install | Out-Null
    python -m venv $venv
    if($LASTEXITCODE -ne 0){throw 'Virtual environment creation failed'}
}
& $python -m pip install --upgrade $root
if($LASTEXITCODE -ne 0){throw 'QuotaDeck installation failed'}
$pythonw=Join-Path $venv 'Scripts\pythonw.exe'
$desktop=[Environment]::GetFolderPath('Desktop')
$shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'QuotaDeck.lnk'))
$shortcut.TargetPath=$pythonw
$shortcut.Arguments='-m quotadeck widget'
$shortcut.WorkingDirectory=$install
$shortcut.Description='QuotaDeck - AI task limits'
$shortcut.Save()
Write-Output "Installed: $install"
Write-Output "Claude Code integration: in QuotaDeck settings choose Connect Claude Code."
if($Launch){Start-Process -FilePath $pythonw -ArgumentList '-m','quotadeck','widget' -WorkingDirectory $install}
