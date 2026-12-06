# aaesha-automation
Public, secret-free helper code for the n8n server.
- `setup.ps1`: installs the local ChatGPT browser bridge (127.0.0.1:3939) under pm2.
- `bridge/bridge.js`: Playwright bridge. `POST /ask {prompt}`, `GET /health`, `GET /login`.
No passwords, tokens or keys live in this repo.
