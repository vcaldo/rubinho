param(
    [string]$Python = "python",
    [string]$Compiler = "makensis.exe",
    [string]$Output = (Join-Path $PSScriptRoot "..\..\Rubinho-packages"),
    [switch]$SignUpdate
)
$ErrorActionPreference = "Stop"
$dest = (New-Item -ItemType Directory -Force -Path $Output).FullName
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("rubinho-setup-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    Copy-Item -LiteralPath "$PSScriptRoot\setup.nsi","$PSScriptRoot\START HERE.txt","$PSScriptRoot\rubinho.ico" -Destination $stage
    Copy-Item -LiteralPath "$PSScriptRoot\licenses" -Destination $stage -Recurse
    Push-Location $stage
    try {
        & $Python -B -m PyInstaller --clean --log-level WARN --distpath $stage "$PSScriptRoot\recorder.spec" -- --single
        if ($LASTEXITCODE) { throw "PyInstaller build failed." }
        $version = (Get-Item -LiteralPath "$stage\Rubinho Lap Recorder.exe").VersionInfo.ProductVersion
        if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "Missing recorder version." }
        & $Compiler /V2 "/DRUBINHO_VERSION=$version" setup.nsi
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
