# Hyonix VPS one-shot bootstrap. Idempotent. Never stops n8n, claude-bridge (3940), or quran-render (3941).
# Restarts ONLY chatgpt-bridge (via update-bridge.ps1) and (re)starts kids-render / layla-render / long-render.
# Run from an elevated PowerShell on the VPS:
#   powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/vps/bootstrap.ps1 -UseBasicParsing | iex"
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Raw = 'https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main'
$Rel = 'https://github.com/alyammahiaysha96-dev/aaesha-automation/releases/download/vps-stack-2026-12-07'
$LogDir = 'C:\render\logs'; New-Item -ItemType Directory -Force $LogDir, 'C:\render\tmp', 'C:\n8n' | Out-Null
$Log = "$LogDir\bootstrap.log"
function Say([string]$m) { $l = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m; Write-Host $l; Add-Content -Path $Log -Value $l }
function FreeMB { [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024) }
function FreeGB { [math]::Round((Get-PSDrive C).Free / 1GB, 1) }
function Get-File($url, $out) {
  New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
  try { Invoke-WebRequest $url -OutFile $out -UseBasicParsing -TimeoutSec 1800; return (Test-Path $out) } catch { Say "DOWNLOAD FAIL $url : $_"; return $false }
}
function Run-Ps1([string]$url, [string]$local, [string]$extra = '') {
  if (-not (Get-File $url $local)) { return "FAIL download $local" }
  Say "running $local $extra"
  $argList = @('-NoProfile','-ExecutionPolicy','Bypass','-File',$local)
  if ($extra) { $argList += ($extra -split ' ') }
  $p = Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -Wait -PassThru -NoNewWindow -RedirectStandardOutput "$LogDir\last-out.txt" -RedirectStandardError "$LogDir\last-err.txt"
  if (Test-Path "$LogDir\last-out.txt") { Get-Content "$LogDir\last-out.txt" | ForEach-Object { Say "  $_" } }
  if (Test-Path "$LogDir\last-err.txt") { Get-Content "$LogDir\last-err.txt" | ForEach-Object { if ($_) { Say "  ERR $_" } } }
  return "exit=$($p.ExitCode)"
}
$R = @{ core='?'; ai='?'; kids='?'; layla='?'; bridge='?'; stock='?'; long='?' }
Say "=== bootstrap start  free disk=$(FreeGB)GB  free RAM=$(FreeMB)MB ==="

# 1) shared render stack: core then AI (one tool at a time, RAM-checked)
Say 'STEP 1/6 shared render stack (core, then ai)'
$stack = 'C:\render\setup-render-stack.ps1'
$R.core = Run-Ps1 "$Raw/vps/setup-render-stack.ps1" $stack '-Phase core'
$R.ai   = Run-Ps1 "$Raw/vps/setup-render-stack.ps1" $stack '-Phase ai'

