# CamBridge first-run setup — run once after install.
# Bootstraps mkcert, trusts the local CA, issues the server cert for the
# detected LAN IP, and prints the iPhone trust steps.
# Safe to re-run: mkcert -install is idempotent, certs are regenerated.

$ErrorActionPreference = "Stop"
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$CertDir = Join-Path $AppDir "certs"
New-Item -ItemType Directory -Force -Path $CertDir | Out-Null

function Write-Step($n, $text) { Write-Host "`n[$n] $text" -ForegroundColor Cyan }
function Write-Ok($text)   { Write-Host "  OK  $text" -ForegroundColor Green }
function Write-Bad($text)  { Write-Host "  !!  $text" -ForegroundColor Red }

Write-Host "CamBridge setup" -ForegroundColor White
Write-Host "=================" -ForegroundColor White

# --- 1. mkcert -------------------------------------------------------------
Write-Step 1 "Checking for mkcert"
$mkcert = Get-Command mkcert -ErrorAction SilentlyContinue
if (-not $mkcert) {
    Write-Host "  mkcert not found — installing via winget..."
    winget install --id FiloSottile.mkcert -e --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        Write-Bad "winget install failed. Install mkcert manually from"
        Write-Bad "https://github.com/FiloSottile/mkcert then re-run setup."
        exit 1
    }
    # winget may not refresh PATH in this session — locate the exe directly
    $candidates = @(
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\FiloSottile.mkcert*\mkcert.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\mkcert.exe"
    )
    foreach ($c in $candidates) {
        $found = Get-ChildItem $c -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { $mkcert = $found.FullName; break }
    }
}
if (-not $mkcert) {
    # Try PATH again after install
    $mkcert = (Get-Command mkcert -ErrorAction SilentlyContinue).Source
}
if (-not $mkcert) { Write-Bad "mkcert still not found on PATH."; exit 1 }
Write-Ok "mkcert: $mkcert"

# --- 2. Trust the local CA on this PC --------------------------------------
Write-Step 2 "Trusting the CamBridge local CA on this PC (mkcert -install)"
& $mkcert -install | Out-Host
if ($LASTEXITCODE -ne 0) { Write-Bad "mkcert -install failed."; exit 1 }
Write-Ok "CA trusted (a Java cacerts warning is harmless)"

# --- 3. Detect the LAN IP --------------------------------------------------
Write-Step 3 "Detecting private LAN address"
$ip = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object {
        $_.IPAddress -notlike "127.*" -and
        $_.IPAddress -notlike "169.254.*" -and
        $_.PrefixOrigin -ne "WellKnown" -and
        $_.InterfaceAlias -notmatch "vEthernet|VMware|VirtualBox|Hyper-V|Loopback"
    } |
    Sort-Object InterfaceMetric |
    Select-Object -First 1 -ExpandProperty IPAddress
if (-not $ip) { Write-Bad "No private IPv4 found — connect to Wi-Fi first."; exit 1 }
Write-Ok "LAN IP: $ip"

# --- 4. Issue the server certificate ---------------------------------------
Write-Step 4 "Issuing certificate for $ip"
& $mkcert -cert-file (Join-Path $CertDir "cambridge.pem") `
         -key-file  (Join-Path $CertDir "cambridge-key.pem") `
         $ip localhost 127.0.0.1 | Out-Host
if ($LASTEXITCODE -ne 0) { Write-Bad "Certificate generation failed."; exit 1 }
Write-Ok "certs written to $CertDir"

# --- 5. Copy the CA root for the iPhone ------------------------------------
$caroot = & $mkcert -CAROOT
$rootCa = Join-Path $caroot "rootCA.pem"
if (Test-Path $rootCa) {
    Copy-Item $rootCa (Join-Path $CertDir "rootCA.pem") -Force
    $hash = (Get-FileHash $rootCa -Algorithm SHA256).Hash
    Write-Ok "rootCA.pem copied to $CertDir"
    Write-Host "      SHA-256: $hash" -ForegroundColor DarkGray
}

# --- 6. iPhone instructions -------------------------------------------------
Write-Step 6 "iPhone — one-time trust (about 1 minute)"
Write-Host @"
  1. Get  $CertDir\rootCA.pem  onto the iPhone
     (email it to yourself, OneDrive, or USB cable).
  2. Tap the file -> Allow -> Settings -> Profile Downloaded -> Install.
  3. Settings -> General -> About -> Certificate Trust Settings
     -> enable FULL TRUST for 'mkcert'.
  4. Both devices on the same Wi-Fi, then open CamBridge and scan the QR.

  Verify the fingerprint above matches what your phone shows before trusting.
"@

Write-Host "`nSetup complete. Start CamBridge from the Start Menu." -ForegroundColor Green
