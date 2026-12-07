# long-render: 8-10h still+audio videos under 950 MB, pm2 on 127.0.0.1:3946.
# Uses C:\render\venv and C:\n8n\ffmpeg. Never stops n8n / 3939 / 3940 / 3941 / 3942 / 3944.
#   powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/long-render/setup.ps1 -UseBasicParsing | iex"
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$dir = 'C:\n8n\long-render'; $tmp = "$env:TEMP\long-setup"; $py = 'C:\render\venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = (Get-Command python -ErrorAction SilentlyContinue).Source }
New-Item -ItemType Directory -Force $dir, $tmp, 'C:\n8n\long-out', 'C:\render\tmp\long' | Out-Null
Write-Host '1/2 long-render code from GitHub'
Invoke-WebRequest 'https://github.com/alyammahiaysha96-dev/aaesha-automation/archive/refs/heads/main.zip' -OutFile "$tmp\repo.zip" -UseBasicParsing
Remove-Item "$tmp\x" -Recurse -Force -ErrorAction SilentlyContinue; Expand-Archive "$tmp\repo.zip" "$tmp\x" -Force
$src = Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1
Copy-Item "$($src.FullName)\long-render\server.py" "$dir\server.py" -Force
Write-Host '2/2 pm2 long-render on 3946'
$ff = 'C:\n8n\ffmpeg\bin\ffmpeg.exe'
$env:FFMPEG = $ff; $env:FFPROBE = 'C:\n8n\ffmpeg\bin\ffprobe.exe'
$env:LONG_PORT = '3946'; $env:LONG_OUT = 'C:\n8n\long-out'; $env:LONG_WORK = 'C:\render\tmp\long'
$env:PYTHONIOENCODING = 'utf-8'
pm2 delete long-render 2>$null | Out-Null
pm2 start "$dir\server.py" --name long-render --interpreter "$py" --update-env
pm2 save | Out-Null; Start-Sleep 4
try { $h = Invoke-RestMethod http://127.0.0.1:3946/health -TimeoutSec 20; Write-Host "long-render ok=$($h.ok) lines=$($h.lines -join ',') libass=$($h.libass) version=$($h.version)" } catch { Write-Host "long-render not answering: $_" }
