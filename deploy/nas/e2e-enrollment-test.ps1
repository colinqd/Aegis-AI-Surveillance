<#
.SYNOPSIS
    End-to-end device enrollment test against a staging Edge endpoint over HTTPS.

.DESCRIPTION
    Exercises the real enrollment contract with a client that trusts exactly the CA bundled
    into the Android debug build, mirroring the trust configuration of the app:

      POST /api/v1/devices/enroll          -> one-time grant consumed, device token issued
      POST /api/v1/devices/{id}/heartbeat  -> device bearer token accepted
      POST /api/v1/devices/enroll (replay) -> rejected, the grant is single use

    Implementation note: the HTTP exchange is performed directly over a validated SslStream
    instead of .NET HttpClient. The server certificate is accepted only when its chain
    terminates at the bundled CA, and the leaf is then pinned for the rest of the session.
    There is no trust-all shortcut, so a wrong or stale CA fails this test.

    This proves the TLS material and the enrollment path work end to end without a phone.
    It does not replace installing the APK on a physical device.

.PARAMETER TargetHost
    Host name or IP of the Edge HTTPS endpoint.

.PARAMETER Port
    HTTPS port. Default 9443.

.PARAMETER SiteId
    Site the enrollment grant belongs to.

.PARAMETER EnrollmentCode
    A one-time enrollment code produced by aegis_edge.create_enrollment.

.PARAMETER DeviceName
    Friendly device name recorded by Edge.

.PARAMETER BundledCa
    CA the test client will trust.

.PARAMETER ShowToken
    Print the issued device token. Off by default so tokens do not land in logs.

.EXAMPLE
    ./e2e-enrollment-test.ps1 -TargetHost 192.168.110.228 -SiteId test-site-01 -EnrollmentCode <code>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$TargetHost,
    [int]$Port = 9443,
    [Parameter(Mandatory = $true)][string]$SiteId,
    [Parameter(Mandatory = $true)][string]$EnrollmentCode,
    [string]$DeviceName = 'aegis-e2e-test',
    [string]$AppVersion = '0.2.0',
    [string]$BundledCa = (Join-Path $PSScriptRoot '..\..\android\app\src\debug\res\raw\caddy_local_root.crt'),
    [switch]$ShowToken
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $BundledCa)) {
    Write-Output "FAIL: bundled CA not found at $BundledCa"
    exit 1
}

$trustedCa = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2((Resolve-Path $BundledCa).Path)
$baseUri = "https://{0}:{1}" -f $TargetHost, $Port

Write-Output 'Aegis end-to-end enrollment test'
Write-Output ("Endpoint    : {0}" -f $baseUri)
Write-Output ("Site        : {0}" -f $SiteId)
Write-Output ("Trusted CA  : {0} / {1}" -f $trustedCa.Subject, $trustedCa.Thumbprint)

# Opens a TLS connection whose certificate chain must terminate at the bundled CA.
function Open-VerifiedTls([string]$HostName, [int]$TlsPort) {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $tcp.Connect($HostName, $TlsPort)

    $presented = @()
    $probe = {
        param($sender, $certificate, $chain, $errors)
        if ($chain) { foreach ($element in $chain.ChainElements) { $script:probeCerts += $element.Certificate } }
        return $true
    }
    $script:probeCerts = @()

    $stream = New-Object System.Net.Security.SslStream($tcp.GetStream(), $false, $probe)
    $stream.AuthenticateAsClient($HostName)

    $leaf = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($stream.RemoteCertificate)

    $chain = New-Object System.Security.Cryptography.X509Certificates.X509Chain
    $chain.ChainPolicy.RevocationMode = 'NoCheck'
    $chain.ChainPolicy.VerificationFlags = 'AllowUnknownCertificateAuthority'
    $chain.ChainPolicy.ExtraStore.Add($trustedCa) | Out-Null
    foreach ($certificate in $script:probeCerts) {
        if ($certificate.Thumbprint -ne $leaf.Thumbprint) {
            $chain.ChainPolicy.ExtraStore.Add($certificate) | Out-Null
        }
    }

    $built = $chain.Build($leaf)
    $top = $null
    if ($chain.ChainElements.Count -gt 0) { $top = $chain.ChainElements[$chain.ChainElements.Count - 1].Certificate }
    $statuses = @($chain.ChainStatus | ForEach-Object { [string]$_.Status }) -join ','
    $anchorOk = ($null -ne $top) -and ($top.Thumbprint -eq $trustedCa.Thumbprint) -and $built -and ($statuses -eq 'UntrustedRoot')

    return [pscustomobject]@{
        Tcp       = $tcp
        Stream    = $stream
        Leaf      = $leaf
        AnchorOk  = $anchorOk
        Statuses  = $statuses
    }
}

