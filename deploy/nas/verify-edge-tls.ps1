<#
.SYNOPSIS
    Verify the TLS trust chain that an Aegis Android debug client sees from a staging Edge endpoint.

.DESCRIPTION
    Reproduces the certificate checks the Android debug build performs, without needing the phone:

      1. the endpoint is reachable and completes a TLS handshake;
      2. the leaf certificate is currently valid;
      3. the leaf certificate SAN covers the host being contacted;
      4. the presented chain terminates at exactly the CA bundled into
         android/app/src/debug/res/raw/caddy_local_root.crt;
      5. that bundled CA is a usable trust anchor (self-signed, CA:TRUE).

    A failure here means the physical device will fail with a certificate error
    (typically "Trust anchor for certification path not found"). A pass here does not
    prove device registration works; it only proves the certificate trust material is
    correct.

.PARAMETER TargetHost
    Host name or IP address of the Edge HTTPS endpoint, for example 192.168.110.228.

.PARAMETER Port
    HTTPS port. Default 9443, the documented local Caddy test port.

.PARAMETER ServerName
    Name used for SNI and host name verification. Defaults to TargetHost.

.PARAMETER BundledCa
    Path to the CA certificate bundled into the debug build.

.EXAMPLE
    ./verify-edge-tls.ps1 -TargetHost 192.168.110.228

.EXAMPLE
    ./verify-edge-tls.ps1 -TargetHost nas.staging.internal -Port 443
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetHost,

    [int]$Port = 9443,

    [string]$ServerName,

    [string]$BundledCa = (Join-Path $PSScriptRoot '..\..\android\app\src\debug\res\raw\caddy_local_root.crt')
)

$ErrorActionPreference = 'Stop'

if (-not $ServerName) { $ServerName = $TargetHost }

$failures = @()
$warnings = @()

function Write-Section([string]$Title) {
    Write-Output ''
    Write-Output "== $Title =="
}

function Write-Result([string]$Label, [bool]$Ok, [string]$Detail) {
    $marker = 'PASS'
    if (-not $Ok) {
        $marker = 'FAIL'
        $script:failures += "$Label`: $Detail"
    }
    Write-Output ("  [{0}] {1}" -f $marker, $Label)
    if ($Detail) { Write-Output ("         {0}" -f $Detail) }
}

function Test-HostCoveredBySan([string]$SanText, [string]$HostName) {
    if (-not $SanText) { return $false }
    $isIp = $HostName -match '^\d{1,3}(\.\d{1,3}){3}$'
    foreach ($entry in ($SanText -split ',\s*')) {
        if ($entry -match '^IP Address=(.+)$') {
            if ($isIp -and $Matches[1].Trim() -eq $HostName) { return $true }
            continue
        }
        if ($entry -match '^DNS Name=(.+)$') {
            if ($isIp) { continue }
            $pattern = $Matches[1].Trim().ToLowerInvariant()
            $candidate = $HostName.ToLowerInvariant()
            if ($pattern -eq $candidate) { return $true }
            if ($pattern.StartsWith('*.')) {
                $suffix = $pattern.Substring(1)
                if ($candidate.EndsWith($suffix)) {
                    $leading = $candidate.Substring(0, $candidate.Length - $suffix.Length)
                    if ($leading.Length -gt 0 -and -not $leading.Contains('.')) { return $true }
                }
            }
        }
    }
    return $false
}

Write-Output "Aegis Edge TLS trust verification"
Write-Output ("Target      : {0}:{1}" -f $TargetHost, $Port)
Write-Output ("Server name : {0}" -f $ServerName)

# --- 1. reachability and handshake -------------------------------------------------
Write-Section 'Handshake'

$tcp = New-Object System.Net.Sockets.TcpClient
try {
    $tcp.Connect($TargetHost, $Port)
}
catch {
    Write-Result 'Endpoint reachable' $false ("cannot connect to {0}:{1} - {2}" -f $TargetHost, $Port, $_.Exception.Message)
    Write-Output ''
    Write-Output 'VERDICT: FAIL (endpoint unreachable)'
    exit 1
}

$script:presented = @()
$script:policyErrors = 'None'

$validationCallback = {
    param($sender, $certificate, $chain, $errors)
    $script:policyErrors = [string]$errors
    if ($chain) {
        foreach ($element in $chain.ChainElements) {
            $script:presented += $element.Certificate
        }
    }
    return $true
}

$ssl = New-Object System.Net.Security.SslStream($tcp.GetStream(), $false, $validationCallback)
try {
    $ssl.AuthenticateAsClient($ServerName)
}
catch {
    Write-Result 'TLS handshake' $false $_.Exception.Message
    Write-Output ''
    Write-Output 'VERDICT: FAIL (handshake failed)'
    $ssl.Dispose(); $tcp.Dispose()
    exit 1
}

$leaf = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($ssl.RemoteCertificate)
$protocol = $ssl.SslProtocol

Write-Result 'TLS handshake' $true ("negotiated {0}; server sent {1} certificate(s)" -f $protocol, $script:presented.Count)
Write-Output ("         OS validation result at handshake: {0}" -f $script:policyErrors)
Write-Output ("         (expected to contain RemoteCertificateChainErrors when the Caddy root is not in the OS store)")

$ssl.Dispose()
$tcp.Dispose()

if ($script:presented.Count -lt 1) {
    Write-Result 'Server presented a certificate' $false 'no certificate received'
}

# --- 2. leaf validity --------------------------------------------------------------
Write-Section 'Leaf certificate'

