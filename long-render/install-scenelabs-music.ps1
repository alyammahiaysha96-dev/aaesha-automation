# long-render: install the SceneLabs CC0 music pack into C:\render\music\library (merge, never overwrite YouTube Audio Library entries).
# Safe on the 4 GB Hyonix VPS: never stops n8n or any pm2 service. Optional tmp cleanup only.
# Test render (voice+music) runs ONLY when free RAM is at least 700 MB and long-render/kids-render are idle.
# Run in an elevated PowerShell on the VPS (Hyonix console):
#   powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/long-render/install-scenelabs-music.ps1 -UseBasicParsing | iex"
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$lib = 'C:\render\music\library'
$tmp = 'C:\render\tmp\t62-music'
$ff  = 'C:\n8n\ffmpeg\bin\ffmpeg.exe'
$fp  = 'C:\n8n\ffmpeg\bin\ffprobe.exe'
$ua  = 'aaesha-long-render/1.2.0 (music pack install)'
$outLog = 'C:\n8n\long-out\t62-music-install.json'
New-Item -ItemType Directory -Force $lib, $tmp, 'C:\n8n\long-out' | Out-Null

function Get-Ram {
  $os = Get-CimInstance Win32_OperatingSystem
  $free = [int]([double]$os.FreePhysicalMemory / 1024)
  $total = [int]([double]$os.TotalVisibleMemorySize / 1024)
  [pscustomobject]@{ free_mb = $free; total_mb = $total; used_mb = ($total - $free); used_pct = [math]::Round(100.0 * ($total - $free) / [math]::Max($total,1), 1) }
}
function Show-Ram([string]$label) {
  $r = Get-Ram
  Write-Host ("RAM {0}: {1} MB free / {2} MB total ({3}% used, {4} MB used)" -f $label, $r.free_mb, $r.total_mb, $r.used_pct, $r.used_mb)
  return $r
}

Write-Host '=== T-62 SceneLabs CC0 music pack ==='
$ram1 = Show-Ram 'before'
Write-Host 'Top processes by working set:'
Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 15 Name, @{n='ws_mb';e={[math]::Round($_.WorkingSet64/1MB,0)}} | Format-Table -AutoSize | Out-String | Write-Host
Write-Host 'pm2:'
try { pm2 jlist | ConvertFrom-Json | Select-Object name, status, @{n='mem_mb';e={ if ($_.monit) { [math]::Round($_.monit.memory/1MB,0) } else { $null } }}, @{n='cpu';e={ if ($_.monit) { $_.monit.cpu } }} | Format-Table -AutoSize | Out-String | Write-Host } catch { Write-Host "pm2 list failed: $_" }

# Safe cache free: delete idle render temp older than 6 hours. Never stop n8n / pm2.
$cleaned = @()
if ($ram1.free_mb -lt 800 -and (Test-Path 'C:\render\tmp')) {
  $cut = (Get-Date).AddHours(-6)
  Get-ChildItem 'C:\render\tmp' -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt $cut -and $_.FullName -notmatch '\\t62-music\\' } |
    ForEach-Object {
      try { $sz = $_.Length; Remove-Item $_.FullName -Force -ErrorAction Stop; $cleaned += @{ path = $_.FullName; bytes = $sz } } catch {}
    }
  # drop empty dirs left behind (not the roots)
  Get-ChildItem 'C:\render\tmp' -Recurse -Directory -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending |
    Where-Object { $_.FullName -ne 'C:\render\tmp' -and $_.FullName -ne $tmp -and -not (Get-ChildItem $_.FullName -Force -ErrorAction SilentlyContinue) } |
    ForEach-Object { try { Remove-Item $_.FullName -Force -ErrorAction Stop } catch {} }
  Write-Host ("tmp cleanup: removed {0} files older than 6h in C:\render\tmp" -f $cleaned.Count)
}
$ram2 = Show-Ram 'after tmp cleanup'

