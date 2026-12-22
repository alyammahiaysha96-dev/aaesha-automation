// Browser bridge for n8n (v2, 2026-12-07; 2.3.2: reply detection via 'ChatGPT said:' turn headings). Listens ONLY on 127.0.0.1:3939. One Chrome profile (C:\n8n\chrome-profile).
// ChatGPT:   POST /ask {prompt, timeoutMs?} -> {ok, engine:"chatgpt", text, via}
//            GET /health -> {ok, loggedIn, url, version}   GET /login -> opens ChatGPT login in the visible Chrome
//            GET /debug[?shot=1][&tab=chat|site] -> last failure diagnostics (+ optional JPEG screenshot, base64)
// Freelance sites (mostaql | khamsat | kafiil), read + send on her own logged-in session; nothing is sent unless /site/send is called:
//            GET  /site/status?site=mostaql      -> {ok, loggedIn, cloudflare, url}
//            GET  /site/login?site=mostaql       -> opens the site's login page in the visible Chrome (one-time login by Aaesha)
//            GET  /site/inbox?site=mostaql       -> {ok, loggedIn, threads:[{url, text, unread}]}
//            POST /site/thread {url}             -> {ok, loggedIn, title, text}
//            POST /site/send {url, text, dryRun} -> {ok, sent, verified, shot}
// Image:     POST /image {prompt, refs:[{b64}|{url}], folder, name, returnB64} (ChatGPT session)   GET /asset/get?folder&name
// Agent:     POST /browser/act {steps[],shot,approved}  POST /admin/selfupdate {ref}
//            2.5.0 steps: {do:clear,sel} {do:value,sel,expect,mode:eq|num|starts,len,name} (read-back; mismatch = ERR)
// Queue:     2.9.21 GET /queue (outside the queue) -> {busy,label,busyForMs,waiting}; POST /queue/reset {ifBusyMs?,closeBrowser?} closes only stuck tabs (profile/logins kept, no exit, no posting, no deletion). Every job has a watchdog (JOB_MAX_MS, long routes JOB_LONG_MS).
// Sessions:  2.5.0 POST /site/relogin {site} [Basic auth]  POST /site/reset {site,user}  POST /site/find {url,needles,sels}  GET /site/list
//            sites: mostaql khamsat (Google SSO) kafiil fiverr freelancer peopleperhour guru contra ureed baaeed (password)
// Web:       POST /web/read {url} -> {ok,title,url,text,links[[text,href]],ogImage} (read-only, for official sources)
// Slides:    POST /slides {id, slides:[{kind:cover|info, photoUrl, series, title|heading, kicker, sub, rows:[[label,value]], note, credit, focus:[x,y]}]} -> files in ASSET_DIR/slides
//            POST /asset/put {folder,name,url,headers} streams a file to a presigned URL
// Assets:    POST /asset/save {folder,name,b64}  GET /asset/list?folder=  POST /asset/upload {site:adobe|dreamstime|vecteezy|redbubble, folder, files[]}  GET /asset/login?site=
const http = require('http');
const fs = require('fs');
const path = require('path');
const https = require('https');
const SL = require('./slides.js');
const { chromium, devices } = require('playwright');

const VERSION = '2.9.29';
const PORT = 3939;
const PROFILE = process.env.BRIDGE_PROFILE || 'C:\\n8n\\chrome-profile';
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const DIAG_DIR = process.env.BRIDGE_DIAG || 'C:\\n8n\\bridge\\diag';
const ASK_TIMEOUT = Number(process.env.BRIDGE_ASK_TIMEOUT || 105000);
const TEMP_CHAT = process.env.BRIDGE_TEMP_CHAT !== '0';
const COMPOSERS = ['#prompt-textarea', '#pending-home-input', '[data-testid="prompt-textarea"]', '[data-testid="pending-home-input"]', 'div.ProseMirror[contenteditable="true"]', 'textarea[name="prompt-textarea"]', 'main [contenteditable="true"]', 'main textarea', 'form [contenteditable="true"]', '[contenteditable="true"][role="textbox"]', 'form textarea'];
const COMPOSER_Q = '#prompt-textarea, #pending-home-input, [data-testid="prompt-textarea"], [data-testid="pending-home-input"], main [contenteditable="true"], form [contenteditable="true"], [contenteditable="true"][role="textbox"], main textarea, form textarea';
const SEND_BTNS = ['[data-testid="send-button"]:not([disabled])', '#composer-submit-button:not([disabled])', 'button[aria-label*="Send"]:not([disabled])', 'button[aria-label*="إرسال"]:not([disabled])'];
const GOOGLE_EMAIL = process.env.BRIDGE_GOOGLE_EMAIL || 'alyammahi.aysha96@gmail.com';
// auth: 'google' = sign in through the persistent Google session (Hsoub SSO); 'password' = stored credential (n8n Basic header or local DPAPI vault), Google button as fallback.
const SITES = {
  mostaql: { host: /(^|\.)mostaql\.com$/i, inbox: 'https://mostaql.com/messages', login: 'https://mostaql.com/login', thread: /mostaql\.com\/message\/\d+/i, auth: 'google', mailFrom: 'hsoub.com' },
  khamsat: { host: /(^|\.)khamsat\.com$/i, inbox: 'https://khamsat.com/messages', login: 'https://khamsat.com/login', thread: /khamsat\.com\/messages?\/[\w-]+/i, auth: 'google', mailFrom: 'hsoub.com' },
  kafiil: { host: /(^|\.)kafiil\.com$/i, inbox: 'https://kafiil.com/chat', login: 'https://kafiil.com/user/login', forgot: 'https://kafiil.com/user/password/reset', thread: /kafiil\.com\/chat\/[\w-]+/i, auth: 'password', mailFrom: 'kafiil.com' },
  fiverr: { host: /(^|\.)fiverr\.com$/i, inbox: 'https://www.fiverr.com/inbox', login: 'https://www.fiverr.com/login', thread: /fiverr\.com\/inbox\/[\w-]+/i, auth: 'password', mailFrom: 'fiverr.com' },
  freelancer: { host: /(^|\.)freelancer\.com$/i, inbox: 'https://www.freelancer.com/messages', login: 'https://www.freelancer.com/login', thread: /freelancer\.com\/messages\/thread\/\d+/i, auth: 'password', mailFrom: 'freelancer.com' },
  peopleperhour: { host: /(^|\.)peopleperhour\.com$/i, inbox: 'https://www.peopleperhour.com/dashboard', login: 'https://www.peopleperhour.com/site/login', thread: /peopleperhour\.com\/.*conversation/i, auth: 'password', mailFrom: 'peopleperhour.com' },
  guru: { host: /(^|\.)guru\.com$/i, inbox: 'https://www.guru.com/', login: 'https://www.guru.com/login.aspx', thread: /guru\.com\/.*inbox/i, auth: 'password', mailFrom: 'guru.com' },
  contra: { host: /(^|\.)contra\.com$/i, inbox: 'https://contra.com/', login: 'https://contra.com/log-in', thread: /contra\.com\/inbox\/[\w-]+/i, auth: 'password', mailFrom: 'contra.com' },
  ureed: { host: /(^|\.)ureed\.com$/i, inbox: 'https://app.ureed.com/', login: 'https://app.ureed.com/login', forgot: 'https://app.ureed.com/forgot-password', thread: /ureed\.com\/.*messages/i, auth: 'password', mailFrom: 'ureed.com' },
  baaeed: { host: /(^|\.)baaeed\.com$/i, inbox: 'https://baaeed.com/', login: 'https://baaeed.com/login', thread: /baaeed\.com\/.*messages/i, auth: 'password', mailFrom: 'baaeed.com' },
};
const LOGIN_URL_RX = /\/(login|log-in|signin|sign-in|sign_in|auth)\b|accounts\.hsoub\.com|accounts\.google\.com/i;
// Keep the Chrome profile persistent: restore the last session on start and never "clear cookies on exit".
function keepProfilePersistent() {
  try {
    const f = path.join(PROFILE, 'Default', 'Preferences'); if (!fs.existsSync(f)) return;
    const j = JSON.parse(fs.readFileSync(f, 'utf8')); let ch = false;
    j.session = j.session || {}; if (j.session.restore_on_startup !== 1) { j.session.restore_on_startup = 1; ch = true; }
    j.profile = j.profile || {}; const cs = j.profile.default_content_setting_values = j.profile.default_content_setting_values || {};
    if (cs.cookies !== undefined && cs.cookies !== 1) { cs.cookies = 1; ch = true; }
    if (ch) { fs.copyFileSync(f, f + '.bak-bridge'); fs.writeFileSync(f, JSON.stringify(j)); }
  } catch (e) { console.log('prefs patch skipped: ' + e.message); }
}
try { fs.mkdirSync(DIAG_DIR, { recursive: true }); } catch {}

let ctx = null, chatPage = null, sitePage = null, queue = Promise.resolve(), lastDiag = null;

async function context() {
  if (ctx) return ctx;
  const opts = { headless: false, viewport: null, args: ['--disable-blink-features=AutomationControlled', '--start-maximized'] };
  if (fs.existsSync(CHROME)) opts.executablePath = CHROME;
  keepProfilePersistent();
  ctx = await chromium.launchPersistentContext(PROFILE, opts);
  ctx.on('close', () => { ctx = null; chatPage = null; sitePage = null; });
  return ctx;
}
async function getChat() {
  const c = await context();
  if (chatPage && !chatPage.isClosed()) return chatPage;
  const pages = c.pages().filter(x => !x.isClosed());
  chatPage = pages.find(x => /chatgpt\.com/i.test(x.url())) || pages.find(x => x !== sitePage && /^about:blank|^chrome:/.test(x.url())) || await c.newPage();
  return chatPage;
}
async function getSite() {
  const c = await context();
  if (sitePage && !sitePage.isClosed()) return sitePage;
  sitePage = await c.newPage();
  return sitePage;
}

async function loggedIn(p) {
  try {
    await p.waitForFunction(() => {
      const loginBtn = document.querySelector('[data-testid="login-button"]');
      const loginText = [...document.querySelectorAll('button, a')].some(b => /^(log in|sign in|تسجيل الدخول)$/i.test((b.innerText || '').trim()));
      const composer = document.querySelector('#prompt-textarea, #pending-home-input, [data-testid="prompt-textarea"], [contenteditable="true"], textarea');
      return !loginBtn && !loginText && !!composer;
    }, { timeout: 20000 });
    return true;
  } catch { return false; }
}

async function dismissOverlays(p) {
  try {
    await p.keyboard.press('Escape').catch(() => {});
    const labels = /^(stay logged out|maybe later|not now|dismiss|close|okay|ok|got it|no thanks|continue|ليس الآن|لاحقًا|لاحقاً|إغلاق|حسنًا|حسنا|فهمت|متابعة)$/i;
    const btns = p.locator('div[role="dialog"] button, [data-testid="modal"] button');
    const n = Math.min(await btns.count().catch(() => 0), 12);
    for (let i = 0; i < n; i++) {
      const b = btns.nth(i);
      const t = ((await b.innerText().catch(() => '')) || '').trim();
      if (labels.test(t) && await b.isVisible().catch(() => false)) { await b.click({ timeout: 2000 }).catch(() => {}); await p.waitForTimeout(400); }
    }
  } catch {}
}

// Parse ChatGPT's SSE conversation stream (old full-message events and the newer delta/patch encoding).
function parseSSE(body) {
  const msgs = {}, order = []; let cur = null, lastP = null;
  const setMsg = (m) => {
    if (!m || !m.author) return;
    const id = m.id || ('m' + order.length);
    if (!msgs[id]) order.push(id);
    const parts = m.content && Array.isArray(m.content.parts) ? m.content.parts.filter(x => typeof x === 'string').join('') : '';
    msgs[id] = { role: m.author.role, ct: m.content && m.content.content_type, text: parts, ch: m.channel || m.recipient || '' };
    cur = id;
  };
  const apply = (op) => {
    if (!op || typeof op !== 'object') return;
    if (op.o === 'patch' && Array.isArray(op.v)) { op.v.forEach(apply); return; }
    const p = op.p !== undefined ? op.p : lastP;
    if (op.p !== undefined) lastP = op.p;
    if (op.v && typeof op.v === 'object' && !Array.isArray(op.v) && op.v.message) { setMsg(op.v.message); return; }
    if (typeof op.v === 'string' && cur && msgs[cur] && /\/message\/content\/parts\/0$/.test(p || '')) {
      const o = op.o || 'append';
      if (o === 'append') msgs[cur].text += op.v; else if (o === 'replace' || o === 'add') msgs[cur].text = op.v;
    }
  };
  for (const line of String(body || '').split(/\r?\n/)) {
    if (!line.startsWith('data:')) continue;
    const d = line.slice(5).trim();
    if (!d || d === '[DONE]') continue;
    let ev; try { ev = JSON.parse(d); } catch { continue; }
    if (typeof ev === 'string') continue;
    if (ev.message) setMsg(ev.message); else apply(ev);
  }
  const a = order.map(id => msgs[id]).filter(m => m.role === 'assistant' && (!m.ct || m.ct === 'text') && m.text.trim());
  return a.length ? a[a.length - 1].text.trim() : '';
}

