// ChatGPT browser bridge for n8n. Listens ONLY on 127.0.0.1:3939.
// POST /ask {prompt} -> {ok, engine:"chatgpt", text}
// GET /health -> {ok, loggedIn}   GET /login -> opens the login page in the visible Chrome window
const http = require('http');
const { chromium } = require('playwright');

const PORT = 3939;
const PROFILE = process.env.BRIDGE_PROFILE || 'C:\\n8n\\chrome-profile';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const ASK_TIMEOUT = 180000;
const COMPOSER = '#prompt-textarea, [data-testid="prompt-textarea"], [contenteditable="true"], textarea[placeholder], [placeholder*="Ask"]';

let ctx = null, page = null, queue = Promise.resolve();

async function getPage() {
  if (ctx) {
    const pages = ctx.pages().filter(x => !x.isClosed());
    const cg = pages.find(x => /chatgpt\.com/i.test(x.url()));
    page = cg || pages[0] || null;
    if (page) return page;
  }
  const fs = require('fs');
  const opts = { headless: false, viewport: null, args: ['--disable-blink-features=AutomationControlled', '--start-maximized'] };
  if (fs.existsSync(CHROME)) opts.executablePath = CHROME;
  ctx = await chromium.launchPersistentContext(PROFILE, opts);
  ctx.on('close', () => { ctx = null; page = null; });
  const pages = ctx.pages();
  page = pages.find(x => /chatgpt\.com/i.test(x.url())) || pages[0] || await ctx.newPage();
  return page;
}

async function loggedIn(p) {
  try {
    await p.waitForFunction(() => {
      const loginBtn = document.querySelector('[data-testid="login-button"]');
      const loginText = [...document.querySelectorAll('button, a')].some(b => /^(log in|sign in|تسجيل الدخول)$/i.test((b.innerText || '').trim()));
      const composer = document.querySelector('#prompt-textarea, [data-testid="prompt-textarea"], [contenteditable="true"], textarea, [placeholder*="Ask"]');
      const app = document.body && (/New chat|دردشة جديدة/i.test(document.body.innerText) || !!document.querySelector('nav'));
      return !loginBtn && !loginText && !!(composer || app);
    }, { timeout: 20000 });
    return true;
  } catch {
    return false;
  }
}

async function uiState(p) {
  return p.evaluate(() => {
    const assistSels = [
      '[data-message-author-role="assistant"]',
      '[data-message-author="assistant"]',
      '[data-testid="assistant-message"]',
      '[data-turn="assistant"]',
      'article[data-turn="assistant"]',
    ];
    let nodes = [];
    for (const s of assistSels) {
      nodes = Array.from(document.querySelectorAll(s));
      if (nodes.length) break;
    }
    const txt = nodes.length ? (nodes[nodes.length - 1].innerText || '').trim() : '';
    const generating = !!(
      document.querySelector('[data-testid="stop-button"]') ||
      document.querySelector('button[aria-label*="Stop"]') ||
      document.querySelector('button[aria-label*="إيقاف"]')
    );
    const body = ((document.body && document.body.innerText) || '').replace(/\s+/g, ' ').slice(0, 400);
    return { n: nodes.length, txt, generating, url: location.href, body };
  });
}

async function ask(prompt) {
  const p = await getPage();
  await p.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 45000 });
  if (!(await loggedIn(p))) throw Object.assign(new Error('not_logged_in'), { code: 503 });
  let before = 0;
  try { before = (await uiState(p)).n; } catch (e) { console.log('uiState before', String(e.message || e)); }
  let typed = false;
  for (let i = 0; i < 4 && !typed; i++) {
    try {
      const box = p.locator(COMPOSER).first();
      await box.waitFor({ state: 'visible', timeout: 15000 });
      await p.waitForTimeout(800);
      await box.click({ timeout: 10000 });
      await p.keyboard.insertText(prompt);
      typed = true;
    } catch (e) { console.log('composer retry', i, String(e.message || e)); await p.waitForTimeout(1500); }
  }
  if (!typed) throw Object.assign(new Error('no_composer'), { code: 500 });
  await p.waitForTimeout(400);
  const sendBtn = p.locator('[data-testid="send-button"]').first();
  if (await sendBtn.count()) await sendBtn.click(); else await p.keyboard.press('Enter');
  const deadline = Date.now() + ASK_TIMEOUT;
  let last = '', stable = 0, state = {};
  while (Date.now() < deadline) {
    try {
      state = await uiState(p);
      if (state.n > before && state.txt) {
        if (state.txt === last && !state.generating) {
          if (++stable >= 3) return state.txt;
        } else stable = 0;
        last = state.txt;
      }
    } catch (e) { console.log('ask poll', String(e.message || e)); }
    await p.waitForTimeout(1000);
  }
  if (last.trim()) return last.trim();
  console.log('ask timeout', JSON.stringify({ before, last, state }));
  throw Object.assign(new Error('timeout'), { code: 504 });
}

function send(res, code, obj) {
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(obj));
}

http.createServer((req, res) => {
  if (req.method === 'GET' && req.url.startsWith('/health')) {
    queue = queue.then(async () => {
      try {
        const p = await getPage();
        if (!/chatgpt\.com/i.test(p.url())) await p.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 45000 });
        send(res, 200, { ok: true, loggedIn: await loggedIn(p), url: p.url() });
      } catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); }
    });
    return;
  }
  if (req.method === 'GET' && req.url.startsWith('/login')) {
    queue = queue.then(async () => {
      try { const p = await getPage(); await p.bringToFront(); await p.goto('https://chatgpt.com/auth/login', { timeout: 45000 });
        send(res, 200, { ok: true, msg: 'Log in inside the Chrome window on the VPS desktop.' }); }
      catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); }
    });
    return;
  }
  if (req.method === 'POST' && req.url.startsWith('/ask')) {
    let body = '';
    req.on('data', c => { body += c; if (body.length > 200000) req.destroy(); });
    req.on('end', () => {
      let prompt = '';
      try { prompt = String(JSON.parse(body || '{}').prompt || ''); } catch {}
      if (!prompt) return send(res, 400, { ok: false, error: 'prompt required' });
      queue = queue.then(async () => {
        try { send(res, 200, { ok: true, engine: 'chatgpt', text: await ask(prompt) }); }
        catch (e) { send(res, e.code || 500, { ok: false, error: String(e.message || e) }); }
      });
    });
    return;
  }
  send(res, 404, { ok: false, error: 'not found' });
}).listen(PORT, '127.0.0.1', () => console.log('chatgpt-bridge on 127.0.0.1:' + PORT));
