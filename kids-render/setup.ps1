# kids-render (Draw Cute + Hoppy Heart Sensory lines) -> pm2 'kids-render' on 127.0.0.1:3942.
# Uses the SHARED render stack (C:\render\venv python, C:\render\tmp); only adds what that venv lacks (skia-python, numpy, scipy).
# Never stops n8n / 3939 / 3940 / 3941. Re-run to update.
#   powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/kids-render/setup.ps1 -UseBasicParsing | iex"
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$dir = 'C:\n8n\kids-render'; $out = 'C:\n8n\kids-out'; $tmpRoot = 'C:\render\tmp'; $tmp = "$tmpRoot\kids-setup"
$py = 'C:\render\venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Write-Host "shared venv missing: $py"; exit 2 }
New-Item -ItemType Directory -Force $dir, $out, $tmp, "$tmpRoot\kids", 'C:\render\assets', 'C:\render\music\library' | Out-Null
Write-Host '1/4 extra packages in the shared venv (only if missing)'
foreach ($m in @(@('skia','skia-python'), @('numpy','numpy'), @('scipy','scipy'), @('PIL','pillow'), @('edge_tts','edge-tts'))) {
  & $py -c "import $($m[0])" 2>$null; if ($LASTEXITCODE -ne 0) { Write-Host "  installing $($m[1])"; & $py -m pip install -q $m[1] }
}
Write-Host '2/4 code from GitHub (kids-render/ only)'
Invoke-WebRequest 'https://github.com/alyammahiaysha96-dev/aaesha-automation/archive/refs/heads/main.zip' -OutFile "$tmp\repo.zip" -UseBasicParsing
Remove-Item "$tmp\x" -Recurse -Force -ErrorAction SilentlyContinue; Expand-Archive "$tmp\repo.zip" "$tmp\x" -Force
$src = Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1
Copy-Item "$($src.FullName)\kids-render\*" $dir -Recurse -Force
Write-Host '3/4 font (Fredoka, SIL OFL)'
$fd = "$dir\fonts\Fredoka"; New-Item -ItemType Directory -Force $fd | Out-Null
if (-not (Test-Path "$fd\Fredoka-VariableFont_wdth,wght.ttf")) { Invoke-WebRequest 'https://raw.githubusercontent.com/google/fonts/main/ofl/fredoka/Fredoka%5Bwdth,wght%5D.ttf' -OutFile "$fd\Fredoka-VariableFont_wdth,wght.ttf" -UseBasicParsing }
Write-Host '4/4 pm2 kids-render'
$ff = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source; if (-not $ff) { $ff = 'C:\n8n\ffmpeg\bin\ffmpeg.exe' }
$env:FFMPEG = $ff; $env:FFPROBE = $ff -replace 'ffmpeg\.exe$', 'ffprobe.exe'
$env:PATH = "C:\render\venv\Scripts;$(Split-Path $ff);$env:PATH"
$env:KR_FONTS = "$dir\fonts"; $env:KR_OUT = $out; $env:KR_TMP = "$tmpRoot\kids"; $env:KR_PORT = '3942'; $env:KR_ASSETS = 'C:\render\assets'; $env:KR_MUSIC = 'C:\render\music\library'; $env:PYTHONIOENCODING = 'utf-8'
pm2 delete kids-render 2>$null | Out-Null
pm2 start "$dir\server.py" --name kids-render --interpreter "$py" --update-env
pm2 save | Out-Null; Start-Sleep 6
try { $h = Invoke-RestMethod http://127.0.0.1:3942/health -TimeoutSec 30; Write-Host "kids-render ok=$($h.ok) lines=$($h.lines -join ',') skia=$($h.skia) pil=$($h.pil) python=$($h.python)" } catch { Write-Host "kids-render not answering: $_" }