async function uiState(p) {
  return p.evaluate(() => {
    const sels = ['[data-message-author-role="assistant"]', '[data-turn="assistant"]', 'article[data-turn="assistant"]', '[data-testid="assistant-message"]'];
    let nodes = [];
    for (const s of sels) { nodes = Array.from(document.querySelectorAll(s)); if (nodes.length) break; }
    if (!nodes.length) nodes = Array.from(document.querySelectorAll('.markdown')); // last resort
    // 2.3.2 (2026-12-07): ChatGPT dropped data-message-author-role / data-turn; turns now carry screen-reader headings
    // "You said:" / "ChatGPT said:". Find those text nodes and use their turn container.
    const AS_RX = /^(ChatGPT said:|قال ChatGPT:|ChatGPT قال:)$/i, US_RX = /^(You said:|قلت:|أنت قلت:)$/i;
    const headEls = (rx) => { const out = []; const w = document.createTreeWalker(document.querySelector('main') || document.body, NodeFilter.SHOW_TEXT); let t; while ((t = w.nextNode())) { if (rx.test((t.nodeValue || '').trim()) && t.parentElement) out.push(t.parentElement); } return out; };
    const turnOf = (h) => { let c = h.closest('article, section, [data-testid^="conversation-turn-"], [data-turn]'); if (c) return c; c = h.parentElement; const hl = (h.innerText || h.textContent || '').trim().length; while (c && c !== document.body && ((c.innerText || '').trim().length <= hl + 1)) c = c.parentElement; return c; };
    const clean = (s) => String(s || '').replace(/^\s*(ChatGPT said:|قال ChatGPT:|ChatGPT قال:)\s*/i, '').replace(/^\s*(Thought for [^\n]*|Thinking[^\n]*)\n+/i, '').trim();
    let headTxt = null;
    if (!nodes.length) {
      const hs = headEls(AS_RX);
      if (hs.length) { nodes = hs.map(turnOf).filter(Boolean); const lt = nodes[nodes.length - 1]; const md = lt.querySelector('.markdown, [class*="markdown"], .prose'); if (md) headTxt = clean(md.innerText || ''); else { const cl = lt.cloneNode(true); cl.querySelectorAll('button, svg, [role="button"], h1, h2, h3, h4, h5, h6, .sr-only').forEach(x => x.remove()); headTxt = clean(cl.textContent || ''); } }
    }
    let bodyN = 0, bodyTxt = '';
    if (!nodes.length) { // final fallback: parse the visible page text
      const bt = ((document.querySelector('main') || document.body).innerText || '');
      const parts = bt.split(/(?:^|\s)(?:ChatGPT said:|قال ChatGPT:)\s*/i); bodyN = parts.length - 1;
      if (bodyN) bodyTxt = parts[parts.length - 1].split(/\s*(?:ChatGPT can make mistakes|Latest response|You said:|يمكن أن يرتكب ChatGPT أخطاء)/i)[0].trim();
    }
    const last = nodes.length ? nodes[nodes.length - 1] : null;
    const txt = headTxt !== null ? headTxt : (last ? ((last.querySelector('.markdown') || last).innerText || '').trim() : bodyTxt);
    if (!nodes.length && bodyN) nodes = new Array(bodyN).fill(null);
    let users = document.querySelectorAll('[data-message-author-role="user"], [data-turn="user"]').length;
    if (!users) users = headEls(US_RX).length;
    const generating = !!(document.querySelector('[data-testid="stop-button"]') || document.querySelector('button[aria-label*="Stop"]') || document.querySelector('button[aria-label*="stop"]') || document.querySelector('button[aria-label*="إيقاف"]'));
    const turns = document.querySelectorAll('[data-testid^="conversation-turn-"]');
    const lastTurn = turns.length ? turns[turns.length - 1] : (last && (last.closest('article, section') || last));
    const copied = !!(lastTurn && lastTurn.querySelector('[data-testid="copy-turn-action-button"], button[aria-label*="Copy"], button[aria-label*="نسخ"]'));
    const ae = document.activeElement; const comp = (ae && ae.matches && ae.matches('[contenteditable="true"], textarea')) ? ae : document.querySelector('#prompt-textarea, #pending-home-input, [data-testid="prompt-textarea"], main [contenteditable="true"], form [contenteditable="true"], main textarea');
    const compText = comp ? (comp.innerText || comp.value || '').trim() : null;
    const body = ((document.body && document.body.innerText) || '').replace(/\s+/g, ' ');
    const limit = /(you've reached|you have reached|usage cap|limit reached|try again later|لقد وصلت|وصلت إلى الحد)/i.test(body.slice(-3000));
    return { n: nodes.length, users, txt, generating, copied, url: location.href, compText, limit, body: body.slice(0, 300), tail: body.slice(-300) };
  });
}

async function shot(p, file) {
  try { const b = await p.screenshot({ type: 'jpeg', quality: 55 }); if (file) fs.writeFileSync(path.join(DIAG_DIR, file), b); return b.toString('base64'); } catch { return ''; }
}

async function typeAndSend(p, prompt) {
  let box = null;
  for (let i = 0; i < 4 && !box; i++) {
    for (const s of COMPOSERS) {
      const l = p.locator(s).first();
      if (await l.count().catch(() => 0) && await l.isVisible().catch(() => false)) { box = l; break; }
    }
    if (!box) { await dismissOverlays(p); await p.waitForTimeout(1500); }
  }
  if (!box) throw Object.assign(new Error('no_composer'), { code: 500 });
  await box.click({ timeout: 10000 });
  await p.waitForTimeout(600);
  for (const s of COMPOSERS) { const l = p.locator(s).first(); if (await l.count().catch(() => 0) && await l.isVisible().catch(() => false)) { box = l; break; } } // home placeholder (#pending-home-input) can swap into the real composer after focus
  await box.click({ timeout: 5000 }).catch(() => {});
  await p.keyboard.insertText(prompt);
  await p.waitForTimeout(500);
  let st = await uiState(p).catch(() => ({}));
  if (!st.compText) { // insertText did not land (e.g. hidden textarea focused): try fill
    try { await box.fill(prompt, { timeout: 8000 }); } catch {}
    await p.waitForTimeout(400);
  }
  const before = await uiState(p).catch(() => ({ users: 0, n: 0 }));
  let clicked = false;
  for (let t = 0; t < 10 && !clicked; t++) {
    for (const s of SEND_BTNS) {
      const b = p.locator(s).first();
      if (await b.count().catch(() => 0) && await b.isVisible().catch(() => false)) { await b.click({ timeout: 5000 }).catch(() => {}); clicked = true; break; }
    }
    if (!clicked) await p.waitForTimeout(500);
  }
  if (!clicked) await box.press('Enter').catch(() => p.keyboard.press('Enter'));
  // confirm the message left the composer
  for (let t = 0; t < 12; t++) {
    await p.waitForTimeout(800);
    const s2 = await uiState(p).catch(() => ({}));
    if (s2.users > before.users || s2.generating || /\/c\//.test(s2.url || '') || (s2.compText === '' && before.compText)) return before;
    if (t === 5) { await dismissOverlays(p); await box.press('Enter').catch(() => {}); }
  }
  return before; // unknown; the wait loop will decide
}

async function ask(prompt, timeoutMs) {
  const p = await getChat();
  const limitMs = Math.max(20000, Math.min(Number(timeoutMs) || ASK_TIMEOUT, 280000));
  const url = TEMP_CHAT ? 'https://chatgpt.com/?temporary-chat=true' : 'https://chatgpt.com/';
  await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 });
  if (!(await loggedIn(p))) throw Object.assign(new Error('not_logged_in'), { code: 503 });
  await dismissOverlays(p);
  const cap = { done: false, text: '', err: '' };
  const onResp = async (r) => {
    try {
      if (r.request().method() !== 'POST' || !/\/backend-api\/(f\/)?conversation(\?|$)/.test(r.url())) return;
      const body = await r.text();
      const t = parseSSE(body);
      if (t) { cap.text = t; cap.done = true; } else cap.err = 'sse_empty:' + body.length;
    } catch (e) { cap.err = String(e.message || e).slice(0, 200); }
  };
  p.on('response', onResp);
  try {
    const before = await typeAndSend(p, prompt);
    const deadline = Date.now() + limitMs;
    let last = '', stable = 0, st = {};
    while (Date.now() < deadline) {
      if (cap.done && cap.text) { await p.waitForTimeout(300); return { text: cap.text, via: 'network' }; }
      try {
        st = await uiState(p);
        if (st.limit && !st.generating && !(st.n > (before.n || 0))) throw Object.assign(new Error('chatgpt_limit'), { code: 429 });
        if (st.n > (before.n || 0) && st.txt) {
          if (st.txt === last && !st.generating) { if (st.copied || ++stable >= 3) return { text: st.txt, via: 'dom' }; }
          else stable = 0;
          last = st.txt;
        }
      } catch (e) { if (e.code) throw e; }
      await p.waitForTimeout(1000);
    }
    if (last.trim()) return { text: last.trim(), via: 'dom-partial' };
    lastDiag = { at: new Date().toISOString(), what: 'ask_timeout', before, state: st, cap, shot: 'last_ask.jpg' };
    await shot(p, 'last_ask.jpg');
    throw Object.assign(new Error('timeout'), { code: 504, diag: lastDiag });
  } finally { p.off('response', onResp); }
}

