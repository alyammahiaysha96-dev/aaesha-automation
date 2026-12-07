// Claude browser bridge for n8n (Aaesha's Claude Pro in a real Chrome profile).
// Listens ONLY on 127.0.0.1:3940.  Never sends anything to people; it only chats with claude.ai.
// POST /ask {prompt, timeout?}  -> {ok, engine:"claude", text}
// GET  /health                  -> {ok, loggedIn, url}
// GET  /login                   -> opens claude.ai/login in the visible Chrome window (log in once by hand)
const http = require('http');
const fs = require('fs');
const { chromium } = require('playwright');

const PORT = 3940;
const PROFILE = process.env.CLAUDE_PROFILE || 'C:\\n8n\\claude-profile';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const MAX_TIMEOUT = 240000;
const COMPOSER = 'div[contenteditable="true"].ProseMirror, [data-testid="chat-input"] [contenteditable="true"], div[contenteditable="true"][role="textbox"], div[contenteditable="true"]';
const SEND = 'button[aria-label="Send message"], button[aria-label="Send Message"], button[data-testid="send-button"]';
const ASSIST = '[data-testid="assistant-message"], .font-claude-response, .font-claude-message';
const STREAMING = '[data-is-streaming="true"]';
const STOP = 'button[aria-label="Stop response"], button[aria-label="Stop Response"]';

let ctx = null, page = null, queue = Promise.resolve();

async function getPage() {
  if (ctx) {
    const pages = ctx.pages().filter(x => !x.isClosed());
    page = pages.find(x => /claude\.ai/i.test(x.url())) || pages[0] || null;
    if (page) return page;
  }
  const opts = { headless: false, viewport: null, args: ['--disable-blink-features=AutomationControlled', '--start-maximized'] };
  if (fs.existsSync(CHROME)) opts.executablePath = CHROME;
  ctx = await chromium.launchPersistentContext(PROFILE, opts);
  ctx.on('close', () => { ctx = null; page = null; });
  const pages = ctx.pages();
  page = pages.find(x => /claude\.ai/i.test(x.url())) || pages[0] || await ctx.newPage();
  return page;
}

async function loggedIn(p) {
  if (/\/login|\/logout|accounts\.google/i.test(p.url())) return false;
  try {
    await p.waitForSelector(COMPOSER, { timeout: 20000 });
    return !/\/login/i.test(p.url());
  } catch { return false; }
}

async function ask(prompt, timeout) {
  const p = await getPage();
  await p.goto('https://claude.ai/new', { waitUntil: 'domcontentloaded', timeout: 45000 });
  if (!(await loggedIn(p))) throw Object.assign(new Error('not_logged_in'), { code: 503 });
  const before = await p.$$eval(ASSIST, els => els.length).catch(() => 0);
  const box = await p.$(COMPOSER);
  if (!box) throw Object.assign(new Error('no_composer'), { code: 500 });
  await box.click();
  await p.keyboard.insertText(prompt);
  await p.waitForTimeout(600);
  const send = await p.$(SEND);
  if (send) await send.click(); else await p.keyboard.press('Enter');
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const n = await p.$$eval(ASSIST, els => els.length).catch(() => 0);
    if (n > before || await p.$(STREAMING)) break;
    const limit = await p.evaluate(() => /usage limit|message limit|out of free messages|limit reached/i.test(document.body.innerText)).catch(() => false);
    if (limit) throw Object.assign(new Error('usage_limit'), { code: 429 });
    await p.waitForTimeout(800);
  }
  let last = '', stable = 0;
  while (Date.now() < deadline) {
    const busy = (await p.$(STREAMING)) || (await p.$(STOP));
    const txt = await p.$$eval(ASSIST, els => els.length ? els[els.length - 1].innerText : '').catch(() => '');
    if (txt && txt === last && !busy) { if (++stable >= 3) return txt.trim(); } else stable = 0;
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
        if (!/claude\.ai/i.test(p.url())) await p.goto('https://claude.ai/new', { waitUntil: 'domcontentloaded', timeout: 45000 });
        send(res, 200, { ok: true, loggedIn: await loggedIn(p), url: p.url() });
      } catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); }
    });
    return;
  }
  if (req.method === 'GET' && req.url.startsWith('/login')) {
    queue = queue.then(async () => {
      try { const p = await getPage(); await p.bringToFront(); await p.goto('https://claude.ai/login', { timeout: 45000 });
        send(res, 200, { ok: true, msg: 'Log in to Claude inside the Chrome window on the VPS desktop.' }); }
      catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); }
    });
    return;
  }
  if (req.method === 'POST' && req.url.startsWith('/ask')) {
    let body = '';
    req.on('data', c => { body += c; if (body.length > 300000) req.destroy(); });
    req.on('end', () => {
      let prompt = '', timeout = 150000;
      try { const j = JSON.parse(body || '{}'); prompt = String(j.prompt || ''); if (j.timeout) timeout = Math.min(MAX_TIMEOUT, Math.max(20000, Number(j.timeout) || timeout)); } catch {}
      if (!prompt) return send(res, 400, { ok: false, error: 'prompt required' });
      queue = queue.then(async () => {
        try { send(res, 200, { ok: true, engine: 'claude', text: await ask(prompt, timeout) }); }
        catch (e) { send(res, e.code || 500, { ok: false, error: String(e.message || e) }); }
      });
    });
    return;
  }
  send(res, 404, { ok: false, error: 'not found' });
}).listen(PORT, '127.0.0.1', () => console.log('claude-bridge on 127.0.0.1:' + PORT));
