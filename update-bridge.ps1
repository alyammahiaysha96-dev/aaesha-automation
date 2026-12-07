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
