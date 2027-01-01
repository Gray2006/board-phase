$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\.."
$env:PYTHONUTF8 = "1"
$compiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (!(Test-Path $compiler)) { throw "Install Inno Setup 6 first" }
$previewData = @()
if ($env:BOARDPHASE_PREVIEW -eq "1") {
    $identityDir = Join-Path $env:TEMP ("boardphase-preview-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $identityDir | Out-Null
    $marker = Join-Path $identityDir "boardphase-design-preview.identity"
    "design-studio-preview" | Set-Content -Encoding ascii -Path $marker
    $previewData = @("--add-data", "${marker}:.")
}
python -m PyInstaller @previewData --noconfirm --clean --onedir --windowed --name BoardPhase --icon "assets/brand/project-icon.ico" --paths . --collect-data agh --add-data "scripts/collect_*.js:scripts" --add-data "scripts/route_easyeda.js:scripts" --add-data "scripts/repair_easyeda_width.js:scripts" --add-data "boardphase/demo.kicad_pcb:boardphase" --add-data "boardphase/assets/project-icon.png:boardphase/assets" --add-data "LICENSE:." packaging/windows/start.py
$buildExit = $LASTEXITCODE
if ($previewData.Count) { Remove-Item -Recurse -Force $identityDir }
if ($buildExit) { throw "PyInstaller failed" }
$version = "2.2.0"
if ($env:BOARDPHASE_PREVIEW -eq "1") {
    $version = "2.2.0-preview"
    & $compiler "/DRoutingPreview" "packaging/windows/boardphase.iss"
} else {
    & $compiler "packaging/windows/boardphase.iss"
}
if ($LASTEXITCODE) { throw "Installer compilation failed" }
$installer = Get-Item "dist/BoardPhase-${version}-windows-x64.exe"
$hash = (Get-FileHash $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $($installer.Name)" | Set-Content -Encoding ascii -Path "$($installer.FullName).sha256"
Write-Output "Installer SHA256 $hash"
