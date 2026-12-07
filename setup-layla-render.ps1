# Installs the Layla Hart line render service (ffmpeg motion fallback) on the VPS under pm2: 127.0.0.1:3944. Does NOT touch quran-render (3941).
# Run once in an elevated PowerShell on the VPS (Hyonix console). Reuses C:\n8n\ffmpeg from setup-render.ps1.
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = 'C:\n8n'; $dir = "$root\layla-render"; $tmp = "$env:TEMP\lr-setup"
New-Item -ItemType Directory -Force $dir, "$dir\library", "$dir\fonts", $tmp, "$root\layla-out", "$root\layla-jobs" | Out-Null
Write-Host '1/5 Code + fonts from GitHub (no images in the public repo)...'
Invoke-WebRequest 'https://github.com/alyammahiaysha96-dev/aaesha-automation/archive/refs/heads/main.zip' -OutFile "$tmp\repo.zip" -UseBasicParsing
Remove-Item "$tmp\x" -Recurse -Force -ErrorAction SilentlyContinue; Expand-Archive "$tmp\repo.zip" "$tmp\x" -Force
$src = Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1
Copy-Item "$($src.FullName)\layla-render\*.js", "$($src.FullName)\layla-render\package.json" $dir -Force
Copy-Item "$($src.FullName)\layla-render\fonts\*" "$dir\fonts" -Force -ErrorAction SilentlyContinue
Write-Host '2/5 Approved stills: copy from C:\n8n\assets\layla-render (library__*) if the bridge file sync put them there...'
Get-ChildItem "$root\assets\layla-render" -Filter 'library__*' -ErrorAction SilentlyContinue | ForEach-Object { Copy-Item $_.FullName (Join-Path "$dir\library" ($_.Name -replace '^library__','')) -Force }
if (-not (Test-Path "$dir\library\library.json")) { Write-Host '   !! library\library.json missing: copy the 8 approved stills + library.json into C:\n8n\layla-render\library' }
Write-Host '3/5 edge-tts from the shared venv (C:\render\venv; free Gulf voices ar-AE-FatimaNeural / ar-AE-HamdanNeural)...'
$vpy = 'C:\render\venv\Scripts\python.exe'
if (Test-Path $vpy) { & $vpy -c "import edge_tts" 2>$null; if ($LASTEXITCODE -ne 0) { & $vpy -m pip install -q edge-tts }; $edge = 'C:\render\venv\Scripts\edge-tts.exe' }
else { python -m pip install --upgrade edge-tts; $edge = (Get-Command edge-tts -ErrorAction SilentlyContinue).Source }
# private character bible (synced by n8n -> bridge /asset/save into C:\n8n\assets\layla-bible, never in the public repo)
if (Test-Path "$root\assets\layla-bible") { New-Item -ItemType Directory -Force "$root\layla-line\bible\refs" | Out-Null
  Get-ChildItem "$root\assets\layla-bible" -File | ForEach-Object { $n = $_.Name -replace '^bible__',''; if ($n -like 'refs__*') { Copy-Item $_.FullName "$root\layla-line\bible\refs\$($n -replace '^refs__','')" -Force } else { Copy-Item $_.FullName "$root\layla-line\bible\$n" -Force } } }
Write-Host '4/5 Starting layla-render under pm2 (starts on boot with the existing pm2 startup)...'
$env:FFMPEG = "$root\ffmpeg\bin\ffmpeg.exe"; $env:FFPROBE = "$root\ffmpeg\bin\ffprobe.exe"; $env:EDGE_TTS = $edge
$env:LR_PORT = '3944'; $env:LR_OUT = "$root\layla-out"; $env:LR_JOBS = "$root\layla-jobs"; $env:LR_LIBRARY = "$dir\library"; $env:LR_THREADS = '2'
pm2 delete layla-render 2>$null | Out-Null
pm2 start "$dir\server.js" --name layla-render --update-env; pm2 save; Start-Sleep 4
Write-Host '5/5 Health:'; try { Invoke-RestMethod http://127.0.0.1:3944/health -TimeoutSec 40 | ConvertTo-Json } catch { Write-Host "layla-render not answering: $_" }
