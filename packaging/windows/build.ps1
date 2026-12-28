$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\.."
$env:PYTHONUTF8 = "1"
$compiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (!(Test-Path $compiler)) { throw "Install Inno Setup 6 first" }
python -m PyInstaller --noconfirm --clean --onedir --windowed --name BoardPhase --paths . --collect-data agh --add-data "scripts/collect_*.js:scripts" --add-data "scripts/route_easyeda.js:scripts" --add-data "scripts/repair_easyeda_width.js:scripts" --add-data "boardphase/demo.kicad_pcb:boardphase" --add-data "LICENSE:." packaging/windows/start.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
& $compiler "packaging/windows/boardphase.iss"
if ($LASTEXITCODE) { throw "Installer compilation failed" }
$installer = Get-Item "dist/BoardPhase-2.1.0-windows-x64.exe"
$hash = (Get-FileHash $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $($installer.Name)" | Set-Content -Encoding ascii -Path "$($installer.FullName).sha256"
Write-Output "Installer SHA256 $hash"