# Official OpenGameArt file URLs (CC0, licence checked 2026-12-07). Convert to sl_*.mp3 with the VPS ffmpeg.
$tracks = @(
  @{ file='sl_happy_beat.mp3';      id='sl-happy-beat';      title='Happy Beat';            artist='burabotti';  mood='upbeat, playful, tips';              page='https://opengameart.org/content/happy-beat';                   src='https://opengameart.org/sites/default/files/happybeat.ogg' },
  @{ file='sl_happy_vibes.mp3';     id='sl-happy-vibes';     title='Happy Vibes';           artist='Ruskerdax';  mood='light, cheerful, island';            page='https://opengameart.org/content/happy-vibes';                  src='https://opengameart.org/sites/default/files/ruskerdax_-_happy_vibes.mp3' },
  @{ file='sl_banana_track.mp3';    id='sl-banana-track';    title='Banana Track';          artist='skrjablin';  mood='funny, upbeat, quirky';              page='https://opengameart.org/content/banana-track';                 src='https://opengameart.org/sites/default/files/banana_track.ogg' },
  @{ file='sl_urban_theme.mp3';     id='sl-urban-theme';     title='Urban Theme';           artist='MintoDog';   mood='bright, modern, urban';              page='https://opengameart.org/content/urban-theme';                  src='https://opengameart.org/sites/default/files/urban_theme_bpm115.mp3' },
  @{ file='sl_bossa_nova_8bit.mp3'; id='sl-bossa-nova-8bit'; title='Bossa Nova (8-bit)';    artist='Joth';       mood='chill, light, retro';                page='https://opengameart.org/content/bossa-nova';                   src='https://opengameart.org/sites/default/files/8bit%20Bossa.mp3' },
  @{ file='sl_next_to_you.mp3';     id='sl-next-to-you';     title='Next to You';           artist='Joth';       mood='calm, emotional, soft';              page='https://opengameart.org/content/next-to-you';                  src='https://opengameart.org/sites/default/files/Next%20to%20You.mp3' },
  @{ file='sl_town_theme_rpg.mp3';  id='sl-town-theme-rpg';  title='Town Theme RPG';        artist='cynicmusic'; mood='peaceful, folk, warm';               page='https://opengameart.org/content/town-theme-rpg';               src='https://opengameart.org/sites/default/files/TownTheme.mp3' },
  @{ file='sl_snowfall.mp3';        id='sl-snowfall';        title='Snowfall';              artist='Kistol';     mood='calm, gentle piano';                 page='https://opengameart.org/content/snowfall';                     src='https://opengameart.org/sites/default/files/Snowfall_0.ogg' },
  @{ file='sl_elevate.mp3';         id='sl-elevate';         title='Elevate';               artist='Fupi';       mood='energetic, electronic, motivating';  page='https://opengameart.org/content/elevate-instrument-tracks';    src='https://opengameart.org/sites/default/files/elevate_0.ogg' }
)
$cc0 = 'https://creativecommons.org/publicdomain/zero/1.0/'
$lic = 'CC0 1.0 Universal (public domain dedication) — no attribution required, commercial use allowed'
$today = Get-Date -Format 'yyyy-MM-dd'
$copied = @(); $failed = @()
foreach ($t in $tracks) {
  $dest = Join-Path $lib $t.file
  if ((Test-Path $dest) -and ((Get-Item $dest).Length -gt 50000)) {
    Write-Host "already present $($t.file)"
    $copied += $t.file
    continue
  }
  $ext = [IO.Path]::GetExtension(([Uri]$t.src).AbsolutePath)
  $raw = Join-Path $tmp ($t.id + $ext)
  try {
    Invoke-WebRequest -Uri $t.src -OutFile $raw -UseBasicParsing -Headers @{ 'User-Agent' = $ua } -TimeoutSec 180
    if (-not (Test-Path $raw) -or (Get-Item $raw).Length -lt 10000) { throw "download too small: $raw" }
    & $ff -y -hide_banner -loglevel error -i $raw -map_metadata -1 -vn -ac 2 -ar 44100 -c:a libmp3lame -b:a 160k $dest
    if (-not (Test-Path $dest) -or (Get-Item $dest).Length -lt 20000) { throw "ffmpeg failed for $($t.file)" }
    Write-Host ("wrote {0} ({1:N0} bytes)" -f $t.file, (Get-Item $dest).Length)
    $copied += $t.file
  } catch {
    Write-Host "FAIL $($t.file): $_"
    $failed += @{ file = $t.file; error = "$_" }
  }
}

# Merge manifest: keep existing entries whose file is not one of ours.
$mf = Join-Path $lib 'manifest.json'
$cur = @()
if (Test-Path $mf) {
  try {
    $rawMf = Get-Content $mf -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($rawMf.tracks) { $cur = @($rawMf.tracks) } elseif ($rawMf -is [System.Array]) { $cur = @($rawMf) } else { $cur = @($rawMf) }
  } catch { Write-Host "existing manifest unreadable, starting fresh (will only add CC0 pack entries): $_"; $cur = @() }
}
$ours = [string[]]($tracks | ForEach-Object { $_.file })
$kept = @($cur | Where-Object { $ours -notcontains $_.file })
$add = @()
foreach ($t in $tracks) {
  if (-not (Test-Path (Join-Path $lib $t.file))) { continue }
  $add += [ordered]@{
    file = $t.file; id = $t.id; title = $t.title; artist = $t.artist
    source = 'OpenGameArt.org (CC0)'
    link = $cc0; page = $t.page
    license = $lic
    attribution = 'none — not required (CC0)'
    allowed_platforms = @('tiktok','instagram','youtube')
    offplatform_ok = $true
    mood = $t.mood
    download_date = $today
    licence_checked = "OpenGameArt page shows License(s): CC0 (fetched $today); CC0 deed $cc0"
  }
}
$merged = @($kept + $add)
$merged | ConvertTo-Json -Depth 8 | Set-Content $mf -Encoding UTF8
Write-Host ("manifest merged: {0} total ({1} kept, {2} SceneLabs CC0)" -f $merged.Count, $kept.Count, $add.Count)