// ---------------- freelance sites ----------------
function siteOf(name, url) {
  if (name && SITES[name]) return [name, SITES[name]];
  try { const h = new URL(url).hostname; for (const k in SITES) if (SITES[k].host.test(h)) return [k, SITES[k]]; } catch {}
  return [null, null];
}
async function pageState(p) {
  return p.evaluate(() => {
    const t = document.title || '';
    const cloudflare = /just a moment|attention required|cloudflare/i.test(t) || !!document.querySelector('#challenge-form, #cf-challenge-running, iframe[src*="challenges.cloudflare"]');
    const pw = !!document.querySelector('input[type="password"]');
    return { title: t, url: location.href, cloudflare, password: pw };
  });
}
async function openSite(url) {
  const p = await getSite();
  await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 });
  await p.waitForTimeout(2500);
  let s = await pageState(p);
  if (s.cloudflare) { await p.waitForTimeout(8000); s = await pageState(p); }
  // 2.6.3: a page with no password box is NOT proof of a session — logged-out headers show «Log in / Sign up / تسجيل الدخول / حساب جديد», and 404 pages prove nothing
  const head = await p.evaluate(() => { const h = document.querySelector('header, nav, .navbar, #header') || document.body; return { t: (h ? h.innerText : '').slice(0, 1500), title: document.title || '' }; }).catch(() => ({ t: '', title: '' }));
  const loggedOutTxt = /(^|\n|\s)(log ?in|sign ?in|sign ?up|join now|تسجيل الدخول|تسجيل دخول|حساب جديد|دخول)(\s|\n|$)/i.test(head.t);
  const notFound = /page not found|404|غير موجودة|page-not-found/i.test(head.title + ' ' + s.url);
  const loggedIn = !s.password && !LOGIN_URL_RX.test(s.url) && !loggedOutTxt && !notFound;
  return { p, s, loggedIn };
}
async function siteInbox(name) {
  const [k, S] = siteOf(name);
  if (!S) throw Object.assign(new Error('unknown site'), { code: 400 });
  const { p, s, loggedIn } = await openSite(S.inbox);
  if (!loggedIn || s.cloudflare) return { ok: true, site: k, loggedIn, cloudflare: s.cloudflare, url: s.url, threads: [] };
  const threads = await p.evaluate((reSrc) => {
    const re = new RegExp(reSrc, 'i'); const seen = {}; const out = [];
    for (const a of document.querySelectorAll('a[href]')) {
      const href = a.href; if (!re.test(href) || seen[href]) continue; seen[href] = 1;
      const box = a.closest('li, tr, article, .message, [class*="message"], [class*="conversation"], [class*="item"]') || a;
      const text = (box.innerText || a.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400);
      const cls = ((box.className || '') + ' ' + (a.className || '')).toString();
      const unread = /unread|new|غير مقروء/i.test(cls) || !!box.querySelector('.badge, [class*="unread"], [class*="new"]');
      out.push({ url: href, text, unread });
      if (out.length >= 25) break;
    }
    return out;
  }, S.thread.source);
  return { ok: true, site: k, loggedIn: true, url: s.url, threads };
}
async function siteThread(url) {
  const [k] = siteOf(null, url);
  if (!k) throw Object.assign(new Error('url not allowed'), { code: 400 });
  const { p, s, loggedIn } = await openSite(url);
  if (!loggedIn || s.cloudflare) return { ok: true, site: k, loggedIn, cloudflare: s.cloudflare, url: s.url, text: '' };
  const text = await p.evaluate(() => {
    const root = document.querySelector('main, #main, .main-content, [role="main"]') || document.body;
    return (root.innerText || '').replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  });
  return { ok: true, site: k, loggedIn: true, url: s.url, title: s.title, text: text.slice(-8000) };
}
async function siteSend(url, text, dryRun) {
  const [k] = siteOf(null, url);
  if (!k) throw Object.assign(new Error('url not allowed'), { code: 400 });
  if (!text || String(text).trim().length < 2) throw Object.assign(new Error('text required'), { code: 400 });
  const { p, s, loggedIn } = await openSite(url);
  if (!loggedIn || s.cloudflare) return { ok: false, site: k, loggedIn, cloudflare: s.cloudflare, error: s.cloudflare ? 'cloudflare' : 'not_logged_in' };
  // biggest visible textarea / contenteditable = reply box
  const handle = await p.evaluateHandle(() => {
    const els = [...document.querySelectorAll('textarea, [contenteditable="true"]')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 50 && r.height > 15 && getComputedStyle(e).visibility !== 'hidden'; });
    els.sort((a, b) => (b.getBoundingClientRect().width * b.getBoundingClientRect().height) - (a.getBoundingClientRect().width * a.getBoundingClientRect().height));
    return els[0] || null;
  });
  const box = handle.asElement();
  if (!box) { await shot(p, 'site_nobox.jpg'); return { ok: false, site: k, error: 'no_reply_box', shot: await shot(p) }; }
  await box.scrollIntoViewIfNeeded().catch(() => {});
  const isTA = await box.evaluate(e => e.tagName === 'TEXTAREA');
  if (isTA) await box.fill(String(text)); else { await box.click(); await p.keyboard.insertText(String(text)); }
  const btn = await p.evaluateHandle((el) => {
    const scope = el.closest('form') || el.parentElement.parentElement.parentElement || document;
    const cands = [...scope.querySelectorAll('button, input[type="submit"]')].filter(b => { const r = b.getBoundingClientRect(); return r.width > 5 && r.height > 5 && !b.disabled; });
    const byText = cands.find(b => /(إرسال|ارسال|أرسل|ارسل|send|رد|submit)/i.test((b.innerText || b.value || b.getAttribute('aria-label') || '').trim()));
    return byText || cands.find(b => b.type === 'submit') || null;
  }, box);
  const b = btn.asElement();
  if (dryRun) { const sh = await shot(p); if (isTA) await box.fill(''); return { ok: true, site: k, dryRun: true, foundBox: true, foundButton: !!b, shot: sh }; }
  if (!b) { const sh = await shot(p, 'site_nobtn.jpg'); return { ok: false, site: k, error: 'no_send_button', shot: sh }; }
  await b.click({ timeout: 8000 });
  await p.waitForTimeout(4000);
  await p.reload({ waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await p.waitForTimeout(2500);
  const probe = String(text).replace(/\s+/g, ' ').trim().slice(0, 40);
  const verified = await p.evaluate((pr) => (document.body.innerText || '').replace(/\s+/g, ' ').includes(pr), probe);
  const sh = await shot(p, 'site_sent.jpg');
  return { ok: true, site: k, sent: true, verified, shot: sh };
}


// ---------------- stock / POD assets on the VPS (no dependency on the Grok box) ----------------
const ASSET_DIR = process.env.BRIDGE_ASSETS || 'C:\\n8n\\assets';
const UPLOAD = {
  adobe: { url: 'https://contributor.stock.adobe.com/en/uploads', open: /^(upload|browse|رفع)$/i },
  dreamstime: { url: 'https://www.dreamstime.com/upload', open: /^(upload|browse|select files)$/i },
  vecteezy: { url: 'https://www.vecteezy.com/upload', open: /^(upload|browse|select files)$/i },
  redbubble: { url: 'https://www.redbubble.com/portfolio/images/new', open: /^(upload|choose file)$/i },
};
const safeName = (n) => String(n || '').replace(/[^\w.\-]/g, '_').slice(0, 120);
function assetSave(j) {
  const dir = path.join(ASSET_DIR, safeName(j.folder || 'stock')); fs.mkdirSync(dir, { recursive: true });
  const f = path.join(dir, safeName(j.name)); if (!j.b64) throw Object.assign(new Error('b64 required'), { code: 400 });
  fs.writeFileSync(f, Buffer.from(String(j.b64), 'base64')); return { ok: true, file: f, bytes: fs.statSync(f).size };
}
function assetList(folder) {
  const dir = path.join(ASSET_DIR, safeName(folder || 'stock')); if (!fs.existsSync(dir)) return { ok: true, files: [] };
  return { ok: true, dir, files: fs.readdirSync(dir).map(n => ({ name: n, bytes: fs.statSync(path.join(dir, n)).size })) };
}
async function assetUpload(j) {
  const U = UPLOAD[j.site]; if (!U) throw Object.assign(new Error('unknown site'), { code: 400 });
  const dir = path.join(ASSET_DIR, safeName(j.folder || 'stock'));
  const files = (j.files || []).map(n => path.join(dir, safeName(n))).filter(f => fs.existsSync(f));
  if (!files.length) return { ok: false, error: 'no_files_on_vps' };
  const { p, s, loggedIn } = await openSite(U.url);
  if (!loggedIn || s.cloudflare) return { ok: false, site: j.site, loggedIn, cloudflare: s.cloudflare, error: s.cloudflare ? 'cloudflare' : 'not_logged_in', url: s.url };
  let input = p.locator('input[type="file"]').first();
  if (!(await input.count())) {
    const btns = p.locator('button, a, [role="button"]'); const n = Math.min(await btns.count(), 60);
    for (let i = 0; i < n; i++) { const b = btns.nth(i); const t = ((await b.innerText().catch(() => '')) || '').trim(); if (U.open.test(t) && await b.isVisible().catch(() => false)) { await b.click().catch(() => {}); await p.waitForTimeout(2000); break; } }
    input = p.locator('input[type="file"]').first();
  }
  if (!(await input.count())) { const sh = await shot(p, 'upload_noinput.jpg'); return { ok: false, site: j.site, error: 'no_file_input', shot: sh }; }
  if (j.dryRun) return { ok: true, site: j.site, dryRun: true, files: files.length, foundInput: true };
  await input.setInputFiles(files);
  const waitMs = Math.min(600000, 60000 + files.length * 45000); const t0 = Date.now();
  // wait until the page stops showing upload progress (generic: no progressbar / "uploading" text) or the time budget ends
  while (Date.now() - t0 < waitMs) {
    await p.waitForTimeout(5000);
    const busy = await p.evaluate(() => !!document.querySelector('[role="progressbar"], progress') || /uploading|جار(ي)? الرفع|in progress/i.test(document.body.innerText.slice(0, 20000)));
    if (!busy && Date.now() - t0 > 20000) break;
  }
  const sh = await shot(p, 'upload_' + j.site + '.jpg');
  return { ok: true, site: j.site, uploaded: files.length, note: 'files handed to the site uploader; titles/keywords/AI flag are set in the next step', shot: sh };
}


// ---------------- read-only web reader (official sources for the guide factory) ----------------
let webPage = null;
async function webRead(j) {
  const url = String(j.url || ''); if (!/^https:\/\//.test(url)) throw Object.assign(new Error('https url required'), { code: 400 });
  const c = await context(); if (!webPage || webPage.isClosed()) webPage = await c.newPage();
  const p = webPage;
  const r = await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(e => ({ err: e }));
  await p.waitForTimeout(j.waitMs || 3500);
  let s = await p.evaluate(() => ({ t: document.title, cf: /just a moment|attention required/i.test(document.title) }));
  if (s.cf) { await p.waitForTimeout(9000); }
  // expand cookie banners / accordions that hide opening hours and prices
  await p.evaluate(() => { for (const b of document.querySelectorAll('button, [role="button"], summary')) { const t = (b.innerText || '').trim(); if (/^(accept|accept all|agree|ok|got it|موافق|قبول)$/i.test(t)) b.click(); } document.querySelectorAll('details').forEach(d => d.open = true); }).catch(() => {});
  const out = await p.evaluate((maxLinks) => {
    const main = document.querySelector('main') || document.body;
    const txt = (main.innerText || '').replace(/\n{3,}/g, '\n\n');
    const links = []; const seen = new Set();
    for (const a of document.querySelectorAll('a[href]')) { const h = a.href; const t = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' '); if (!t || t.length < 3 || seen.has(h) || !/^https?:/.test(h)) continue; seen.add(h); links.push([t.slice(0, 120), h]); if (links.length >= maxLinks) break; }
    const og = (n) => { const m = document.querySelector('meta[property="' + n + '"], meta[name="' + n + '"]'); return m ? m.content : ''; };
    return { title: document.title, url: location.href, text: txt.slice(0, 40000), links, ogImage: og('og:image'), description: og('og:description') || og('description') };
  }, j.maxLinks || 250);
  return Object.assign({ ok: out.text.length > 200, status: r && r.status ? r.status() : 0 }, out);
}



// ---------------- ChatGPT image generation with reference images (Layla Hart and others) ----------------
// POST /image {prompt, refs:[{b64, name?, mime?}|{url}], folder?, name?, timeoutMs?} -> {ok, file, bytes, b64?, src}
// Uses the logged-in ChatGPT session: attaches the reference images, sends the prompt, waits for the generated image,
// downloads it with the session and saves it to ASSET_DIR/<folder>/<name>. returnB64:true also returns the bytes.
async function fetchBuf(u) { return new Promise((ok, bad) => { const g = (x, n) => https.get(x, { headers: { 'User-Agent': 'Mozilla/5.0' } }, (r) => { if ([301, 302, 303, 307, 308].includes(r.statusCode) && r.headers.location && n < 4) return g(new URL(r.headers.location, x).href, n + 1); if (r.statusCode !== 200) return bad(new Error('ref http ' + r.statusCode)); const c = []; r.on('data', d => c.push(d)); r.on('end', () => ok({ buf: Buffer.concat(c), mime: String(r.headers['content-type'] || 'image/png').split(';')[0] })); }).on('error', bad); g(u, 0); }); }
async function imageGen(j) {
  const prompt = String(j.prompt || ''); if (!prompt) throw Object.assign(new Error('prompt required'), { code: 400 });
  const limitMs = Math.max(60000, Math.min(Number(j.timeoutMs) || 240000, 290000));
  const files = [];
  for (const [i, r] of (j.refs || []).slice(0, 8).entries()) {
    if (r.b64) files.push({ name: safeName(r.name || ('ref' + i + '.png')), mimeType: r.mime || 'image/png', buffer: Buffer.from(String(r.b64), 'base64') });
    else if (/^https:\/\//.test(String(r.url || ''))) { const f = await fetchBuf(r.url); files.push({ name: safeName(r.name || ('ref' + i + '.' + (f.mime.split('/')[1] || 'png'))), mimeType: f.mime, buffer: f.buf }); }
  }
  const p = await getChat();
  await p.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 45000 });
  if (!(await loggedIn(p))) throw Object.assign(new Error('not_logged_in'), { code: 503 });
  await dismissOverlays(p);
  const seen = new Set(await p.evaluate(() => [...document.querySelectorAll('img')].map(i => i.src)));
  if (files.length) {
    const inp = p.locator('input[type="file"]').first();
    await inp.setInputFiles(files, { timeout: 20000 });
    // wait for the attachments to finish uploading (thumbnails present, send button enabled)
    for (let t = 0; t < 40; t++) { await p.waitForTimeout(1000); const busy = await p.evaluate(() => !!document.querySelector('[role="progressbar"], .animate-spin')); if (!busy && t > 2) break; }
  }
  const netImgs = []; const onResp = async (r) => { try { const u = r.url(); const ct = (r.headers()['content-type'] || ''); if (/^image\//.test(ct) && /oaiusercontent|backend-api\/(estuary|files)|sdmntpr|files\.oai/.test(u)) { const len = Number(r.headers()['content-length'] || 0); if (!len || len > 150000) netImgs.push({ u, t: Date.now(), len }); } } catch {} };
  p.on('response', onResp);
  let src = '', lastSrc = '', stable = 0;
  try {
  await typeAndSend(p, prompt);
  const t0 = Date.now(); const deadline = t0 + limitMs;
  while (Date.now() < deadline) {
    await p.waitForTimeout(2500);
    const st = await p.evaluate((seenArr) => {
      const seen = new Set(seenArr);
      const turns = [...document.querySelectorAll('[data-message-author-role="assistant"], [data-turn="assistant"], article')];
      const last = turns[turns.length - 1];
      const scope = [...(last ? last.querySelectorAll('img') : []), ...document.querySelectorAll('main img')];
      const big = scope.filter(i => !seen.has(i.src) && i.complete && (i.naturalWidth || 0) >= 512 && /oaiusercontent|backend-api\/(estuary|files)|sdmntpr|files\.oai|^blob:/.test(i.src)).map(i => i.src);
      const body = (document.body.innerText || '');
      const gen = !!document.querySelector('button[data-testid="stop-button"], [aria-label*="Stop"], [aria-label*="إيقاف"]') || /(Creating image|Generating image|جارٍ إنشاء الصورة|جاري إنشاء الصورة)/i.test(body.slice(-2000));
      return { big, gen, txt: last ? (last.innerText || '').slice(-300) : '' };
    }, [...seen]).catch(() => ({ big: [], gen: true }));
    const cand = (st.big || []).pop() || '';
    if (cand && !st.gen) { if (cand === lastSrc && ++stable >= 2) { src = cand; break; } lastSrc = cand; } else stable = 0;
    // network fallback: a large generated image arrived and the page stopped generating for a few polls
    if (!src && !st.gen && netImgs.length && Date.now() - netImgs[netImgs.length - 1].t > 6000) { src = netImgs[netImgs.length - 1].u; break; }
    if (!st.gen && !cand && /can't|cannot|unable|policy|limit|لا أستطيع/i.test(st.txt || '') && Date.now() > t0 + 30000) throw Object.assign(new Error('chatgpt_refused: ' + st.txt.slice(-200)), { code: 422 });
  }
  } finally { p.off('response', onResp); }
  if (!src) { await shot(p, 'last_image.jpg'); throw Object.assign(new Error('image_timeout'), { code: 504 }); }
  const b64 = await p.evaluate(async (u) => { const r = await fetch(u, { credentials: 'include' }); const b = new Uint8Array(await r.arrayBuffer()); let s = ''; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768)); return btoa(s); }, src);
  const dir = path.join(ASSET_DIR, safeName(j.folder || 'images')); fs.mkdirSync(dir, { recursive: true });
  const f = path.join(dir, safeName(j.name || ('img-' + Date.now() + '.png'))); fs.writeFileSync(f, Buffer.from(b64, 'base64'));
  const out = { ok: true, file: f, folder: safeName(j.folder || 'images'), name: path.basename(f), bytes: fs.statSync(f).size, src, chat: p.url() };
  if (j.returnB64) out.b64 = b64;
  return out;
}
// GET /asset/get?folder=&name= -> {ok, b64, bytes}  (lets n8n pull a saved file, e.g. to upload to BulkPublish)
function assetGet(q) { const f = path.join(ASSET_DIR, safeName(q.folder || 'images'), safeName(q.name)); if (!fs.existsSync(f)) throw Object.assign(new Error('no file'), { code: 404 }); const b = fs.readFileSync(f); return { ok: true, bytes: b.length, b64: b.toString('base64') }; }

// ---------------- agent browser (persistent logged-in profile) ----------------
// POST /browser/act {steps:[{do:goto,url}|{do:click,text|sel}|{do:fill,sel|label,value}|{do:press,key}|{do:wait,ms}|{do:upload,sel,file}], shot?:bool}
// Money/destructive clicks (pay, buy, checkout, withdraw, delete...) are refused unless approved:true (only set after Aaesha's approval card).
const RISKY = /(pay|purchase|buy now|checkout|place order|withdraw|transfer|delete|remove account|close account|ادفع|دفع|شراء|اشتر|سحب|تحويل|حذف|إغلاق الحساب)/i;

// ---------------- agent-browser lease (mutex across calls) ----------------
// POST /browser/lock {owner, ttlMs<=900000} -> {ok, owner, expiresAt} or 423 {busy, holder}; POST /browser/unlock {owner}; GET /browser/lock.
// While a lease is held, /browser/act from another owner (or with no owner) waits up to waitMs (default 60s, max 120s) then gets 423 browser_busy.
let lease = null; // { owner, expiresAt }
function leaseLive() { if (lease && Date.now() > lease.expiresAt) lease = null; return lease; }
function leaseTake(owner, ttlMs) {
  owner = String(owner || '').slice(0, 80); if (!owner) return { ok: false, error: 'owner required' };
  const L = leaseLive(); if (L && L.owner !== owner) return { ok: false, busy: true, holder: L.owner, expiresInMs: L.expiresAt - Date.now() };
  lease = { owner, expiresAt: Date.now() + Math.min(Math.max(Number(ttlMs) || 900000, 10000), 900000) };
  return { ok: true, owner, expiresAt: new Date(lease.expiresAt).toISOString() };
}
async function leaseWait(owner, waitMs) {
  const end = Date.now() + Math.min(Number(waitMs) || 60000, 120000);
  for (;;) { const L = leaseLive(); if (!L || (owner && L.owner === owner)) return null; if (Date.now() > end) return L; await new Promise(r => setTimeout(r, 2000)); }
}
// ---------------- OTP from Gmail (same browser context, separate tab; the code is never returned or logged) ----------------
async function otpFromGmail(c, st, t0) {
  const maxAgeMs = Math.min(Number(st.maxAgeMin) || 10, 4320) * 60000, waitMs = Math.min(Number(st.waitMs) || 90000, 180000);
  const terms = ['newer_than:' + Math.max(1, Math.ceil(maxAgeMs / 86400000)) + 'd'];
  if (st.from) terms.push('from:(' + String(st.from).replace(/[()]/g, ' ') + ')');
  if (st.subject) terms.push('subject:(' + String(st.subject).replace(/[()]/g, ' ') + ')');
  if (st.query) terms.push(String(st.query));
  const url = 'https://mail.google.com/mail/u/' + (Number(st.gmailUser) || 0) + '/#search/' + encodeURIComponent(terms.join(' '));
  const notBefore = st.notBeforeStart ? t0 - 120000 : 0;
  const tab = await c.newPage(); const end = Date.now() + waitMs; let info = { searched: terms.join(' ') };
  try {
    for (let i = 0; ; i++) {
      await tab.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 }); await tab.waitForTimeout(6000);
      const row = tab.locator('div[role=main] tr.zA').first();
      if (await row.count()) {
        const meta = await row.evaluate(r => { const d = r.querySelector('td.xW span[title], span[title][aria-label]'); const s = r.querySelector('span.bog'); const f = r.querySelector('span[email]'); return { when: d ? d.getAttribute('title') : '', subject: s ? s.innerText : '', from: f ? f.getAttribute('email') : '' }; }).catch(() => ({}));
        const ts = Date.parse(String(meta.when || '').replace(/[\u202f\u00a0]/g, ' ').replace(/^\w{3},\s*/, '').replace(/ at /, ' '));
        info = Object.assign(info, { from: meta.from, subject: String(meta.subject || '').slice(0, 120), when: meta.when, ageSec: isNaN(ts) ? null : Math.round((Date.now() - ts) / 1000) });
        const fresh = !isNaN(ts) && Date.now() - ts <= maxAgeMs && ts >= notBefore - 60000;
        if (fresh) {
          await row.click({ timeout: 10000 }); await tab.waitForTimeout(3500);
          const body = await tab.evaluate(() => { const els = document.querySelectorAll('div.a3s'); return els.length ? els[els.length - 1].innerText : ''; }).catch(() => '');
          const txt = (String(meta.subject || '') + '\n' + body).replace(/\b(19|20)\d{2}\b/g, ' ');
          const rx = st.pattern ? new RegExp(st.pattern, 'i') : /(?:code|otp|pin|verification|verify|passcode|رمز|كود)[^0-9]{0,80}?(\d{4,8})\b/i;
          let m = txt.match(rx); if (!m) m = txt.match(/\b(\d{6})\b/);
          // 2.6.4: alphanumeric codes (e.g. Contra «Verification code VX3NNJ»)
          if (!m) m = txt.match(/(?:verification code|confirmation code|your code|login code|رمز التحقق)[^A-Za-z0-9]{0,40}([A-Z0-9]{5,8})\b/);
          if (m) return { code: m[1] || m[0], info: Object.assign(info, { codeLen: (m[1] || m[0]).length }) };
          info.parse = 'no code in newest matching email';
        } else info.parse = isNaN(ts) ? 'could not read email time' : 'newest matching email is older than ' + Math.round(maxAgeMs / 60000) + ' min';
      } else info.parse = 'no matching email';
      if (Date.now() > end) return { code: '', info };
      await tab.waitForTimeout(10000);
    }
  } finally { await tab.close().catch(() => {}); }
}
let agentPage = null;
// 2.9.22: <select> support. Choose an option by value, then exact label, then label containing the text / leading number, then numeric index. Never submits anything.
async function selectOnLocator(loc, st) {
  const opts = await loc.evaluate(e => [...e.options].map((o, i) => ({ i, value: String(o.value), label: String(o.text || '').replace(/\s+/g, ' ').trim(), disabled: !!o.disabled })), undefined, { timeout: 10000 });
  const norm = (x) => String(x === undefined || x === null ? '' : x).replace(/\s+/g, ' ').trim();
  const usable = opts.filter(o => !o.disabled);
  let hit = null, how = '';
  if (st.value !== undefined && st.value !== null && norm(st.value) !== '') {
    const v = norm(st.value);
    hit = usable.find(o => o.value === v); if (hit) how = 'value';
    if (!hit) { hit = usable.find(o => o.label === v); if (hit) how = 'label'; }
    if (!hit) { const num = (v.match(/\d+/) || [''])[0]; if (num) { hit = usable.find(o => o.value === num); if (hit) how = 'number-value'; if (!hit) { hit = usable.find(o => (o.label.match(/\d+/) || [''])[0] === num); if (hit) how = 'number-label'; } } }
    if (!hit && v.length >= 2) { hit = usable.find(o => o.label.includes(v)); if (hit) how = 'label-contains'; }
  }
  if (!hit && st.label !== undefined && norm(st.label) !== '') { const l = norm(st.label); hit = usable.find(o => o.label === l) || usable.find(o => o.value === l); if (hit) how = 'label'; }
  if (!hit && st.index !== undefined && Number.isInteger(Number(st.index)) && opts[Number(st.index)] && !opts[Number(st.index)].disabled) { hit = opts[Number(st.index)]; how = 'index'; }
  if (!hit) throw new Error('select: no option matches ' + JSON.stringify({ value: st.value, label: st.label, index: st.index }).slice(0, 120) + ' among ' + opts.length + ' options');
  await loc.selectOption({ index: hit.i }, { timeout: 10000 });
  await loc.evaluate(e => { e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }).catch(() => {});
  const got = await loc.inputValue({ timeout: 5000 }).catch(() => null);
  return { how, value: hit.value, label: hit.label, got };
}
async function isSelect(loc) { return await loc.evaluate(e => e.tagName === 'SELECT', undefined, { timeout: 10000 }); }

