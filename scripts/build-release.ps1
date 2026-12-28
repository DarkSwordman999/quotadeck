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
    $observer=Join-Path $root 'dist\QuotaDeck\observer\quotadeck'
    New-Item -ItemType Directory -Force $observer | Out-Null
    foreach($module in @('__init__.py','model.py','storage.py','telemetry.py','fcc_observer.py')){
        Copy-Item -LiteralPath (Join-Path $root ('quotadeck\'+$module)) -Destination $observer
    }
    $version=(& $Python -c 'from quotadeck import __version__;print(__version__)').Trim()
    if($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$'){throw 'Invalid package version'}
    $archive=Join-Path $root ('dist\QuotaDeck-v'+$version+'-windows-x64.zip')
    Compress-Archive -Path (Join-Path $root 'dist\QuotaDeck\*') -DestinationPath $archive -Force
    Get-FileHash $archive -Algorithm SHA256
} finally {Pop-Location}