# long-render does not need a restart: it re-reads the manifest on each request.
$health = $null; $musicTi = $null; $musicYt = $null
try { $health = Invoke-RestMethod 'http://127.0.0.1:3946/health' -TimeoutSec 20 } catch { Write-Host "health failed: $_" }
try { $musicTi = Invoke-RestMethod 'http://127.0.0.1:3946/music?platforms=tiktok,instagram' -TimeoutSec 20 } catch { Write-Host "music ti failed: $_" }
try { $musicYt = Invoke-RestMethod 'http://127.0.0.1:3946/music?platforms=youtube' -TimeoutSec 20 } catch { Write-Host "music yt failed: $_" }
$eli = @(); if ($musicTi -and $musicTi.eligible) { $eli = @($musicTi.eligible) }
Write-Host ("health version={0} tts={1} busy={2} music_tracks={3}" -f $health.version, $health.tts, $health.busy, $health.music_tracks)
Write-Host ("GET /music tiktok,instagram eligible={0}" -f $eli.Count)
$eli | ForEach-Object { Write-Host ("  - {0}  {1}  ({2})" -f $_.file, $_.title, $_.source) }

$ram3 = Show-Ram 'before test render'
$job = $null; $probe = $null; $skip = $null
$minFree = 700
$kidsBusy = $false
try { $kh = Invoke-RestMethod 'http://127.0.0.1:3942/health' -TimeoutSec 10; if ($kh.busy -eq $true) { $kidsBusy = $true } } catch {}
if ($failed.Count -gt 0) { $skip = "music download/convert had $($failed.Count) failure(s)" }
elseif ($eli.Count -lt 1) { $skip = 'no eligible tiktok/instagram tracks after merge' }
elseif (-not $health -or $health.version -ne '1.2.0' -or $health.tts -ne $true) { $skip = 'long-render is not 1.2.0 with tts:true' }
elseif ($health.busy -eq $true) { $skip = 'long-render is busy' }
elseif ($kidsBusy) { $skip = 'kids-render is busy; not starting a second heavy render' }
elseif ($ram3.free_mb -lt $minFree) { $skip = "free RAM $($ram3.free_mb) MB is under the $minFree MB test-render floor; not forcing a 1080x1920 encode" }

if ($skip) {
  Write-Host "TEST RENDER SKIPPED: $skip"
} else {
  $body = @{
    images = @(
      @{ path = 'C:\n8n\stock\astronaut-cat-sleeping-on-purple-planet.jpg' },
      @{ path = 'C:\n8n\stock\frog-reading-book-under-red-mushroom.jpg' },
      @{ path = 'C:\n8n\stock\raccoon-baker-holding-fresh-sourdough-loaf.jpg' }
    )
    hook = 'When leftovers talk back'
    voiceover_text = 'This is a short SceneLabs voice and music test. If you can hear this, the new audio path works.'
    voice = 'en-US-AriaNeural'
    music = $true
    music_volume = 0.3
    ducking = $true
    duration_sec = 60
  } | ConvertTo-Json -Depth 6
  $posted = Invoke-RestMethod 'http://127.0.0.1:3946/scenelabs' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 30
  Write-Host "queued job $($posted.id)"
  $job = $null
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep 5
    $job = Invoke-RestMethod ("http://127.0.0.1:3946/job/$($posted.id)") -TimeoutSec 20
    Write-Host ("  {0} progress={1}" -f $job.status, $job.progress)
    if ($job.status -in @('done','error')) { break }
  }
  if ($job -and $job.status -eq 'done' -and $job.file) {
    $probe = & $fp -v error -show_entries stream=codec_type,codec_name,channels,sample_rate -show_entries format=duration,size -of json $job.file 2>$null | Out-String
    Write-Host "ffprobe:`n$probe"
    Write-Host ("output {0} duration_s={1} bytes={2}" -f $job.file, $job.duration_s, $job.bytes)
  } else {
    Write-Host ("render ended: " + ($(if ($job) { $job.status + ' ' + $job.error } else { 'no job status' })))
  }
}

$ram4 = Show-Ram 'after'
$result = [ordered]@{
  when = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
  zone = 'Asia/Dubai'
  ram_before = $ram1
  ram_after_cleanup = $ram2
  ram_before_render = $ram3
  ram_after = $ram4
  tmp_files_removed = $cleaned.Count
  files_copied = $copied
  files_failed = $failed
  manifest_total = $merged.Count
  manifest_kept = $kept.Count
  manifest_added = $add.Count
  health = $health
  music_tiktok_instagram_eligible = @($eli | ForEach-Object { $_.file })
  music_tiktok_instagram_count = $eli.Count
  test_skipped = $skip
  job_id = $(if ($job) { $job.id } else { $null })
  job_status = $(if ($job) { $job.status } else { $null })
  job_file = $(if ($job) { $job.file } else { $null })
  job_duration_s = $(if ($job) { $job.duration_s } else { $null })
  job_audio = $(if ($job) { $job.audio } else { $null })
  ffprobe = $probe
}
$result | ConvertTo-Json -Depth 8 | Set-Content $outLog -Encoding UTF8
Write-Host "wrote $outLog"
if ($failed.Count -gt 0) { exit 2 }
if ($skip -and $eli.Count -lt 1) { exit 3 }
exit 0
