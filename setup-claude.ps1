# Installs the Claude browser bridge on the VPS (127.0.0.1:3940) under pm2, next to the ChatGPT bridge.
# Run in an elevated PowerShell:
#   iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/setup-claude.ps1 -UseBasicParsing | iex
$ErrorActionPreference = 'Continue'
$base = 'https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main'
$dir = 'C:\n8n\bridge'
New-Item -ItemType Directory -Force $dir, 'C:\n8n\claude-profile' | Out-Null
foreach ($f in 'package.json', 'claude-bridge.js') { Invoke-WebRequest "$base/bridge/$f" -OutFile "$dir\$f" -UseBasicParsing }
Push-Location $dir
if (-not (Test-Path "$dir\node_modules\playwright")) { npm install --omit=dev --no-audit --no-fund }
Pop-Location
pm2 delete claude-bridge 2>$null | Out-Null
pm2 start "$dir\claude-bridge.js" --name claude-bridge
pm2 save
Start-Sleep 10
try { $h = Invoke-RestMethod http://127.0.0.1:3940/health -TimeoutSec 90; Write-Host "Claude bridge health: ok=$($h.ok) loggedIn=$($h.loggedIn)" } catch { Write-Host "Claude bridge not answering yet: $_" }
Write-Host 'If loggedIn=False: a Chrome window is open on the VPS desktop -> log in to claude.ai once (or open http://127.0.0.1:3940/login).'
