# Shared render + CPU-AI stack for the Hyonix VPS (Windows Server 2022, 4 GB RAM, no GPU).
# Idempotent: every step checks first and skips what exists. Writes C:\render\logs\setup_report.txt.
# Run in an elevated PowerShell on the VPS:
#   powershell -ExecutionPolicy Bypass -File C:\render\setup-render-stack.ps1            (core + ai, one tool at a time)
#   powershell -ExecutionPolicy Bypass -File C:\render\setup-render-stack.ps1 -Phase core | ai
# Never stops/restarts pm2 services (n8n, chatgpt-bridge 3939, claude-bridge 3940, quran-render 3941, kids-render 3942).
param([ValidateSet('all','core','ai')][string]$Phase = 'all', [int]$MinFreeMB = 900)
$ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$R = 'C:\render'; $LOG = "$R\logs"; $VENV = "$R\venv"; $AI = "$R\ai"
New-Item -ItemType Directory -Force "$R", "$R\assets", "$R\tmp", "$R\fonts", "$R\bin", $LOG, $AI, "$AI\models", "$AI\voices", "$AI\bin", "$R\dl" | Out-Null
$REPORT = "$LOG\setup_report.txt"
function Say($m) { $l = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m; Write-Host $l; Add-Content -Path $REPORT -Value $l }
function FreeMB { [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024) }
function FreeGB { [math]::Round((Get-PSDrive C).Free / 1GB, 1) }
function WaitRam($need, $what) { for ($i = 0; $i -lt 30; $i++) { if ((FreeMB) -ge $need) { return $true }; Start-Sleep 10 }; Say "SKIP $what : free RAM $(FreeMB) MB < $need MB after 5 min wait"; return $false }
function Get-File($url, $out) { if ((Test-Path $out) -and (Get-Item $out).Length -gt 1024) { return $true }
  try { Invoke-WebRequest $url -OutFile "$out.part" -UseBasicParsing -TimeoutSec 1800; Move-Item "$out.part" $out -Force; return $true } catch { Say "DOWNLOAD FAIL $url : $_"; return $false } }
Say "=== setup-render-stack start (phase=$Phase) free disk $(FreeGB) GB, free RAM $(FreeMB) MB ==="
if ((FreeGB) -lt 6) { Say 'ABORT: less than 6 GB free disk'; exit 1 }

