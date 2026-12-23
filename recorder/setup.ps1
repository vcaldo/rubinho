param(
    [string]$Python = "python",
    [string]$Compiler = "makensis.exe",
    [string]$Track = "$env:LOCALAPPDATA\BeamNG\BeamNG.drive\current\mods\Gheo_Interlagos.zip",
    [string]$Output = (Join-Path $PSScriptRoot "..\..\Rubinho-packages"),
    [switch]$SignUpdate
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$dest = (New-Item -ItemType Directory -Force -Path $Output).FullName
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("rubinho-setup-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    Copy-Item -LiteralPath $Track -Destination "$stage\Gheo_Interlagos.zip"
    Push-Location $root
    try {
        & $Python -B -c "import sys,track_install as t;t.verify(t.Path(sys.argv[1]))" "$stage\Gheo_Interlagos.zip"
        if ($LASTEXITCODE) { throw "Incompatible track." }
    } finally { Pop-Location }
    Copy-Item -LiteralPath "$PSScriptRoot\setup.nsi","$PSScriptRoot\START HERE.txt" -Destination $stage
    Push-Location $stage
    try {
        & $Python -B -m PyInstaller --clean --log-level WARN --onefile --windowed --name "Rubinho Lap Recorder" --distpath $stage `
            --add-data "$PSScriptRoot\mod:recorder/mod" --add-data "$root\lapLab.lua:." `
            --add-data "$root\dashboard\interlagos.json:dashboard" "$root\rubinho_recorder.py"
        if ($LASTEXITCODE) { throw "PyInstaller build failed." }
        & $Compiler /V2 setup.nsi
        if ($LASTEXITCODE) { throw "NSIS build failed." }
        Copy-Item -LiteralPath "$stage\Rubinho-Setup.exe" -Destination $dest
        if ($SignUpdate) {
            Copy-Item -LiteralPath "$stage\Rubinho Lap Recorder.exe" -Destination "$dest\Rubinho-Recorder.exe"
            & "$PSScriptRoot\sign-update.ps1" -Output $dest
        }
        Get-FileHash -LiteralPath "$dest\Rubinho-Setup.exe"
    } finally { Pop-Location }
} finally {
    if ((Resolve-Path -LiteralPath $stage).Path -eq $stage -and (Split-Path -Leaf $stage) -like "rubinho-setup-*") {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