async function browserAct(j) {
  const c = await context(); if (!agentPage || agentPage.isClosed()) agentPage = await c.newPage();
  const p = agentPage; const log = []; const t0 = Date.now(); const otpInfo = []; const values = [];
  for (const st of (j.steps || []).slice(0, 25)) {
    const d = String(st.do || '');
    try {
      if (d === 'goto') { if (!/^https?:\/\//.test(String(st.url || ''))) throw new Error('bad url'); const r = await p.goto(st.url, { waitUntil: 'domcontentloaded', timeout: 45000 }); await p.waitForTimeout(2500); log.push('goto ' + (r ? r.status() : '?')); }
      else if (d === 'click') {
        const loc = st.sel ? p.locator(st.sel).first() : p.getByText(String(st.text), { exact: !!st.exact }).first();
        const label = ((await loc.innerText({ timeout: 8000 }).catch(() => '')) || st.text || st.sel || '').slice(0, 80);
        if (RISKY.test(label) && j.approved !== true) { log.push('REFUSED risky click: ' + label); break; }
        await loc.click({ timeout: 10000 }); await p.waitForTimeout(st.ms || 2000); log.push('click ' + label);
      }
      else if (d === 'fill') { const loc = st.sel ? p.locator(st.sel).first() : p.getByLabel(String(st.label)).first(); if (await isSelect(loc).catch(() => false)) { const s = await selectOnLocator(loc, st); log.push('fill(select ' + s.how + ') ' + (st.sel || st.label) + ' -> ' + s.value + ' [' + s.label + '] readback=' + s.got); } else { await loc.fill(String(st.value || ''), { timeout: 10000 }); log.push('fill ' + (st.sel || st.label)); } }
      else if (d === 'select' || d === 'selectOption') { const loc = st.sel ? p.locator(st.sel).first() : p.getByLabel(String(st.label)).first(); const s = await selectOnLocator(loc, st); log.push(d + '(' + s.how + ') ' + (st.sel || st.label) + ' -> ' + s.value + ' [' + s.label + '] readback=' + s.got); }
      else if (d === 'press') { await p.keyboard.press(String(st.key || 'Enter')); await p.waitForTimeout(1500); log.push('press ' + st.key); }
      else if (d === 'wait') { await p.waitForTimeout(Math.min(30000, st.ms || 2000)); log.push('wait'); }
      else if (d === 'upload') { /* 2.9.25: multi-file upload - files: [names] uploads all carousel slides in one setInputFiles call */
        const dir = path.join(ASSET_DIR, safeName(st.folder || 'slides'));
        const names = (Array.isArray(st.files) && st.files.length) ? st.files.map(x => String(x)) : [String(st.file || '')];
        const paths = names.map(n => path.join(dir, safeName(n)));
        const missing = names.filter((n, i) => !n || !fs.existsSync(paths[i]));
        if (missing.length) throw new Error('no file ' + missing.join(','));
        const inp = p.locator(st.sel || 'input[type=file]').first();
        const multi = paths.length > 1 ? await inp.evaluate(e => !!e.multiple).catch(() => true) : true;
        if (paths.length > 1 && !multi) { for (const f of paths) { await inp.setInputFiles(f, { timeout: 15000 }); await p.waitForTimeout(2500); } log.push('upload (single-file input, sequential) ' + names.join(',')); }
        else { await inp.setInputFiles(paths.length === 1 ? paths[0] : paths, { timeout: 20000 }); log.push('upload ' + names.length + ' file(s) ' + names.join(',')); }
        await p.waitForTimeout(Math.min(Number(st.ms) || 3000, 20000)); }
      else if (d === 'google_sso') { /* 2.9.26: 'Continue with Google' incl. popup window; picks only the signed-in bridge Google account (GOOGLE_EMAIL) */
        const gf = await googleFlow(p); await p.bringToFront().catch(() => {}); await p.waitForTimeout(2500);
        const pops = p.context().pages().filter(x => x !== p && !x.isClosed() && /accounts\.google\.com/.test(x.url())).length;
        let gdiag = null;
        try { gdiag = await p.evaluate(() => { const els = [...document.querySelectorAll('div, a, button, span, p')].filter(e => /^\s*Continue with Google\s*$/.test(e.innerText || '') ); const e = els[els.length - 1]; if (!e) return { found: false }; const r = e.getBoundingClientRect(); const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); const chain = []; let q = e; for (let i = 0; i < 4 && q; i++) { chain.push(q.tagName.toLowerCase() + (q.getAttribute('role') ? '[role=' + q.getAttribute('role') + ']' : '') + (q.getAttribute('data-e2e') ? '[e2e=' + q.getAttribute('data-e2e') + ']' : '')); q = q.parentElement; } return { found: true, matches: els.length, tag: e.tagName, rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)], topAtCenter: top ? top.tagName.toLowerCase() + '.' + String(top.className || '').slice(0, 50) : null, chain, iframes: [...document.querySelectorAll('iframe')].map(f => String(f.src || '').split('?')[0].slice(0, 80)).slice(0, 6) }; }); } catch (e) { gdiag = { err: String(e.message || e).slice(0, 120) }; }
        values.push({ name: 'google_sso', ok: gf.step === 'google_done' && !gf.challenge, step: gf.step, challenge: gf.challenge || null, googlePopupsOpen: pops, url: p.url(), gdiag, pages: p.context().pages().filter(x => !x.isClosed()).map(x => String(x.url()).split('?')[0].slice(0, 120)) });
        log.push('google_sso ' + gf.step + (gf.challenge ? ' challenge=' + gf.challenge : '') + ' popups=' + pops); }
      else if (d === 'otp_gmail') {
        const r = await otpFromGmail(c, st, t0); await p.bringToFront().catch(() => {}); otpInfo.push(r.info);
        if (!r.code) throw new Error('otp not found: ' + (r.info.parse || '?'));
        if (st.fill === false) log.push('otp found (len ' + r.code.length + ', not typed)');
        else { const loc = st.sel ? p.locator(st.sel).first() : (st.label ? p.getByLabel(String(st.label)).first() : null);
          if (loc) await loc.fill(r.code, { timeout: 10000 }); else await p.keyboard.type(r.code, { delay: 60 });
          await p.waitForTimeout(st.ms || 1000); log.push('otp typed (len ' + r.code.length + ')'); }
      }
      else if (d === 'inspect') { // read-only: list visible form fields + buttons so selectors can be proven
        const r = await p.evaluate((arg) => { const scope = arg && typeof arg === 'object' ? arg.scope : arg; const root = scope ? document.querySelector(scope) || document : document; const vis = (e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
          const f = [...root.querySelectorAll('input, textarea, select, [contenteditable="true"]')].filter(e => e.type !== 'hidden').slice(0, 60).map(e => ({ tag: e.tagName.toLowerCase(), type: e.type || '', name: e.name || '', id: e.id || '', ph: (e.placeholder || '').slice(0, 60), ml: e.maxLength > 0 ? e.maxLength : null, vis: vis(e), form: e.form ? (e.form.id || e.form.action || '').slice(0, 80) : '' }));
          const btn = [...root.querySelectorAll('button, input[type=submit], a.btn, [role=button]')].filter(vis).slice(0, 40).map(e => ({ tag: e.tagName.toLowerCase(), type: e.type || '', text: (e.innerText || e.value || '').trim().slice(0, 40), id: e.id || '', cls: String(e.className || '').slice(0, 60) }));
          const rx = scope && /^\//.test(scope) ? null : null; const lk = [...document.querySelectorAll('a[href], [onclick]')].filter(vis).map(e => ({ text: (e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 50), href: (e.getAttribute('href') || '').slice(0, 160), tag: e.tagName.toLowerCase() })).filter(x => x.text || x.href).slice(0, 120);
          let detail = null;
          if (arg && arg.detail) { const e = document.querySelector(String(arg.detail)); if (e) { const attrs = {}; for (const at of e.attributes) attrs[at.name] = String(at.value).slice(0, 80);
            const wrap = e.closest('.form-group, .select-wrapper, .input-group, div') || e.parentElement;
            const opts = [...(wrap || document).querySelectorAll('option, li, [role=option], .dropdown-item, .select-option')].slice(0, 30).map(o => ({ tag: o.tagName.toLowerCase(), text: (o.innerText || '').trim().slice(0, 40), value: o.value !== undefined ? String(o.value).slice(0, 40) : '', selected: !!o.selected }));
            detail = { tag: e.tagName.toLowerCase(), attrs, readonly: !!e.readOnly, disabled: !!e.disabled, value: String(e.value || '').slice(0, 60), options: e.tagName === 'SELECT' ? [...e.options].map(o => ({ text: o.text.trim(), value: o.value, selected: o.selected })) : opts, wrapperHtml: String((wrap || e).outerHTML || '').replace(/\s+/g, ' ').slice(0, 1800) }; } }
          return { fields: f, buttons: btn, links: lk, detail }; }, { scope: st.scope || '', detail: st.detail || '' });
        values.push({ name: 'inspect', ok: true, inspect: r }); log.push('inspect ' + r.fields.length + ' fields');
      }
      else if (d === 'clear') { const cl = p.locator(st.sel).first(); if (await isSelect(cl).catch(() => false)) { const hasEmpty = await cl.evaluate(e => [...e.options].some(o => o.value === '')); /* 2.9.23: by index (value '' timed out on Kafiil placeholder) */ const ci = hasEmpty ? await cl.evaluate(e => [...e.options].findIndex(o => o.value === '')) : 0; await cl.evaluate((e, i) => { e.selectedIndex = i; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }, Math.max(0, ci), { timeout: 10000 }); /* 2.9.24: placeholder option is disabled on Kafiil, so selectOption cannot pick it */ log.push('clear(select) ' + (st.name || st.sel)); } else { await cl.fill('', { timeout: 10000 }); log.push('clear ' + (st.name || st.sel)); } }
      else if (d === 'value') {
        const loc = p.locator(st.sel).first(); const v = await loc.inputValue({ timeout: 8000 });
        const ml = await loc.getAttribute('maxlength').catch(() => null); const norm = (x) => String(x || '').replace(/\s+/g, ' ').trim();
        const exp = norm(st.expect), got = norm(v); let okv;
        if (st.mode === 'num') okv = got !== '' && Number(got.replace(/[^\d.]/g, '')) === Number(exp.replace(/[^\d.]/g, ''));
        else if (st.mode === 'starts') okv = got.startsWith(exp.slice(0, 80)) && (!st.len || Math.abs(got.length - Number(st.len)) <= 3);
        else okv = got === exp;
        values.push({ name: st.name || st.sel, ok: okv, len: got.length, maxlength: ml ? Number(ml) : null });
        if (!okv) throw new Error('value mismatch ' + (st.name || st.sel));
        log.push('value ok ' + (st.name || st.sel));
      }
      else log.push('unknown step ' + d);
    } catch (e) { log.push('ERR ' + d + ': ' + String(e.message || e).slice(0, 160)); if (st.stopOnError !== false) break; }
  }
  const page = await p.evaluate(() => ({ title: document.title, url: location.href, text: ((document.querySelector('main') || document.body).innerText || '').replace(/\n{3,}/g, '\n\n').slice(0, 12000) })).catch(() => ({}));
  const out = Object.assign({ ok: !log.some(x => /^(ERR|REFUSED)/.test(x)), log }, page); if (otpInfo.length) out.otp = otpInfo; if (values.length) out.values = values;
  if (j.shot) out.shot = await shot(p);
  return out;
}
// POST /admin/selfupdate {ref?} -> pulls bridge.js + slides.js from GitHub, syntax-checks, then exits so pm2 restarts it.
async function selfUpdate(j) {
  const ref = /^[\w.-]{1,60}$/.test(String(j.ref || '')) ? j.ref : 'main';
  const get = (f) => new Promise((ok, bad) => https.get('https://raw.githubusercontent.com/alyammahiaysha96-dev/aaesha-automation/' + ref + '/bridge/' + f, (r) => { if (r.statusCode !== 200) return bad(new Error(f + ' http ' + r.statusCode)); let d = ''; r.setEncoding('utf8'); r.on('data', c => d += c); r.on('end', () => ok(d)); }).on('error', bad));
  const files = {};
  for (const f of ['bridge.js', 'slides.js']) files[f] = await get(f);
  const { execFileSync } = require('child_process');
  for (const [f, src] of Object.entries(files)) { const tmp = path.join(__dirname, f.replace(/\.js$/, '') + '.new.js'); fs.writeFileSync(tmp, src); execFileSync(process.execPath, ['--check', tmp]); }
  for (const f of Object.keys(files)) { const cur = path.join(__dirname, f); if (fs.existsSync(cur)) fs.copyFileSync(cur, cur + '.bak'); fs.renameSync(path.join(__dirname, f.replace(/\.js$/, '') + '.new.js'), cur); }
  const nv = (files['bridge.js'].match(/const VERSION = '([^']+)'/) || [])[1];
  setTimeout(() => process.exit(0), 800);
  return { ok: true, from: VERSION, to: nv, restarting: true };
}

// ---------------- self-login: session keeper support (2.5.0) ----------------
// POST /site/relogin {site, shot?}  [Authorization: Basic user:pass from an n8n credential, optional] -> {ok, site, loggedIn, method, challenge, tried[]}
// POST /site/reset {site, user?}    [Authorization: Basic user:x optional] -> forgot-password + reset link from Gmail (VPS Chrome session); the new random
//                                   password is saved DPAPI-encrypted in C:\n8n\vault\<site>.dpapi (never returned, never logged)
// POST /site/find {url, needles[], sels[]} -> {ok, loggedIn, found[], present{}} (read-only)
// Secrets: never written to logs, responses or diag files.
const VAULT_DIR = process.env.BRIDGE_VAULT || 'C:\\n8n\\vault';
function basicCred(req) {
  const m = String(req.headers['authorization'] || '').match(/^Basic\s+(.+)$/i); if (!m) return null;
  const s = Buffer.from(m[1], 'base64').toString('utf8'); const i = s.indexOf(':'); if (i < 1) return null;
  return { user: s.slice(0, i), pass: s.slice(i + 1) };
}
function ps(script, env) {
  const { execFileSync } = require('child_process');
  return execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { env: Object.assign({}, process.env, env || {}), encoding: 'utf8', timeout: 30000, windowsHide: true }).trim();
}
function vaultPut(site, cred) {
  fs.mkdirSync(VAULT_DIR, { recursive: true });
  const enc = ps("Add-Type -AssemblyName System.Security; [Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect([Text.Encoding]::UTF8.GetBytes($env:BV), $null, 'CurrentUser'))", { BV: JSON.stringify(cred) });
  fs.writeFileSync(path.join(VAULT_DIR, safeName(site) + '.dpapi'), enc);
}
function vaultGet(site) {
  const f = path.join(VAULT_DIR, safeName(site) + '.dpapi'); if (!fs.existsSync(f)) return null;
  try { const j = JSON.parse(ps("Add-Type -AssemblyName System.Security; [Text.Encoding]::UTF8.GetString([Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($env:BV), $null, 'CurrentUser'))", { BV: fs.readFileSync(f, 'utf8').trim() })); return j && j.pass ? j : null; } catch { return null; }
}
function genPassword() { const b = require('crypto').randomBytes(18).toString('base64').replace(/[^A-Za-z0-9]/g, ''); return 'Ak' + b.slice(0, 14) + '7#' + b.slice(14, 18) + 'q'; }
async function firstVisible(p, sels) {
  for (const s of sels) { const l = p.locator(s); const n = Math.min(await l.count().catch(() => 0), 6); for (let i = 0; i < n; i++) { const e = l.nth(i); if (await e.isVisible().catch(() => false)) return e; } }
  return null;
}
async function challengeOf(p) {
  return p.evaluate(() => {
    const t = (document.body ? document.body.innerText : '').slice(0, 8000); const u = location.href;
    // 2.6.0: only a VISIBLE, interactive challenge counts (invisible reCAPTCHA v3 / badge iframes are not a blocker)
    const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 60 && r.height > 60 && s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity || 1) > 0.1; };
    const caps = [...document.querySelectorAll('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="challenges.cloudflare"], iframe[src*="arkoselabs"], iframe[src*="funcaptcha"], #px-captcha')].filter(e => !/size=invisible/.test(e.src || '') && vis(e));
    if (caps.length || /press (&|and) hold|verify you are human|i'm not a robot|أنا لست روبوت/i.test(t)) return 'captcha';
    if (/passkey|مفتاح المرور/i.test(t)) return 'passkey';
    if (/(غير متطابقة|incorrect password|wrong password|invalid (email|credentials|password)|password is incorrect|do not match our records|بيانات الاعتماد)/i.test(t)) return 'bad_password';
    if (document.querySelector('input[autocomplete="one-time-code"], input[name*="otp" i]') || /(verification code|enter the code|we sent (you )?a code|رمز التحقق|كود التحقق|أدخل الرمز)/i.test(t)) return 'otp';
    if (/accounts\.google\.com/.test(u) && document.querySelector('input[type="password"]')) return 'google_reauth';
    return '';
  }).catch(() => '');
}
const SUBMIT_SELS = ['form button[type="submit"]', 'button[type="submit"]', 'input[type="submit"]', 'button:has-text("Log in")', 'button:has-text("Login")', 'button:has-text("Sign in")', 'button:has-text("Continue")', 'button:has-text("تسجيل الدخول")', 'button:has-text("دخول")', 'button:has-text("متابعة")'];
async function clickSubmit(p, fallbackEl) { const b = await firstVisible(p, SUBMIT_SELS); if (b) await b.click({ timeout: 8000 }).catch(() => {}); else if (fallbackEl) await fallbackEl.press('Enter').catch(() => {}); else await p.keyboard.press('Enter').catch(() => {}); }
async function googleFlow(p) {
  const btn = await firstVisible(p, ['a:has-text("Google")', 'button:has-text("Google")', '[role="button"]:has-text("Google")', 'a:has-text("جوجل")', 'button:has-text("جوجل")', 'a[href*="google" i]', 'text=/سجل دخول بجوجل|الدخول بجوجل|بواسطة جوجل|continue with google|sign in with google|log in with google/i']);
  if (!btn) return { step: 'no_google_button' };
  const popP = p.context().waitForEvent('page', { timeout: 8000 }).catch(() => null);
  await btn.click({ timeout: 10000 }).catch(() => {});
  const pop = await popP; const g = pop || p;
  await g.waitForTimeout(4000).catch(() => {});
  for (let i = 0; i < 8; i++) {
    if (g.isClosed() || !/accounts\.google\.com/.test(g.url())) break;
    const acct = await firstVisible(g, ['[data-identifier="' + GOOGLE_EMAIL + '"]', '[data-email="' + GOOGLE_EMAIL + '"]', 'div[role="link"]:has-text("' + GOOGLE_EMAIL + '")', 'li:has-text("' + GOOGLE_EMAIL + '")']);
    if (acct) { await acct.click({ timeout: 8000 }).catch(() => {}); await g.waitForTimeout(4000).catch(() => {}); continue; }
    const cont = await firstVisible(g, ['button:has-text("Continue")', 'button:has-text("متابعة")', 'button:has-text("Allow")', 'button:has-text("السماح")']);
    if (cont) { await cont.click({ timeout: 8000 }).catch(() => {}); await g.waitForTimeout(4000).catch(() => {}); continue; }
    const ch = await challengeOf(g); if (ch) return { step: 'google', challenge: ch };
    await g.waitForTimeout(3000).catch(() => {});
  }
  if (pop && !pop.isClosed()) await pop.waitForEvent('close', { timeout: 15000 }).catch(() => {});
  await p.waitForTimeout(3000);
  return { step: 'google_done' };
}
async function passwordFlow(p, cred, S) {
  const u = await firstVisible(p, ['input[type="email"]', 'input[name*="email" i]', 'input[id*="email" i]', 'input[name*="user" i]', 'input[name*="login" i]', 'input[autocomplete="username"]', 'form input[type="text"]']);
  if (!u) return { step: 'no_user_field', challenge: await challengeOf(p) };
  await u.fill(cred.user, { timeout: 8000 });
  let pw = await firstVisible(p, ['input[type="password"]']);
  if (!pw) { await clickSubmit(p, u); await p.waitForTimeout(3500); pw = await firstVisible(p, ['input[type="password"]']); }
  if (!pw) return { step: 'no_password_field', challenge: await challengeOf(p) };
  await pw.fill(cred.pass, { timeout: 8000 });
  await clickSubmit(p, pw); await p.waitForTimeout(6000);
  let ch = await challengeOf(p);
  if (ch === 'otp' && S.mailFrom) {
    const r = await otpFromGmail(p.context(), { from: S.mailFrom, maxAgeMin: 15, waitMs: 120000, notBeforeStart: true }, Date.now());
    await p.bringToFront().catch(() => {});
    if (r.code) {
      const box = await firstVisible(p, ['input[autocomplete="one-time-code"]', 'input[name*="otp" i]', 'input[name*="code" i]', 'input[inputmode="numeric"]']);
      if (box) await box.fill(r.code).catch(() => {}); else await p.keyboard.type(r.code, { delay: 60 });
      await clickSubmit(p, box); await p.waitForTimeout(6000); ch = await challengeOf(p);
    }
  }
  return { step: 'password_done', challenge: ch };
}
async function siteRelogin(name, cred, opts) {
  const [k, S] = siteOf(name); if (!S) throw Object.assign(new Error('unknown site'), { code: 400 });
  let o = await openSite(S.inbox);
  if (o.loggedIn && !o.s.cloudflare) return { ok: true, site: k, loggedIn: true, already: true, url: o.s.url };
  const p = o.p; const tried = [];
  const creds = []; const local = vaultGet(k); if (local) creds.push(['vault', local]); if (cred && cred.pass) creds.push(['n8n', cred]);
  const methods = S.auth === 'google' ? [['google']] : [...creds.map(c => ['password', c]), ['google']];
  let last = {};
  for (const m of methods) {
    await p.goto(S.login, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {}); await p.waitForTimeout(3000);
    const s = await pageState(p).catch(() => ({ url: p.url() })); if (s.cloudflare) await p.waitForTimeout(9000);
    if (!s.password && !LOGIN_URL_RX.test(String(s.url || ''))) { const chk = await openSite(S.inbox); if (chk.loggedIn) return { ok: true, site: k, loggedIn: true, method: 'cookie', tried }; }
    last = m[0] === 'google' ? await googleFlow(p) : await passwordFlow(p, m[1][1], S);
    tried.push((m[0] === 'password' ? 'password:' + m[1][0] : 'google') + ' -> ' + (last.challenge || last.step));
    o = await openSite(S.inbox);
    if (o.loggedIn && !o.s.cloudflare) return { ok: true, site: k, loggedIn: true, method: m[0] === 'password' ? 'password:' + m[1][0] : 'google', tried, url: o.s.url };
  }
  const sh = await shot(p, 'relogin_' + k + '.jpg');
  const challenge = last.challenge || (o.s.cloudflare ? 'cloudflare' : (!creds.length && S.auth !== 'google' ? 'no_credential' : (last.step || 'unknown')));
  return { ok: true, site: k, loggedIn: false, challenge, tried, url: String(o.s.url || '').split('?')[0], hasCredential: creds.length > 0, shot: opts && opts.shot ? sh : undefined };
}
async function linkFromGmail(c, st, t0) {
  const terms = ['newer_than:1d']; if (st.from) terms.push('from:(' + String(st.from).replace(/[()]/g, ' ') + ')');
  const url = 'https://mail.google.com/mail/u/' + (Number(st.gmailUser) || 0) + '/#search/' + encodeURIComponent(terms.join(' '));
  const tab = await c.newPage(); const end = Date.now() + Math.min(Number(st.waitMs) || 180000, 240000); const info = { searched: terms.join(' ') };
  try {
    for (;;) {
      await tab.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 }); await tab.waitForTimeout(6000);
      const row = tab.locator('div[role=main] tr.zA').first();
      if (await row.count()) {
        const when = await row.evaluate(r => { const d = r.querySelector('td.xW span[title], span[title][aria-label]'); return d ? d.getAttribute('title') : ''; }).catch(() => '');
        const ts = Date.parse(String(when || '').replace(/[\u202f\u00a0]/g, ' ').replace(/^\w{3},\s*/, '').replace(/ at /, ' '));
        if (!isNaN(ts) && ts >= t0 - 120000) {
          await row.click({ timeout: 10000 }); await tab.waitForTimeout(3500);
          const hrefs = await tab.evaluate(() => { const els = document.querySelectorAll('div.a3s'); const last = els[els.length - 1]; return last ? [...last.querySelectorAll('a[href]')].map(a => a.href) : []; }).catch(() => []);
          const unwrap = (h) => { try { const u = new URL(h); if (/google\.com$/.test(u.hostname) && u.searchParams.get('q')) return u.searchParams.get('q'); } catch {} return h; };
          const link = hrefs.map(unwrap).find(h => /reset|password|passwd|token|recover/i.test(h));
          if (link) return { url: link, info };
          info.parse = 'no reset link in newest email';
        } else info.parse = 'no fresh email yet';
      } else info.parse = 'no matching email';
      if (Date.now() > end) return { url: '', info };
      await tab.waitForTimeout(12000);
    }
  } finally { await tab.close().catch(() => {}); }
}
async function siteReset(name, user) {
  const [k, S] = siteOf(name); if (!S) throw Object.assign(new Error('unknown site'), { code: 400 });
  if (!user) throw Object.assign(new Error('user required'), { code: 400 });
  const p = await getSite(); const t0 = Date.now();
  await p.goto(S.login, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {}); await p.waitForTimeout(3000);
  const fl = await firstVisible(p, ['a:has-text("نسيت")', 'a:has-text("Forgot")', 'a:has-text("forgot")', 'a[href*="forgot" i]', 'a[href*="password/reset" i]', 'a[href*="reset" i]', 'a[href*="lostpassword" i]', 'text=/هل نسيت|نسيت كلمة|نسيت كلمة المرور|forgot (your )?password|lost your password/i']);
  if (fl) { await fl.click({ timeout: 10000 }).catch(() => {}); await p.waitForTimeout(3500); }
  else if (S.forgot) { await p.goto(S.forgot, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {}); await p.waitForTimeout(3500); }
  else return { ok: true, site: k, reset: false, step: 'no_forgot_link' };
  const em = await firstVisible(p, ['input[type="email"]', 'input[name*="email" i]', 'form input[type="text"]']);
  if (!em) return { ok: true, site: k, reset: false, step: 'no_email_field', challenge: await challengeOf(p) };
  await em.fill(user, { timeout: 8000 }); await clickSubmit(p, em); await p.waitForTimeout(5000);
  let ch = await challengeOf(p); if (ch === 'captcha') return { ok: true, site: k, reset: false, step: 'forgot_form', challenge: 'captcha' };
  const link = await linkFromGmail(p.context(), { from: S.mailFrom, waitMs: 180000 }, t0);
  await p.bringToFront().catch(() => {});
  if (!link.url) return { ok: true, site: k, reset: false, step: 'no_reset_email', info: link.info };
  await p.goto(link.url, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {}); await p.waitForTimeout(3500);
  const pws = p.locator('input[type="password"]'); const n = Math.min(await pws.count().catch(() => 0), 4);
  if (!n) return { ok: true, site: k, reset: false, step: 'no_new_password_field', challenge: await challengeOf(p) };
  const newPass = genPassword();
  vaultPut(k, { user, pass: newPass, at: Date.now(), via: 'reset' }); // saved before submit so the new password can never be lost
  for (let i = 0; i < n; i++) { const e = pws.nth(i); if (await e.isVisible().catch(() => false)) await e.fill(newPass).catch(() => {}); }
  const em2 = await firstVisible(p, ['input[type="email"]', 'input[name="email"]']); if (em2 && !(await em2.inputValue().catch(() => ''))) await em2.fill(user).catch(() => {});
  await clickSubmit(p, pws.first()); await p.waitForTimeout(6000);
  ch = await challengeOf(p);
  const v = await siteRelogin(k, null, {});
  return { ok: true, site: k, reset: true, savedTo: 'vps_dpapi', loggedIn: v.loggedIn, challenge: v.loggedIn ? '' : (v.challenge || ch) };
}
async function siteFind(j) {
  const url = String(j.url || ''); const [k] = siteOf(null, url); if (!k) throw Object.assign(new Error('url not allowed'), { code: 400 });
  const { p, s, loggedIn } = await openSite(url);
  const r = await p.evaluate(({ needles, sels }) => {
    const norm = (x) => String(x || '').replace(/\s+/g, ' ').trim(); const body = norm(document.body ? document.body.innerText : '');
    const present = {}; for (const q of sels) { try { present[q] = !!document.querySelector(q); } catch { present[q] = false; } }
    return { found: needles.filter(n => n && body.includes(norm(n))), present, len: body.length };
  }, { needles: (j.needles || []).map(String).slice(0, 20), sels: (j.sels || []).map(String).slice(0, 10) });
  return { ok: true, site: k, loggedIn, cloudflare: s.cloudflare, url: s.url, title: s.title, found: r.found, present: r.present, textLen: r.len };
}


