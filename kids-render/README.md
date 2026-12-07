# kids-render (127.0.0.1:3942)
Local render service for the n8n kids lines: `[Line] Draw Cute` (@DrawCuteKids) and `[Line] Sensory` (Hoppy Heart Sensory, BulkPublish 7499).
Free and code-generated only: Draw Cute = skia vector drawing lessons (original characters, edge-tts narration, original music);
Sensory = `sensory/render_episode.py` (Pillow + numpy + ffmpeg: original Fruit Band characters, deep high-contrast backgrounds,
flash-free motion, procedural instrumental music). No links, no third-party media.
One job at a time; ffmpeg `-threads 2`. Uses the shared venv `C:\render\venv`. Install/update: `kids-render/setup.ps1`.
API: GET /health · POST /job {id,line,topic|episode,world,...} · GET /job/<id> · GET /stock?line= · GET /file/<id>?file= · POST /put {id,file,url,headers} · POST /cleanup {id,file}