# 2) kids-render (Draw Cute + Sensory) on 3942
Say 'STEP 2/6 kids-render'
$R.kids = Run-Ps1 "$Raw/kids-render/setup.ps1" 'C:\render\kids-render-setup.ps1'
try { $h = Invoke-RestMethod http://127.0.0.1:3942/health -TimeoutSec 20; $R.kids = "ok=$($h.ok) lines=$($h.lines -join ',')"; Say "kids-render $($R.kids)" } catch { Say "kids-render health: $_" }

# 3) Layla render on 3944 + private assets from the release (character bible is not in the public tree)
Say 'STEP 3/6 layla-render + assets'
$layZip = 'C:\render\tmp\layla-assets.zip'
if (Get-File "$Rel/layla-assets.zip" $layZip) {
  $dest = 'C:\render\tmp\layla-assets'; Remove-Item $dest -Recurse -Force -ErrorAction SilentlyContinue
  Expand-Archive $layZip $dest -Force
  New-Item -ItemType Directory -Force 'C:\n8n\layla-line\bible\refs', 'C:\n8n\layla-render\library', 'C:\n8n\assets\layla-render', 'C:\n8n\assets\layla-bible' | Out-Null
  if (Test-Path "$dest\bible") { Copy-Item "$dest\bible\*" 'C:\n8n\layla-line\bible' -Recurse -Force }
  if (Test-Path "$dest\library") { Copy-Item "$dest\library\*" 'C:\n8n\layla-render\library' -Recurse -Force }
  # also stage for setup-layla-render.ps1 (library__* / bible__* prefixes)
  Get-ChildItem 'C:\n8n\layla-render\library' -File -ErrorAction SilentlyContinue | ForEach-Object { Copy-Item $_.FullName "C:\n8n\assets\layla-render\library__$($_.Name)" -Force }
  Get-ChildItem 'C:\n8n\layla-line\bible' -File -ErrorAction SilentlyContinue | ForEach-Object { Copy-Item $_.FullName "C:\n8n\assets\layla-bible\bible__$($_.Name)" -Force }
  Get-ChildItem 'C:\n8n\layla-line\bible\refs' -File -ErrorAction SilentlyContinue | ForEach-Object { Copy-Item $_.FullName "C:\n8n\assets\layla-bible\bible__refs__$($_.Name)" -Force }
  Say 'layla-assets unpacked'
} else { Say 'layla-assets.zip missing — setup will still install the service, stills may be absent' }
$R.layla = Run-Ps1 "$Raw/setup-layla-render.ps1" 'C:\render\setup-layla-render.ps1'
try { $h = Invoke-RestMethod http://127.0.0.1:3944/health -TimeoutSec 20; $R.layla = "ok health=$($h | ConvertTo-Json -Compress)"; Say "layla-render $($R.layla)" } catch { Say "layla-render health: $_" }

# 4) ChatGPT bridge 2.3 — restarts ONLY chatgpt-bridge
Say 'STEP 4/6 update-bridge (chatgpt-bridge only)'
$R.bridge = Run-Ps1 "$Raw/update-bridge.ps1" 'C:\render\update-bridge.ps1'
try { $h = Invoke-RestMethod http://127.0.0.1:3939/health -TimeoutSec 30; $R.bridge = "version=$($h.version) loggedIn=$($h.loggedIn)"; Say "bridge $($R.bridge)" } catch { Say "bridge health: $_" }

# 5) 31 stock images -> C:\n8n\stock
Say 'STEP 5/6 stock images'
New-Item -ItemType Directory -Force 'C:\n8n\stock' | Out-Null
$stZip = 'C:\render\tmp\stock-images.zip'
if (Get-File "$Rel/stock-images.zip" $stZip) {
  Expand-Archive $stZip 'C:\n8n\stock' -Force
  $n = @(Get-ChildItem 'C:\n8n\stock' -Recurse -File | Where-Object { $_.Extension -match '\.(jpg|jpeg|png|webp)$' }).Count
  $R.stock = "$n files"; Say "stock images: $n files in C:\n8n\stock"
} else { $R.stock = 'FAIL download' }

# 6) long-render (Relaxing Ambience 8-10h still+audio, < 950 MB) on 3946
Say 'STEP 6/6 long-render'
$R.long = Run-Ps1 "$Raw/long-render/setup.ps1" 'C:\render\setup-long-render.ps1'
try { $h = Invoke-RestMethod http://127.0.0.1:3946/health -TimeoutSec 20; $R.long = "ok=$($h.ok) version=$($h.version)"; Say "long-render $($R.long)" } catch { Say "long-render health: $_" }

# confirm protected services still running
$pm = @{}
try { (pm2 jlist | ConvertFrom-Json) | ForEach-Object { $pm[$_.name] = $_.pm2_env.status } } catch {}
$pm2status = @($pm.GetEnumerator() | ForEach-Object { $_.Key + '=' + $_.Value })
Say ('pm2: ' + ($pm2status -join ', '))
$summary = "BOOTSTRAP DONE core=$($R.core) ai=$($R.ai) kids=$($R.kids) layla=$($R.layla) bridge=$($R.bridge) stock=$($R.stock) long=$($R.long) disk=$(FreeGB)GB ram=$(FreeMB)MB n8n=$($pm['n8n']) claude=$($pm['claude-bridge']) quran=$($pm['quran-render'])"
Say $summary
Write-Host $summary