// ---------------- portal login (2.7.0): generic developer-portal sign-in with saved sessions ----------------
// POST /portal/login {portal, shot?} [Authorization: Basic user:pass from an n8n credential] -> {ok, portal, loggedIn, state, url}
// POST /portal/otp {portal, code}   -> submits a verification code, saves session
// GET  /portal/status?portal=...   -> {ok, portal, loggedIn, state, url}
// state: logged_in | needs_login | otp | approval | captcha | blocked | bad_credentials | no_credential | unknown
// Secrets are never written to logs, responses or files. Sessions: storageState in C:\\n8n\\portal-sessions\\<portal>.json
const PORTAL_DIR = process.env.BRIDGE_PORTALS || 'C:\\n8n\\portal-sessions';
const PORTALS = {
  meta: { login: 'https://www.facebook.com/login', check: 'https://developers.facebook.com/apps/', userSel: 'input[name="email"], #email', passSel: 'input[name="pass"], #pass', submitSel: 'button[name="login"], button[type="submit"], input[type="submit"]',
    loggedIn: async (p, txt, url) => !/facebook\.com\/login|login\.php|checkpoint/i.test(url) && !/Page Not Found/i.test(await p.title().catch(() => '')) && !/^\s*Login\s*$/m.test(txt.slice(0, 300)) },
  tiktok: { login: 'https://developers.tiktok.com/login', check: 'https://developers.tiktok.com/apps/', userSel: 'input[type="email"], input[name="email"], input[placeholder*="email" i]', passSel: 'input[type="password"]', submitSel: 'button[type="submit"], button:has-text("Log in")',
    loggedIn: async (p, txt, url) => !/login/i.test(url) && !/Log in with the email|Get started with\s*TikTok for developers/i.test(txt.slice(0, 600)) },
};
const portalPages = {};
async function portalPage(k) { const c = await context(); if (portalPages[k] && !portalPages[k].isClosed()) return portalPages[k]; portalPages[k] = await c.newPage(); return portalPages[k]; }
async function portalState(k) {
  const P = PORTALS[k]; const p = await portalPage(k);
  await p.goto(P.check, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await p.waitForTimeout(4000);
  const url = p.url();
  const txt = await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '');
  const low = txt.toLowerCase();
  let state = 'unknown';
  if (/captcha|verify you are human|security check/.test(low) || await p.locator('iframe[src*="captcha"], iframe[title*="captcha" i]').count().catch(() => 0)) state = 'captcha';
  else if (/check your (notifications|other device)|approve (this|the) login|waiting for approval|was this you|login request sent/.test(low)) state = 'approval';
  else if (/enter (the )?(code|security code)|verification code|two-factor|authentication code|6-digit|confirm it.s you|we sent (a|you a) code/.test(low) || /checkpoint|two_factor|two-step/.test(url)) state = 'otp';
  else if (await P.loggedIn(p, txt, url)) state = 'logged_in';
  else if (/login/i.test(url) || /log in|login/.test(low.slice(0, 400))) state = 'needs_login';
  return { p, url, state, low };
}
async function portalSave(k, p) { try { fs.mkdirSync(PORTAL_DIR, { recursive: true }); await p.context().storageState({ path: path.join(PORTAL_DIR, k + '.json') }); return true; } catch (e) { return false; } }
async function portalStatus(k) { if (!PORTALS[k]) throw Object.assign(new Error('unknown portal'), { code: 400 }); const s = await portalState(k); return { ok: true, version: VERSION, portal: k, loggedIn: s.state === 'logged_in', state: s.state, url: String(s.url).split('?')[0] }; }
async function portalLogin(k, cred, req) {
  if (!PORTALS[k]) throw Object.assign(new Error('unknown portal'), { code: 400 });
  const P = PORTALS[k];
  let s = await portalState(k);
  if (s.state === 'logged_in') { const saved = await portalSave(k, s.p); return { ok: true, version: VERSION, portal: k, loggedIn: true, already: true, state: s.state, saved, url: String(s.url).split('?')[0] }; }
  if (['otp', 'approval', 'captcha'].includes(s.state)) return { ok: true, version: VERSION, portal: k, loggedIn: false, state: s.state, url: String(s.url).split('?')[0] };
  if (!cred || !cred.user || !cred.pass) return { ok: true, version: VERSION, portal: k, loggedIn: false, state: 'no_credential', hasAuthHeader: !!(req && req.headers && req.headers['authorization']), scheme: String((req && req.headers && req.headers['authorization']) || '').split(/\s+/)[0].slice(0, 12), decodedHasColon: (() => { const m = String((req && req.headers && req.headers['authorization']) || '').match(/^Basic\s+(.+)$/i); if (!m) return null; const d = Buffer.from(m[1], 'base64').toString('utf8'); return d.indexOf(':') > 0 ? 'user' : (d.indexOf(':') === 0 ? 'emptyuser' : 'nocolon'); })(), hasUser: !!(cred && cred.user), hasPass: !!(cred && cred.pass), passLen: (() => { const m = String((req && req.headers && req.headers['authorization']) || '').match(/^Basic\s+(.+)$/i); if (!m) return null; const d = Buffer.from(m[1], 'base64').toString('utf8'); const i = d.indexOf(':'); const p = i < 0 ? d : d.slice(i + 1); return p.length; })(), passHasColon: (() => { const m = String((req && req.headers && req.headers['authorization']) || '').match(/^Basic\s+(.+)$/i); if (!m) return null; const d = Buffer.from(m[1], 'base64').toString('utf8'); const i = d.indexOf(':'); return (i < 0 ? d : d.slice(i + 1)).includes(':'); })(), passHasAt: (() => { const m = String((req && req.headers && req.headers['authorization']) || '').match(/^Basic\s+(.+)$/i); if (!m) return null; const d = Buffer.from(m[1], 'base64').toString('utf8'); const i = d.indexOf(':'); return (i < 0 ? d : d.slice(i + 1)).includes('@'); })(), url: String(s.url).split('?')[0] };
  const p = s.p;
  await p.goto(P.login, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await p.waitForTimeout(3500);
  // cookie banners
  for (const t of ['Allow all cookies', 'Accept all', 'Accept All', 'Allow essential and optional cookies']) { const b = p.getByRole('button', { name: t }).first(); if (await b.count().catch(() => 0)) { await b.click({ timeout: 3000 }).catch(() => {}); break; } }
  try {
    await p.locator(P.userSel).first().fill(cred.user, { timeout: 10000 });
    await p.locator(P.passSel).first().fill(cred.pass, { timeout: 10000 });
    const filled = await p.evaluate((sels) => sels.map(sel => { const el = document.querySelector(sel); return el ? String(el.value || '').length : -1; }), [P.userSel, P.passSel]).catch(() => []);
    const respP = p.waitForResponse(r => /passport|login|account|auth/i.test(r.url()) && r.request().method() === 'POST', { timeout: 15000 }).catch(() => null);
    const btn = p.getByRole('button', { name: /^log in$/i }).last();
    let how = 'role';
    if (await btn.count().catch(() => 0)) await btn.click({ timeout: 10000 }); else { how = 'selector'; await p.locator(P.submitSel).first().click({ timeout: 10000 }); }
    const resp = await respP;
    global.__loginNet = { how, filledLens: filled, respStatus: resp ? resp.status() : null, respPath: resp ? String(resp.url()).split('?')[0] : null };
    if (resp) { try { const t = await resp.text(); const m = t.match(/"(message|description|error_code)"\s*:\s*"?([^",}]{0,80})/g); global.__loginNet.respHints = (m || []).slice(0, 5); } catch (e) {} }
  } catch (e) { return { ok: true, version: VERSION, portal: k, loggedIn: false, state: 'login_form_not_found', err: String(e.message || e).slice(0, 200), credUserLen: String(cred.user || '').length, credPassLen: String(cred.pass || '').length, url: String(p.url()).split('?')[0] }; }
  await p.waitForTimeout(7000);
  // diagnostic: state right after submit, before portalState navigates away (screenshot stays on VPS diag dir)
  const postUrl = String(p.url()).split('?')[0];
  const postText = await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '');
  let shotFile = '';
  try { fs.mkdirSync(DIAG_DIR, { recursive: true }); shotFile = path.join(DIAG_DIR, 'portal-' + k + '-after-submit.png'); await p.screenshot({ path: shotFile }); } catch (e) { shotFile = 'shot_failed'; }
  const errs = await p.evaluate(() => Array.from(document.querySelectorAll('[class*="error" i],[role="alert"],[class*="toast" i],[class*="message" i]')).map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 8)).catch(() => []);
  const frames = p.frames().map(f => String(f.url()).split('?')[0]).filter(u => u && u !== 'about:blank').slice(0, 8);
  const diag = { net: global.__loginNet || null, credUserLen: String(cred.user || '').length, credPassLen: String(cred.pass || '').length, userHasAt: String(cred.user || '').includes('@'), postUrl, postText: postText.replace(/\s+/g, ' ').slice(0, 700), errs, frames, shotFile };
  s = await portalState(k);
  let state = s.state;
  const after = await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '');
  if (state !== 'logged_in' && /incorrect|wrong password|isn.t connected|doesn.t match|invalid/i.test(after)) state = 'bad_credentials';
  const saved = state === 'logged_in' ? await portalSave(k, s.p) : false;
  return { ok: true, version: VERSION, portal: k, loggedIn: state === 'logged_in', state, saved, url: String(s.url).split('?')[0], diag };
}
async function portalOtp(k, code) {
  if (!PORTALS[k]) throw Object.assign(new Error('unknown portal'), { code: 400 });
  const p = await portalPage(k);
  const inp = p.locator('input[autocomplete="one-time-code"], input[name="approvals_code"], input[type="tel"], input[name="code"], input[inputmode="numeric"]').first();
  try { await inp.fill(String(code || ''), { timeout: 10000 }); await p.keyboard.press('Enter'); } catch (e) { return { ok: true, portal: k, loggedIn: false, state: 'otp_field_not_found' }; }
  await p.waitForTimeout(6000);
  for (const t of ['Continue', 'Trust this device', 'Save browser', 'Submit']) { const b = p.getByRole('button', { name: t }).first(); if (await b.count().catch(() => 0)) { await b.click({ timeout: 3000 }).catch(() => {}); await p.waitForTimeout(3000); } }
  const s = await portalState(k);
  const saved = s.state === 'logged_in' ? await portalSave(k, s.p) : false;
  return { ok: true, portal: k, loggedIn: s.state === 'logged_in', state: s.state, saved, url: String(s.url).split('?')[0] };
}