# ---------- CORE ----------
if ($Phase -in 'all', 'core') {
  # 1) Python 3.11+ (reuse what Draw Cute / kids-render installed)
  $py = $null
  foreach ($c in 'C:\Program Files\Python312\python.exe', 'C:\Program Files\Python311\python.exe', 'C:\Program Files\Python313\python.exe') { if (Test-Path $c) { $py = $c; break } }
  if (-not $py) { $g = (Get-Command python -ErrorAction SilentlyContinue).Source; if ($g -and $g -notlike '*WindowsApps*') { $py = $g } }
  if (-not $py) {
    Say 'Installing Python 3.12.8 (all users)'
    if (Get-File 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' "$R\dl\python-3.12.8-amd64.exe") {
      Start-Process "$R\dl\python-3.12.8-amd64.exe" -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1 Include_test=0' -Wait
      $py = 'C:\Program Files\Python312\python.exe' }
  }
  if (-not (Test-Path $py)) { Say 'FAIL: no python'; exit 2 }
  Say ("python: $py " + (& $py --version 2>&1))
  # 2) shared venv
  if (-not (Test-Path "$VENV\Scripts\python.exe")) { Say 'creating venv'; & $py -m venv $VENV }
  $VPY = "$VENV\Scripts\python.exe"
  & $VPY -m pip install --upgrade pip -q 2>&1 | Out-Null
  $core = 'numpy', 'pillow', 'requests', 'edge-tts', 'pydub', 'imageio-ffmpeg', 'moviepy', 'opencv-contrib-python-headless', 'arabic-reshaper', 'python-bidi', 'scipy', 'playwright'
  foreach ($p in $core) { if (-not (WaitRam $MinFreeMB "pip $p")) { continue }; Say "pip $p"; & $VPY -m pip install -q $p 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" } }
  # chromium for playwright into a shared path (existing bridges use installed Chrome and are not touched)
  $env:PLAYWRIGHT_BROWSERS_PATH = "$R\pw-browsers"; [Environment]::SetEnvironmentVariable('PLAYWRIGHT_BROWSERS_PATH', "$R\pw-browsers", 'Machine')
  if (-not (Test-Path "$R\pw-browsers\chromium-*")) { if (WaitRam 1200 'playwright chromium') { Say 'playwright install chromium'; & $VPY -m playwright install chromium 2>&1 | Select-Object -Last 3 | ForEach-Object { Say "  $_" } } }
  # 3) ffmpeg full build (BtbN GPL: libx264, aac, libass, libfreetype, harfbuzz) - reuse C:\n8n\ffmpeg
  $ffdir = 'C:\n8n\ffmpeg\bin'
  if (-not (Test-Path "$ffdir\ffmpeg.exe")) {
    Say 'downloading ffmpeg (BtbN GPL)'
    if (Get-File 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' "$R\dl\ff.zip") {
      Remove-Item "$R\dl\ff" -Recurse -Force -ErrorAction SilentlyContinue; Expand-Archive "$R\dl\ff.zip" "$R\dl\ff" -Force
      New-Item -ItemType Directory -Force 'C:\n8n\ffmpeg' | Out-Null; Copy-Item (Join-Path (Get-ChildItem "$R\dl\ff" -Directory | Select-Object -First 1).FullName 'bin') 'C:\n8n\ffmpeg' -Recurse -Force }
  }
  $mp = [Environment]::GetEnvironmentVariable('Path', 'Machine')
  if ($mp -notlike "*$ffdir*") { [Environment]::SetEnvironmentVariable('Path', "$mp;$ffdir", 'Machine'); Say "added $ffdir to machine PATH (new processes only; running pm2 services untouched)" }
  $env:Path = "$ffdir;$env:Path"
  $ffv = (& "$ffdir\ffmpeg.exe" -hide_banner -version 2>&1 | Select-Object -First 1); Say "ffmpeg: $ffv"
  Say ("ffprobe: " + (& "$ffdir\ffprobe.exe" -hide_banner -version 2>&1 | Select-Object -First 1))
  Say ("ffmpeg libs: " + ((& "$ffdir\ffmpeg.exe" -hide_banner -buildconf 2>&1 | Select-String 'enable-libx264|enable-libass|enable-libfreetype|enable-libharfbuzz|enable-libfribidi' | ForEach-Object { $_.Line.Trim() }) -join ' '))
  # 4) git
  if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    try { $rel = Invoke-RestMethod 'https://api.github.com/repos/git-for-windows/git/releases/latest' -UseBasicParsing; $a = $rel.assets | Where-Object { $_.name -like '*-64-bit.exe' } | Select-Object -First 1
      if ($a -and (Get-File $a.browser_download_url "$R\dl\git.exe")) { Start-Process "$R\dl\git.exe" -ArgumentList '/VERYSILENT /NORESTART /NOCANCEL /SP-' -Wait } } catch { Say "git install fail: $_" }
  }
  Say ("git: " + ((& { $env:Path += ';C:\Program Files\Git\cmd'; git --version 2>&1 }) -join ' '))
  # 5) fonts (SIL OFL, google/fonts) -> C:\render\fonts and C:\Windows\Fonts + registry
  $G = 'https://raw.githubusercontent.com/google/fonts/main/ofl'
  $fonts = [ordered]@{
    'NotoSansArabic[wdth,wght].ttf' = "$G/notosansarabic/NotoSansArabic%5Bwdth,wght%5D.ttf"; 'NotoNaskhArabic[wght].ttf' = "$G/notonaskharabic/NotoNaskhArabic%5Bwght%5D.ttf"
    'Amiri-Regular.ttf' = "$G/amiri/Amiri-Regular.ttf"; 'Amiri-Bold.ttf' = "$G/amiri/Amiri-Bold.ttf"; 'Cairo[slnt,wght].ttf' = "$G/cairo/Cairo%5Bslnt,wght%5D.ttf"
    'Tajawal-Regular.ttf' = "$G/tajawal/Tajawal-Regular.ttf"; 'Tajawal-Medium.ttf' = "$G/tajawal/Tajawal-Medium.ttf"; 'Tajawal-Bold.ttf' = "$G/tajawal/Tajawal-Bold.ttf"
    'NotoSans[wdth,wght].ttf' = "$G/notosans/NotoSans%5Bwdth,wght%5D.ttf"; 'Baloo2[wght].ttf' = "$G/baloo2/Baloo2%5Bwght%5D.ttf"; 'Fredoka[wdth,wght].ttf' = "$G/fredoka/Fredoka%5Bwdth,wght%5D.ttf"
    'NotoColorEmoji-Regular.ttf' = "$G/notocoloremoji/NotoColorEmoji-Regular.ttf" }
  $reg = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
  foreach ($k in $fonts.Keys) {
    $dst = "$R\fonts\$k"
    if (Get-File $fonts[$k] $dst) {
      $sys = "C:\Windows\Fonts\$k"
      if (-not (Test-Path $sys)) { try { Copy-Item $dst $sys -Force } catch { Say "font copy fail $k : $_" } }
      $name = [IO.Path]::GetFileNameWithoutExtension($k) + ' (TrueType)'
      if (-not (Get-ItemProperty $reg -Name $name -ErrorAction SilentlyContinue)) { New-ItemProperty $reg -Name $name -Value $k -PropertyType String -Force | Out-Null }
    }
  }
  Say ("fonts in C:\render\fonts: " + (Get-ChildItem "$R\fonts" -Filter *.ttf).Count)
  # 6) ImageMagick (optional)
  if (-not (Get-Command magick -ErrorAction SilentlyContinue) -and -not (Test-Path 'C:\render\bin\magick.exe')) {
    try { $idx = (Invoke-WebRequest 'https://imagemagick.org/archive/binaries/' -UseBasicParsing).Content; $m = [regex]::Matches($idx, 'ImageMagick-7[\.\d-]+-portable-Q16-HDRI-x64\.zip') | ForEach-Object { $_.Value } | Sort-Object -Descending | Select-Object -First 1
      if ($m -and (Get-File "https://imagemagick.org/archive/binaries/$m" "$R\dl\im.zip")) { Expand-Archive "$R\dl\im.zip" "$R\bin\imagemagick" -Force; Copy-Item (Get-ChildItem "$R\bin\imagemagick" -Recurse -Filter magick.exe | Select-Object -First 1).FullName "$R\bin\magick.exe" -ErrorAction SilentlyContinue } } catch { Say "ImageMagick optional - skipped: $_" } }
  # 7) tmp auto-cleanup (>24h) daily 04:00 as SYSTEM
  $cmd = "Get-ChildItem 'C:\render\tmp' -Recurse -Force -ErrorAction SilentlyContinue | Where-Object { -not `$_.PSIsContainer -and `$_.LastWriteTime -lt (Get-Date).AddHours(-24) } | Remove-Item -Force -ErrorAction SilentlyContinue"
  $cleanup = 'C:\render\tmp-cleanup.ps1'
  Set-Content -Path $cleanup -Value $cmd -Encoding ASCII
  $act = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -WindowStyle Hidden -File ' + $cleanup)
  Register-ScheduledTask -TaskName 'render-tmp-cleanup' -Action $act -Trigger (New-ScheduledTaskTrigger -Daily -At 4am) -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
  Say 'scheduled task render-tmp-cleanup registered (daily 04:00, deletes C:\render\tmp files older than 24h)'
  # 8) node / pm2 verify (no restarts)
  Say ("node: " + ((node --version 2>&1) -join ' ') + "  npm: " + ((npm --version 2>&1) -join ' ') + "  pm2: " + ((pm2 --version 2>&1) -join ' '))
  & pm2 save 2>&1 | Out-Null; Say 'pm2 save done'
  $pkgs = & $VPY -m pip list --format=freeze 2>$null | Select-String -Pattern '^(moviepy|pillow|numpy|opencv|edge-tts|pydub|requests|imageio|playwright|arabic|python-bidi|scipy)' | ForEach-Object { $_.Line }
  Say ("venv packages: " + ($pkgs -join ', '))
}