$sanText = ''
$sanExtension = $leaf.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.17' }
if ($sanExtension) { $sanText = $sanExtension.Format($false) }

Write-Output ("  Subject     : {0}" -f $(if ($leaf.Subject) { $leaf.Subject } else { '(empty)' }))
Write-Output ("  Issuer      : {0}" -f $leaf.Issuer)
Write-Output ("  NotBefore   : {0}" -f $leaf.NotBefore)
Write-Output ("  NotAfter    : {0}" -f $leaf.NotAfter)
Write-Output ("  Thumbprint  : {0}" -f $leaf.Thumbprint)
Write-Output ("  SAN         : {0}" -f $(if ($sanText) { $sanText } else { '(none)' }))

$now = Get-Date
$daysLeft = [math]::Round(($leaf.NotAfter - $now).TotalDays, 1)
$notYetValid = $leaf.NotBefore -gt $now

Write-Result 'Leaf is currently valid' ((-not $notYetValid) -and ($daysLeft -gt 0)) ("expires in {0} day(s)" -f $daysLeft)

if ($notYetValid) {
    Write-Output ("         leaf NotBefore is in the future; check the device/client clock and the Caddy host clock")
}
if ($daysLeft -gt 0 -and $daysLeft -le 2) {
    $warnings += ("leaf expires in {0} day(s); Caddy internal leaves are short lived and renew automatically" -f $daysLeft)
}

Write-Result 'SAN covers the contacted host' (Test-HostCoveredBySan -SanText $sanText -HostName $ServerName) ("contacted as '{0}'" -f $ServerName)

# --- 3. bundled trust anchor -------------------------------------------------------
Write-Section 'Bundled trust anchor'

if (-not (Test-Path $BundledCa)) {
    Write-Result 'Bundled CA present' $false ("not found at {0}" -f $BundledCa)
    Write-Output ''
    Write-Output 'VERDICT: FAIL (bundled CA missing)'
    exit 1
}

$bundled = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2((Resolve-Path $BundledCa).Path)
$selfSigned = ($bundled.Subject -eq $bundled.Issuer)
$basicConstraints = $bundled.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.19' }
$isCa = $false
if ($basicConstraints) { $isCa = $basicConstraints.Format($false) -match 'CA' }

Write-Output ("  Path        : {0}" -f (Resolve-Path $BundledCa).Path)
Write-Output ("  Subject     : {0}" -f $bundled.Subject)
Write-Output ("  Thumbprint  : {0}" -f $bundled.Thumbprint)
Write-Output ("  NotAfter    : {0}" -f $bundled.NotAfter)
Write-Output ("  Basic       : {0}" -f $(if ($basicConstraints) { $basicConstraints.Format($false) } else { '(absent)' }))

Write-Result 'Bundled CA is a CA certificate' ($selfSigned -and $isCa) 'must be self-signed with basic constraints CA:TRUE'

# --- 4. chain terminates at the bundled anchor -------------------------------------
Write-Section 'Chain to bundled anchor'

$chain = New-Object System.Security.Cryptography.X509Certificates.X509Chain
$chain.ChainPolicy.RevocationMode = 'NoCheck'
$chain.ChainPolicy.VerificationFlags = 'AllowUnknownCertificateAuthority'
$chain.ChainPolicy.ExtraStore.Add($bundled) | Out-Null
foreach ($certificate in $script:presented) {
    if ($certificate.Thumbprint -ne $leaf.Thumbprint) {
        $chain.ChainPolicy.ExtraStore.Add($certificate) | Out-Null
    }
}

$built = $chain.Build($leaf)
$statuses = @($chain.ChainStatus | ForEach-Object { [string]$_.Status })
$top = $chain.ChainElements[$chain.ChainElements.Count - 1].Certificate
$topIsBundled = ($top.Thumbprint -eq $bundled.Thumbprint)
$onlyUntrustedRoot = (($statuses -join ',') -eq 'UntrustedRoot')

$index = 0
foreach ($element in $chain.ChainElements) {
    Write-Output ("  [{0}] {1}" -f $index, $element.Certificate.Subject)
    $index++
}

Write-Result 'Chain builds to the bundled CA' ($built -and $topIsBundled -and $onlyUntrustedRoot) `
    ("status: {0}; top thumbprint {1}" -f (($statuses -join ','), $top.Thumbprint))

if ($built -and -not $topIsBundled) {
    Write-Output '         The endpoint is served by a different CA instance than the one bundled in the app.'
    Write-Output '         Re-export the live root with sync-staging-ca.ps1 before testing on a device.'
}

# --- summary -----------------------------------------------------------------------
Write-Section 'Summary'

foreach ($warning in $warnings) { Write-Output ("  [WARN] {0}" -f $warning) }

if ($failures.Count -eq 0) {
    Write-Output ''
    Write-Output 'VERDICT: PASS - certificate trust material is correct for the Android debug build.'
    Write-Output '         Next: install the CI-built debug APK on the phone and complete registration.'
    exit 0
}

Write-Output ''
Write-Output ("VERDICT: FAIL ({0} check(s) failed)" -f $failures.Count)
foreach ($failure in $failures) { Write-Output ("  - {0}" -f $failure) }
Write-Output ''
Write-Output 'Remediation:'
Write-Output '  - Different CA instance serving this endpoint: run sync-staging-ca.ps1 to refresh the bundled CA.'
Write-Output '  - SAN mismatch: contact the endpoint by a name the certificate actually covers.'
Write-Output '  - Expired leaf: restart Caddy so it renews, then re-run this check.'
exit 1