// POST /portal/create-app {portal} -> creates the developer app if signed in. Never accepts paid steps. Secrets are returned once to the local caller only.
const APP_CFG = {
  meta: { name: 'SceneLabs Instagram Publisher', apps: 'https://developers.facebook.com/apps/', create: 'https://developers.facebook.com/apps/creation/' },
  tiktok: { name: 'SceneLabs Publisher', apps: 'https://developers.tiktok.com/apps/', create: 'https://developers.tiktok.com/apps/' },
};
const PAID = /payment method|credit card|billing|subscribe to|purchase|add funds|\$\s?\d|pay now|upgrade plan/i;
async function portalText(p) { return await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => ''); }
async function clickText(p, names, timeout) {
  for (const n of names) {
    const b = p.getByRole('button', { name: n }).first();
    if (await b.count().catch(() => 0) && await b.isVisible().catch(() => false)) { await b.click({ timeout: timeout || 5000 }).catch(() => {}); return n; }
    const t = p.getByText(n, { exact: false }).first();
    if (await t.count().catch(() => 0) && await t.isVisible().catch(() => false)) { await t.click({ timeout: timeout || 5000 }).catch(() => {}); return n; }
  }
  return '';
}
async function portalCreateApp(k, mode) {
  if (!PORTALS[k] || !APP_CFG[k]) throw Object.assign(new Error('unknown portal'), { code: 400 });
  const C = APP_CFG[k];
  const st = await portalState(k);
  if (st.state !== 'logged_in') return { ok: true, version: VERSION, portal: k, created: false, state: st.state, url: String(st.url).split('?')[0] };
  const p = st.p;
  const log = [];
  let txt = await portalText(p);
  if (txt.includes(C.name)) return { ok: true, version: VERSION, portal: k, created: false, state: 'app_exists', appName: C.name, url: String(p.url()).split('?')[0] };
  await p.goto(C.create, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await p.waitForTimeout(4000);
  txt = await portalText(p);
  if (/login/i.test(p.url()) || /Log in with the email/i.test(txt)) return { ok: true, portal: k, created: false, state: 'needs_login', url: String(p.url()).split('?')[0] };
  if (PAID.test(txt)) return { ok: true, portal: k, created: false, state: 'paid_step_refused', url: String(p.url()).split('?')[0] };
  if (/captcha|verify you are human/i.test(txt)) return { ok: true, portal: k, created: false, state: 'captcha', url: String(p.url()).split('?')[0] };
  if (k === 'tiktok') { const c = await clickText(p, ['Connect an app', 'Create an app']); log.push('open:' + c); await p.waitForTimeout(3000); }
  if (mode === 'fill' || mode === 'fill_only') {
    const ind = p.getByText('Individual', { exact: true }).last();
    if (await ind.count().catch(() => 0) && await ind.isVisible().catch(() => false)) { await ind.click({ timeout: 5000, force: true }).catch(() => {}); log.push('individual'); await p.waitForTimeout(800); const cf = p.getByRole('button', { name: /^confirm$/i }).last(); if (await cf.count().catch(() => 0)) { await cf.click({ timeout: 5000 }).catch(() => {}); log.push('confirm'); } await p.waitForTimeout(4000); }
    const ni = p.locator('input[placeholder="Enter name"]:visible').first();
    if (await ni.count().catch(() => 0)) { await ni.fill(C.name).catch(() => {}); log.push('name filled'); }
    const ot = p.getByText('Other', { exact: true }).last();
    if (await ot.count().catch(() => 0)) { await ot.click({ timeout: 4000, force: true }).catch(() => {}); log.push('type other'); }
    await p.waitForTimeout(800);
    if (mode === 'fill') {
      const ca = p.getByRole('button', { name: /^create app$/i }).last();
      if (await ca.count().catch(() => 0)) { await ca.click({ timeout: 6000 }).catch(() => {}); log.push('create app clicked'); }
      await p.waitForTimeout(7000);
    }
  }
  if (mode === 'individual') {
    const ind = p.getByText('Individual', { exact: true }).last();
    if (await ind.count().catch(() => 0)) { await ind.click({ timeout: 5000, force: true }).catch(() => {}); log.push('individual'); }
    await p.waitForTimeout(1000);
    const cf = p.getByRole('button', { name: /^confirm$/i }).last();
    if (await cf.count().catch(() => 0)) { await cf.click({ timeout: 5000 }).catch(() => {}); log.push('confirm'); }
    await p.waitForTimeout(5000);
  }
  if (mode === 'inspect' || mode === 'individual' || mode === 'fill' || mode === 'fill_only') { const snap = await pageSnap(p, 'portal-' + k + '-create'); return Object.assign({ ok: true, version: VERSION, portal: k, state: 'inspect', log }, snap); }
  // app name
  const nameInput = p.locator('input[type="text"]:visible, input:not([type]):visible').first();
  if (await nameInput.count().catch(() => 0)) { await nameInput.fill(C.name).catch(() => {}); log.push('name filled'); }
  else return { ok: true, portal: k, created: false, state: 'create_form_not_found', log, url: String(p.url()).split('?')[0], snippet: (await portalText(p)).slice(0, 300) };
  for (let i = 0; i < 8; i++) {
    txt = await portalText(p);
    if (PAID.test(txt)) return { ok: true, portal: k, created: false, state: 'paid_step_refused', log, url: String(p.url()).split('?')[0] };
    if (k === 'meta') {
      const uc = p.getByText(/Instagram API with Instagram Login|Instagram login/i).first();
      if (await uc.count().catch(() => 0) && await uc.isVisible().catch(() => false)) { await uc.click({ timeout: 4000 }).catch(() => {}); log.push('use case instagram login'); await p.waitForTimeout(1500); }
    }
    if (k === 'tiktok') {
      for (const prod of ['Login Kit', 'Content Posting API']) { const el = p.getByText(prod, { exact: false }).first(); if (await el.count().catch(() => 0)) log.push('seen ' + prod); }
    }
    const nx = await clickText(p, ['Create app', 'Create App', 'Next', 'Continue', 'Confirm'], 6000);
    log.push('click:' + nx);
    if (!nx) break;
    await p.waitForTimeout(4000);
    if (/\/apps\/\d+/.test(p.url()) || /\/portal\/app\//.test(p.url())) break;
  }
  const url = p.url();
  txt = await portalText(p);
  const idm = url.match(/\/apps\/(\d+)/) || txt.match(/App ID\s*[:\n]?\s*(\d{6,})/i);
  return { ok: true, version: VERSION, portal: k, created: !!(idm), state: idm ? 'created' : 'needs_review', appId: idm ? idm[1] : '', log, url: String(url).split('?')[0], snippet: txt.replace(/\s+/g, ' ').slice(0, 400) };
}

// POST /portal/tiktok-qr-inspect -> opens TikTok QR login, returns QR image (base64) + QR-related network URLs. Diagnostic only.
async function tiktokQrInspect() {
  const p = await portalPage('tiktok');
  const seen = [];
  const onResp = async (r) => { try { const u = r.url(); if (/qr|passport|token/i.test(u) && !/\.(js|css|png|jpg|webp|svg)(\?|$)/i.test(u)) { let body = ''; try { body = (await r.text()).slice(0, 1500); } catch (e) {} seen.push({ u: u.split('?')[0], body }); } } catch (e) {} };
  p.on('response', onResp);
  await p.goto('https://www.tiktok.com/login/qrcode', { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await p.waitForTimeout(7000);
  p.off('response', onResp);
  const txt = await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '');
  const imgs = await p.evaluate(() => Array.from(document.querySelectorAll('canvas, img')).map(e => ({ tag: e.tagName, w: e.width || e.naturalWidth, h: e.height || e.naturalHeight, src: e.tagName === 'IMG' ? String(e.src || '').slice(0, 80) : '' }))).catch(() => []);
  let qr = '';
  const c = p.locator('canvas').first();
  if (await c.count().catch(() => 0)) qr = (await c.screenshot({ type: 'png' }).catch(() => Buffer.alloc(0))).toString('base64');
  if (!qr) { const im = p.locator('img[src^="data:image"]').first(); if (await im.count().catch(() => 0)) qr = (await im.screenshot({ type: 'png' }).catch(() => Buffer.alloc(0))).toString('base64'); }
  return { ok: true, version: VERSION, url: p.url(), captcha: /captcha|verify you are human/i.test(txt), imgs, qr, net: seen.slice(0, 12) };
}

// POST /portal/mobile-inspect {url} -> opens url in an iPhone-emulated context (separate, no saved session), returns text/links/buttons.
async function mobileInspect(url, clickText) {
  const dev = devices['iPhone 14'] || devices['iPhone 13'];
    const b = await chromium.launch({ headless: false, executablePath: fs.existsSync(CHROME) ? CHROME : undefined });
  try {
    const c = await b.newContext(dev);
    const p = await c.newPage();
    const schemes = [];
    p.on('request', (rq) => { const u = rq.url(); if (!/^https?:|^data:|^blob:|^about:/.test(u)) schemes.push(u.slice(0, 200)); });
    const net = [];
    p.on('response', async (rr) => { try { const u = rr.url(); if (/sotl|app2web|onelink/i.test(u)) { let bdy = ''; try { bdy = (await rr.text()).slice(0, 4000); } catch (e) {} net.push({ u: u.slice(0, 220), b: bdy }); } } catch (e) {} });
    await p.goto(String(url), { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
    await p.waitForTimeout(6000);
    const txt = await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '');
    let clicked = null;
    if (clickText) {
      const pops = [];
      c.on('page', (np) => pops.push(np));
      const el = p.getByText(String(clickText), { exact: true }).first();
      clicked = { found: (await el.count().catch(() => 0)) > 0 };
      const nn = p.getByText('Not now', { exact: true }).first();
      if (await nn.count().catch(() => 0)) { await nn.click({ timeout: 4000 }).catch(() => {}); clicked.dismissedBanner = true; await p.waitForTimeout(1000); }
      if (clicked.found) await el.click({ timeout: 8000, force: true }).catch((e) => { clicked.err = String(e.message || e).slice(0, 120); });
      await p.waitForTimeout(6000);
      clicked.afterUrl = p.url();
      clicked.afterText = (await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '')).slice(0, 800);
      clicked.popups = pops.map(x => x.url());
      clicked.links = await p.evaluate(() => Array.from(document.querySelectorAll('a[href]')).map(e => ((e.innerText || '').trim().slice(0, 50) + ' | ' + e.getAttribute('href'))).slice(0, 30)).catch(() => []);
    }
    const links = await p.evaluate(() => Array.from(document.querySelectorAll('a[href],button,[role=button],[role=link]')).map(e => ((e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 60) + ' | ' + (e.getAttribute('href') || ''))).filter(x => x.length > 3).slice(0, 40)).catch(() => []);
    return { ok: true, version: VERSION, url: p.url(), text: txt.slice(0, 1500), links, schemes, clicked, net: net.slice(-15) };
  } finally { await b.close().catch(() => {}); }
}

// POST /portal/signup {portal, stage:'start'|'inspect'} [Authorization: Basic from n8n credential]
// POST /portal/signup-code {portal, code} -> enters email code, sets password from stored credential passed again via Basic.
const SIGNUP = { tiktok: { url: 'https://developers.tiktok.com/signup' }, meta: { url: 'https://developers.facebook.com/' } };
const signupCred = {};
async function pageSnap(p, name) {
  const txt = await p.evaluate(() => (document.body && document.body.innerText) || '').catch(() => '');
  let shotFile = '';
  try { fs.mkdirSync(DIAG_DIR, { recursive: true }); shotFile = path.join(DIAG_DIR, name + '.png'); await p.screenshot({ path: shotFile }); } catch (e) {}
  const fields = await p.evaluate(() => Array.from(document.querySelectorAll('input')).filter(e => e.offsetParent !== null).map(e => ({ type: e.type, name: e.name, ph: e.placeholder, len: String(e.value || '').length }))).catch(() => []);
  const buttons = await p.evaluate(() => Array.from(document.querySelectorAll('button')).filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 15)).catch(() => []);
  return { url: String(p.url()).split('?')[0], text: txt.replace(/\s+/g, ' ').slice(0, 900), fields, buttons, shotFile };
}
function classifySignup(snap) {
  const t = snap.text.toLowerCase();
  if (/captcha|puzzle|drag the|slide to|verify you are human/.test(t)) return 'captcha';
  if (/phone number|verify your phone|government id|identity/.test(t)) return 'phone_or_id_wall';
  if (/already (registered|exists|have an account)|account exists/.test(t)) return 'already_exists';
  if (/enter (the )?code|verification code|digit code|code sent/.test(t) || snap.fields.some(f => /code/i.test((f.ph || '') + (f.name || '')))) return 'code_sent';
  return 'unknown';
}
async function portalSignup(k, cred, stage) {
  if (!SIGNUP[k]) throw Object.assign(new Error('unknown portal'), { code: 400 });
  if (!cred || !cred.user || !cred.pass) return { ok: true, portal: k, state: 'no_credential', hasUser: !!(cred && cred.user), hasPass: !!(cred && cred.pass) };
  signupCred[k] = cred;
  const p = await portalPage(k);
  if (stage === 'inspect') return Object.assign({ ok: true, portal: k }, await pageSnap(p, 'portal-' + k + '-signup'));
  await p.goto(SIGNUP[k].url, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
  await p.waitForTimeout(4000);
  for (const t of ['Allow all cookies', 'Accept all', 'Allow essential and optional cookies']) { const b = p.getByRole('button', { name: t }).first(); if (await b.count().catch(() => 0)) { await b.click({ timeout: 3000 }).catch(() => {}); break; } }
  try { await p.locator('input[type="email"], input[name="email"]').first().fill(cred.user, { timeout: 10000 }); } catch (e) { return Object.assign({ ok: true, portal: k, state: 'email_field_not_found' }, await pageSnap(p, 'portal-' + k + '-signup')); }
  const send = p.getByRole('button', { name: /send code/i }).first();
  if (await send.count().catch(() => 0)) await send.click({ timeout: 8000 }).catch(() => {});
  await p.waitForTimeout(6000);
  const snap = await pageSnap(p, 'portal-' + k + '-signup');
  return Object.assign({ ok: true, version: VERSION, portal: k, state: classifySignup(snap), sentAt: new Date().toISOString() }, snap);
}
async function portalSignupCode(k, code, cred, submit) {
  if (!SIGNUP[k]) throw Object.assign(new Error('unknown portal'), { code: 400 });
  const c = cred && cred.pass ? cred : signupCred[k];
  const p = await portalPage(k);
  const inputs = p.locator('input:visible');
  const n = await inputs.count().catch(() => 0);
  let filledCode = false;
  for (let i = 0; i < n; i++) {
    const el = inputs.nth(i);
    const meta = ((await el.getAttribute('placeholder').catch(() => '')) || '') + ' ' + ((await el.getAttribute('name').catch(() => '')) || '') + ' ' + ((await el.getAttribute('type').catch(() => '')) || '');
    if (/code/i.test(meta)) { await el.fill(String(code)).catch(() => {}); filledCode = true; break; }
  }
  if (!filledCode) {
    // segmented code inputs
    const seg = p.locator('input[maxlength="1"]:visible');
    const m = await seg.count().catch(() => 0);
    if (m >= 4) { for (let i = 0; i < Math.min(m, String(code).length); i++) await seg.nth(i).fill(String(code)[i]).catch(() => {}); filledCode = true; }
  }
  let filledPass = 0;
  if (c && c.pass) {
    const pw = p.locator('input[type="password"]:visible');
    const pc = await pw.count().catch(() => 0);
    for (let i = 0; i < pc; i++) { await pw.nth(i).fill(c.pass).catch(() => {}); filledPass++; }
  }
  let nextClicked = false;
  if (submit) {
    const nx = p.getByRole('button', { name: /^next$/i }).first();
    if (await nx.count().catch(() => 0)) { await nx.click({ timeout: 8000 }).catch(() => {}); nextClicked = true; }
    await p.waitForTimeout(6000);
    if (c && c.pass) {
      const pw = p.locator('input[type="password"]:visible');
      const pc = await pw.count().catch(() => 0);
      for (let i = 0; i < pc; i++) { await pw.nth(i).fill(c.pass).catch(() => {}); filledPass++; }
    }
  }
  const snap1 = await pageSnap(p, 'portal-' + k + '-signup-filled');
  return Object.assign({ ok: true, portal: k, filledCode, filledPass, nextClicked, state: 'filled_not_submitted' }, snap1);
}

// POST /portal/signup-finish {portal} -> clicks the free Sign up button, reports resulting state.
async function portalSignupFinish(k) {
  const p = await portalPage(k);
  const respP = p.waitForResponse(r => /passport|signup|register/i.test(r.url()) && r.request().method() === 'POST', { timeout: 15000 }).catch(() => null);
  const b = p.getByRole('button', { name: /^sign up$/i }).last();
  let clicked = false;
  if (await b.count().catch(() => 0)) { await b.click({ timeout: 8000 }).catch(() => {}); clicked = true; }
  const resp = await respP;
  let hints = [];
  if (resp) { try { const t = await resp.text(); hints = (t.match(/"(message|description|error_code)"\s*:\s*"?([^",}]{0,100})/g) || []).slice(0, 5); } catch (e) {} }
  await p.waitForTimeout(6000);
  const snap = await pageSnap(p, 'portal-' + k + '-signup-finish');
  return Object.assign({ ok: true, version: VERSION, portal: k, clicked, respStatus: resp ? resp.status() : null, respPath: resp ? String(resp.url()).split('?')[0] : null, hints }, snap);
}

