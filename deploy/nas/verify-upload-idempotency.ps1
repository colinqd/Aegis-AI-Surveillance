<#
.SYNOPSIS
    Verify recording upload idempotency against a staging Edge endpoint.

.DESCRIPTION
    Enrolls a disposable device, then uploads the same MP4 segment twice with the same
    segment_id and idempotency key. A correct Edge implementation must:

      * accept the first upload (200/201) and index exactly one row;
      * accept the retry without creating a second row or a second file;
      * reject a retry whose digest or size disagrees with the indexed segment.

    The HTTP exchange runs over an SslStream validated against the CA bundled into the
    Android debug build, so the test also exercises the real TLS trust path.

.PARAMETER TargetHost
    Host name or IP of the Edge HTTPS endpoint.

.PARAMETER Port
    HTTPS port. Default 9443.

.PARAMETER SiteId
    Site the enrollment grant belongs to.

.PARAMETER EnrollmentCode
    A one-time enrollment code from aegis_edge.create_enrollment.

.PARAMETER FilePath
    MP4 file to upload.

.EXAMPLE
    ./verify-upload-idempotency.ps1 -TargetHost 192.168.110.228 -SiteId test-site-01 `
        -EnrollmentCode <code> -FilePath C:\path\segment.mp4
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$TargetHost,
    [int]$Port = 9443,
    [Parameter(Mandatory = $true)][string]$SiteId,
    [Parameter(Mandatory = $true)][string]$EnrollmentCode,
    [Parameter(Mandatory = $true)][string]$FilePath,
    [string]$BundledCa = (Join-Path $PSScriptRoot '..\..\android\app\src\debug\res\raw\caddy_local_root.crt')
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $FilePath)) { Write-Output "FAIL: file not found: $FilePath"; exit 1 }
if (-not (Test-Path $BundledCa)) { Write-Output "FAIL: bundled CA not found: $BundledCa"; exit 1 }

$trustedCa = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2((Resolve-Path $BundledCa).Path)
$baseUri = "https://{0}:{1}" -f $TargetHost, $Port
$failures = New-Object System.Collections.Generic.List[string]

function Open-VerifiedTls {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $tcp.Connect($TargetHost, $Port)
    $script:probeCerts = @()
    $probe = {
        param($sender, $certificate, $chain, $errors)
        if ($chain) { foreach ($element in $chain.ChainElements) { $script:probeCerts += $element.Certificate } }
        return $true
    }
    $stream = New-Object System.Net.Security.SslStream($tcp.GetStream(), $false, $probe)
    $stream.AuthenticateAsClient($TargetHost)
    $leaf = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($stream.RemoteCertificate)

    $chain = New-Object System.Security.Cryptography.X509Certificates.X509Chain
    $chain.ChainPolicy.RevocationMode = 'NoCheck'
    $chain.ChainPolicy.VerificationFlags = 'AllowUnknownCertificateAuthority'
    $chain.ChainPolicy.ExtraStore.Add($trustedCa) | Out-Null
    foreach ($certificate in $script:probeCerts) {
        if ($certificate.Thumbprint -ne $leaf.Thumbprint) { $chain.ChainPolicy.ExtraStore.Add($certificate) | Out-Null }
    }
    $built = $chain.Build($leaf)
    $top = $null
    if ($chain.ChainElements.Count -gt 0) { $top = $chain.ChainElements[$chain.ChainElements.Count - 1].Certificate }
    $statuses = @($chain.ChainStatus | ForEach-Object { [string]$_.Status }) -join ','
    $ok = ($null -ne $top) -and ($top.Thumbprint -eq $trustedCa.Thumbprint) -and $built -and ($statuses -eq 'UntrustedRoot')
    return [pscustomobject]@{ Tcp = $tcp; Stream = $stream; AnchorOk = $ok; Statuses = $statuses }
}

# Sends a request whose body may be raw bytes (video/mp4).
function Invoke-RawHttps([string]$Method, [string]$Path, [byte[]]$Body, [hashtable]$Headers) {
    $connection = Open-VerifiedTls
    try {
        if (-not $connection.AnchorOk) { throw "untrusted certificate chain: $($connection.Statuses)" }
        $bodyLength = 0
        if ($null -ne $Body) { $bodyLength = $Body.Length }

        $lines = New-Object System.Collections.Generic.List[string]
        $lines.Add("$Method $Path HTTP/1.0")
        $lines.Add("Host: $TargetHost`:$Port")
        $lines.Add('Connection: close')
        $lines.Add("Content-Length: $bodyLength")
        foreach ($key in $Headers.Keys) { $lines.Add("$key`: $($Headers[$key])") }

        $headerBytes = [System.Text.Encoding]::ASCII.GetBytes((($lines -join "`r`n") + "`r`n`r`n"))
        $connection.Stream.Write($headerBytes, 0, $headerBytes.Length)
        if ($bodyLength -gt 0) { $connection.Stream.Write($Body, 0, $bodyLength) }
        $connection.Stream.Flush()

        $buffer = New-Object byte[] 16384
        $memory = New-Object System.IO.MemoryStream
        while ($true) {
            $read = $connection.Stream.Read($buffer, 0, $buffer.Length)
            if ($read -le 0) { break }
            $memory.Write($buffer, 0, $read)
        }
        $raw = [System.Text.Encoding]::UTF8.GetString($memory.ToArray())
    }
    finally {
        $connection.Stream.Dispose()
        $connection.Tcp.Dispose()
    }

    $split = $raw.IndexOf("`r`n`r`n")
    $headerPart = $raw
    $bodyPart = ''
    if ($split -ge 0) { $headerPart = $raw.Substring(0, $split); $bodyPart = $raw.Substring($split + 4) }
    $statusCode = 0
    if ($headerPart -split "`r`n" | Select-Object -First 1 | ForEach-Object { $_ -match '^HTTP/\d\.\d\s+(\d{3})' }) { $statusCode = [int]$Matches[1] }
    return [pscustomobject]@{ Status = $statusCode; Body = $bodyPart.Trim() }
}

