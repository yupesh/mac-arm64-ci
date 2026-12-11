// node ui.mjs <agent> [prefix…]: start the agent, open its UI in headless Chrome and click through the SSO screens before sign-in.
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const [exe, ...prefix] = process.argv.slice(2);
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const PORT = 9334;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const out = 'shots'; mkdirSync(out, { recursive: true });
const tag = prefix.length ? 'rosetta' : 'native';

const agent = spawn(prefix[0] ?? exe, [...prefix.slice(1), ...(prefix.length ? [exe] : []), '--no-dev-tunnel', '--no-browser', '--port', '0'],
  { stdio: ['ignore', 'pipe', 'pipe'], detached: true });
let log = ''; agent.stdout.on('data', (d) => (log += d)); agent.stderr.on('data', (d) => (log += d));
let chrome; let failed = 0;
const check = (name, ok, detail = '') => { console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ': ' + detail : ''}`); if (!ok) failed += 1; };

try {
  let url;
  for (let i = 0; i < 90 && !url; i += 1) { url = log.match(/http:\/\/127\.0\.0\.1:\d+\/\?launch_token=[\w-]+/)?.[0]; if (!url) await sleep(1000); }
  if (!url) throw new Error('no launch url: ' + log.slice(-500));
  chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', `--remote-debugging-port=${PORT}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), 'chrome-'))}`,
    '--window-size=1400,1000', url], { stdio: 'ignore' });
  let page;
  for (let i = 0; i < 60 && !page; i += 1) {
    try { page = (await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json()).find((x) => x.type === 'page'); } catch { /* not up yet */ }
    if (!page) await sleep(1000);
  }
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0; const waiting = new Map();
  ws.onmessage = (m) => { const d = JSON.parse(m.data); waiting.get(d.id)?.(d.result); };
  const cdp = (method, params = {}) => new Promise((r) => { id += 1; waiting.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
  const ev = async (expression) => (await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })).result?.value;
  const shot = async (name) => writeFileSync(join(out, `${tag}-${name}.png`), Buffer.from((await cdp('Page.captureScreenshot', { format: 'png' })).data, 'base64'));
  const state = () => ev(`({path: location.pathname, title: document.title, text: document.body.innerText.replace(/\\s+/g, ' ').slice(0, 200),
    buttons: [...document.querySelectorAll('button')].map((b) => b.innerText.trim()).filter(Boolean),
    fields: [...document.querySelectorAll('input')].map((i) => i.name)})`);
  const until = async (pred) => { let s; for (let i = 0; i < 30; i += 1) { s = await state(); if (s && pred(s)) return s; await sleep(1000); } return s; };
  const click = (text) => ev(`[...document.querySelectorAll('button')].find((b) => b.innerText.trim() === ${JSON.stringify(text)}).click()`);

  const link = () => ev(`[...document.querySelectorAll('a')].find((a) => a.innerText.trim() === 'Продолжить вход в браузере')?.href ?? ''`);

  let s = await until((x) => x.path === '/auth/login' && x.buttons.includes('Войти через SSO'));
  check('login screen', s.fields.length === 0 && ['Войти через SSO', 'Войти в другой аккаунт', 'Зарегистрироваться'].every((b) => s.buttons.includes(b)), JSON.stringify(s));
  await shot('1-login');

  await click('Зарегистрироваться');
  s = await until((x) => x.text.includes('Регистрация в DEH'));
  check('registration form', ['last_name', 'first_name', 'email', 'phone', 'login', 'password'].every((f) => s.fields.includes(f))
    && s.buttons.includes('Отправить заявку') && s.buttons.includes('Ко входу'), JSON.stringify(s));
  await shot('2-register');

  await click('Ко входу');
  s = await until((x) => x.text.includes('Вход в DEH') && x.buttons.includes('Войти через SSO'));
  check('back to sign-in', s.fields.length === 0, s.text);

  await click('Войти через SSO');
  s = await until((x) => x.buttons.includes('Начать вход заново'));
  const sso = new URL((await link()) || 'about:blank');
  check('SSO sign-in starts', s.buttons.includes('Начать вход заново') && sso.protocol === 'https:', `${s.buttons.join('|')} ${sso.host}`);
  await shot('3-sso-started');
  ws.close();
} catch (e) {
  check('run', false, String(e));
} finally {
  chrome?.kill(); try { process.kill(-agent.pid); } catch { /* gone */ }
}
process.exit(failed ? 1 : 0);
