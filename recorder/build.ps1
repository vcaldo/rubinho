param(
    [string]$Python = "python",
    [string]$Output = (Join-Path $PSScriptRoot "..\..\Rubinho-packages")
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("rubinho-build-" + [guid]::NewGuid())
$name = "Rubinho Lap Recorder"
$packaged = Join-Path $stage $name
$outputFolder = (New-Item -ItemType Directory -Force -Path $Output).FullName
$archive = Join-Path $outputFolder "Rubinho-Lap-Recorder-Windows-x64.zip"
if (Test-Path -LiteralPath $archive) {
    throw "The output ZIP already exists. Move it or choose another output folder."
}

New-Item -ItemType Directory -Path $stage | Out-Null
try {
    Push-Location $stage
    try {
        & $Python -B -m PyInstaller --onedir --windowed --name $name --distpath $stage `
            --add-data "$(Join-Path $root 'lapLab.lua'):." `
            --add-data "$(Join-Path $PSScriptRoot 'mod'):recorder/mod" `
            --add-data "$(Join-Path $root 'dashboard\interlagos.json'):dashboard" `
            (Join-Path $root "rubinho_recorder.py")
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }
    } finally {
        Pop-Location
    }

    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "START HERE.txt") -Destination $packaged
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $stagedArchive = Join-Path $stage "Rubinho-Lap-Recorder-Windows-x64.zip"
    [System.IO.Compression.ZipFile]::CreateFromDirectory($packaged, $stagedArchive,
        [System.IO.Compression.CompressionLevel]::Optimal, $true)
    Copy-Item -LiteralPath $stagedArchive -Destination $archive
    Write-Output $archive
} finally {
    $resolvedStage = (Resolve-Path -LiteralPath $stage).Path
    if ($resolvedStage -eq $stage -and (Split-Path -Leaf $resolvedStage) -like "rubinho-build-*") {
        Remove-Item -LiteralPath $resolvedStage -Recurse -Force
    }
}