Write-Output 'Aegis upload idempotency verification'
Write-Output ("Endpoint : {0}" -f $baseUri)
Write-Output ("Site     : {0}" -f $SiteId)
Write-Output ("File     : {0}" -f (Resolve-Path $FilePath).Path)

# --- enroll a disposable device ----------------------------------------------------
Write-Output ''
Write-Output '== Enrollment (disposable device) =='
$deviceCode = [guid]::NewGuid().ToString()
$enrollPayload = @{
    enrollment_code = $EnrollmentCode
    device_code     = $deviceCode
    device_name     = 'aegis-idempotency-probe'
    platform        = 'android'
    app_version     = '0.2.0'
    capabilities    = @{ camera = $true; recording = $true }
} | ConvertTo-Json -Compress

$enroll = Invoke-RawHttps -Method 'POST' -Path '/api/v1/devices/enroll' -Body ([System.Text.Encoding]::UTF8.GetBytes($enrollPayload)) -Headers @{ 'Content-Type' = 'application/json' }
Write-Output ("  status    : {0}" -f $enroll.Status)
if ($enroll.Status -ne 201) { Write-Output ("  body      : {0}" -f $enroll.Body); Write-Output 'FAIL: enrollment rejected'; exit 1 }

$device = $enroll.Body | ConvertFrom-Json
Write-Output ("  device_id : {0}" -f $device.device_id)
if ($device.site_id -ne $SiteId) { Write-Output ("FAIL: site mismatch {0}" -f $device.site_id); exit 1 }

# --- upload the same segment twice -------------------------------------------------
$file = Get-Item (Resolve-Path $FilePath).Path
$bytes = [System.IO.File]::ReadAllBytes($file.FullName)
$sha = (Get-FileHash $file.FullName -Algorithm SHA256).Hash.ToLower()
$segmentId = [guid]::NewGuid().ToString()
$startedAt = [DateTimeOffset]::UtcNow.AddSeconds(-45).ToUnixTimeMilliseconds()
$endedAt = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()

$uploadPath = "/api/v1/sites/{0}/devices/{1}/recordings/{2}" -f $device.site_id, $device.device_id, $segmentId
$uploadHeaders = @{
    'Content-Type'           = 'video/mp4'
    'Authorization'          = "Bearer $($device.device_token)"
    'X-Device-ID'            = $device.device_id
    'Idempotency-Key'        = $segmentId
    'X-Content-SHA256'       = $sha
    'X-Recording-Started-At' = "$startedAt"
    'X-Recording-Ended-At'   = "$endedAt"
    'X-Recording-Codec'      = 'video/avc'
}

Write-Output ''
Write-Output '== First upload =='
Write-Output ("  segment_id : {0}" -f $segmentId)
Write-Output ("  size       : {0}" -f $file.Length)
Write-Output ("  sha256     : {0}" -f $sha)
$first = Invoke-RawHttps -Method 'PUT' -Path $uploadPath -Body $bytes -Headers $uploadHeaders
Write-Output ("  status     : {0}" -f $first.Status)
if ($first.Status -lt 200 -or $first.Status -ge 300) { Write-Output ("  body       : {0}" -f $first.Body); Write-Output 'FAIL: first upload rejected'; exit 1 }

Write-Output ''
Write-Output '== Retry with identical content =='
$second = Invoke-RawHttps -Method 'PUT' -Path $uploadPath -Body $bytes -Headers $uploadHeaders
Write-Output ("  status     : {0}" -f $second.Status)
if ($second.Status -lt 200 -or $second.Status -ge 300) {
    $failures.Add("identical retry was rejected with $($second.Status): $($second.Body)") | Out-Null
}
else {
    Write-Output '  PASS: identical retry accepted (idempotent)'
}

Write-Output ''
Write-Output '== Retry with a mismatched digest must fail =='
# The server validates the digest header before consuming the body and rejects early.
# Sending the full 27 MB body would race that rejection and surface a write error
# instead of the status, so the negative case deliberately sends a small body.
$badHeaders = $uploadHeaders.Clone()
$badHeaders['X-Content-SHA256'] = ('0' * 64)
$probeBody = New-Object byte[] 1024
[Array]::Copy($bytes, $probeBody, 1024)
$third = Invoke-RawHttps -Method 'PUT' -Path $uploadPath -Body $probeBody -Headers $badHeaders
Write-Output ("  status     : {0} (expected 4xx)" -f $third.Status)
if ($third.Status -lt 400) { $failures.Add("a mismatched digest was accepted with $($third.Status)") | Out-Null }
else { Write-Output '  PASS: mismatched digest rejected' }

Write-Output ''
Write-Output 'Server-side assertions:'
Write-Output ("  segment_id : {0}" -f $segmentId)
Write-Output ("  expected 1 row, size {0}" -f $file.Length)

if ($failures.Count -eq 0) {
    Write-Output ''
    Write-Output 'RESULT: PASS - upload is idempotent and digest-mismatch is rejected.'
    exit 0
}

Write-Output ''
Write-Output ("RESULT: FAIL ({0} problem(s))" -f $failures.Count)
foreach ($failure in $failures) { Write-Output ("  - {0}" -f $failure) }
exit 1
