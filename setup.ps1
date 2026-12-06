# Installs the ChatGPT browser bridge on the VPS and registers it under pm2.
# Run in an elevated PowerShell:
#   iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/setup.ps1 -UseBasicParsing | iex
# Optional stable tunnel: set $env:CF_TUNNEL_TOKEN='<token from Cloudflare Zero Trust>' before running.
$ErrorActionPreference = 'Continue'
$base = 'https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main'
$dir = 'C:\n8n\bridge'
New-Item -ItemType Directory -Force $dir, 'C:\n8n\chrome-profile' | Out-Null
foreach ($f in 'package.json', 'bridge.js') { Invoke-WebRequest "$base/bridge/$f" -OutFile "$dir\$f" -UseBasicParsing }
if (-not (Test-Path 'C:\Program Files\Google\Chrome\Application\chrome.exe')) {
  Write-Host 'Installing Google Chrome...'
  winget install -e --id Google.Chrome --silent --accept-package-agreements --accept-source-agreements
}
Push-Location $dir
npm install --omit=dev --no-audit --no-fund
if (-not (Test-Path 'C:\Program Files\Google\Chrome\Application\chrome.exe')) { npx playwright install chromium }
Pop-Location
pm2 delete chatgpt-bridge 2>$null | Out-Null
pm2 start "$dir\bridge.js" --name chatgpt-bridge
pm2 save
if ($env:CF_TUNNEL_TOKEN) {
  $cf = 'C:\n8n\cloudflared.exe'
  if (-not (Test-Path $cf)) { Invoke-WebRequest https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe -OutFile $cf -UseBasicParsing }
  & $cf service install $env:CF_TUNNEL_TOKEN
  Write-Host 'cloudflared service installed. Now set WEBHOOK_URL to your tunnel hostname and run: pm2 restart n8n --update-env'
}
Start-Sleep 8
try { $h = Invoke-RestMethod http://127.0.0.1:3939/health -TimeoutSec 60; Write-Host "Bridge health: ok=$($h.ok) loggedIn=$($h.loggedIn)" } catch { Write-Host "Bridge not answering yet: $_" }
Write-Host 'If loggedIn=False: log in to ChatGPT in the Chrome window that opened (one time only).'
