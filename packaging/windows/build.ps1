$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\.."
$env:PYTHONUTF8 = "1"
$compiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (!(Test-Path $compiler)) { throw "Install Inno Setup 6 first" }
python -m PyInstaller --noconfirm --clean --onedir --windowed --name BoardPhase --icon "assets/brand/project-icon.ico" --paths . --collect-data agh --copy-metadata agh-cgk --collect-data agh_cgk --add-data "scripts/collect_*.js:scripts" --add-data "scripts/route_easyeda.js:scripts" --add-data "scripts/repair_easyeda_width.js:scripts" --add-data "boardphase/assets/lab:boardphase/assets/lab" --add-data "boardphase/demo.kicad_pcb:boardphase" --add-data "boardphase/assets/project-icon.png:boardphase/assets" --add-data "LICENSE:." packaging/windows/start.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
$version = "2.2.0"
if ($env:BOARDPHASE_PREVIEW -eq "1") {
    $version = "3.0.0-dev"
    & $compiler "/DRoutingPreview" "packaging/windows/boardphase.iss"
} else {
    & $compiler "packaging/windows/boardphase.iss"
}
if ($LASTEXITCODE) { throw "Installer compilation failed" }
$installer = Get-Item "dist/BoardPhase-${version}-windows-x64.exe"
$hash = (Get-FileHash $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $($installer.Name)" | Set-Content -Encoding ascii -Path "$($installer.FullName).sha256"
Write-Output "Installer SHA256 $hash"
