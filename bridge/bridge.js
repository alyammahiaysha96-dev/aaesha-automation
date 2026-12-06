// ChatGPT browser bridge for n8n. Listens ONLY on 127.0.0.1:3939.
// POST /ask {prompt} -> {ok, engine:"chatgpt", text}
// GET /health -> {ok, loggedIn}   GET /login -> opens the login page in the visible Chrome window
const http = require('http');
const { chromium } = require('playwright');

const PORT = 3939;
const PROFILE = process.env.BRIDGE_PROFILE || 'C:\\n8n\\chrome-profile';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const ASK_TIMEOUT = 110000;
const COMPOSER = '#prompt-textarea, [data-testid="prompt-textarea"], [contenteditable="true"], textarea[placeholder], [placeholder*="Ask"]';
const ASSIST = '[data-message-author-role="assistant"]';
const STOP = '[data-testid="stop-button"]';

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

async function ask(prompt) {
  const p = await getPage();
  await p.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 45000 });
  if (!(await loggedIn(p))) throw Object.assign(new Error('not_logged_in'), { code: 503 });
  const before = await p.$$eval(ASSIST, els => els.length).catch(() => 0);
  // the composer re-renders right after load: use a fresh locator and retry instead of a stale element handle
  let typed = false;
  for (let i = 0; i < 4 && !typed; i++) {
    try {
      const box = p.locator(COMPOSER).first();
      await box.waitFor({ state: 'visible', timeout: 15000 });
      await p.waitForTimeout(800);
      await box.click({ timeout: 10000 });
      await p.keyboard.insertText(prompt);
      typed = true;
    } catch (e) { await p.waitForTimeout(1500); }
  }
  if (!typed) throw Object.assign(new Error('no_composer'), { code: 500 });
  await p.waitForTimeout(400);
  const send = await p.$('[data-testid="send-button"]');
  if (send) await send.click(); else await p.keyboard.press('Enter');
  const deadline = Date.now() + ASK_TIMEOUT;
  while (Date.now() < deadline) {
    const n = await p.$$eval(ASSIST, els => els.length).catch(() => 0);
    if (n > before) break;
    await p.waitForTimeout(700);
  }
  let last = '', stable = 0;
  while (Date.now() < deadline) {
    const generating = await p.$(STOP);
    const txt = await p.$$eval(ASSIST, els => els.length ? els[els.length - 1].innerText : '').catch(() => '');
    if (txt && txt === last && !generating) { if (++stable >= 3) return txt.trim(); } else stable = 0;
    last = txt;
    await p.waitForTimeout(1000);
  }
  if (last.trim()) return last.trim();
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