// TikTok app draft details: icon, description, terms/privacy, platform Web, products Login Kit + Content Posting API, redirect URI.
const SL_ICON_B64 = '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';
async function tiktokAppDetails(j) {
  const p = await portalPage('tiktok');
  const log = [];
  const appUrl = String(j.appUrl || 'https://developers.tiktok.com/app/7719582078752524296/pending');
  if (!/\/app\//.test(p.url()) || j.reload) { await p.goto(appUrl, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {}); await p.waitForTimeout(6000); }
  const step = String(j.step || 'inspect');
  if (step === 'urlprops') {
    const log2 = [];
    try {
      const pages = p.context().pages();
      const hrefs = await p.evaluate(() => Array.from(document.querySelectorAll('a, button')).filter(e => /URL properties/i.test(e.innerText || '')).map(e => ({ tag: e.tagName, href: e.getAttribute('href'), target: e.getAttribute('target') })));
      log2.push('hrefs ' + JSON.stringify(hrefs));
      const h = (hrefs.find(x => x.href) || {}).href;
      if (h) { await p.goto(new URL(h, p.url()).href, { waitUntil: 'domcontentloaded', timeout: 45000 }); }
      else { const before = p.context().pages().length; const popP = p.context().waitForEvent('page', { timeout: 8000 }).catch(() => null); await p.getByRole('button', { name: /^URL properties$/ }).first().click({ timeout: 6000, force: true }); const pop = await popP; log2.push('popup ' + (pop ? pop.url() : 'none') + ' pages ' + before + '->' + p.context().pages().length); if (pop) { await pop.waitForLoadState('domcontentloaded').catch(() => {}); await pop.waitForTimeout(5000); const t2 = await pop.evaluate(() => (document.body.innerText || '').replace(/\s+/g, ' ')); const b2 = await pop.evaluate(() => Array.from(document.querySelectorAll('button, a')).filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 30)); const sh2 = (await pop.screenshot({ type: 'jpeg', quality: 50 })).toString('base64'); return { ok: true, version: VERSION, step, log: log2, url: pop.url(), text: t2.slice(0, 2500), buttons: b2, shot: sh2 }; } }
      await p.waitForTimeout(5000);
      const np = p.context().pages();
      log2.push('pages ' + pages.length + '->' + np.length);
      const tp = p;
      await tp.waitForTimeout(1500);
      const t = await tp.evaluate(() => (document.body.innerText || '').replace(/\s+/g, ' '));
      const btns = await tp.evaluate(() => Array.from(document.querySelectorAll('button, a')).filter(e => e.offsetParent !== null).map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 30));
      if (j.verify) {
        try {
          await p.getByRole('button', { name: /^Verify properties$/ }).first().click({ timeout: 6000 }); await p.waitForTimeout(3000);
          log2.push('verify clicked');
          const d1 = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"]')).map(e => (e.innerText || '').replace(/\s+/g,' ').slice(0, 1500)).join(' || '));
          log2.push('after verify: ' + d1);
          const inputs = p.locator('[role="dialog"] input:visible');
          const ni = await inputs.count(); log2.push('dialog inputs ' + ni);
          if (j.domain && ni) {
            // choose Domain method if offered
            const dom = p.locator('[role="dialog"]').getByText(/^Domain$/).first();
            if (await dom.count().catch(() => 0)) { await dom.click({ timeout: 4000 }).catch(() => {}); log2.push('domain option clicked'); await p.waitForTimeout(1000); }
            const inputs2 = p.locator('[role="dialog"] input[type="text"]:visible, [role="dialog"] input:not([type]):visible');
            if (await inputs2.count()) { await inputs2.first().fill(String(j.domain)); log2.push('domain filled'); }
            const vb = p.locator('[role="dialog"]').getByRole('button', { name: /^Verify$/ }).first();
            if (await vb.count().catch(() => 0)) { await vb.click({ timeout: 5000 }); log2.push('Verify clicked'); await p.waitForTimeout(4000); }
            const d2 = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"]')).map(e => (e.innerText || '').replace(/\s+/g,' ').slice(0, 2000)).join(' || '));
            log2.push('after domain: ' + d2);
            const codes = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"] code, [role="dialog"] input, [role="dialog"] textarea, [role="dialog"] pre')).map(e => (e.value || e.innerText || '').trim()).filter(Boolean).slice(0, 10));
            log2.push('codes ' + JSON.stringify(codes));
          }
        } catch (e) { log2.push('verify err ' + String(e.message || e).slice(0, 150)); }
      }
      if (j.prefix) {
        try {
          const dl = p.locator('[role="dialog"]').filter({ hasText: 'Select property type' }).last();
          await dl.getByText(/^URL prefix$/).first().click({ timeout: 5000 }); await p.waitForTimeout(1500); log2.push('prefix option clicked');
          const btns = await dl.evaluate(e => Array.from(e.querySelectorAll('button')).map(b => (b.innerText || '').trim()).filter(Boolean));
          log2.push('prefix buttons ' + JSON.stringify(btns));
          const ins = dl.locator('input[type="text"]:visible, input:not([type]):visible, input[type="url"]:visible');
          log2.push('prefix inputs ' + (await ins.count()));
          if (await ins.count()) { await ins.first().click(); await ins.first().fill(''); await ins.first().pressSequentially(String(j.prefix), { delay: 40 }); await ins.first().press('Tab').catch(() => {}); await p.waitForTimeout(1000); log2.push('prefix typed'); }
          const vb2 = dl.getByRole('button', { name: /^Verify$/ }).first();
          log2.push('verify disabled ' + (await vb2.isDisabled().catch(() => '?')));
          if (j.prefixVerify && !(await vb2.isDisabled().catch(() => true))) {
            const dlp = p.waitForEvent('download', { timeout: 15000 }).catch(() => null);
            await vb2.click({ timeout: 5000 }); log2.push('prefix Verify clicked');
            const dlx = await dlp;
            if (dlx) { const fn = dlx.suggestedFilename(); const pth = path.join(DIAG_DIR, 'tiktok-' + safeName(fn)); await dlx.saveAs(pth); log2.push('download ' + fn); try { log2.push('file: ' + fs.readFileSync(pth, 'utf8').slice(0, 300)); } catch (e) {} }
            if (!dlx || j.fileClick) {
              try {
                const dlp2 = p.waitForEvent('download', { timeout: 15000 }).catch(() => null);
                await p.getByText(/tiktok[A-Za-z0-9]+\.txt/).first().click({ timeout: 5000 });
                const d2 = await dlp2;
                if (d2) { const fn = d2.suggestedFilename(); const pth = path.join(DIAG_DIR, 'tiktok-' + safeName(fn)); await d2.saveAs(pth); log2.push('download2 ' + fn); log2.push('file: ' + fs.readFileSync(pth, 'utf8').slice(0, 300)); }
                else { log2.push('no download on file click; pages ' + p.context().pages().map(x => x.url()).join(' , ')); }
              } catch (e) { log2.push('file click err ' + String(e.message || e).slice(0, 120)); }
            }
            await p.waitForTimeout(3000);
          }
          for (const nm of ['Next', 'Verify', 'Continue', 'Confirm']) { const b = dl.getByRole('button', { name: new RegExp('^' + nm + '$') }).first(); if (await b.count().catch(() => 0) && await b.isVisible().catch(() => false)) { await b.click({ timeout: 5000 }); log2.push('clicked ' + nm); break; } }
          await p.waitForTimeout(4000);
          const d3 = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"]')).map(e => (e.innerText || '').replace(/\s+/g,' ').slice(0, 2000)).join(' || '));
          log2.push('after prefix: ' + d3);
        } catch (e) { log2.push('prefix err ' + String(e.message || e).slice(0, 150)); }
      }
      if (j.finalVerify) {
        try {
          const dtxt = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"]')).map(e => (e.innerText || '').replace(/\s+/g,' ')).join(' || '));
          log2.push('dialog before final: ' + dtxt.slice(0, 600));
          if (/Verify URL prefix/.test(dtxt)) {
            const dl = p.locator('[role="dialog"]').filter({ hasText: 'Verify URL prefix' }).last();
            await dl.getByRole('button', { name: /^Verify$/ }).last().click({ timeout: 6000 }); log2.push('final Verify clicked'); await p.waitForTimeout(6000);
          } else if (j.reopenPrefix) {
            const vp = p.getByRole('button', { name: /^Verify properties$/ }).first();
            if (await vp.count().catch(() => 0)) { await vp.click({ timeout: 5000 }); await p.waitForTimeout(2500); }
            const dl = p.locator('[role="dialog"]').filter({ hasText: 'Select property type' }).last();
            await dl.getByText(/^URL prefix$/).first().click({ timeout: 5000 }); await p.waitForTimeout(1200);
            const ins = dl.locator('input:visible').last();
            await ins.click(); await ins.fill(''); await ins.pressSequentially('https://getscenelabs.com/', { delay: 40 }); await ins.press('Tab').catch(() => {}); await p.waitForTimeout(800);
            await dl.getByRole('button', { name: /^Verify$/ }).first().click({ timeout: 5000 }); await p.waitForTimeout(3500);
            const dl2 = p.locator('[role="dialog"]').filter({ hasText: 'Verify URL prefix' }).last();
            await dl2.getByRole('button', { name: /^Verify$/ }).last().click({ timeout: 6000 }); log2.push('reopened and final Verify clicked'); await p.waitForTimeout(6000);
          }
          const d4 = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"]')).map(e => (e.innerText || '').replace(/\s+/g,' ').slice(0, 1200)).join(' || '));
          log2.push('after final: ' + d4);
        } catch (e) { log2.push('final err ' + String(e.message || e).slice(0, 150)); }
      }
      const dlgs = await p.evaluate(() => Array.from(document.querySelectorAll('[role="dialog"], [class*="modal" i], [class*="drawer" i], [class*="popover" i]')).map(e => (e.innerText || '').replace(/\s+/g,' ').slice(0, 1500))); const shot = (await p.screenshot({ type: 'jpeg', quality: 50 })).toString('base64'); return { ok: true, version: VERSION, step, log: log2, url: tp.url(), text: t.slice(0, 2500), buttons: btns, dlgs, shot };
    } catch (e) { return { ok: false, version: VERSION, step, error: String(e.message || e).slice(0, 200), url: p.url() }; }
  }
  if (step === 'fill') {
    // icon
    try {
      const fi = p.locator('input[type="file"]').first();
      if (await fi.count().catch(() => 0)) { await fi.setInputFiles({ name: 'scenelabs-icon.png', mimeType: 'image/png', buffer: Buffer.from(SL_ICON_B64, 'base64') }); log.push('icon set'); await p.waitForTimeout(3000);
        for (const t of ['Confirm', 'Apply', 'Done', 'Save']) { const b = p.getByRole('button', { name: new RegExp('^' + t + '$', 'i') }).last(); if (await b.count().catch(() => 0) && await b.isVisible().catch(() => false)) { const tx = await p.evaluate(() => (document.body.innerText || '')); if (/crop|adjust/i.test(tx)) { await b.click({ timeout: 4000 }).catch(() => {}); log.push('crop ' + t); await p.waitForTimeout(2000); break; } } }
      } else log.push('no file input');
    } catch (e) { log.push('icon err ' + String(e.message || e).slice(0, 100)); }
    // description
    try { const ta = p.locator('textarea:visible').filter({ hasNot: p.locator('[placeholder*="question"]') }); const n = await p.locator('textarea:visible').count(); for (let i = 0; i < n; i++) { const t = p.locator('textarea:visible').nth(i); const ph = (await t.getAttribute('placeholder').catch(() => '')) || ''; if (/question/i.test(ph)) continue; await t.fill('SceneLabs Publisher publishes videos to our own TikTok accounts using the official Content Posting API.'); log.push('description'); break; } } catch (e) { log.push('desc err'); }
    // category
    try {
      let combo = p.getByText(/Select a category/i).first();
      if (!(await combo.count().catch(() => 0))) combo = p.locator('[role="combobox"]:visible, .semi-select:visible, [class*="select" i]:visible').first();
      if (await combo.count().catch(() => 0)) {
        await combo.click({ timeout: 5000 }); await p.waitForTimeout(1500);
        const opts = await p.evaluate(() => Array.from(document.querySelectorAll('[role="option"], [role="listbox"] *, [class*="option" i], [class*="dropdown" i] li, [class*="popover" i] li')).map(e => (e.innerText || '').trim()).filter(x => x && x.length < 40).slice(0, 40));
        log.push('cat options ' + JSON.stringify(opts));
        const pick = opts.find(o => /social|utilit|productiv|other|business|entertainment/i.test(o)) || opts[0];
        if (pick) { await p.getByText(pick, { exact: true }).last().click({ timeout: 5000 }).catch(e => log.push('cat click err')); log.push('category ' + pick); await p.waitForTimeout(800); }
      } else log.push('no category combo');
    } catch (e) { log.push('cat err ' + String(e.message || e).slice(0, 80)); }
    // urls: inputs 1 and 2
    const inputs = p.locator('input[type="text"]:visible, input:not([type]):visible');
    try {
      const n0 = await inputs.count();
      if (n0 >= 3) { await inputs.nth(1).fill('https://getscenelabs.com/terms/'); await inputs.nth(2).fill('https://getscenelabs.com/privacy/'); log.push('urls filled'); }
    } catch (e) { log.push('url err'); }
    // web platform
    try {
      const web = p.locator('label').filter({ hasText: /^Web$/ }).first();
      if (await web.count().catch(() => 0)) { await web.click({ timeout: 4000 }); log.push('web clicked'); } else log.push('no web label');
    } catch (e) { log.push('web err'); }
    if (j.save) { try { await p.getByRole('button', { name: /^Save$/ }).first().click({ timeout: 5000 }); await p.waitForTimeout(4000); log.push('pre-save clicked'); } catch (e) { log.push('pre-save err'); } }
    try {
      await p.getByRole('button', { name: /^Add products$/ }).first().click({ timeout: 6000 }); await p.waitForTimeout(2500);
      const dlg = await p.evaluate(() => { const d = document.querySelector('[role="dialog"], [class*="modal" i]'); return d ? (d.innerText || '').replace(/\s+/g, ' ').slice(0, 1200) : 'no dialog'; });
      log.push('products dialog: ' + dlg);
    } catch (e) { log.push('add products err ' + String(e.message || e).slice(0, 80)); }
    await p.waitForTimeout(800);
    if (j.save) {
      try { await p.getByRole('button', { name: /^Save$/ }).first().click({ timeout: 5000 }); await p.waitForTimeout(4000); log.push('save clicked'); } catch (e) { log.push('save err ' + String(e.message || e).slice(0, 80)); }
    }
    const n = await inputs.count().catch(() => 0);
    const info = [];
    for (let i = 0; i < n; i++) { const el = inputs.nth(i); info.push({ i, ph: (await el.getAttribute('placeholder').catch(() => '')) || '', len: String(await el.inputValue().catch(() => '')).length }); }
    log.push('inputs ' + JSON.stringify(info));
  }
  const snap = await pageSnap(p, 'portal-tiktok-details');
  const labels = await p.evaluate(() => Array.from(document.querySelectorAll('label, [class*="label" i]')).map(e => (e.innerText || '').trim().replace(/\s+/g, ' ')).filter(x => x && x.length < 60).slice(0, 40)).catch(() => []);
  const errs = await p.evaluate(() => Array.from(document.querySelectorAll('[class*="error" i], [class*="invalid" i]')).map(e => (e.innerText || '').trim().replace(/\s+/g,' ')).filter(x => x && x.length < 160).slice(0, 20)).catch(() => []);
  const full = await p.evaluate(() => ((document.body && document.body.innerText) || '').replace(/\s+/g, ' ')).catch(() => '');
  const k = full.indexOf('Terms of Service URL * Link');
  return Object.assign({ ok: true, version: VERSION, step, log, labels, errs, tail: full.slice(Math.max(0, k), Math.max(0, k) + 2200) }, snap);
}
// ---------------- http ----------------
function send(res, code, obj) { if (res.headersSent || res.writableEnded) return; res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(obj)); }
// 2.9.21 queue watchdog: one hung browser call can no longer block every later job forever.
const JOB_MAX_MS = Number(process.env.JOB_MAX_MS || 300000);
const JOB_LONG_MS = Number(process.env.JOB_LONG_MS || 600000);
const LONG_RX = /^\/(slides|image|asset\/upload|asset\/login|portal|browser\/act|site\/relogin|admin\/selfupdate)/;
let QGEN = 0, CUR = null; const PENDING = new Set();
const QSTATS = { timeouts: 0, resets: 0, lastTimeout: null, lastReset: null };
const raceMs = (p, ms) => Promise.race([p, new Promise(r => setTimeout(r, ms))]);
async function resetTabs(closeBrowser) {
  const closed = [];
  const pages = [['chat', chatPage], ['site', sitePage], ['web', webPage], ['agent', agentPage]].concat(Object.keys(portalPages).map(k => ['portal:' + k, portalPages[k]]));
  for (const [k, p] of pages) { try { if (p && !p.isClosed()) { await raceMs(p.close({ runBeforeUnload: false }).catch(() => {}), 10000); closed.push(k); } } catch (e) { closed.push(k + ':err'); } }
  chatPage = null; sitePage = null; webPage = null; agentPage = null; for (const k of Object.keys(portalPages)) delete portalPages[k];
  if (closeBrowser && ctx) { const c = ctx; ctx = null; await raceMs(c.close().catch(() => {}), 15000); closed.push('browser'); } // profile + cookies stay on disk, next job relaunches
  return closed;
}
function job(res, fn) {
  const gen = QGEN; const label = res.__label || ''; const max = LONG_RX.test(label.split(' ')[1] || '') ? JOB_LONG_MS : JOB_MAX_MS;
  const ent = { res, label }; PENDING.add(ent);
  queue = queue.then(async () => {
    PENDING.delete(ent);
    if (gen !== QGEN || res.writableEnded) return send(res, 503, { ok: false, error: 'queue_reset' });
    CUR = { label, at: Date.now(), res }; let t;
    const to = new Promise((_, bad) => { t = setTimeout(() => bad(Object.assign(new Error('job_timeout after ' + max + 'ms: ' + label), { code: 504, jobTimeout: true })), max); });
    try { send(res, 200, await Promise.race([Promise.resolve().then(fn), to])); }
    catch (e) {
      send(res, e.code || 500, { ok: false, error: String(e.message || e), diag: e.diag });
      if (e && e.jobTimeout && gen === QGEN) { QSTATS.timeouts++; QSTATS.lastTimeout = { label, at: new Date().toISOString() }; await resetTabs(false).catch(() => {}); }
    }
    finally { clearTimeout(t); if (CUR && CUR.res === res) CUR = null; }
  }).catch(() => {});
}
async function queueReset(j) {
  const busyFor = CUR ? Date.now() - CUR.at : 0; const min = Number(j && j.ifBusyMs) || 0;
  if (min && (!CUR || busyFor < min)) return { ok: true, version: VERSION, cleared: false, reason: CUR ? 'busy ' + busyFor + 'ms < ifBusyMs' : 'idle', busy: !!CUR, busyForMs: busyFor };
  const stuck = CUR ? CUR.label : ''; QGEN++;
  if (CUR) { send(CUR.res, 504, { ok: false, error: 'queue_reset' }); CUR = null; }
  let failed = 0; for (const e of PENDING) { send(e.res, 503, { ok: false, error: 'queue_reset' }); failed++; } PENDING.clear();
  queue = Promise.resolve();
  const closed = await resetTabs(!!(j && j.closeBrowser)).catch(e => ['err ' + String(e.message || e)]);
  QSTATS.resets++; QSTATS.lastReset = { at: new Date().toISOString(), stuck, busyForMs: busyFor, failedWaiting: failed };
  return { ok: true, version: VERSION, cleared: true, stuck, busyForMs: busyFor, failedWaiting: failed, closed };
}
function readBody(req, cb) {
  let body = ''; req.on('data', c => { body += c; if (body.length > 25000000) req.destroy(); });
  req.on('end', () => { let j = {}; try { j = JSON.parse(body || '{}'); } catch {} cb(j); });
}

