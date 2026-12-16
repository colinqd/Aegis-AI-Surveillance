<#
.SYNOPSIS
    Refresh the Caddy root CA bundled into the Aegis Android debug build.

.DESCRIPTION
    The Android debug build trusts exactly one extra CA, bundled at
    android/app/src/debug/res/raw/caddy_local_root.crt. That CA must be the root of the
    Caddy instance actually serving the staging endpoint. If Caddy storage is recreated,
    a new root is generated and every previously built APK stops trusting the server with
    "Trust anchor for certification path not found".

    This script resolves the live root CA, validates it, compares it with the bundled copy
    and rewrites the bundled copy when it differs.

    Resolution order:
      1. -RootCaPath, an explicit PEM/DER file;
      2. a Caddy container volume (docker exec, /data/caddy/pki/authorities/local/root.crt);
      3. the local Caddy data directory used by a Windows Caddy install;
      4. the self-signed top of the chain presented by the live endpoint, when available.

.PARAMETER TargetHost
    Host name or IP of the staging Edge endpoint, used for the presentation fallback.

.PARAMETER Port
    HTTPS port of the staging endpoint. Default 9443.

.PARAMETER RootCaPath
    Explicit path to the live Caddy root CA certificate.

.PARAMETER ContainerName
    Caddy container name to read the root CA from. Default aegis-caddy.

.PARAMETER BundledCa
    Destination of the bundled CA resource.

.PARAMETER CheckOnly
    Report whether the bundled CA is current without modifying any file.

.EXAMPLE
    ./sync-staging-ca.ps1 -TargetHost 192.168.110.228

.EXAMPLE
    ./sync-staging-ca.ps1 -TargetHost 192.168.110.228 -CheckOnly
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetHost,

    [int]$Port = 9443,

    [string]$RootCaPath,

    [string]$ContainerName = 'aegis-caddy',

    [string]$BundledCa = (Join-Path $PSScriptRoot '..\..\android\app\src\debug\res\raw\caddy_local_root.crt'),

    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'

function ConvertTo-Pem([System.Security.Cryptography.X509Certificates.X509Certificate2]$Certificate) {
    $base64 = [Convert]::ToBase64String($Certificate.RawData)
    $builder = New-Object System.Text.StringBuilder
    [void]$builder.Append("-----BEGIN CERTIFICATE-----`n")
    for ($offset = 0; $offset -lt $base64.Length; $offset += 64) {
        $take = [math]::Min(64, $base64.Length - $offset)
        [void]$builder.Append($base64.Substring($offset, $take))
        [void]$builder.Append("`n")
    }
    [void]$builder.Append("-----END CERTIFICATE-----`n")
    return $builder.ToString()
}

function Read-RootCandidate([string]$Path) {
    if (-not $Path -or -not (Test-Path $Path)) { return $null }
    try { return New-Object System.Security.Cryptography.X509Certificates.X509Certificate2((Resolve-Path $Path).Path) }
    catch { Write-Output ("  skipped {0}: {1}" -f $Path, $_.Exception.Message); return $null }
}

function Test-IsCaRoot([System.Security.Cryptography.X509Certificates.X509Certificate2]$Certificate) {
    if ($null -eq $Certificate) { return $false }
    if ($Certificate.Subject -ne $Certificate.Issuer) { return $false }
    $constraints = $Certificate.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.19' }
    if (-not $constraints) { return $false }
    return ($constraints.Format($false) -match 'CA')
}

Write-Output 'Aegis staging CA sync'
Write-Output ("Bundled CA  : {0}" -f (Resolve-Path $BundledCa -ErrorAction SilentlyContinue))

$candidates = New-Object System.Collections.Generic.List[object]

if ($RootCaPath) {
    $candidates.Add([pscustomobject]@{ Source = 'explicit -RootCaPath'; Certificate = (Read-RootCandidate $RootCaPath) })
}

$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($docker) {
    $containerPath = '/data/caddy/pki/authorities/local/root.crt'
    $tempFile = Join-Path ([System.IO.Path]::GetTempPath()) ("aegis-root-{0}.crt" -f [guid]::NewGuid().ToString('N'))
    try {
        & docker exec $ContainerName cat $containerPath 2>$null | Set-Content -Path $tempFile -Encoding ASCII
        if ((Test-Path $tempFile) -and (Get-Item $tempFile).Length -gt 0) {
            $candidates.Add([pscustomobject]@{ Source = ("container {0}" -f $ContainerName); Certificate = (Read-RootCandidate $tempFile) })
        }
    }
    catch {
        Write-Output ("  container probe unavailable: {0}" -f $_.Exception.Message)
    }
    finally {
        Remove-Item $tempFile -ErrorAction SilentlyContinue
    }
}

