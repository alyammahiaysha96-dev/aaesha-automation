# Installs the Quran video render service (ffmpeg + libass, CPU only) on the VPS under pm2 (127.0.0.1:3941).
# Run (Win+R or PowerShell):
#   powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/setup-render.ps1 -UseBasicParsing | iex"
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = 'C:\n8n'; $dir = "$root\quran-render"; $tmp = "$env:TEMP\qr-setup"
New-Item -ItemType Directory -Force $dir, $tmp, "$root\render-cache", "$root\render-out", "$root\render-jobs" | Out-Null
Write-Host '1/4 Downloading render service from GitHub...'
Invoke-WebRequest 'https://github.com/alyammahiaysha96-dev/aaesha-automation/archive/refs/heads/main.zip' -OutFile "$tmp\repo.zip" -UseBasicParsing
Remove-Item "$tmp\x" -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive "$tmp\repo.zip" "$tmp\x" -Force
$src = Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1
Copy-Item "$($src.FullName)\quran-render\*" $dir -Recurse -Force
# fonts (SIL OFL) from upstream, same versions as the old renderer
$fdir = "$dir\fonts"; New-Item -ItemType Directory -Force $fdir | Out-Null
foreach ($w in 'Bold','Medium','Regular') { $o = "$fdir\NotoKufiArabic-$w.ttf"; if (-not (Test-Path $o)) { Invoke-WebRequest "https://github.com/notofonts/notofonts.github.io/raw/main/fonts/NotoKufiArabic/hinted/ttf/NotoKufiArabic-$w.ttf" -OutFile $o -UseBasicParsing } }
if (-not (Test-Path "$fdir\BebasNeue-Regular.ttf")) { Invoke-WebRequest 'https://raw.githubusercontent.com/google/fonts/main/ofl/bebasneue/BebasNeue-Regular.ttf' -OutFile "$fdir\BebasNeue-Regular.ttf" -UseBasicParsing }
if (-not (Test-Path "$fdir\Lora-wght.ttf")) { Invoke-WebRequest 'https://raw.githubusercontent.com/google/fonts/main/ofl/lora/Lora%5Bwght%5D.ttf' -OutFile "$fdir\Lora-wght.ttf" -UseBasicParsing }
if (-not (Test-Path "$fdir\ScheherazadeNew-Bold.ttf")) {
  Invoke-WebRequest 'https://github.com/silnrsi/font-scheherazade/releases/download/v4.300/ScheherazadeNew-4.300.zip' -OutFile "$tmp\sch.zip" -UseBasicParsing
  Expand-Archive "$tmp\sch.zip" "$tmp\sch" -Force
  Copy-Item (Get-ChildItem "$tmp\sch" -Recurse -Filter 'ScheherazadeNew-Bold.ttf' | Select-Object -First 1).FullName $fdir
}
$ff = "$root\ffmpeg\bin\ffmpeg.exe"
if (-not (Test-Path $ff)) {
  Write-Host '2/4 Downloading ffmpeg (GPL build with libass)...'
  Invoke-WebRequest 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' -OutFile "$tmp\ff.zip" -UseBasicParsing
  Remove-Item "$tmp\ff" -Recurse -Force -ErrorAction SilentlyContinue
  Expand-Archive "$tmp\ff.zip" "$tmp\ff" -Force
  $fd = Get-ChildItem "$tmp\ff" -Directory | Select-Object -First 1
  New-Item -ItemType Directory -Force "$root\ffmpeg" | Out-Null
  Copy-Item "$($fd.FullName)\bin" "$root\ffmpeg" -Recurse -Force
} else { Write-Host '2/4 ffmpeg already installed' }
& $ff -hide_banner -version | Select-Object -First 1
Write-Host '3/4 Starting quran-render under pm2...'
$env:FFMPEG = $ff; $env:QR_CACHE = "$root\render-cache"; $env:QR_OUT = "$root\render-out"; $env:QR_JOBS = "$root\render-jobs"; $env:QR_PORT = '3941'; $env:QR_THREADS = '2'
pm2 delete quran-render 2>$null | Out-Null
pm2 start "$dir\server.js" --name quran-render --update-env
pm2 save
Start-Sleep 4
Write-Host '4/4 Health check:'
try { $h = Invoke-RestMethod http://127.0.0.1:3941/health -TimeoutSec 30; Write-Host "quran-render: ok=$($h.ok) libass=$($h.libass) surahs=$($h.surahs)" } catch { Write-Host "quran-render not answering: $_" }
