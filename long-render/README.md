# long-render 1.2.0 (pm2 `long-render`, 127.0.0.1:3946)

Lines: `long` (8-10 h still+audio) and `scenelabs` (60-180 s vertical Ken Burns + captions).
**1.2.0** adds optional free voiceover (edge-tts, run per job, no always-on process) and licensed library music with ducking
to `POST /scenelabs` jobs. Jobs without the new fields render byte-for-byte as in 1.1.1.

## New optional scenelabs job fields
| field | type | meaning |
|---|---|---|
| `voiceover_text` | string | one narration, starts at `voiceover_start` (default 0.3 s) |
| `voiceover_lines` | `[string \| {text, voice?, start?, rate?}]` | one line per scene (line *i* starts 0.25 s into image *i*; never overlaps the previous line) |
| `voice` | string | edge-tts voice, e.g. `en-US-AriaNeural`, `ar-AE-FatimaNeural`. Default: Arabic text -> `ar-AE-FatimaNeural`, else `en-US-AriaNeural` |
| `voice_rate` | `"+10%"` / `"-5%"` | speaking rate (default `+0%`) |
| `voice_required` | bool, default `true` | `true`: a TTS failure fails the job; `false`: continue without voice |
| `music` | `true` \| `"track-id"` \| `false` | `true` = auto-pick an eligible library track; string = manifest `id` / file stem / title; absent/false = no music |
| `music_volume` | 0..1 | bed gain before ducking (default 0.30 with voice, 0.60 without) |
| `ducking` | bool, default `true` | sidechain-compress the music under the voice; `duck_ratio` 2..20 (default 10) |
| `music_platforms` | `[string]` | where it will be posted (default `["tiktok","instagram","youtube"]`); a track is used only if its licence covers ALL of them |
| `music_mood` | string | optional filter on manifest `mood` |
| `music_seed` | any | deterministic track choice (default: job id) |

If there is no permitted track the job still renders (voice only, or silent if no voice) and says why in `note`, `audio.notes` and `<job id>_music.json`.
The mix is loudness-normalised to about -16 LUFS (loudnorm, TP -1.5), AAC 128k stereo 44.1 kHz.

Example:
```json
{"images":["https://.../1.jpg","https://.../2.jpg","https://.../3.jpg"],"duration_sec":60,"hook":"When leftovers talk back",
 "voiceover_lines":["Did you know your fridge keeps a secret diary?","Every night the leftovers hold a tiny meeting.","Tonight, let the fridge decide dinner."],
 "voice":"en-US-AriaNeural","music":true,"music_volume":0.3,"ducking":true}
```

## Music library and licences
`LONG_MUSIC` (default `C:\render\music\library`, shared with kids-render) holds mp3 files + `manifest.json` (a list, or `{"tracks":[...]}`).
Entry fields used: `file`, `id?`, `title`, `artist`, `source`, `link`/`page`/`studio_link`, `license`, `mood?`, `download_date?`, and the permission fields:
- `allowed_platforms: ["tiktok","instagram","youtube"]` or `offplatform_ok: true` = licence covers use outside YouTube (record the licence link in `link`);
- otherwise only a CC0 / public-domain licence text counts as covering all platforms;
- `source: "YouTube Audio Library"` without those fields = **YouTube only** (not used for TikTok/Instagram jobs);
- attribution-required (CC-BY...) and NC/ND licences are never used.

Outputs: `<job id>.mp4`, `<job id>.jpg`, `<job id>_music.json` (chosen track + licence, or the reason none was used; `GET /file/<id>?kind=music`).

## Endpoints added
`GET /health` -> `version:"1.2.0"`, `tts` (edge-tts importable), `audio_filters` (ffmpeg has sidechaincompress/loudnorm/amix/alimiter), `music_library`, `music_tracks`.
`GET /music?platforms=tiktok,instagram` -> eligible and rejected tracks with reasons.
Optional Piper fallback (English only) is used only when `PIPER_EXE` and `PIPER_MODEL` env vars point to existing files; setup.ps1 does not install it.

## SceneLabs CC0 music pack (TikTok / Instagram / YouTube)
The 8 YouTube Audio Library tracks already on the VPS are YouTube-only. To add 9 CC0 tracks that `/music?platforms=tiktok,instagram` will accept, run this in an elevated PowerShell on the VPS (it never stops n8n; a test render runs only if free RAM is at least 700 MB):

    powershell -ep bypass -c "iwr https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/main/long-render/install-scenelabs-music.ps1 -UseBasicParsing | iex"

The script downloads the official OpenGameArt files, converts them to `sl_*.mp3` under `C:\render\music\library`, and **merges** `manifest.json` (existing YouTube Audio Library entries are kept). Result log: `C:\n8n\long-out\t62-music-install.json`.
