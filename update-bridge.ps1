# Updates the ChatGPT/site bridge (C:\n8n\bridge) to the latest repo version and restarts it under pm2.
# Run from an open PowerShell window:
#   iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/update-bridge.ps1 -UseBasicParsing | iex
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$d = 'C:\n8n\bridge'; $raw = 'https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/bridge'
New-Item -ItemType Directory -Force $d, 'C:\n8n\assets', 'C:\n8n\bridge\diag' | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if (Test-Path "$d\bridge.js") { Copy-Item "$d\bridge.js" "$d\bridge.js.bak-$stamp" -Force }
foreach ($f in 'bridge.js','slides.js') { Invoke-WebRequest "$raw/$f`?t=$stamp" -OutFile "$d\$f" -UseBasicParsing; Write-Host "downloaded $f $((Get-Item "$d\$f").Length) bytes" }
pm2 restart chatgpt-bridge --update-env | Out-Null; pm2 save | Out-Null
Start-Sleep 8
try { $h = Invoke-RestMethod http://127.0.0.1:3939/health -TimeoutSec 60; Write-Host "bridge version=$($h.version) loggedIn=$($h.loggedIn)" } catch { Write-Host "bridge not answering yet: $_" }
# Watchdog: every 10 minutes, restart the bridge under pm2 if /health does not answer (installed once, idempotent).
$wd = 'C:\n8n\bridge\watchdog.ps1'
$pmHome = if ($env:PM2_HOME) { $env:PM2_HOME } else { Join-Path $env:USERPROFILE '.pm2' }
$pm2 = (Get-Command pm2.cmd -ErrorAction SilentlyContinue).Source; if (-not $pm2) { $pm2 = (Get-Command pm2 -ErrorAction SilentlyContinue).Source }
$body = @"
`$env:PM2_HOME = '$pmHome'
try { `$h = Invoke-RestMethod http://127.0.0.1:3939/health -TimeoutSec 170; if (-not `$h.ok) { throw 'not ok' } }
catch { Add-Content C:\n8n\bridge\diag\watchdog.log ((Get-Date -Format s) + ' restart: ' + `$_); & '$pm2' restart chatgpt-bridge | Out-Null }
"@
Set-Content $wd $body -Encoding UTF8
schtasks /Create /F /TN "n8n-bridge-watchdog" /SC MINUTE /MO 10 /RU SYSTEM /TR "powershell -NoProfile -ExecutionPolicy Bypass -File $wd" | Out-Null
Write-Host "watchdog task installed (every 10 min), pm2=$pm2 home=$pmHome"
