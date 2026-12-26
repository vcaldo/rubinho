param([Parameter(Mandatory=$true)][string]$Output)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$source = Get-Content -LiteralPath (Join-Path $root "manager\recorder_update.py") -Raw
$releaseSource = Get-Content -LiteralPath (Join-Path $root "shared\release.py") -Raw
$version = [regex]::Match($releaseSource, '(?m)^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"').Groups[1].Value
$public = [regex]::Match($source, '(?m)^PUBLIC_KEY = "([^"]+)"').Groups[1].Value
if (!$version -or !$public) { throw 'Missing release version or key.' }
$binary = Get-Item -LiteralPath (Join-Path $Output 'Rubinho-Recorder.exe')
if ($binary.VersionInfo.ProductVersion -cne $version) { throw 'Recorder version mismatch.' }
$sha = (Get-FileHash -LiteralPath $binary.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
$params = [Security.Cryptography.CspParameters]::new(24)
$params.KeyContainerName = 'Rubinho.Update.Release.v1'
$params.Flags = [Security.Cryptography.CspProviderFlags]::UseExistingKey
$key = [Security.Cryptography.RSACryptoServiceProvider]::new($params)
try {
    if ([Convert]::ToBase64String($key.ExportCspBlob($false)) -cne $public) {
        throw 'Release key mismatch.'
    }
    $payload = [Text.Encoding]::ASCII.GetBytes("rubinho/windows-x64/$version/$($binary.Length)/$sha")
    $signature = [Convert]::ToBase64String($key.SignData($payload, 'SHA256'))
    $release = [ordered]@{version=$version; size=$binary.Length; sha256=$sha; signature=$signature}
    $release | ConvertTo-Json -Compress | Set-Content -Encoding ASCII -LiteralPath (Join-Path $Output 'latest.json')
} finally {
    $key.Dispose()
}
