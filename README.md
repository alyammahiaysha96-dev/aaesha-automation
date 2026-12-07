# aaesha-automation
Public, secret-free helper code for the n8n server.
- `setup.ps1`: installs the local ChatGPT browser bridge (127.0.0.1:3939) under pm2.
- `bridge/bridge.js`: Playwright bridge. `POST /ask {prompt}`, `GET /health`, `GET /login`.
No passwords, tokens or keys live in this repo.
- `setup-render.ps1`: installs the Quran video render service (`quran-render/`, 127.0.0.1:3941) + ffmpeg under pm2.
- `quran-render/`: CPU-only renderer (ffmpeg + libass). `POST /render {surah,from,to,format:'short'|'long',hook,keyPhrase,bg}`, `GET /job/:id`, `GET /file/:id[?kind=cover]`, `POST /put {id,kind,url,headers}`, `GET /health`, `GET /library`. Library (`library.json`) = 50 surahs of CC0 Wikimedia Commons recitations with per-ayah alignment.
- `quran-render/library.json`: aligned CC0 library (50 surahs), 20 CC0 backgrounds, curated Shorts queue.