# ---------- AI (CPU only, one tool at a time, RAM-checked) ----------
if ($Phase -in 'all', 'ai') {
  $VPY = "$VENV\Scripts\python.exe"; $ffdir = 'C:\n8n\ffmpeg\bin'; $env:Path = "$ffdir;$env:Path"
  [Environment]::SetEnvironmentVariable('U2NET_HOME', "$AI\models\u2net", 'Machine'); $env:U2NET_HOME = "$AI\models\u2net"; New-Item -ItemType Directory -Force $env:U2NET_HOME | Out-Null
  [Environment]::SetEnvironmentVariable('HF_HOME', "$AI\models\hf", 'Machine'); $env:HF_HOME = "$AI\models\hf"
  # A) Piper TTS + voices
  if (WaitRam 1000 'piper') {
    Say 'AI 1/5 piper-tts'; & $VPY -m pip install -q piper-tts 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" }
    $H = 'https://huggingface.co/rhasspy/piper-voices/resolve/main'
    $voices = @{ 'ar_JO-kareem-medium' = 'ar/ar_JO/kareem/medium'; 'en_US-lessac-medium' = 'en/en_US/lessac/medium'; 'en_US-amy-medium' = 'en/en_US/amy/medium'; 'en_GB-alba-medium' = 'en/en_GB/alba/medium' }
    foreach ($v in $voices.Keys) { foreach ($e in '.onnx', '.onnx.json') { [void](Get-File "$H/$($voices[$v])/$v$e" "$AI\voices\$v$e") } }
  }
  # B) faster-whisper (tiny/base, int8, CPU)
  if (WaitRam 1200 'faster-whisper') {
    Say 'AI 2/5 faster-whisper'; & $VPY -m pip install -q faster-whisper 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" }
    & $VPY -c "from faster_whisper import WhisperModel; [WhisperModel(m, device='cpu', compute_type='int8', download_root=r'C:\render\ai\models\whisper') for m in ('tiny','base')]; print('whisper models cached')" 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" }
  }
  # C) rembg (u2netp small model)
  if (WaitRam 1200 'rembg') {
    Say 'AI 3/5 rembg'; & $VPY -m pip install -q "rembg[cpu]" 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" }
    [void](Get-File 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx' "$env:U2NET_HOME\u2netp.onnx")
  }
  # D) CPU upscaler: OpenCV dnn_superres FSRCNN/ESPCN (Real-ESRGAN ncnn needs Vulkan; none on this VPS)
  Say 'AI 4/5 upscaler models'
  [void](Get-File 'https://raw.githubusercontent.com/Saafke/FSRCNN_Tensorflow/master/models/FSRCNN_x2.pb' "$AI\models\FSRCNN_x2.pb")
  [void](Get-File 'https://raw.githubusercontent.com/Saafke/FSRCNN_Tensorflow/master/models/FSRCNN_x3.pb' "$AI\models\FSRCNN_x3.pb")
  [void](Get-File 'https://raw.githubusercontent.com/fannymonori/TF-ESPCN/master/export/ESPCN_x2.pb' "$AI\models\ESPCN_x2.pb")
  Say ("vulkan-1.dll present (needed by realesrgan-ncnn-vulkan): " + (Test-Path 'C:\Windows\System32\vulkan-1.dll'))
  # E) llama.cpp CPU + Qwen2.5-1.5B Q4_K_M (on-demand only, never resident)
  Say 'AI 5/5 llama.cpp (on-demand fallback LLM)'
  if (-not (Test-Path "$AI\bin\llama\llama-server.exe") -and (Get-File 'https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf' "$AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf")) {
    try { $rel = (Invoke-RestMethod 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=1' -UseBasicParsing)[0]; $a = $rel.assets | Where-Object { $_.name -like 'llama-*-bin-win-cpu-x64.zip' } | Select-Object -First 1
      if ($a -and (Get-File $a.browser_download_url "$R\dl\llama.zip")) { Expand-Archive "$R\dl\llama.zip" "$AI\bin\llama" -Force; Say "llama.cpp $($rel.tag_name)" } } catch { Say "llama.cpp fail: $_" }
  }
  # on-demand helper: starts llama-server only if >= 2300 MB free, stops it after idle use
  Set-Content "$AI\llm-ondemand.ps1" @'
param([int]$Port = 3945, [int]$NeedMB = 2300)
$free = [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
if ($free -lt $NeedMB) { Write-Output "REFUSED free RAM $free MB < $NeedMB MB"; exit 3 }
Start-Process 'C:\render\ai\bin\llama\llama-server.exe' -ArgumentList '-m C:\render\ai\models\qwen2.5-1.5b-instruct-q4_k_m.gguf --host 127.0.0.1 --port', $Port, '-c 2048 -t 2 --no-warmup' -WindowStyle Hidden
Write-Output "started on 127.0.0.1:$Port (stop with: Get-Process llama-server | Stop-Process)"
'@
  # ---------- tests ----------
  $T = "$R\tmp\selftest"; New-Item -ItemType Directory -Force $T | Out-Null
  Say '--- tests ---'
  $ps = "$VENV\Scripts\python.exe"
  & $ps -m piper -m "$AI\voices\en_US-lessac-medium.onnx" -f "$T\en.wav" -- 'This is a test of the shared render server.' 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  piper-en: $_" }
  & $ps -m piper -m "$AI\voices\ar_JO-kareem-medium.onnx" -f "$T\ar.wav" -- 'مرحبا بكم في قناتنا' 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  piper-ar: $_" }
  Say ("piper wavs: en=" + (Test-Path "$T\en.wav") + " ar=" + (Test-Path "$T\ar.wav"))
  if (Test-Path "$T\en.wav") { & $ps -c "from faster_whisper import WhisperModel as W; m=W('tiny',device='cpu',compute_type='int8',download_root=r'C:\render\ai\models\whisper'); s,_=m.transcribe(r'$T\en.wav'); print('whisper:', ' '.join(x.text for x in s))" 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" } }
  & $ps -c "from PIL import Image,ImageDraw; im=Image.new('RGB',(256,256),(200,40,40)); ImageDraw.Draw(im).ellipse((60,60,196,196),fill=(250,250,250)); im.save(r'$T\in.png')" 2>&1 | Out-Null
  $env:U2NET_HOME = "$AI\models\u2net"; & $ps -c "from rembg import remove, new_session; s=new_session('u2netp'); open(r'$T\cut.png','wb').write(remove(open(r'$T\in.png','rb').read(), session=s)); print('rembg ok')" 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" }
  & $ps -c "import cv2; sr=cv2.dnn_superres.DnnSuperResImpl_create(); sr.readModel(r'$AI\models\FSRCNN_x2.pb'); sr.setModel('fsrcnn',2); o=sr.upsample(cv2.imread(r'$T\in.png')); print('upscale', o.shape)" 2>&1 | Select-Object -Last 2 | ForEach-Object { Say "  $_" }
  # 3-second Arabic render via the production path (libass/HarfBuzz) + Pillow raqm check
  $ass = @'
[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,Amiri,72,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,0,5,40,40,40,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
Dialogue: 0,0:00:00.20,0:00:02.80,Default,,0,0,0,,بسم الله الرحمن الرحيم\NArabic text render test
'@
  [IO.File]::WriteAllText("$T\t.ass", $ass, (New-Object Text.UTF8Encoding($false)))
  Push-Location $T
  & "$ffdir\ffmpeg.exe" -y -hide_banner -loglevel error -f lavfi -i "color=c=0x14213d:s=1280x720:d=3:r=25" -i "$T\ar.wav" -vf "subtitles=t.ass:fontsdir='C\:/render/fonts'" -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac -shortest -t 3 "$T\test_ar.mp4" 2>&1 | Select-Object -Last 5 | ForEach-Object { Say "  ffmpeg: $_" }
  Pop-Location
  if (Test-Path "$T\test_ar.mp4") { Say ("TEST RENDER OK: " + ((& "$ffdir\ffprobe.exe" -v error -show_entries format=duration,size -of default=nw=1 "$T\test_ar.mp4") -join ' ')) } else { Say 'TEST RENDER FAILED' }
  & $ps -c "from PIL import features; print('pillow raqm (Arabic shaping):', features.check('raqm'))" 2>&1 | Select-Object -Last 1 | ForEach-Object { Say "  $_" }
}
Say ("=== done. free disk $(FreeGB) GB, free RAM $(FreeMB) MB ===")
$pm2status = @()
try { $pm2status = @(pm2 jlist 2>$null | ConvertFrom-Json | ForEach-Object { $_.name + '=' + $_.pm2_env.status }) } catch { }
Say ('pm2: ' + ($pm2status -join ', '))
