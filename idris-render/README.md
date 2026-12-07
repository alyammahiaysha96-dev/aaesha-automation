# idris-render (127.0.0.1:3947)
Local render service for `[Line] Idris & Sara` (YouTube @IdrisAndSara, BulkPublish 7498). n8n sends one item from the fixed,
source-checked bank (hook, phrase, meaning, source, character lines, 3 still URLs); the service voices it with local Kokoro (free, offline),
renders a 1080x1920 Short (Ken Burns stills, Poppins captions, -14 LUFS) and streams the file to a BulkPublish presigned URL. No AI text, no links.
One job at a time; ffmpeg `-threads 2`. Shared venv `C:\render\venv`. Install/update: `idris-render/setup.ps1`.
API: GET /health · POST /job {id,item} · GET /job/<id> · GET /file/<id>?file= · POST /put {id,file,url,headers} · POST /cleanup {id,file}