# Minimal HTTP/1.0 exchange over an already-verified TLS stream.
function Invoke-Https([string]$Method, [string]$Path, [string]$Body, [hashtable]$Headers) {
    $connection = Open-VerifiedTls -HostName $TargetHost -TlsPort $Port
    try {
        if (-not $connection.AnchorOk) { throw "untrusted certificate chain: $($connection.Statuses)" }
        if ($connection.Leaf.Thumbprint -ne $script:PinnedLeaf) {
            throw "served leaf changed mid-test: $($connection.Leaf.Thumbprint)"
        }

        $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($(if ($Body) { $Body } else { '' }))
        $headerLines = New-Object System.Collections.Generic.List[string]
        $headerLines.Add("$Method $Path HTTP/1.0")
        $headerLines.Add("Host: $TargetHost`:$Port")
        $headerLines.Add('Connection: close')
        $headerLines.Add('Accept: application/json')
        if ($Body) { $headerLines.Add('Content-Type: application/json') }
        $headerLines.Add("Content-Length: $($bodyBytes.Length)")
        foreach ($key in $Headers.Keys) { $headerLines.Add("$key`: $($Headers[$key])") }

        $headerText = ($headerLines -join "`r`n") + "`r`n`r`n"
        $headerBytes = [System.Text.Encoding]::ASCII.GetBytes($headerText)

        $stream = $connection.Stream
        $stream.Write($headerBytes, 0, $headerBytes.Length)
        if ($bodyBytes.Length -gt 0) { $stream.Write($bodyBytes, 0, $bodyBytes.Length) }
        $stream.Flush()

        $buffer = New-Object byte[] 8192
        $memory = New-Object System.IO.MemoryStream
        while ($true) {
            $read = $stream.Read($buffer, 0, $buffer.Length)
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
    if ($split -ge 0) {
        $headerPart = $raw.Substring(0, $split)
        $bodyPart = $raw.Substring($split + 4)
    }

    $lines = $headerPart -split "`r`n"
    $statusLine = $lines[0]
    $statusCode = 0
    if ($statusLine -match '^HTTP/\d\.\d\s+(\d{3})') { $statusCode = [int]$Matches[1] }

    return [pscustomobject]@{ Status = $statusCode; Body = $bodyPart.Trim() }
}

# ---------------------------------------------------------------------------------
# Step 1: validate the trust anchor and pin the leaf certificate.
# ---------------------------------------------------------------------------------
Write-Output ''
Write-Output '== Trust anchor validation =='

$initial = Open-VerifiedTls -HostName $TargetHost -TlsPort $Port
$initial.Stream.Dispose()
$initial.Tcp.Dispose()

Write-Output ("  leaf        : {0}" -f $initial.Leaf.Thumbprint)
Write-Output ("  chain status: {0}" -f $(if ($initial.Statuses) { $initial.Statuses } else { '(none)' }))
if (-not $initial.AnchorOk) {
    Write-Output '  FAIL: the served chain does not terminate at the bundled CA.'
    Write-Output '  Run sync-staging-ca.ps1 to refresh the bundled CA.'
    exit 1
}
Write-Output '  PASS: chain terminates at the bundled CA'
$script:PinnedLeaf = $initial.Leaf.Thumbprint

# ---------------------------------------------------------------------------------
# Step 2: health.
# ---------------------------------------------------------------------------------
Write-Output ''
Write-Output '== Health =='
$health = Invoke-Https -Method 'GET' -Path '/healthz' -Body $null -Headers @{}
Write-Output ("  status {0}: {1}" -f $health.Status, $health.Body)
if ($health.Status -ne 200) {
    Write-Output '  FAIL: health endpoint did not return 200 over the pinned trust chain'
    exit 1
}

# ---------------------------------------------------------------------------------
# Step 3: enrollment.
# ---------------------------------------------------------------------------------
Write-Output ''
Write-Output '== Enrollment =='

$deviceCode = [guid]::NewGuid().ToString()
$payload = @{
    enrollment_code = $EnrollmentCode
    device_code     = $deviceCode
    device_name     = $DeviceName
    platform        = 'android'
    app_version     = $AppVersion
    capabilities    = @{ camera = $true; recording = $true }
} | ConvertTo-Json -Compress

$enroll = Invoke-Https -Method 'POST' -Path '/api/v1/devices/enroll' -Body $payload -Headers @{}
Write-Output ("  device_code : {0}" -f $deviceCode)
Write-Output ("  status      : {0}" -f $enroll.Status)

if ($enroll.Status -ne 201) {
    Write-Output ("  body        : {0}" -f $enroll.Body)
    Write-Output '  FAIL: enrollment was rejected'
    exit 1
}

$device = $enroll.Body | ConvertFrom-Json
Write-Output ("  device_id   : {0}" -f $device.device_id)
Write-Output ("  site_id     : {0}" -f $device.site_id)
Write-Output ("  token issued: {0}" -f ($device.device_token.Length -gt 0))
if ($ShowToken) { Write-Output ("  device_token: {0}" -f $device.device_token) }

if ($device.site_id -ne $SiteId) {
    Write-Output ("  FAIL: server returned site_id '{0}' but the grant belonged to '{1}'" -f $device.site_id, $SiteId)
    exit 1
}

# ---------------------------------------------------------------------------------
# Step 4: heartbeat with the issued device token.
# ---------------------------------------------------------------------------------
Write-Output ''
Write-Output '== Heartbeat =='

$heartbeat = @{
    device_time      = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    battery_percent  = 87
    temperature_c    = 31.5
    network_type     = 'wifi'
    camera_status    = 'ok'
    ai_status        = 'idle'
    recording_status = 'ok'
    ptz_status       = 'idle'
} | ConvertTo-Json -Compress

$hb = Invoke-Https -Method 'POST' -Path ("/api/v1/devices/{0}/heartbeat" -f $device.device_id) -Body $heartbeat -Headers @{
    'Authorization' = "Bearer $($device.device_token)"
    'X-Device-ID'   = $device.device_id
}
Write-Output ("  status      : {0}" -f $hb.Status)
if ($hb.Status -ne 202) {
    Write-Output ("  body        : {0}" -f $hb.Body)
    Write-Output '  FAIL: heartbeat was rejected with a valid device token'
    exit 1
}

# ---------------------------------------------------------------------------------
# Step 5: the enrollment grant must be single use.
# ---------------------------------------------------------------------------------
Write-Output ''
Write-Output '== Grant reuse must fail =='

$replay = Invoke-Https -Method 'POST' -Path '/api/v1/devices/enroll' -Body $payload -Headers @{}
Write-Output ("  status      : {0} (expected 4xx)" -f $replay.Status)
if ($replay.Status -lt 400) {
    Write-Output '  FAIL: a consumed enrollment grant was accepted a second time'
    exit 1
}

Write-Output ''
Write-Output 'RESULT: PASS - TLS anchor, HTTPS enrollment, token issuance, heartbeat and grant single-use verified.'
exit 0
