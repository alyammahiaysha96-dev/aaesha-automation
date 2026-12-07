# idris-render ([Line] Idris & Sara Shorts) -> pm2 'idris-render' on 127.0.0.1:3947. Uses the SHARED render stack (C:\render\venv, ffmpeg in C:\n8n\ffmpeg\bin).
# Adds only what the shared venv lacks (kokoro-onnx, soundfile), the free Kokoro voice model (~190 MB, Apache-2.0) and Poppins (SIL OFL).
# Never stops n8n or the other services (3939-3946). Re-run to update. Run in PowerShell on the VPS:
#   powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/idris-render/setup.ps1 -UseBasicParsing | iex"
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$dir = 'C:\n8n\idris-render'; $out = 'C:\n8n\idris-out'; $tmpRoot = 'C:\render\tmp'; $tmp = "$tmpRoot\idris-setup"
$models = 'C:\render\models\kokoro'; $fonts = "$dir\fonts"; $py = 'C:\render\venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Write-Host "shared venv missing: $py"; exit 2 }
New-Item -ItemType Directory -Force $dir, $out, $tmp, "$tmpRoot\idris", "$tmpRoot\idris-cache", $models, $fonts | Out-Null
Write-Host '1/5 packages in the shared venv (only if missing)'
foreach ($m in @(@('kokoro_onnx','kokoro-onnx'), @('soundfile','soundfile'))) {
  & $py -c "import $($m[0])" 2>$null; if ($LASTEXITCODE -ne 0) { Write-Host "  installing $($m[1])"; & $py -m pip install -q $m[1] }
}
Write-Host '2/5 Kokoro model (free, offline)'
$rel = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
foreach ($f in @('kokoro-v1.0.fp16.onnx', 'voices-v1.0.bin')) { if (-not (Test-Path "$models\$f")) { Write-Host "  downloading $f"; Invoke-WebRequest "$rel/$f" -OutFile "$models\$f.part" -UseBasicParsing; Move-Item "$models\$f.part" "$models\$f" -Force } }
Write-Host '3/5 code from GitHub (idris-render/ only)'
Invoke-WebRequest 'https://github.com/alyammahiaysha96-dev/aaesha-automation/archive/refs/heads/main.zip' -OutFile "$tmp\repo.zip" -UseBasicParsing
Remove-Item "$tmp\x" -Recurse -Force -ErrorAction SilentlyContinue; Expand-Archive "$tmp\repo.zip" "$tmp\x" -Force
$src = Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1
Copy-Item "$($src.FullName)\idris-render\*" $dir -Recurse -Force
Write-Host '4/5 fonts (Poppins, SIL OFL)'
foreach ($w in @('Bold', 'SemiBold', 'ExtraBold')) { $f = "$fonts\Poppins-$w.ttf"; if (-not (Test-Path $f)) { Invoke-WebRequest "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-$w.ttf" -OutFile $f -UseBasicParsing } }
Write-Host '5/5 pm2 idris-render'
$ff = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source; if (-not $ff) { $ff = 'C:\n8n\ffmpeg\bin\ffmpeg.exe' }
$env:FFMPEG = $ff; $env:FFPROBE = $ff -replace 'ffmpeg\.exe$', 'ffprobe.exe'
$env:PATH = "C:\render\venv\Scripts;$(Split-Path $ff);$env:PATH"
$env:IR_FONTS = $fonts; $env:IR_MODELS = $models; $env:IR_OUT = $out; $env:IR_TMP = "$tmpRoot\idris"; $env:IR_CACHE = "$tmpRoot\idris-cache"; $env:IR_PORT = '3947'; $env:PYTHONIOENCODING = 'utf-8'
pm2 delete idris-render 2>$null | Out-Null
pm2 start "$dir\server.py" --name idris-render --interpreter "$py" --update-env
pm2 save | Out-Null; Start-Sleep 8
try { $h = Invoke-RestMethod http://127.0.0.1:3947/health -TimeoutSec 30; Write-Host "idris-render ok=$($h.ok) kokoro=$($h.kokoroModel)/$($h.kokoroModules) ffmpeg=$($h.ffmpeg) rubberband=$($h.rubberband) fonts=$($h.fonts) python=$($h.python)" } catch { Write-Host "idris-render not answering: $_" }