foreach ($base in @($env:APPDATA, $env:LOCALAPPDATA)) {
    if (-not $base) { continue }
    $candidatePath = Join-Path $base 'caddy\pki\authorities\local\root.crt'
    if (Test-Path $candidatePath) {
        $candidates.Add([pscustomobject]@{ Source = ("local Caddy store {0}" -f $candidatePath); Certificate = (Read-RootCandidate $candidatePath) })
    }
}

# Presentation fallback: a Caddy internal CA normally does not send its root, but when it
# does, the self-signed top of the chain is the anchor we need.
try {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $tcp.Connect($TargetHost, $Port)
    $presented = @()
    $callback = {
        param($sender, $certificate, $chain, $errors)
        if ($chain) { foreach ($element in $chain.ChainElements) { $script:presentedFallback += $element.Certificate } }
        return $true
    }
    $script:presentedFallback = @()
    $ssl = New-Object System.Net.Security.SslStream($tcp.GetStream(), $false, $callback)
    $ssl.AuthenticateAsClient($TargetHost)
    $ssl.Dispose(); $tcp.Dispose()
    foreach ($certificate in $script:presentedFallback) {
        if (Test-IsCaRoot $certificate) {
            $candidates.Add([pscustomobject]@{ Source = ("presented by {0}:{1}" -f $TargetHost, $Port); Certificate = $certificate })
        }
    }
}
catch {
    Write-Output ("  endpoint probe unavailable: {0}" -f $_.Exception.Message)
}

if ($candidates.Count -eq 0) {
    Write-Output ''
    Write-Output 'No CA candidate found. Supply -RootCaPath pointing at the Caddy root certificate.'
    exit 1
}

Write-Output ''
Write-Output 'Candidates:'
$selected = $null
foreach ($candidate in $candidates) {
    $certificate = $candidate.Certificate
    if ($null -eq $certificate) { continue }
    $usable = Test-IsCaRoot $certificate
    $marker = 'skip'
    if ($usable -and -not $selected) { $marker = 'use '; $selected = $candidate }
    Write-Output ("  [{0}] {1}" -f $marker, $candidate.Source)
    Write-Output ("         {0} / {1} / notAfter {2}" -f $certificate.Subject, $certificate.Thumbprint, $certificate.NotAfter)
    if (-not $usable) { Write-Output '         not a self-signed CA certificate' }
}

if (-not $selected) {
    Write-Output ''
    Write-Output 'No candidate is a self-signed CA certificate. Refusing to write a non-CA trust anchor.'
    exit 1
}

$live = $selected.Certificate
$current = Read-RootCandidate $BundledCa
$currentThumbprint = ''
if ($current) { $currentThumbprint = $current.Thumbprint }

Write-Output ''
Write-Output ("Live CA thumbprint     : {0}" -f $live.Thumbprint)
Write-Output ("Bundled CA thumbprint  : {0}" -f $(if ($currentThumbprint) { $currentThumbprint } else { '(missing)' }))

if ($currentThumbprint -eq $live.Thumbprint) {
    Write-Output ''
    Write-Output 'RESULT: bundled CA is already current; nothing to do.'
    exit 0
}

if ($CheckOnly) {
    Write-Output ''
    Write-Output 'RESULT: bundled CA is STALE. Re-run without -CheckOnly to rewrite it.'
    exit 1
}

$destination = $BundledCa
if (-not (Test-Path (Split-Path $destination -Parent))) {
    Write-Output ("Destination directory does not exist: {0}" -f (Split-Path $destination -Parent))
    exit 1
}

$pem = ConvertTo-Pem $live
$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText([System.IO.Path]::GetFullPath($destination), $pem, $utf8)

Write-Output ''
Write-Output ("Wrote {0}" -f $destination)
Write-Output 'Rebuild the debug APK before installing it on a test device:'
Write-Output '  cd android; ./gradlew :app:assembleDebug'
exit 0