http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1');
  const q = Object.fromEntries(u.searchParams);
  res.__label = req.method + ' ' + u.pathname;
  if (req.method === 'GET' && u.pathname === '/queue') return send(res, 200, { ok: true, version: VERSION, busy: !!CUR, label: CUR ? CUR.label : '', busyForMs: CUR ? Date.now() - CUR.at : 0, waiting: PENDING.size, jobMaxMs: JOB_MAX_MS, jobLongMs: JOB_LONG_MS, stats: QSTATS });
  if (req.method === 'POST' && u.pathname === '/queue/reset') return readBody(req, async (j) => { try { send(res, 200, await queueReset(j)); } catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); } });
  if (req.method === 'GET' && u.pathname === '/health') return job(res, async () => {
    const p = await getChat();
    if (!/chatgpt\.com/i.test(p.url())) await p.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 45000 });
    return { ok: true, version: VERSION, loggedIn: await loggedIn(p), url: p.url() };
  });
  if (req.method === 'GET' && u.pathname === '/login') return job(res, async () => {
    const p = await getChat(); await p.bringToFront(); await p.goto('https://chatgpt.com/auth/login', { timeout: 45000 });
    return { ok: true, msg: 'Log in inside the Chrome window on the VPS desktop.' };
  });
  if (req.method === 'GET' && u.pathname === '/debug') return job(res, async () => {
    const p = q.tab === 'site' ? await getSite() : await getChat();
    const out = { ok: true, version: VERSION, lastDiag, url: p.url() };
    try { out.state = q.tab === 'site' ? await pageState(p) : await uiState(p); } catch (e) { out.stateError = String(e.message || e); }
    if (q.shot) out.shot = await shot(p);
    return out;
  });
  if (req.method === 'POST' && u.pathname === '/ask') return readBody(req, (j) => {
    const prompt = String(j.prompt || '');
    if (!prompt) return send(res, 400, { ok: false, error: 'prompt required' });
    job(res, async () => { const r = await ask(prompt, j.timeoutMs); return { ok: true, engine: 'chatgpt', text: r.text, via: r.via }; });
  });
  if (req.method === 'GET' && u.pathname === '/site/status') return job(res, async () => {
    const [k, S] = siteOf(q.site); if (!S) throw Object.assign(new Error('unknown site'), { code: 400 });
    const { s, loggedIn } = await openSite(S.inbox); return { ok: true, site: k, loggedIn, cloudflare: s.cloudflare, url: s.url };
  });
  if (req.method === 'GET' && u.pathname === '/site/login') return job(res, async () => {
    const [k, S] = siteOf(q.site); if (!S) throw Object.assign(new Error('unknown site'), { code: 400 });
    const p = await getSite(); await p.bringToFront(); await p.goto(S.login, { timeout: 45000 });
    return { ok: true, site: k, msg: 'Log in inside the Chrome window on the VPS desktop (one time).' };
  });
  if (req.method === 'POST' && u.pathname === '/site/relogin') { const cred = basicCred(req); return readBody(req, (j) => job(res, () => siteRelogin(String(j.site || q.site || ''), cred, j))); }
  if (req.method === 'POST' && u.pathname === '/site/reset') { const cred = basicCred(req); return readBody(req, (j) => job(res, () => siteReset(String(j.site || ''), (cred && cred.user) || String(j.user || '')))); }
  if (req.method === 'POST' && u.pathname === '/site/find') return readBody(req, (j) => job(res, () => siteFind(j)));
  if (req.method === 'GET' && u.pathname === '/site/list') return send(res, 200, { ok: true, version: VERSION, sites: Object.keys(SITES).map(k => ({ site: k, auth: SITES[k].auth, vault: fs.existsSync(path.join(VAULT_DIR, k + '.dpapi')) })) });
  if (req.method === 'GET' && u.pathname === '/site/inbox') return job(res, () => siteInbox(q.site));
  if (req.method === 'POST' && u.pathname === '/site/thread') return readBody(req, (j) => job(res, () => siteThread(String(j.url || ''))));
  if (req.method === 'POST' && u.pathname === '/site/send') return readBody(req, (j) => job(res, () => siteSend(String(j.url || ''), String(j.text || ''), !!j.dryRun)));
  if (req.method === 'POST' && u.pathname === '/asset/save') return readBody(req, (j) => { try { send(res, 200, assetSave(j)); } catch (e) { send(res, e.code || 500, { ok: false, error: String(e.message || e) }); } });
  if (req.method === 'GET' && u.pathname === '/asset/list') { try { return send(res, 200, assetList(q.folder)); } catch (e) { return send(res, 500, { ok: false, error: String(e.message || e) }); } }
  if (req.method === 'POST' && u.pathname === '/asset/upload') return readBody(req, (j) => job(res, () => assetUpload(j)));
  if (req.method === 'GET' && u.pathname === '/asset/login') return job(res, async () => { const U = UPLOAD[q.site]; if (!U) throw Object.assign(new Error('unknown site'), { code: 400 }); const p = await getSite(); await p.bringToFront(); await p.goto(U.url, { timeout: 45000 }); return { ok: true, site: q.site, msg: 'Log in inside the Chrome window on the VPS desktop (one time).' }; });
  if (req.method === 'POST' && u.pathname === '/image') return readBody(req, (j) => job(res, () => imageGen(j)));
  if (req.method === 'GET' && u.pathname === '/asset/get') { try { return send(res, 200, assetGet(q)); } catch (e) { return send(res, e.code || 500, { ok: false, error: String(e.message || e) }); } }
  if (req.method === 'GET' && u.pathname === '/browser/lock') { const L = leaseLive(); return send(res, 200, { ok: true, held: !!L, holder: L ? L.owner : null, expiresInMs: L ? L.expiresAt - Date.now() : 0 }); }
  if (req.method === 'POST' && u.pathname === '/browser/lock') return readBody(req, async (j) => { let r = leaseTake(j.owner, j.ttlMs); const end = Date.now() + Math.min(Number(j.waitMs) || 0, 120000); while (!r.ok && r.busy && Date.now() < end) { await new Promise(x => setTimeout(x, 2000)); r = leaseTake(j.owner, j.ttlMs); } send(res, r.ok ? 200 : (r.busy ? 423 : 400), r); });
  if (req.method === 'POST' && u.pathname === '/browser/unlock') return readBody(req, (j) => { const L = leaseLive(); if (L && L.owner === String(j.owner || '')) lease = null; send(res, 200, { ok: true, released: !!L && !leaseLive(), holder: leaseLive() ? lease.owner : null }); });
  if (req.method === 'POST' && u.pathname === '/browser/act') return readBody(req, async (j) => { const L = await leaseWait(j.owner, j.waitMs); if (L) return send(res, 423, { ok: false, error: 'browser_busy', holder: L.owner, expiresInMs: L.expiresAt - Date.now() }); job(res, () => browserAct(j)); });
  if (req.method === 'POST' && u.pathname === '/portal/login') { const cred = basicCred(req); return readBody(req, (j) => job(res, () => portalLogin(String(j.portal || ''), cred, req))); }
  if (req.method === 'POST' && u.pathname === '/portal/otp') return readBody(req, (j) => job(res, () => portalOtp(String(j.portal || ''), String(j.code || ''))));
  if (req.method === 'POST' && u.pathname === '/portal/create-app') return readBody(req, (j) => job(res, () => portalCreateApp(String(j.portal || ''), String(j.mode || ''))));
  if (req.method === 'POST' && u.pathname === '/portal/tiktok-qr-inspect') return readBody(req, () => job(res, () => tiktokQrInspect()));
  if (req.method === 'POST' && u.pathname === '/portal/mobile-inspect') return readBody(req, (j) => job(res, () => mobileInspect(j.url, j.click)));
  if (req.method === 'GET' && u.pathname === '/portal/diag-shot') { const f = path.join(DIAG_DIR, safeName(q.name || '')); if (!/^portal-[a-z]+-after-submit\.png$/.test(safeName(q.name || '')) || !fs.existsSync(f)) return send(res, 404, { ok: false }); const b = fs.readFileSync(f); return send(res, 200, { ok: true, bytes: b.length, b64: b.toString('base64') }); }
  if (req.method === 'POST' && u.pathname === '/portal/signup') { const cred = basicCred(req); return readBody(req, (j) => job(res, () => portalSignup(String(j.portal || ''), cred, String(j.stage || 'start')))); }
  if (req.method === 'POST' && u.pathname === '/portal/signup-code') { const cred = basicCred(req); return readBody(req, (j) => job(res, () => portalSignupCode(String(j.portal || ''), String(j.code || ''), cred, j.submit === true))); }
  if (req.method === 'POST' && u.pathname === '/portal/signup-finish') return readBody(req, (j) => job(res, () => portalSignupFinish(String(j.portal || ''))));
  if (req.method === 'POST' && u.pathname === '/portal/tiktok-app-details') return readBody(req, (j) => job(res, () => tiktokAppDetails(j)));
  if (req.method === 'GET' && u.pathname === '/portal/status') return job(res, () => portalStatus(String(q.portal || '')));
  if (req.method === 'POST' && u.pathname === '/admin/selfupdate') return readBody(req, (j) => job(res, () => selfUpdate(j)));
  if (req.method === 'POST' && u.pathname === '/web/read') return readBody(req, (j) => job(res, () => webRead(j)));
  if (req.method === 'POST' && u.pathname === '/slides') return readBody(req, (j) => job(res, async () => SL.renderSlides(await context(), ASSET_DIR, j)));
  if (req.method === 'POST' && u.pathname === '/asset/put') return readBody(req, async (j) => {
    try {
      const f = path.join(ASSET_DIR, safeName(j.folder || 'slides'), safeName(j.name));
      if (!fs.existsSync(f)) return send(res, 404, { ok: false, error: 'no file' });
      if (!/^https:\/\//.test(String(j.url || ''))) return send(res, 400, { ok: false, error: 'https url required' });
      const size = fs.statSync(f).size; const U = new URL(j.url);
      const r = await new Promise((ok, bad) => { const rq = https.request({ method: j.method || 'PUT', hostname: U.hostname, path: U.pathname + U.search, headers: Object.assign({ 'Content-Length': size }, j.headers || {}) }, (x) => { let d = ''; x.on('data', c => d += c); x.on('end', () => ok({ status: x.statusCode, body: d.slice(0, 500) })); }); rq.on('error', bad); fs.createReadStream(f).pipe(rq); });
      send(res, 200, Object.assign({ ok: r.status >= 200 && r.status < 300, size }, r));
    } catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); }
  });
  if (req.method === 'POST' && u.pathname === '/asset/clean') return readBody(req, (j) => { let n = 0; try { const d = path.join(ASSET_DIR, safeName(j.folder || 'slides')); for (const f of fs.readdirSync(d)) if (j.prefix && f.startsWith(safeName(j.prefix))) { fs.unlinkSync(path.join(d, f)); n++; } } catch (e) {} send(res, 200, { ok: true, removed: n }); });
  if (req.method === 'POST' && u.pathname === '/asset/chunk') return readBody(req, (j) => {
    try {
      const dir = path.join(ASSET_DIR, safeName(j.folder || 'orbitbrief')); fs.mkdirSync(dir, { recursive: true });
      const f = path.join(dir, safeName(j.name)); if (!j.b64) return send(res, 400, { ok: false, error: 'b64 required' });
      const buf = Buffer.from(String(j.b64), 'base64');
      if (j.append) fs.appendFileSync(f, buf); else fs.writeFileSync(f, buf);
      send(res, 200, { ok: true, file: f, chunkBytes: buf.length, totalBytes: fs.statSync(f).size });
    } catch (e) { send(res, 500, { ok: false, error: String(e.message || e) }); }
  });
  if (req.method === 'POST' && u.pathname === '/admin/orbitbrief-install') return readBody(req, (j) => {
    try {
      const { execFileSync } = require('child_process');
      const srcDir = path.join(ASSET_DIR, safeName(j.folder || 'orbitbrief'));
      const psScript = [
        "$ErrorActionPreference = 'Stop'",
        "$src = '" + srcDir.replace(/'/g, "''") + "'",
        "$dst = 'C:\\n8n\\orbitbrief'",
        "New-Item -ItemType Directory -Force -Path $dst | Out-Null",
        "New-Item -ItemType Directory -Force -Path \"$dst\\library\\music\" | Out-Null",
        "New-Item -ItemType Directory -Force -Path \"$dst\\fonts\" | Out-Null",
        "$z1 = Join-Path $src 'orbitbrief_part1_engine.zip'",
        "$z2 = Join-Path $src 'orbitbrief_part2_europa_clips.zip'",
        "if (Test-Path $z1) { Expand-Archive -Force -Path $z1 -DestinationPath $dst }",
        "if (Test-Path $z2) { Expand-Archive -Force -Path $z2 -DestinationPath $dst }",
        "foreach ($f in 'Rajdhani-Bold.ttf','Orbitron-VariableFont_wght.ttf','Anton-Regular.ttf') { if (Test-Path \"C:\\render\\fonts\\$f\") { Copy-Item -Force \"C:\\render\\fonts\\$f\" \"$dst\\fonts\\\" } }",
        "$py = 'C:\\render\\venv\\Scripts\\python.exe'",
        "$deps = (& $py -c \"import numpy, PIL, edge_tts; print('deps_ok')\" 2>&1) -join ' '",
        "$pm2 = (Get-Command pm2 -ErrorAction SilentlyContinue).Source; if (-not $pm2) { $pm2 = \"$env:APPDATA\\npm\\pm2.cmd\" }",
        "try { & $pm2 delete orbitbrief-render 2>$null | Out-Null } catch {}",
        "& $pm2 start \"$dst\\server.py\" --name orbitbrief-render --interpreter $py | Out-Null",
        "& $pm2 save | Out-Null",
        "Start-Sleep -Seconds 3",
        "$health = try { Invoke-RestMethod -Uri 'http://127.0.0.1:3949/health' -TimeoutSec 10 } catch { @{ error = $_.Exception.Message } }",
        "$pm2Json = (& $pm2 jlist 2>$null) -join [Environment]::NewLine",
        "$pm2List = @(); try { $pm2List = ($pm2Json | ConvertFrom-Json) | ForEach-Object { @{ name=$_.name; status=$_.pm2_env.status; restarts=$_.pm2_env.restart_time; memMB=[math]::Round($_.monit.memory/1MB) } } } catch {}",
        "$libFiles = @(Get-ChildItem -File \"$dst\\library\" | Select-Object -ExpandProperty Name)",
        "$mp4Count = @($libFiles | Where-Object { $_ -like '*.mp4' }).Count",
        "Remove-Item -Force -ErrorAction SilentlyContinue $z1, $z2",
        "@{ ok=$true; deps=$deps; health=$health; pm2=$pm2List; libTotal=$libFiles.Count; mp4Count=$mp4Count; libFiles=$libFiles } | ConvertTo-Json -Depth 6 -Compress"
      ].join('; ');
      const out = execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', psScript], { encoding: 'utf8', timeout: 240000, maxBuffer: 8 * 1024 * 1024, windowsHide: true }).trim();
      const idx = out.lastIndexOf('{');
      send(res, 200, idx >= 0 ? JSON.parse(out.slice(idx)) : { ok: true, raw: out });
    } catch (e) { send(res, 500, { ok: false, error: String(e.message || e), stderr: String(e.stderr || '').slice(-800), stdout: String(e.stdout || '').slice(-800) }); }
  });
  send(res, 404, { ok: false, error: 'not found' });
}).listen(PORT, '127.0.0.1', () => console.log('browser bridge ' + VERSION + ' on 127.0.0.1:' + PORT));

module.exports = { parseSSE };
