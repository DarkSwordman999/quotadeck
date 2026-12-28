param([string]$Python='python')
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & $Python -m pip install -e . pyinstaller==6.12.0
    if($LASTEXITCODE -ne 0){throw 'Dependency install failed'}
    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --name QuotaDeck --collect-submodules keyring --collect-data keyring scripts/windows_entry.py
    if($LASTEXITCODE -ne 0){throw 'GUI build failed'}
    & $Python -m PyInstaller --noconfirm --clean --onefile --console --name QuotaDeckHook --exclude-module PySide6 scripts/windows_entry.py
    if($LASTEXITCODE -ne 0){throw 'Hook build failed'}
    Copy-Item -LiteralPath (Join-Path $root 'dist\QuotaDeckHook.exe') -Destination (Join-Path $root 'dist\QuotaDeck\QuotaDeckHook.exe')
    Copy-Item -LiteralPath (Join-Path $root 'README.md') -Destination (Join-Path $root 'dist\QuotaDeck\README.md')
    $archive=Join-Path $root 'dist\QuotaDeck-v0.1.0-windows-x64.zip'
    Compress-Archive -Path (Join-Path $root 'dist\QuotaDeck\*') -DestinationPath $archive -Force
    Get-FileHash $archive -Algorithm SHA256
} finally {Pop-Location}
