"""iPhone Safari (simulator, real taps) on chat.deh: field zoom and the layout under the keyboard, stage CSS against the BG-0516 fix CSS.

QA_AUTH supplies the QA account as JSON with username and password. Measurements and screenshots go to the output folder only.
"""
import html
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import zlib

from appium import webdriver
from appium.options.ios import XCUITestOptions
from selenium.common.exceptions import UnexpectedAlertPresentException
from selenium.webdriver.common.by import By

URL = "https://chat.deh.deeppavlov.ai/"
FIX_CSS = """@media (hover: none) and (pointer: coarse) {
  :is(.m1d-app, .m1d-home-modal, .auth-page, .m1-diagnostics-shell) :is(input:not([type="checkbox"]), select, textarea) { font-size: 16px; }
  .m1d-composer-tools-group { flex-wrap: nowrap; }
  .m1d-text-control { flex-shrink: 1; }
  .m1d-text-control select { max-width: 100%; }
}"""
MEASURE = """
const q = (s) => document.querySelector(s), vv = window.visualViewport;
const box = (e) => { if (!e) return null; const b = e.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.bottom), Math.round(b.left), Math.round(b.right)]; };
const f = q('#project-message') || q('#home-message');
return JSON.stringify({scale: +vv.scale.toFixed(3), vv: [Math.round(vv.width), Math.round(vv.height)], off: [Math.round(vv.offsetLeft), Math.round(vv.offsetTop)],
  inner: [innerWidth, innerHeight], scrollY: Math.round(scrollY), docH: document.documentElement.scrollHeight,
  hosted: getComputedStyle(document.documentElement).getPropertyValue('--m1-hosted-height').trim(),
  font: f && getComputedStyle(f).fontSize, field: box(f), app: box(q('.m1d-app')), send: box(q('[aria-label="Отправить запрос"]')),
  list: q('.m1d-chat-scroll') ? q('.m1d-chat-scroll').clientHeight : null,
  gap: q('.m1d-chat-scroll') ? (({scrollHeight: h, clientHeight: c, scrollTop: t}) => Math.round(h - c - t))(q('.m1d-chat-scroll')) : null,
  newer: !!q('.m1d-new-messages'), value: f ? f.value : null, header: box(q('.m1d-project-header')),
  sent: window.__qaSent || null, picked: window.__qaFiles || null, keys: window.__qaKeys || null,
  focus: box(document.activeElement), asset: ([...document.scripts].map((x) => x.src).find((x) => x.includes('/assets/index-')) || '').split('/').pop(),
  active: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : null});
"""
CLICK_TEXT = """
const b = [...document.querySelectorAll('button, a')].find((e) => e.textContent.trim() === arguments[0]);
if (b) b.click();
return !!b;
"""
SYNC = "const vv = visualViewport; const app = () => document.querySelector('.m1d-app');"
VARIANTS = {
    "stage": ("", ""),
    "fix": (FIX_CSS, ""),
    "scroll0": (FIX_CSS, SYNC + " vv.addEventListener('resize', () => { if (Math.abs(vv.scale - 1) < 0.01) window.scrollTo(0, 0); });"),
    "fixed": (FIX_CSS + " .m1d-app { position: fixed; inset: 0 0 auto 0; }",
              SYNC + " const move = () => { if (app()) app().style.transform = `translateY(${vv.offsetTop}px)`; };"
              " vv.addEventListener('resize', move); vv.addEventListener('scroll', move);"),
    "guard": ("", SYNC + " const fix = () => { if (document.querySelector('.m1d-app') && Math.abs(vv.scale - 1) < 0.01 && window.scrollY) window.scrollTo(0, 0); };"
              " window.addEventListener('scroll', fix); vv.addEventListener('scroll', fix); vv.addEventListener('resize', fix);"),
    "follow": ("@media (max-width: 830px), (max-width: 1100px) and (pointer: coarse) { .m1d-app { position: fixed; inset: var(--qa-top, 0px) 0 auto 0; } }",
               SYNC + " const move = () => { if (Math.abs(vv.scale - 1) < 0.01) document.documentElement.style.setProperty('--qa-top', vv.offsetTop + 'px'); };"
               " vv.addEventListener('resize', move); vv.addEventListener('scroll', move);"),
    "ts150": ("html, body { -webkit-text-size-adjust: 150% !important; }", ""),
    "ts200": ("html, body { -webkit-text-size-adjust: 200% !important; }", ""),
    "lock": (FIX_CSS + " html, body { height: 100%; min-height: 0; overflow: hidden; }",
             SYNC + " vv.addEventListener('resize', () => { if (Math.abs(vv.scale - 1) < 0.01) window.scrollTo(0, 0); });"),
}
HEADER = """
return [...document.querySelectorAll('.m1d-project-header .m1d-project-actions button')].map((b) => {
  const r = b.getBoundingClientRect();
  return [b.getAttribute('aria-label'), Math.round(r.left), Math.round(r.right), innerWidth];
}).concat([[document.querySelector('.m1d-session-name h1').textContent.slice(0, 40)]]);
"""
OPEN_CHAT = """
const click = (e) => { if (e) e.click(); return !!e; };
const byLabel = (re) => [...document.querySelectorAll('button[aria-label]')].find((b) => re.test(b.getAttribute('aria-label')));
switch (arguments[0]) {
  case 'project': return click(document.querySelector('.m1d-sidebar button.m1d-project-label'));
  case 'menu': return click(byLabel(/^Открыть меню$/));
  case 'expand': return click(byLabel(/^Развернуть проект/));
  case 'row': return click(document.querySelector('button.m1d-project-row'));
  case 'close': return document.querySelector('.m1d-sidebar--mobile-open') ? click(byLabel(/^Закрыть меню$/)) : false;
}
"""
HOOKS = """
if (!window.__qaFetch) {
  window.__qaFetch = window.fetch; window.__qaSent = [];
  window.fetch = function (url, options) {
    const body = options && typeof options.body === 'string' ? options.body : '';
    if (/\\/api\\/v1\\/hosted\\/upload\\//.test(String(url)) || (/\\/api\\/v1\\/action/.test(String(url)) && /"action":"(submit_message|new_conversation)"/.test(body))) {
      window.__qaSent.push(String(url).split('?')[0].split('/').slice(-2).join('/') + ' ' + body.slice(0, 120));
      return Promise.reject(new TypeError('qa: blocked'));
    }
    return window.__qaFetch.apply(this, arguments);
  };
  window.__qaKeys = [];
  document.addEventListener('keydown', (e) => window.__qaKeys.push(['down', e.key, e.keyCode, e.isComposing, e.shiftKey]), true);
  window.addEventListener('keydown', (e) => window.__qaKeys.push(['after', e.key, e.defaultPrevented]));
  document.addEventListener('beforeinput', (e) => window.__qaKeys.push(['input', e.inputType]), true);
  document.addEventListener('submit', () => window.__qaKeys.push(['submit']), true);
  const click = HTMLInputElement.prototype.click;
  HTMLInputElement.prototype.click = function () {
    if (this.type === 'file') this.addEventListener('change', () => { window.__qaFiles = [...this.files].map((f) => [f.name, f.size, f.type]); }, {once: true});
    return click.apply(this, arguments);
  };
}
"""
STATE = """
const done = arguments[arguments.length - 1];
Promise.all(['/api/v1/history', '/api/v1/state'].map((u) => fetch(u).then((r) => r.json()))).then(([h, s]) => {
const w = s.workspace || {};
done(JSON.stringify({tmp: h.temporary_project_ids || [], ref: w.source_ref || null, name: w.display_name || null,
  files: (w.files || []).map((f) => `${f.name || f.relative_path} ${f.size_bytes}`), conversation: (s.conversation || {}).conversation_id || null}));
}, (e) => done(JSON.stringify({error: String(e), tmp: [], ref: null})));
"""
WATCH = """
if (!window.__qaWatch) {
  window.__qaWatch = []; const log = (x) => window.__qaWatch.push([Math.round(performance.now()), x]);
  const f = window.fetch;
  window.fetch = function (url, options) {
    const u = String(url).split('?')[0], m = (options && options.method) || 'GET';
    if (m !== 'GET' || /upload|cloud/.test(u)) log(`${m} ${u} ${options && typeof options.body === 'string' ? options.body.slice(0, 80) : ''}`);
    return f.apply(this, arguments).then((r) => { if (m !== 'GET' || /upload/.test(u)) log(`${r.status} ${u}`); return r; }, (e) => { log(`fail ${u} ${e}`); throw e; });
  };
  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (m, u) { log(`xhr ${m} ${String(u).split('?')[0]}`); this.addEventListener('loadend', () => log(`xhr ${this.status} ${String(u).split('?')[0]}`)); return open.apply(this, arguments); };
  document.addEventListener('change', (e) => { const t = e.target; if (t && t.type === 'file') log(`change ${[...t.files].map((x) => `${x.name}:${x.size}:${x.type}`).join(',')}`); }, true);
  document.addEventListener('cancel', (e) => { if (e.target && e.target.type === 'file') log('cancel'); }, true);
}
"""
ANCHOR = """
if (!window.__qaAnchor) {
  window.__qaAnchor = []; window.__qaAlive = Date.now();
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    window.__qaAnchor.push([Math.round(performance.now()), this.download, String(this.href).split(':')[0], this.isConnected]);
    return click.apply(this, arguments);
  };
}
"""
WIDE = """
const d = document.documentElement, s = document.querySelector('.m1d-chat-scroll');
const box = (e) => { const b = e.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.right)]; };
const tables = [...document.querySelectorAll('.m1d-assistant-message table')].map((t) => ({table: box(t), sw: t.scrollWidth, parent: box(t.parentElement),
  message: box(t.closest('.m1d-assistant-message')), cells: [...t.querySelectorAll('th, td')].slice(0, 10).map((c) => [Math.round(c.getBoundingClientRect().width), Math.round(c.getBoundingClientRect().height), c.textContent.slice(0, 24)])}));
const pres = [...document.querySelectorAll('.m1d-assistant-message pre')].map((p) => ({pre: box(p), sw: p.scrollWidth, cw: p.clientWidth}));
return JSON.stringify({docW: d.scrollWidth, bodyW: document.body.scrollWidth, inner: innerWidth, scrollX: Math.round(scrollX), vvLeft: Math.round(visualViewport.offsetLeft),
  chat: s ? [s.scrollWidth, s.clientWidth] : null, tables, pres});
"""
LIFE = """
if (!window.__qaLife) {
  window.__qaLife = []; let last = Date.now();
  const log = (x) => window.__qaLife.push([Date.now(), x]);
  setInterval(() => { const now = Date.now(); if (now - last > 3000) log(`gap ${Math.round((now - last) / 1000)} s`); last = now; }, 1000);
  document.addEventListener('visibilitychange', () => log(document.visibilityState));
  for (const name of ['pagehide', 'pageshow']) window.addEventListener(name, (e) => log(`${name} persisted=${e.persisted}`));
  for (const name of ['online', 'offline']) window.addEventListener(name, () => log(name));
  const f = window.fetch;
  window.fetch = function (url) {
    const u = String(url).split('?')[0];
    return f.apply(this, arguments).then((r) => { log(`${r.status} ${u}`); return r; }, (e) => { log(`fail ${u} ${e.name}`); throw e; });
  };
}
"""
POST_FILL = """
const e = document.querySelector(arguments[0]);
Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(e, arguments[1]);
e.dispatchEvent(new Event('input', {bubbles: true}));
"""
POST_SEND = """
const b = [...document.querySelectorAll('[aria-label="Отправить запрос"]')].find((x) => x.offsetParent && !x.disabled);
if (b) b.click();
return !!b;
"""
LOOK = """
const answers = [...document.querySelectorAll('.m1d-assistant-message')].map((e) => e.innerText);
return JSON.stringify({done: answers.some((t) => t.includes(arguments[0])), busy: !!document.querySelector('[aria-label="Остановить запуск"]'),
  chat: !!document.querySelector('#project-message'), path: location.pathname, now: Date.now(), life: !!window.__qaLife,
  alerts: [...document.querySelectorAll('[role=alert], .error-banner')].map((e) => e.innerText.trim().slice(0, 160)), tail: (answers.pop() || '').slice(-160)});
"""
BACK = """
const box = (e) => { if (!e) return null; const b = e.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.bottom)]; }, vv = visualViewport, q = (s) => document.querySelector(s);
return JSON.stringify({y: Math.round(scrollY), vv: [Math.round(vv.height), Math.round(vv.offsetTop), +vv.scale.toFixed(2)], inner: innerHeight, docH: document.documentElement.scrollHeight,
  app: box(q('.m1d-app')), menu: box(q('.m1d-mobile-menu')), auth: box(q('.auth-page')), field: box(q('#project-message') || q('#home-message')), path: location.pathname, same: !!window.__qaPage});
"""
CLOSE_HOOK = """
if (!window.__qaClose) {
  const q = window.__qaClose = {puts: 0, free: null}, held = new Promise((r) => { q.free = r; }), f = window.fetch;
  window.fetch = function (url, options) {
    if (/hosted\\/upload/.test(String(url)) && options && options.method === 'PUT' && ++q.puts > 1) return held.then(() => f.apply(window, arguments));
    return f.apply(this, arguments);
  };
  q.pick = (input, mark) => {
    const files = new DataTransfer();
    for (const n of [1, 2, 3]) files.items.add(new File([mark + n], `${mark}${n}.txt`, {type: 'text/plain'}));
    input.files = files.files; input.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const click = HTMLInputElement.prototype.click;
  HTMLInputElement.prototype.click = function () { return this.type === 'file' ? q.pick(this, 'p') : click.apply(this, arguments); };
}
"""
CLOSE_STEP = """
const name = arguments[1], q = (s) => document.querySelector(s), press = (e) => { if (e) e.click(); return !!e; };
const button = (root, re) => [...(root || document).querySelectorAll('button, [role=menuitem]')].find((b) => re.test(b.textContent.trim()));
switch (arguments[0]) {
  case 'dialog': return press(button(q('.m1d-hosted-actions'), /^Загрузить проект$/));
  case 'fill': {
    const e = q('dialog[open] input[data-initial-focus]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, name);
    e.dispatchEvent(new Event('input', {bubbles: true}));
    window.__qaClose.pick(q('dialog[open] input[type=file]'), 'd');
    return true;
  }
  case 'submit': { const b = q('dialog[open] footer button[type=submit]'); if (!b || b.disabled) return null; b.id = 'qa-submit'; return '#qa-submit'; }
  case 'menu': return press(q(`[aria-label="Меню проекта: ${name}"]`));
  case 'chat': return press(button(q(':popover-open'), /Новый чат/));
  case 'files': return !!q('.m1d-cloud-box') || press(q('.m1d-project-actions [aria-label="Файлы"]'));
  case 'send': { const b = button(q('.m1d-cloud-box'), /^Загрузить файлы$/); if (!b) return null; b.id = 'qa-send'; return '#qa-send'; }
}
"""
CLOSE_LISTEN = """
localStorage.removeItem('qa-close'); window.__qaPage = 1;
const log = (x) => localStorage.setItem('qa-close', JSON.stringify([...JSON.parse(localStorage.getItem('qa-close') || '[]'), x])), own = arguments[0];
window.addEventListener('beforeunload', (e) => { const app = e.defaultPrevented; if (own) { e.preventDefault(); e.returnValue = 'qa'; } log(`beforeunload app=${app} own=${own}`); });
window.addEventListener('pagehide', () => log('pagehide'));
"""
CLOSE_LOOK = """
const text = (s) => { const e = document.querySelector(s); return e ? e.innerText.replace(/\\s+/g, ' ').slice(0, 260) : null; };
return JSON.stringify({kept: !!window.__qaPage, log: JSON.parse(localStorage.getItem('qa-close') || '[]'), touched: navigator.userActivation ? navigator.userActivation.hasBeenActive : null,
  puts: window.__qaClose ? window.__qaClose.puts : null, dialog: text('dialog[open]'), panel: text('.m1d-cloud-upload'), alerts: [...document.querySelectorAll('[role=alert]')].map((e) => e.innerText.slice(0, 160)), script: ([...document.scripts].map((x) => x.src).find((x) => /index-/.test(x)) || '').split('/').pop()});
"""
CLOUD = """
const done = arguments[arguments.length - 1];
fetch('/api/v1/session').then((r) => r.json()).then((s) => fetch('/api/v1/cloud', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-M1-CSRF': s.csrf_token}, body: arguments[0]}))
  .then((r) => r.text()).then(done, (e) => done(JSON.stringify({error: String(e)})));
"""
BIG = """
const shown = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.opacity !== '0' && !e.closest('[inert], [aria-hidden=true]') ? r : null; };
const name = (e) => `${e.tagName.toLowerCase()}.${String(e.className.baseVal ?? e.className).split(' ')[0]} "${(e.getAttribute('aria-label') || e.innerText || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 40)}"`;
const scrolls = (e, axis) => { for (let p = e.parentElement; p; p = p.parentElement) { const s = getComputedStyle(p)[axis === 'y' ? 'overflowY' : 'overflowX'];
  if (/auto|scroll/.test(s) && (axis === 'y' ? p.scrollHeight > p.clientHeight + 1 : p.scrollWidth > p.clientWidth + 1)) return true; } return axis === 'y' && document.documentElement.scrollHeight > innerHeight + 1; };
const root = document.querySelector('dialog[open], .m1d-sidebar--mobile-open') || document.body, out = new Set(), vv = visualViewport;
for (const e of root.querySelectorAll('button, a, label, h1, h2, h3, p, span, strong, small, input, select, textarea')) {
  const r = shown(e); if (!r || (!(e.innerText || e.value || '').trim() && !e.matches('button, input, select, textarea'))) continue;
  const s = getComputedStyle(e), at = `[${[r.left, r.right, r.top, r.bottom].map(Math.round)}]`;
  if ((r.right > innerWidth + 1 || r.left < -1) && !scrolls(e, 'x')) out.add(`OUT ${name(e)} ${at}`);
  if (/hidden|clip/.test(s.overflowX + s.overflowY) && e.clientHeight && (e.scrollHeight > e.clientHeight + 3 || e.scrollWidth > e.clientWidth + 3)) out.add(`CUT ${name(e)} ${e.scrollWidth}x${e.scrollHeight} in ${e.clientWidth}x${e.clientHeight}${s.textOverflow === 'ellipsis' ? ' ellipsis' : ''}${s.webkitLineClamp !== 'none' ? ' clamp' : ''}`);
  if (e.matches('button, a, input, select, textarea')) {
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (y < 0 || y > innerHeight) { if (!scrolls(e, 'y')) out.add(`LOST ${name(e)} ${at}`); }
    else if (x > 0 && x < innerWidth) { const top = document.elementFromPoint(x, y); if (top && !e.contains(top) && !top.contains(e) && !(e.labels && [...e.labels].some((l) => l.contains(top)))) out.add(`COVERED ${name(e)} ${at} by ${name(top)}`); }
  }
}
const lines = [], walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
while (walk.nextNode()) {
  const t = walk.currentNode, e = t.parentElement; if (!t.data.trim() || !e || e.closest('script, style, option, [inert], [aria-hidden=true]')) continue;
  const s = getComputedStyle(e); if (s.visibility === 'hidden' || s.opacity === '0') continue;
  const g = document.createRange(); g.selectNodeContents(t);
  for (const r of g.getClientRects()) {
    if (r.width < 3 || r.height < 3 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
    const x = Math.min(innerWidth - 2, Math.max(1, r.left + r.width / 2)), y = r.top + r.height / 2;
    if (y > 0 && y < innerHeight && document.elementsFromPoint(x, y).includes(e)) lines.push({e, r, t: t.data.trim().slice(0, 30)});
  }
}
for (let i = 0; i < lines.length; i++) for (let j = i + 1; j < lines.length; j++) {
  const a = lines[i], b = lines[j]; if (a.e === b.e || a.e.contains(b.e) || b.e.contains(a.e)) continue;
  const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left), h = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
  if (w > 4 && h > Math.min(a.r.height, b.r.height) * 0.35) out.add(`OVER "${a.t}" x "${b.t}" ${Math.round(w)}x${Math.round(h)}`);
}
const probe = document.createElement('span'); probe.textContent = 'Проба'; probe.style.cssText = 'position:absolute;font-size:14px;line-height:normal'; document.body.append(probe);
const line = probe.getBoundingClientRect().height; probe.remove();
return JSON.stringify({line: +line.toFixed(1), adjust: getComputedStyle(document.body).webkitTextSizeAdjust, dpr: devicePixelRatio, docW: document.documentElement.scrollWidth, path: location.pathname, root: name(root).slice(0, 60), found: [...out]});
"""
SIGN_IN = """
const b = [...document.querySelectorAll('button, a')].find((e) => /Войти/.test(e.textContent));
if (b) b.click();
return !!b;
"""


def simulator() -> tuple[str, str, str]:
    """Newest iOS runtime and an iPhone on it."""
    devices = json.loads(subprocess.check_output(["xcrun", "simctl", "list", "devices", "available", "-j"]))["devices"]
    runtimes = sorted((r for r in devices if "iOS" in r and any(d["name"].startswith("iPhone") for d in devices[r])),
                      key=lambda r: [int(x) for x in r.rsplit("iOS-", 1)[1].split("-")])
    wanted = os.environ.get("IOS", "")
    runtime = next((r for r in runtimes if r.endswith("iOS-" + wanted.replace(".", "-"))), runtimes[-1])
    phones = [d for d in devices[runtime] if d["name"].startswith("iPhone") and "Pro" not in d["name"] and "Plus" not in d["name"]]
    phone = (phones or [d for d in devices[runtime] if d["name"].startswith("iPhone")])[0]
    return phone["udid"], phone["name"], runtime.rsplit("iOS-", 1)[1].replace("-", ".")


def photos(udid: str, out: pathlib.Path) -> None:
    """Two different photos in the simulator library, for the upload picker."""
    for n, color in ((1, (200, 40, 40)), (2, (40, 40, 200))):
        raw = b"".join(b"\x00" + bytes(color) * 64 for _ in range(64))
        png = b"\x89PNG\r\n\x1a\n" + b"".join(len(d).to_bytes(4, "big") + t + d + zlib.crc32(t + d).to_bytes(4, "big")
                                             for t, d in ((b"IHDR", (64).to_bytes(4, "big") * 2 + bytes([8, 2, 0, 0, 0])),
                                                          (b"IDAT", zlib.compress(raw)), (b"IEND", b"")))
        (out / f"photo{n}.png").write_bytes(png)
        subprocess.run(["sips", "-s", "format", "jpeg", str(out / f"photo{n}.png"), "--out", str(out / f"photo{n}.jpg")], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["xcrun", "simctl", "addmedia", udid, str(out / "photo1.jpg"), str(out / "photo2.jpg")], check=True)


TURN_MODE = """
  // BG-0514: the short layout as it is, without it, one half of it, or applied after the turn has ended.
  const root = document.documentElement, plain = Element.prototype.toggleAttribute;
  if (!window.__turnLog) {
    window.__turnLog = [];
    const note = (what) => window.__turnLog.push(`${Math.round(performance.now())} ${what} vv ${Math.round(visualViewport.width)}x${Math.round(visualViewport.height)}+${Math.round(visualViewport.offsetTop)} page ${root.clientWidth}x${root.clientHeight} inner ${innerHeight} y ${Math.round(scrollY)} ${document.activeElement.id || document.activeElement.tagName}`);
    visualViewport.addEventListener('resize', () => note('vv'));
    window.addEventListener('resize', () => note('win'));
    window.addEventListener('orientationchange', () => note('turn'));
    document.addEventListener('focusin', () => note('focusin'));
    document.addEventListener('focusout', () => note('focusout'));
    root.toggleAttribute = (name, on) => {
      if (name !== 'data-m1-short') return plain.call(root, name, on);
      const mode = window.__turnMode, put = () => plain.call(root, {bars: 'data-short-bars', sizes: 'data-short-sizes'}[mode] || name, on);
      if (mode === 'off') return false;
      if (mode === 'late') { clearTimeout(window.__turnLate); window.__turnLate = setTimeout(put, 700); return on; }
      return put();
    };
    const css = document.createElement('style');
    css.textContent = `[data-short-bars] :is(.m1d-sidebar:not(.m1d-sidebar--mobile-open), .m1d-project-header, .m1d-home-hero > h1, .m1d-hosted-actions) { display: none; }
      [data-short-sizes] .m1d-home-main { padding-block: 4px; } [data-short-sizes] .m1d-home-hero { margin-bottom: 0; }
      [data-short-sizes] :is(.m1d-composer-input, .m1d-composer-input textarea) { min-height: 40px; }
      [data-short-sizes] .m1d-composer-input textarea { height: 40px; padding-block: 8px; } [data-short-sizes] .m1d-composer-tools { flex-flow: row nowrap; }`;
    document.head.append(css);
  }
  clearTimeout(window.__turnLate);
  for (const name of ['data-m1-short', 'data-short-bars', 'data-short-sizes']) root.removeAttribute(name);
  window.__turnMode = arguments[0];"""
TURN_SEEN = """
  const vv = visualViewport, root = document.documentElement, app = document.querySelector('.m1d-app').getBoundingClientRect(), tools = document.querySelector('.m1d-composer-tools').getBoundingClientRect(), log = window.__turnLog.splice(0);
  return JSON.stringify({visible: Math.round(vv.height), offset: Math.round(vv.offsetTop), page: `${root.clientWidth}x${root.clientHeight}`, inner: innerHeight, y: Math.round(scrollY),
    short: ['data-m1-short', 'data-short-bars', 'data-short-sizes'].filter((name) => root.hasAttribute(name)).join(), focus: document.activeElement.id, tools: Math.round(tools.bottom - app.top), log});"""
LAYER = """const seen = (s) => [...document.querySelectorAll(s)].filter((e) => e.getClientRects().length).length;
return JSON.stringify({path: location.pathname, entries: history.length, tapped: navigator.userActivation && navigator.userActivation.isActive, layer: history.state && history.state.layer || 0, panel: seen('.m1d-docked-panel'),
  menu: seen('.m1d-sidebar--mobile-open'), account: seen('.m1d-user-dropdown'), dialog: document.querySelectorAll('dialog[open]').length, root: document.getElementById('root')?.childElementCount ?? null,
  chat: document.querySelector('main header h1')?.innerText.slice(0, 20) ?? null, asset: document.querySelector('script[src*="/assets/"]')?.src.split('/').pop()})"""


class Run:
    def __init__(self, out: pathlib.Path, driver: webdriver.Remote):
        self.out, self.driver, self.rows = out, driver, []

    def measure(self, name: str, shot: bool = True) -> dict:
        row = {"step": name, **json.loads(self.driver.execute_script(MEASURE))}
        if shot:
            self.driver.get_screenshot_as_file(str(self.out / f"{len(self.rows):02d}-{name}.png"))
        self.rows.append(row)
        print(name, json.dumps({k: row[k] for k in ("scale", "vv", "off", "scrollY", "hosted", "font", "field", "focus", "asset")}), flush=True)
        return row

    def wait_for(self, selector: str, timeout: float = 90) -> None:
        end = time.time() + timeout
        while time.time() < end:
            if self.driver.execute_script("return !!document.querySelector(arguments[0])", selector):
                return
            time.sleep(1)
        self.stuck(selector)
        raise RuntimeError(f"{selector} did not appear")

    def stuck(self, selector: str) -> None:
        """What a page that did not open shows, and which of its requests are complete."""
        name = f"stuck-{len(self.rows):02d}-{int(time.time()) % 10000}"
        self.driver.get_screenshot_as_file(str(self.out / f"{name}.png"))
        page = self.driver.execute_script(
            "return JSON.stringify({at: location.pathname, ready: document.readyState, age: Math.round(performance.now()), text: document.body.innerText.trim().slice(0, 300),"
            " loads: performance.getEntriesByType('resource').map((e) => `${e.name.replace(location.origin, '').split('?')[0]} ${Math.round(e.startTime)}+${Math.round(e.duration)}`)})")
        print(f"{name} waiting for {selector}: {page}", flush=True)

    extra = ""
    blank: tuple[str, ...] = ()

    def load(self, fix: bool) -> None:
        self.driver.get(URL + "home")  # the bare address opens the last chat when it has a draft
        self.wait_for("#home-message")
        time.sleep(3)
        if self.extra:
            self.inject(self.extra)
        if fix:
            self.driver.execute_script("const s = document.createElement('style'); s.textContent = arguments[0]; document.head.append(s);", FIX_CSS)
            time.sleep(1)

    def tap(self, selector: str) -> None:
        for _ in range(2):
            self.driver.find_element(By.CSS_SELECTOR, selector).click()
            time.sleep(3)
            if self.driver.execute_script("return document.activeElement === document.querySelector(arguments[0])", selector):
                return

    def dismiss_native(self, label: str) -> None:
        """Close a Safari sheet such as Save Password, which covers the page for taps."""
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            buttons = self.driver.find_elements("accessibility id", label)
            if buttons:
                buttons[0].click()
                time.sleep(2)
            print(f"native {label}: {len(buttons)}", flush=True)
        finally:
            self.driver.switch_to.context(web)

    def blur(self) -> None:
        self.driver.execute_script("document.activeElement && document.activeElement.blur()")
        time.sleep(3)

    def open_chat(self) -> bool:
        for step, pause in (("project", 3), ("menu", 2), ("expand", 2), ("row", 5), ("close", 2)):
            done = self.driver.execute_script(OPEN_CHAT, step)
            if step == "row" and not done:
                return False
            time.sleep(pause if done else 0.5)
        return self.driver.execute_script("return !!document.querySelector('#project-message')")

    def swap(self, tag: str) -> None:
        """build — the page and assets come from the branch build through site_proxy.py, build2 — from its folder 2; site — the real server."""
        if not os.environ.get("SWAP_FLAG"):
            return
        flag = pathlib.Path(os.environ["SWAP_FLAG"])
        if tag.startswith("build"):
            flag.write_text(re.match(r"build(\d*)", tag)[1])
        else:
            flag.unlink(missing_ok=True)

    def registration(self, tag: str) -> None:
        """Signed out: the registration form scrolls the window, the last field must stay above the keyboard."""
        self.swap(tag)
        self.driver.get(URL)
        self.wait_for("button")
        time.sleep(3)
        self.driver.execute_script(CLICK_TEXT, "Зарегистрироваться")
        self.wait_for("textarea[name=description]", 30)
        time.sleep(2)
        self.measure(f"{tag}-reg")
        self.tap("textarea[name=description]")
        self.measure(f"{tag}-reg-focus")
        self.dismiss_native("Done")
        self.measure(f"{tag}-reg-done")

    def paths(self, tag: str) -> None:
        """Every keyboard path the BG-0516/BG-0517 fix touches: home, new project dialog, chat (type, Done, tap out), mode select."""
        self.swap(tag)
        self.extra = tag.partition("+")[2].rstrip("0123456789")
        self.load(False)
        self.measure(f"{tag}-home")
        self.tap("#home-message")
        self.measure(f"{tag}-home-focus")
        self.dismiss_native("Done")
        self.measure(f"{tag}-home-done")
        self.load(False)
        if self.driver.execute_script(CLICK_TEXT, "Создать проект"):
            time.sleep(2)
            self.tap("input[data-initial-focus]")
            self.measure(f"{tag}-project-focus")
            self.dismiss_native("Done")
            self.measure(f"{tag}-project-done")
            self.driver.execute_script(CLICK_TEXT, "Отмена")
        self.load(False)
        if not self.open_chat():
            print(f"{tag}: no saved chat to open", flush=True)
            return
        if self.driver.execute_script(OPEN_CHAT, "menu"):
            time.sleep(2)
            if self.driver.execute_script("return !!document.querySelector('.m1d-sidebar--mobile-open input')"):
                self.tap(".m1d-sidebar--mobile-open input")
                self.measure(f"{tag}-drawer-focus")
                self.dismiss_native("Done")
                self.measure(f"{tag}-drawer-done")
            self.driver.execute_script(OPEN_CHAT, "close")
            time.sleep(2)
        self.measure(f"{tag}-chat")
        self.tap("#project-message")
        self.measure(f"{tag}-chat-focus")
        self.driver.find_element(By.CSS_SELECTOR, "#project-message").send_keys("qa")
        time.sleep(2)
        self.measure(f"{tag}-chat-typed")
        self.dismiss_native("Done")
        self.measure(f"{tag}-chat-done")
        self.driver.execute_script("const e = document.querySelector('#project-message'); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', {bubbles: true}));")
        self.tap("#project-message")
        self.measure(f"{tag}-chat-refocus")
        self.blur()
        self.measure(f"{tag}-chat-tapout")
        self.tap(".m1d-text-control select")
        self.measure(f"{tag}-select-open")
        self.dismiss_native("Done")
        self.measure(f"{tag}-select-done")
        self.driver.orientation = "LANDSCAPE"
        time.sleep(3)
        self.measure(f"{tag}-land")
        self.tap("#project-message")
        self.measure(f"{tag}-land-focus")
        self.dismiss_native("Done")
        self.measure(f"{tag}-land-done")
        self.driver.orientation = "PORTRAIT"
        time.sleep(3)
        self.measure(f"{tag}-portrait")

    def native(self, names: tuple[str, ...], dump: str) -> bool:
        """Tap the first native element with one of these names (keyboard key, sheet item); dump the native tree when none is there."""
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            for name in names:
                found = self.driver.find_elements("accessibility id", name)
                if found:
                    found[0].click()
                    time.sleep(2)
                    print(f"native {name}", flush=True)
                    return True
            (self.out / f"{dump}.xml").write_text(self.driver.page_source)
            print(f"native {names}: none, tree in {dump}.xml", flush=True)
            return False
        finally:
            self.driver.switch_to.context(web)

    def click(self, selector: str) -> None:
        """One native tap on a control that does not take the focus (a button that opens a dialog)."""
        self.driver.find_element(By.CSS_SELECTOR, selector).click()
        time.sleep(2)

    def photos(self, tag: str) -> None:
        """BG-0512: names Safari gives to photos picked from the library (uploads are blocked by HOOKS)."""
        self.click('[aria-label="Файлы"]')
        self.driver.find_element(By.XPATH, "//button[normalize-space()='Загрузить файлы']").click()
        time.sleep(3)
        self.measure(f"{tag}-files-sheet")
        if not self.native(("Photo Library", "Фото"), f"{tag}-sheet"):
            return
        time.sleep(4)
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            cells = self.driver.find_elements("-ios predicate string", "type == 'XCUIElementTypeImage' AND name == 'PXGGridLayout-Info'")
            print(f"{tag} library photos: {len(cells)}", flush=True)
            for cell in cells[:2]:
                cell.click()
                time.sleep(1)
            self.driver.get_screenshot_as_file(str(self.out / f"{tag}-picker.png"))
            if not cells:
                (self.out / f"{tag}-picker.xml").write_text(self.driver.page_source)
        finally:
            self.driver.switch_to.context(web)
        self.native(("Add", "Добавить"), f"{tag}-picker-add")
        time.sleep(4)
        self.measure(f"{tag}-picked")
        self.dismiss_native("Cancel")  # the picker, if Add did not close it

    def fresh(self, tag: str) -> bool:
        """Reload into the saved chat (a reload also drops the zoom of an earlier field) and block sends and uploads."""
        self.driver.orientation = "PORTRAIT"
        self.load(False)
        if not self.open_chat():
            print(f"{tag}: no saved chat to open", flush=True)
            return False
        self.driver.execute_script(HOOKS)
        return True

    def recheck(self, tag: str) -> None:
        """Real Safari for the earlier emulated iPhone findings: BG-0513 rotation at the bottom, BG-0514 landscape, BG-0515 return key, BG-0512 photo names."""
        self.swap(tag)
        steps = [("rotate", self.rotate), ("landscape", self.landscape), ("return-web", self.return_web), ("return-keys", self.return_keys)]
        if tag.startswith("site"):
            steps.append(("photos", self.photos))
        for name, step in steps:
            try:
                if self.fresh(tag):
                    step(tag)
            except Exception as error:  # keep the other paths
                print(f"{tag} {name} failed: {type(error).__name__}", flush=True)
                (self.out / f"{tag}-{name}-error.txt").write_text(repr(error))
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{name}-error.png"))

    def return_web(self, tag: str) -> None:
        """BG-0515: text set by WebDriver, then the return key of the on-screen keyboard; then the help."""
        self.tap("#project-message")
        self.driver.find_element(By.CSS_SELECTOR, "#project-message").send_keys("qa one")
        time.sleep(1)
        self.measure(f"{tag}-rw-typed")
        self.native(("Return", "return"), f"{tag}-keyboard")
        time.sleep(2)
        self.measure(f"{tag}-rw-return")
        self.dismiss_native("Done")
        self.click('[aria-label="Помощь по вводу сообщения"]')
        help_text = self.driver.execute_script("const d = document.querySelector('.m1d-composer-help dl'); return d ? d.innerText : null;")
        print(f"{tag} help: {help_text!r}", flush=True)
        self.rows.append({"step": f"{tag}-help", "help": help_text})
        self.measure(f"{tag}-help")

    def return_keys(self, tag: str) -> None:
        """BG-0515 as a user types: letters and return on the on-screen keyboard."""
        self.tap("#project-message")
        for key in ("q", "a"):
            self.native((key, key.upper()), f"{tag}-keys")
        self.measure(f"{tag}-rk-typed")
        self.native(("Return", "return"), f"{tag}-keyboard2")
        time.sleep(2)
        self.measure(f"{tag}-rk-return")
        for key in ("w",):
            self.native((key, key.upper()), f"{tag}-keys2")
        self.measure(f"{tag}-rk-more")
        self.driver.execute_script("const e = document.querySelector('#project-message'); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', {bubbles: true})); window.__qaKeys.length = 0; window.__qaSent.length = 0;")
        for key in ("w", "space", "space"):  # a double space types ". " and turns the shift on
            self.native((key, key.upper()), f"{tag}-keys3")
        self.measure(f"{tag}-rk-period")
        self.native(("Return", "return"), f"{tag}-keyboard3")
        time.sleep(2)
        self.measure(f"{tag}-rk-period-return")

    def to_bottom(self) -> None:
        self.driver.execute_script("const s = document.querySelector('.m1d-chat-scroll'); if (s) s.scrollTop = s.scrollHeight;")
        time.sleep(2)

    def rotate(self, tag: str) -> None:
        """BG-0513: at the bottom of the chat, turn the phone both ways."""
        self.to_bottom()
        self.measure(f"{tag}-rot-bottom")
        self.driver.orientation = "LANDSCAPE"
        time.sleep(4)
        self.measure(f"{tag}-rot-land")
        self.driver.orientation = "PORTRAIT"
        time.sleep(4)
        self.measure(f"{tag}-rot-back")

    def landscape(self, tag: str) -> None:
        """BG-0514: room for messages in landscape, with and without the keyboard."""
        self.to_bottom()
        self.driver.orientation = "LANDSCAPE"
        time.sleep(4)
        self.measure(f"{tag}-ls")
        self.tap("#project-message")
        time.sleep(2)
        self.measure(f"{tag}-ls-focus")
        self.dismiss_native("Done")
        self.measure(f"{tag}-ls-done")
        self.driver.orientation = "PORTRAIT"
        time.sleep(3)

    def land(self, tag: str) -> None:
        """BG-0514: a phone in landscape with the keyboard open — what is left on the screen on the home page and in a chat."""
        self.swap(tag)
        # On iOS the coordinates of a page shifted by the keyboard start at the top of the visible area, where the app starts too.
        look = """
          const vv = visualViewport, q = (s) => [...document.querySelectorAll(s)].find((e) => e.getClientRects().length), app = q('.m1d-app').getBoundingClientRect(), top = app.top, end = app.top + vv.height;
          const px = (e) => { if (!e) return -1; const b = e.getBoundingClientRect(); let t = Math.max(b.top, top), d = Math.min(b.bottom, end);
            for (let p = e.parentElement; p; p = p.parentElement) if (getComputedStyle(p).overflowY !== 'visible' && !['HTML', 'BODY'].includes(p.tagName)) { const c = p.getBoundingClientRect(); t = Math.max(t, c.top); d = Math.min(d, c.bottom); }
            return `${Math.max(0, Math.round(d - t))} of ${Math.round(b.height)}`; };
          const last = [...document.querySelectorAll('.m1d-chat-scroll .markdown-content')].pop(), field = q('#project-message, #home-message'), menu = q('#composer-suggestions'), rows = menu ? [...menu.querySelectorAll('[role=option]')] : [];
          let list = null; if (rows.length) { menu.scrollTop = 0; list = `${rows.length} rows, first ${px(rows[0])}`; menu.scrollTop = 9999; list += `, last ${px(rows.at(-1))}`; menu.scrollTop = 0; }
          return JSON.stringify({visible: Math.round(vv.height), offset: Math.round(vv.offsetTop), scale: +vv.scale.toFixed(2), scrolled: Math.round(scrollY), app: [Math.round(app.top), Math.round(app.bottom)],
            hosted: document.documentElement.style.getPropertyValue('--m1-hosted-top') + ' ' + document.documentElement.style.getPropertyValue('--m1-hosted-height'), short: document.documentElement.hasAttribute('data-m1-short'),
            bar: px(q('.m1d-sidebar')), header: px(q('.m1d-project-header')), messages: px(q('.m1d-chat-scroll')), last: px(last), field: px(field), send: px(q('[aria-label="Отправить запрос"]')), tools: px(q('.m1d-composer-tools')),
            list, error: px(q('.m1d-project-error, .m1d-error-toast')), close: px(q('.m1d-project-error button, .m1d-error-toast button')), text: field.value, focus: document.activeElement.id});"""
        def see(step: str) -> dict:
            info = json.loads(self.driver.execute_script(look))
            self.driver.get_screenshot_as_file(str(self.out / f"{len(self.rows):02d}-{tag}-{step.replace(' ', '-').replace(',', '')}.png"))
            self.rows.append({"step": f"{tag}-{step}", **info})
            print(f"{tag} {step}: {json.dumps(info, ensure_ascii=False)}", flush=True)
            return info
        def turn(side: str) -> None:
            self.driver.orientation = side
            time.sleep(4)
        turn("PORTRAIT")
        self.driver.get(URL + "home")  # the bare address opens the last chat when it has a draft
        self.wait_for("#home-message")
        time.sleep(3)
        self.driver.execute_script(HOOKS)
        for field, opened in (("#home-message", True), ("#project-message", False)):
            if not opened and not self.fresh(tag):
                print(f"{tag}: no saved chat to open", flush=True)
                return
            page = "home" if opened else "chat"
            if not opened:
                self.to_bottom()
            turn("LANDSCAPE")
            see(f"{page} landscape")
            self.tap(field)
            see(f"{page} keyboard")
            self.native(("q", "Q"), f"{tag}-keys")
            see(f"{page} typed")
            self.driver.execute_script(POST_FILL, field, "/")
            time.sleep(1.5)
            see(f"{page} commands")
            self.driver.execute_script(POST_FILL, field, "Проверь отчёт,\nсводку\nи план")
            time.sleep(1)
            see(f"{page} three lines")
            self.driver.execute_script(POST_FILL, field, "Отчёт")
            time.sleep(1)
            self.click('[aria-label="Отправить запрос"]')  # a real tap: does the focus stay in the field? HOOKS refuse the message, nothing reaches the server
            see(f"{page} not sent")
            time.sleep(3)
            see(f"{page} not sent, 3 s later")
            if opened:  # BG-0582: the second refusal finds the page scrolled down to the button
                self.click('[aria-label="Отправить запрос"]')
                time.sleep(3)
                see(f"{page} not sent twice")
            self.tap(field)  # the tap on the button closed the keyboard: only now does the error share the screen with it
            info = see(f"{page} not sent, the field again")
            close = ".m1d-project-error button, .m1d-error-toast button"
            shown, _, height = str(info["close"]).partition(" of ")
            if height and int(shown) * 2 > int(height):
                self.click(close)
            else:  # a tap there would land in the address bar
                print(f"{tag} {page} Close is off the screen: {info['close']}", flush=True)
            see(f"{page} error closed")
            self.driver.execute_script("document.querySelector(arguments[0])?.click()", close)  # when there was nothing to tap
            self.dismiss_native("Done")
            see(f"{page} keyboard closed")
            self.tap(field)
            see(f"{page} keyboard again")
            self.driver.background_app(3)
            time.sleep(3)
            see(f"{page} after another app")
            self.dismiss_native("Done")
            see(f"{page} after another app, closed")
            self.tap(field)
            turn("PORTRAIT")
            see(f"{page} turned with the keyboard")
            self.dismiss_native("Done")
            see(f"{page} portrait")
            self.driver.execute_script(POST_FILL, field, "")
            time.sleep(1)
        turn("PORTRAIT")

    def settings(self, tag: str) -> None:
        """The settings window: can its pane be dragged sideways? WebKit counts the whole text of a select into the width."""
        self.swap(tag)
        self.driver.orientation = "PORTRAIT"
        self.driver.get(URL + "home")
        self.wait_for("#home-message")
        time.sleep(3)
        self.click('[aria-label="Открыть меню"]')
        time.sleep(1.5)
        self.driver.execute_script("[...document.querySelectorAll('aside.m1d-sidebar--mobile-open button')].find((e) => e.innerText.trim() === 'Настройки').click();")
        time.sleep(2)
        look = """const p = document.querySelector('dialog[open] .m1d-settings-pane'); if (!p) return 'no pane'; const was = [p.scrollWidth, p.clientWidth], box = p.getBoundingClientRect(); p.scrollLeft = 500; const by = p.scrollLeft; p.scrollLeft = 0;
          const left = Math.min(...[...p.querySelectorAll('button, input, select')].map((e) => e.getBoundingClientRect().left));
          return JSON.stringify({page: [innerWidth, innerHeight], pane: was, scrolledBy: by, cutOnTheLeft: Math.max(0, Math.round(box.left - left)), longest: Math.max(0, ...[...p.querySelectorAll('.m1d-setting-row > div > span')].map((e) => e.textContent.length))});"""
        for number, section in enumerate(("Тема и цвета", "Выполнение", "Лимиты", "Аккаунт", "Диагностика")):
            self.driver.execute_script("[...document.querySelectorAll('dialog[open] .m1d-settings-tab')].find((e) => e.innerText.trim() === arguments[0]).click();", section)
            time.sleep(1)
            info = self.driver.execute_script(look)
            self.driver.get_screenshot_as_file(str(self.out / f"{tag}-pane-{number}.png"))
            print(f"{tag} settings {section}: {info}", flush=True)
            self.rows.append({"step": f"{tag}-settings-{number}", "info": info})

    def turns(self, tag: str) -> None:
        """BG-0514: turn the phone with the keyboard open. Safari must go on telling the page how much of it the keyboard covers."""
        self.swap(tag)
        self.driver.orientation = "PORTRAIT"
        self.load(False)
        self.driver.execute_script(HOOKS)
        wrong, logs = {}, set()
        def turn(side: str) -> dict:
            self.driver.orientation = side
            time.sleep(4)
            return json.loads(self.driver.execute_script(TURN_SEEN))
        def cycle(name: str, mode: str, field: str) -> None:
            self.driver.execute_script(TURN_MODE, mode)
            turn("LANDSCAPE")
            self.tap(field)
            steps = [("opened", json.loads(self.driver.execute_script(TURN_SEEN)))]
            for side in ("PORTRAIT", "LANDSCAPE", "PORTRAIT"):
                steps.append((side.lower(), turn(side)))
            bad = [step for step, seen in steps if seen["focus"] == field[1:] and seen["visible"] > (600 if step == "portrait" else 300)]
            wrong.setdefault(name, []).append(len(bad))
            if bad:
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{name.replace(' ', '-')}-{len(wrong[name])}.png"))
            show = (name, bool(bad)) not in logs
            logs.add((name, bool(bad)))
            for step, seen in steps:
                log = seen.pop("log")
                self.rows.append({"step": f"{tag} {name} {step}", **seen, "log": log})
                if show:
                    print(f"  {tag} {name} {step}: {seen}", *(f"\n      {line}" for line in log), flush=True)
            print(f"{tag} {name}: {'WRONG ' + ', '.join(bad) if bad else 'ok'} | " + " ".join(f"{seen['visible']}{'s' if seen['short'] else ''}" for _, seen in steps), flush=True)
            self.dismiss_native("Done")
            self.blur()
        modes = ("full", "off", "bars", "sizes", "late") if tag.startswith("build") else ("full",)
        for _ in range(4):
            for mode in modes:
                cycle(f"home {mode}", mode, "#home-message")
        self.driver.orientation = "PORTRAIT"
        if self.fresh(tag):
            for _ in range(3):
                cycle("chat full", "full", "#project-message")
        self.driver.orientation = "PORTRAIT"
        print(f"{tag} wrong: {json.dumps(wrong)}", flush=True)

    def visible(self, selector: str) -> str | None:
        """Mark the visible element matching selector with an id for a native tap; the id, or None."""
        return self.driver.execute_script(
            "const e = [...document.querySelectorAll(arguments[0])].find((x) => x.offsetParent && x.getClientRects().length);"
            " if (!e) return null; e.id = e.id || 'qa-' + Math.random().toString(36).slice(2, 8); return e.id;", selector)

    def state(self) -> str:
        """Quick chat ids, the open project and its files, the open conversation."""
        self.driver.set_script_timeout(30)
        return self.driver.execute_async_script(STATE)

    def turn(self, tag: str, limit: float = 300) -> dict:
        """Wait for the agent: the stop button shows, then stays gone for two polls."""
        start, seen, idle = time.time(), False, 0
        while time.time() - start < limit:
            time.sleep(3)
            busy = self.driver.execute_script("return !!document.querySelector('[aria-label=\"Остановить запуск\"]')")
            seen = seen or busy
            idle = 0 if busy else idle + 1
            if idle >= 2 and (seen or time.time() - start > 30):
                break
        tail = self.driver.execute_script("const s = document.querySelector('.m1d-chat-scroll'); return s ? s.innerText.slice(-700) : null;")
        info = {"step": f"{tag}-answer", "seconds": round(time.time() - start), "busy_seen": seen, "tail": tail,
                **json.loads(self.state())}
        self.rows.append(info)
        print(f"{tag} answer after {info['seconds']} s:", json.dumps(info, ensure_ascii=False)[:900], flush=True)
        return info

    def typing(self, tag: str) -> None:
        """Text typed by WebDriver into the home field and the chat field, three times each, against what was sent."""
        text = "acc: выполни ls -l в корне проекта и перечисли файлы с размерами, затем создай файл phone-ok.txt с одной строкой."
        for field in ("#qa-plain", "#qa-plain14", "#home-message", "#project-message"):
            if not self.fresh(tag):
                return
            if field == "#home-message":
                self.load(False)
                self.driver.execute_script(HOOKS)
            if field.startswith("#qa-plain"):  # controls outside React: 16 px (no zoom) and 14 px like the app fields (zoom on focus)
                self.driver.execute_script("const t = document.createElement('textarea'); t.id = arguments[0];"
                                           " t.style.cssText = 'position:fixed;top:60px;left:10px;width:300px;height:80px;z-index:99999;font-size:' + arguments[1];"
                                           " document.body.append(t);", field[1:], "14px" if field.endswith("14") else "16px")
            for n in range(3):
                self.driver.execute_script("const e = document.querySelector(arguments[0]); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', {bubbles: true}));", field)
                self.tap(field)
                self.driver.find_element(By.CSS_SELECTOR, field).send_keys(text)
                time.sleep(2)
                value = self.driver.execute_script("return document.querySelector(arguments[0]).value", field)
                self.rows.append({"step": f"{tag}-typing", "field": field, "n": n, "same": value == text, "value": value})
                print(f"{tag} typing {field} {n}: same={value == text} {value!r}", flush=True)
                self.dismiss_native("Done")

    def typed_native(self, text: str, words: bool) -> None:
        """Type through the on-screen keyboard (XCTest typeText into the focused text view); words — one word at a time with pauses, like a person."""
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            views = self.driver.find_elements("-ios predicate string", "type IN {'XCUIElementTypeTextView', 'XCUIElementTypeTextField'}")
            def focus(view) -> bool:
                try:
                    return view.get_attribute("focused") in ("true", "1")
                except Exception:
                    return False
            focused = [v for v in views if focus(v)]
            print(f"native text views: {len(views)}, focused: {len(focused)}", flush=True)
            if not views:
                (self.out / f"textviews-{int(time.time())}.xml").write_text(self.driver.page_source)
            view = (focused or views)[-1]
            for part in ([w + " " for w in text.split(" ")[:-1]] + [text.split(" ")[-1]]) if words else [text]:
                view.send_keys(part)
                if words:
                    time.sleep(0.5)
        finally:
            self.driver.switch_to.context(web)

    def typing_native(self, tag: str) -> None:
        """Lost characters: WebDriver text against the on-screen keyboard (fast, and word by word), app fields against a plain 14 px textarea."""
        text = "acc: выполни ls -l в корне проекта и перечисли файлы с размерами, затем создай файл phone-ok.txt с одной строкой."
        for field in ("#qa-plain14", "#project-message", "#home-message"):
            if not self.fresh(tag):
                return
            if field == "#home-message":
                self.load(False)
                self.driver.execute_script(HOOKS)
            if field == "#qa-plain14":
                self.driver.execute_script("const t = document.createElement('textarea'); t.id = 'qa-plain14';"
                                           " t.style.cssText = 'position:fixed;top:60px;left:10px;width:300px;height:80px;z-index:99999;font-size:14px';"
                                           " document.body.append(t);")
            for method in ("web", "keys", "keys-words", "keys", "keys-words"):
                self.driver.execute_script("const e = document.querySelector(arguments[0]); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', {bubbles: true}));", field)
                self.tap(field)
                try:
                    if method == "web":
                        self.driver.find_element(By.CSS_SELECTOR, field).send_keys(text)
                    else:
                        self.typed_native(text, method == "keys-words")
                except Exception as error:
                    print(f"{tag} typing {field} {method} failed: {type(error).__name__} {str(error)[:200]}", flush=True)
                time.sleep(2)
                value = self.driver.execute_script("return document.querySelector(arguments[0]).value", field)
                self.rows.append({"step": f"{tag}-typing", "field": field, "method": method, "same": value == text, "value": value})
                print(f"{tag} typing {field} {method}: same={value == text} {value!r}", flush=True)
                self.dismiss_native("Done")

    def acceptance(self, tag: str) -> None:
        """README: on the phone pick a single file and send a message with the keyboard open (a real quick chat, kept for the next device)."""
        self.swap(tag)
        self.load(False)
        before = json.loads(self.state())["tmp"]
        mark = f"acc-{int(time.time()) % 100000:05d}"
        self.tap("#home-message")
        self.driver.find_element(By.CSS_SELECTOR, "#home-message").send_keys(f"{mark}: ответь одним словом РАЗ.")
        time.sleep(1)
        self.measure(f"{tag}-home-typed")
        send = self.visible('[aria-label="Отправить запрос"]')
        if not send:
            print(f"{tag}: no visible send button on home", flush=True)
            return
        self.click(f"#{send}")
        self.turn(f"{tag}-first")
        state = json.loads(self.state())
        quick = [ref for ref in state["tmp"] if ref not in before]
        print(f"{tag} quick chat {quick} source {state['ref']} mark {mark}", flush=True)
        self.rows.append({"step": f"{tag}-chat", "mark": mark, "quick": quick, **state})
        self.wait_for("#project-message", 30)
        self.driver.execute_script(WATCH)
        self.tap("#project-message")
        self.driver.find_element(By.CSS_SELECTOR, "#project-message").send_keys(
            f"{mark}: выполни ls -l в корне проекта и перечисли файлы с размерами, затем создай файл phone-ok.txt с одной строкой {mark}.")
        time.sleep(1)
        row = self.measure(f"{tag}-kb-typed")
        if row["header"] and row["header"][1] <= 0:
            print(f"{tag}: header with Файлы above the screen with the keyboard open, Done first", flush=True)
            self.dismiss_native("Done")
            self.measure(f"{tag}-kb-hidden-done")
        upload = "//button[normalize-space()='Загрузить файлы']"
        for attempt in range(3):  # a tap on a zoomed, scrolled page can land on the field instead of the header button
            if attempt == 1:
                self.native(("Файлы",), f"{tag}-files-native")
            else:
                self.click('[aria-label="Файлы"]')
            time.sleep(1)
            self.measure(f"{tag}-kb-panel{attempt}")
            if self.driver.find_elements(By.XPATH, upload):
                break
        self.driver.find_element(By.XPATH, upload).click()
        time.sleep(3)
        if not self.native(("Photo Library", "Фото"), f"{tag}-sheet"):
            return
        time.sleep(4)
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            cells = self.driver.find_elements("-ios predicate string", "type == 'XCUIElementTypeImage' AND name == 'PXGGridLayout-Info'")
            print(f"{tag} library photos: {len(cells)}", flush=True)
            if cells:
                cells[0].click()
                time.sleep(1)
            self.driver.get_screenshot_as_file(str(self.out / f"{tag}-picker.png"))
        finally:
            self.driver.switch_to.context(web)
        self.native(("Add", "Добавить"), f"{tag}-picker-add")
        time.sleep(3)
        self.driver.get_screenshot_as_file(str(self.out / f"{tag}-after-add.png"))
        for _ in range(60):
            time.sleep(1)
            if not self.driver.execute_script("return !!document.querySelector('progress[aria-label=\"Загрузка в облако\"]')"):
                break
        time.sleep(3)
        panel = self.driver.execute_script("const p = document.querySelector('.m1d-panel-stack'); return p ? p.innerText.replace(/\\s+/g, ' ').slice(0, 500) : null;")
        watch = self.driver.execute_script("return window.__qaWatch || null")
        self.rows.append({"step": f"{tag}-uploaded", "panel": panel, "watch": watch, **json.loads(self.state())})
        print(f"{tag} panel after upload: {panel!r}", flush=True)
        print(f"{tag} watch: {json.dumps(watch, ensure_ascii=False)[:1500]}", flush=True)
        self.measure(f"{tag}-kb-uploaded")
        self.dismiss_native("Cancel")
        # the close button is past the right edge while the page stays zoomed (BG-0516): close it from the page
        self.driver.execute_script("const b = document.querySelector('[aria-label=\"Закрыть: Файлы\"]'); if (b) b.click();")
        time.sleep(2)
        self.wait_for("#project-message", 20)
        self.tap("#project-message")
        row = self.measure(f"{tag}-kb-before-send")
        if not row["value"]:
            print(f"{tag}: DRAFT LOST after the file pick, typing again", flush=True)
            self.driver.find_element(By.CSS_SELECTOR, "#project-message").send_keys(f"{mark}: выполни ls -l в корне проекта и перечисли файлы с размерами, затем создай файл phone-ok.txt с одной строкой {mark}.")
            time.sleep(1)
        send = self.visible('[aria-label="Отправить запрос"]')
        if not send:
            print(f"{tag}: no visible send button with the keyboard open", flush=True)
            return
        self.click(f"#{send}")
        self.measure(f"{tag}-kb-sent")
        self.turn(f"{tag}-second")
        self.dismiss_native("Done")
        self.measure(f"{tag}-done")
        for ref in quick:  # the account holds five projects with quick chats
            self.driver.set_script_timeout(30)
            done = self.driver.execute_async_script(
                "const done = arguments[arguments.length - 1]; fetch('/api/v1/session').then((r) => r.json()).then((s) => fetch('/api/v1/cloud', {method: 'POST',"
                " headers: {'Content-Type': 'application/json', 'X-M1-CSRF': s.csrf_token}, body: JSON.stringify({op: 'delete', project_id: arguments[0]})}))"
                ".then((r) => r.text()).then((t) => done(t.slice(0, 120)), (e) => done(String(e)));", ref)
            print(f"{tag} cleanup {ref}: {done}", flush=True)

    def header(self, tag: str) -> None:
        """BG-0518: chat header buttons with the saved long title, tapped natively in portrait and landscape."""
        self.swap(tag)
        for orientation in ("PORTRAIT", "LANDSCAPE"):
            self.driver.orientation = "PORTRAIT"
            self.load(False)
            if not self.open_chat():
                print(f"{tag}: no saved chat to open", flush=True)
                return
            self.driver.orientation = orientation
            time.sleep(3)
            name = f"{tag}-{orientation.lower()}"
            buttons = self.driver.execute_script(HEADER)
            self.driver.get_screenshot_as_file(str(self.out / f"{name}-header.png"))
            print(name, json.dumps(buttons, ensure_ascii=False), flush=True)
            try:
                self.driver.find_element(By.CSS_SELECTOR, '.m1d-project-header [aria-label="Навыки"]').click()
            except Exception as error:
                print(f"{name} tap Навыки: {type(error).__name__}", flush=True)
            time.sleep(3)
            opened = self.driver.execute_script("return !!document.querySelector('.m1d-project-header .m1d-icon-button--active[aria-label=\"Навыки\"]')")
            self.driver.get_screenshot_as_file(str(self.out / f"{name}-skills.png"))
            print(f"{name} Навыки panel open: {opened}", flush=True)
            self.rows.append({"step": name, "buttons": buttons, "skills": opened})
        self.driver.orientation = "PORTRAIT"

    def save_native(self, name: str) -> None:
        """Safari's prompt after a page download: keep its tree and screenshot, tap Download; then whether the page stayed."""
        time.sleep(3)
        self.driver.get_screenshot_as_file(str(self.out / f"{name}-prompt.png"))
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            tree = self.driver.page_source
            (self.out / f"{name}-prompt.xml").write_text(tree)
            tapped = None
            for label in ("Download", "Загрузить", "Скачать"):
                found = self.driver.find_elements("accessibility id", label)
                if found:
                    found[0].click()
                    tapped = label
                    break
        finally:
            self.driver.switch_to.context(web)
        time.sleep(4)
        self.driver.get_screenshot_as_file(str(self.out / f"{name}-after.png"))
        page = json.loads(self.driver.execute_script("return JSON.stringify({url: location.href, alive: window.__qaAlive || null, anchor: window.__qaAnchor || null,"
                                                     " error: [...document.querySelectorAll('[role=alert], .m1d-message-error, .m1d-toast')].map((e) => e.innerText.slice(0, 200))})"))
        row = {"step": f"{name}-download", "tapped": tapped, **page}
        self.rows.append(row)
        print(name, json.dumps(row, ensure_ascii=False)[:600], flush=True)

    def downloaded(self, since: float) -> list:
        """Files Safari saved in the simulator since the given time; copies go next to the logs."""
        root = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / self.udid / "data"
        found, keep = [], self.out / "downloads"
        keep.mkdir(exist_ok=True)
        for path in root.rglob("*"):
            try:
                if path.is_file() and path.stat().st_mtime >= since and "Download" in str(path.parent):
                    found.append([str(path.relative_to(root)), path.stat().st_size])
                    (keep / path.name).write_bytes(path.read_bytes())
            except OSError:
                continue
        print("downloaded", json.dumps(found, ensure_ascii=False), flush=True)
        self.rows.append({"step": "downloaded", "files": found})
        return found

    def send(self, tag: str, selector: str, text: str) -> bool:
        self.tap(selector)
        self.driver.find_element(By.CSS_SELECTOR, selector).send_keys(text)
        time.sleep(1)
        send = self.visible('[aria-label="Отправить запрос"]')
        if not send:
            self.dismiss_native("Done")
            send = self.visible('[aria-label="Отправить запрос"]')
        if not send:
            print(f"{tag}: no visible send button", flush=True)
            return False
        self.click(f"#{send}")
        return True

    def downloads(self, tag: str) -> None:
        """Long answers and downloads in a quick chat: a wide table and a long code line, a project file, the project archive, the full answer."""
        since = time.time()
        self.swap(tag)
        self.load(False)
        before = json.loads(self.state())["tmp"]
        mark = f"dl-{int(time.time()) % 100000:05d}"
        quick = []
        try:
            if not self.send(tag, "#home-message", f"{mark}: создай в корне проекта файл report.csv из пяти строк с заголовком. В ответе дай markdown-таблицу"
                             " из 8 колонок и 6 строк, в ячейках длинные значения: полные пути файлов и URL без пробелов; после таблицы — блок кода с одной строкой из 200 символов."):
                return
            self.turn(f"{tag}-first", 400)
            quick = [ref for ref in json.loads(self.state())["tmp"] if ref not in before]
            print(f"{tag} quick chat {quick} mark {mark}", flush=True)
            self.wait_for("#project-message", 30)
            self.dismiss_native("Done")
            self.driver.execute_script(ANCHOR)
            for what in ("table", "pre"):
                self.driver.execute_script("const e = [...document.querySelectorAll('.m1d-assistant-message ' + arguments[0])].pop(); if (e) e.scrollIntoView({block: 'center'});", what)
                time.sleep(2)
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{what}.png"))
            wide = json.loads(self.driver.execute_script(WIDE))
            self.rows.append({"step": f"{tag}-wide", **wide})
            print(f"{tag} wide", json.dumps(wide, ensure_ascii=False)[:1500], flush=True)
            self.click('[aria-label="Файлы"]')
            time.sleep(3)
            self.driver.get_screenshot_as_file(str(self.out / f"{tag}-files.png"))
            listed = self.driver.execute_script("return [...document.querySelectorAll('[aria-label^=\"Скачать \"]')].map((b) => b.getAttribute('aria-label'))")
            print(f"{tag} download buttons {listed}", flush=True)
            file = next((x for x in listed if x.endswith("report.csv")), None) or next(iter(listed), None)
            if file:
                self.click(f'[aria-label="{file}"]')
                self.save_native(f"{tag}-file")
            for text in ("Скачать архив проекта", "Скачать архив"):
                found = self.driver.find_elements(By.XPATH, f"//button[normalize-space()='{text}']")
                if found:
                    found[0].click()
                    time.sleep(5)
                    self.save_native(f"{tag}-archive")
                    break
            self.driver.execute_script("const b = document.querySelector('[aria-label=\"Закрыть: Файлы\"]'); if (b) b.click();")
            time.sleep(2)
            if self.send(tag, "#project-message", f"{mark}: Выведи ровно 1300 строк вида «строка N: контрольная фраза КФ-N», N от 1 до 1300, без пояснений до и после."):
                self.turn(f"{tag}-long", 900)
                self.dismiss_native("Done")
                full = self.visible('[aria-label="Скачать answer.md"]')
                self.measure(f"{tag}-long", shot=True)
                if full:
                    self.driver.execute_script("document.getElementById(arguments[0]).scrollIntoView({block: 'center'})", full)
                    time.sleep(2)
                    self.click(f"#{full}")
                    self.save_native(f"{tag}-answer")
                else:
                    print(f"{tag}: no full answer button", flush=True)
            self.downloaded(since)
        finally:
            for ref in quick:  # the account holds five projects with quick chats
                self.driver.set_script_timeout(30)
                done = self.driver.execute_async_script(
                    "const done = arguments[arguments.length - 1]; fetch('/api/v1/session').then((r) => r.json()).then((s) => fetch('/api/v1/cloud', {method: 'POST',"
                    " headers: {'Content-Type': 'application/json', 'X-M1-CSRF': s.csrf_token}, body: JSON.stringify({op: 'delete', project_id: arguments[0]})}))"
                    ".then((r) => r.text()).then((t) => done(t.slice(0, 120)), (e) => done(String(e)));", ref)
                print(f"{tag} cleanup {ref}: {done}", flush=True)

    def popover(self) -> dict:
        return json.loads(self.driver.execute_script(
            "const m = document.querySelector('.m1-popover-menu:popover-open'); const b = m && m.getBoundingClientRect();"
            " return JSON.stringify({open: !!m, box: b ? [Math.round(b.left), Math.round(b.top), Math.round(b.right), Math.round(b.bottom)] : null,"
            " items: m ? [...m.querySelectorAll('button')].map((x) => x.textContent.trim()) : [], inner: [innerWidth, innerHeight], scale: +visualViewport.scale.toFixed(3),"
            " drawer: !!document.querySelector('.m1d-sidebar--mobile-open'), field: !!document.querySelector('#project-message'),"
            " focus: document.activeElement ? (document.activeElement.getAttribute('aria-label') || document.activeElement.tagName) : null})"))

    def tap_outside(self) -> list | None:
        """A native tap on a plain spot of the page (no control under it, outside the open menu), through a marker that lets taps pass."""
        point = self.driver.execute_script(
            "const busy = (e) => !e || e.closest('button, a, input, select, textarea, summary, label, [role=button], .m1-popover-menu');"
            " for (let y = innerHeight - 80; y > 60; y -= 20) for (let x = 20; x < innerWidth - 20; x += 40) {"
            "  if (!busy(document.elementFromPoint(x, y))) { const m = document.getElementById('qa-outside') || document.createElement('div'); m.id = 'qa-outside';"
            "   m.style.cssText = `position:fixed;left:${x - 3}px;top:${y - 3}px;width:6px;height:6px;pointer-events:none;z-index:2147483647`; document.body.append(m);"
            "   return [x, y, document.elementFromPoint(x, y).className.toString().slice(0, 60)]; } } return null;")
        if point:
            self.click("#qa-outside")
            self.driver.execute_script("const m = document.getElementById('qa-outside'); if (m) m.remove();")
        print("outside tap", point, flush=True)
        return point

    def menus(self, tag: str) -> None:
        """Project and chat menus in the phone drawer: native popovers opened, dismissed by an outside tap, rename and new chat."""
        self.swap(tag)
        self.driver.orientation = "PORTRAIT"
        self.load(False)
        steps = []
        def note(name: str) -> dict:
            row = {"step": f"{tag}-{name}", **self.popover()}
            self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{name}.png"))
            self.rows.append(row)
            steps.append(name)
            print(name, json.dumps(row, ensure_ascii=False), flush=True)
            return row
        def drawer_menu(label: str) -> str | None:
            if not self.driver.execute_script("return !!document.querySelector('[aria-label^=\"Меню проекта:\"]')"):
                self.driver.execute_script(OPEN_CHAT, "project")  # project menus live in the Projects drawer, not on home
                time.sleep(3)
            if not self.driver.execute_script("return !!document.querySelector('.m1d-sidebar--mobile-open')"):
                self.driver.execute_script(OPEN_CHAT, "menu")
                time.sleep(2)
            trigger = self.visible(f'[aria-label^="{label}"]')
            if trigger:
                self.click(f"#{trigger}")
            return trigger
        if not drawer_menu("Меню проекта:"):
            print(f"{tag}: no project menu", flush=True)
            return
        row = note("project-menu")
        self.tap_outside()
        note("project-menu-outside")
        if not self.popover()["open"]:
            drawer_menu("Меню проекта:")
        found = self.driver.find_elements(By.XPATH, "//div[contains(@class,'m1-popover-menu')]//button[normalize-space()='Изменить название']")
        if found:
            found[0].click()
            time.sleep(3)
            note("project-rename")
            self.dismiss_native("Done")
            self.driver.execute_script("const e = document.activeElement; if (e && e.tagName === 'INPUT') e.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));")
            time.sleep(2)
            note("project-rename-escape")
        self.load(False)
        drawer_menu("Меню проекта:")
        found = self.driver.find_elements(By.XPATH, "//div[contains(@class,'m1-popover-menu')]//button[normalize-space()='Новый чат в проекте']")
        if found:
            found[0].click()
            time.sleep(4)
            note("project-new-chat")
        self.load(False)
        for label in ("Меню чата:", "Меню сессии:"):
            if drawer_menu(label):
                note(f"chat-menu-{label[5:9]}")
                self.tap_outside()
                note(f"chat-menu-{label[5:9]}-outside")
                break
        self.driver.execute_script(OPEN_CHAT, "close")

    def context_items(self, tag: str) -> None:
        """BG-0520: the last item of the project and session menus is on screen and a native tap on it opens the delete dialog (cancelled)."""
        self.swap(tag)
        for turn in ("PORTRAIT", "LANDSCAPE"):
            self.driver.orientation = turn
            for label, last in (("Меню проекта:", "Удалить проект"), ("Меню сессии:", "Удалить сессию")):
                self.load(False)
                self.driver.execute_script(OPEN_CHAT, "project")
                time.sleep(3)
                if not self.driver.execute_script("return !!document.querySelector('.m1d-sidebar--mobile-open')"):
                    self.driver.execute_script(OPEN_CHAT, "menu")
                    time.sleep(2)
                fold = self.visible('[aria-label^="Развернуть проект:"]')
                if not self.visible(f'[aria-label^="{label}"]') and fold:
                    self.click(f"#{fold}")
                trigger = self.visible(f'[aria-label^="{label}"]')
                name = f"{tag}-{turn[:4].lower()}-{'project' if 'проекта' in label else 'session'}"
                row = {"step": name, "trigger": trigger}
                if trigger:
                    self.click(f"#{trigger}")
                    row |= self.popover()
                    row["last"] = self.driver.execute_script(
                        "const e = [...document.querySelectorAll('.m1-popover-menu:popover-open button')].find((x) => x.textContent.trim() === arguments[0]); if (!e) return null;"
                        " e.id = 'qa-last'; const g = document.createRange(); g.selectNodeContents(e); const r = g.getBoundingClientRect();"
                        " return [Math.round(r.top), Math.round(r.bottom), r.bottom <= innerHeight];", last)
                    self.driver.get_screenshot_as_file(str(self.out / f"{name}.png"))
                    if row["last"] and row["last"][2]:
                        self.click("#qa-last")
                        row["dialog"] = self.driver.execute_script("const d = document.querySelector('dialog[open]'); return d && d.getAttribute('aria-label');")
                        self.driver.get_screenshot_as_file(str(self.out / f"{name}-dialog.png"))
                        self.driver.execute_script("const b = [...document.querySelectorAll('dialog[open] button')].find((x) => x.textContent.trim() === 'Отмена'); if (b) b.click();")
                self.rows.append(row)
                print(name, json.dumps(row, ensure_ascii=False), flush=True)
        self.driver.orientation = "PORTRAIT"

    def reloads(self, tag: str) -> None:
        """Playwright WebKit crashes on the second reload of the Projects view; the same steps in Safari."""
        self.swap(tag)
        self.load(False)
        for turn in range(1, 6):
            self.driver.execute_script("window.__qaPage = 1")
            self.driver.execute_script(OPEN_CHAT, "project")
            time.sleep(2)
            self.driver.refresh()
            time.sleep(5)
            row = {"step": f"{tag}-{turn}", **json.loads(self.driver.execute_script(
                "return JSON.stringify({fresh: !window.__qaPage, path: location.pathname, root: document.getElementById('root')?.childElementCount ?? null, text: document.body.innerText.slice(0, 80)})"))}
            self.rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{turn}.png"))

    def watch_back(self, name: str, seconds: float = 8) -> dict:
        """Position of the page after Back until it settles: every change, then a screenshot."""
        start, seen = time.time(), []
        while time.time() - start < seconds:
            try:
                now = json.loads(self.driver.execute_script(BACK))
            except Exception as error:
                now = {"error": type(error).__name__}
            if not seen or seen[-1][1] != now:
                seen.append([round(time.time() - start, 1), now])
            time.sleep(0.2)
        self.driver.get_screenshot_as_file(str(self.out / f"{name}.png"))
        row = {"step": name, "seen": seen}
        self.rows.append(row)
        print(name, json.dumps(seen, ensure_ascii=False), flush=True)
        return seen[-1][1]

    def drag(self, top: int) -> None:
        """A real finger pulls the page down by 150 points, starting at this height of the screen."""
        self.driver.execute_script("mobile: dragFromToForDuration", {"duration": 0.5, "fromX": 100, "fromY": top, "toX": 100, "toY": top + 150})
        time.sleep(2)

    def backs(self, tag: str) -> None:
        """Back from another site into a saved chat and the home page, by Safari's button and by history: the header must stay on screen."""
        self.swap(tag)
        for n, (page, way) in enumerate((("chat", "button"), ("chat", "history"), ("home", "button"), ("chat", "button"), ("chat", "history"))):
            name = f"{tag}-{n}-{page}-{way}"
            try:
                self.load(False)
                if page == "chat" and not self.open_chat():
                    print(f"{name}: no saved chat to open", flush=True)
                    continue
                self.driver.execute_script("window.__qaPage = 1")
                print(name, "before", self.driver.execute_script(BACK), flush=True)
                self.driver.get("https://example.org/")
                time.sleep(2)
                if way == "history" or not self.native(("BackButton", "Back"), f"{name}-tree"):
                    self.driver.back()
                last = self.watch_back(name)
                if last.get("y"):  # does a finger bring the header back: on the messages, on the chat header
                    for step in (400, 85):
                        self.drag(step)
                        print(name, "after drag from", step, self.driver.execute_script(BACK), flush=True)
                        self.driver.get_screenshot_as_file(str(self.out / f"{name}-drag{step}.png"))
            except Exception as error:
                print(f"{name} failed: {type(error).__name__} {str(error)[:200]}", flush=True)

    def layer_state(self, name: str, shot: bool = False) -> dict:
        try:
            row = json.loads(self.driver.execute_script(LAYER))
        except Exception as error:
            row = {"error": type(error).__name__}
        print(name, json.dumps(row, ensure_ascii=False), flush=True)
        self.rows.append({"step": name, **row})
        if shot:
            self.driver.get_screenshot_as_file(str(self.out / f"{name}.png"))
        return row

    def go_back(self, way: str, name: str) -> None:
        """Safari's own Back: its button or a finger from the left edge; history.back() only when the button is not found."""
        if way == "swipe":
            self.driver.execute_script("mobile: dragFromToForDuration", {"duration": 0.1, "fromX": 1, "fromY": 420, "toX": 330, "toY": 420})
        elif not self.native(("BackButton", "Back"), f"{name}-tree"):
            print(name, "no Back button, history.back()", flush=True)
            self.driver.back()
        time.sleep(2.5)

    def open_chat_by_taps(self) -> bool:
        """The way of open_chat() with real taps: Safari's Back skips history entries added without one."""
        def shown(selector: str) -> bool:
            for element in self.driver.find_elements(By.CSS_SELECTOR, selector):
                if element.is_displayed():
                    element.click()
                    time.sleep(3)
                    return True
            return False
        menu, row = '[aria-label="Открыть меню"]', "button.m1d-project-row"
        steps = [shown(menu), shown(".m1d-sidebar button.m1d-project-label"), shown(menu)]
        steps.append(shown(row) or (shown('[aria-label^="Развернуть проект"]') and shown(row)))
        time.sleep(3)
        shown('.m1d-sidebar--mobile-open [aria-label="Закрыть меню"]')
        ready = self.driver.execute_script("return !!document.querySelector('#project-message')")
        print("opened by taps", steps, ready, flush=True)
        return ready

    def lost_chat(self, name: str) -> bool:
        """The chat of the tab is gone after a reload and Home is shown: after Back the address must stand still (the page once went back and forth without end)."""
        self.driver.execute_script("""const k = 'deh:view-conversation', v = JSON.parse(sessionStorage.getItem(k));
            sessionStorage.setItem(k, JSON.stringify({ ...v, conversationId: 'gone', historyEntryId: 'gone' }));""")
        self.driver.refresh()
        time.sleep(8)
        before = self.layer_state(f"{name}-0-reloaded", shot=True)
        self.go_back("button", f"{name}-1")
        self.driver.set_script_timeout(10)
        seen = self.driver.execute_async_script("""const done = arguments[arguments.length - 1], seen = []; let last;
            const timer = setInterval(() => { const now = `${location.pathname}+${history.state?.layer ?? 0}`; if (now !== last) { seen.push(now); last = now; } }, 5);
            setTimeout(() => { clearInterval(timer); done(seen); }, 2000);""")
        good = before.get("path") == "/home" and len(seen) == 1
        print(f"{'ok' if good else 'WRONG'}: {name} reloaded at {before.get('path')}, after Back {len(seen)} addresses in 2 s: {seen[:4]}", flush=True)
        return good

    def layers(self, tag: str) -> None:
        """BG-0564: Back over an open panel, the menu, a dialog; then the page under it, then a reload (Playwright WebKit crashes there).

        `tap` — the chat is opened as a person does it, `script` — by script, so its entries carry Safari's "added without a tap" mark."""
        self.swap(tag)
        files, menu, close = '[aria-label="Файлы"]', ".m1d-mobile-menu", '[aria-label="Закрыть: Файлы"]'
        taps = {"files": [files], "menu": [menu], "help": ['[aria-label="Помощь по вводу сообщения"]'], "closed": [files, close],
                "reuse": [files, close, menu], "nested": [files, menu], "account": ['[aria-label^="Меню аккаунта"]'], "gone": []}
        chat, home, panel = "chat", "/home", "chat panel"
        wanted = {"closed": [home], "nested": [panel, chat, home]}
        cases = [("tap", what, way) for what, way in (("files", "button"), ("files", "swipe"), ("menu", "button"), ("menu", "swipe"), ("help", "button"),
                                                     ("closed", "button"), ("closed", "swipe"), ("reuse", "button"), ("nested", "swipe"), ("account", "button"), ("account", "swipe"), ("gone", "button"))]
        cases += [("script", what, "button") for what in ("files", "menu", "help", "closed", "reuse")]
        bad = 0
        for mode, what, way in cases:
            name = f"{tag}-{mode}-{what}-{way}"
            try:
                self.load(False)
                if not (self.open_chat_by_taps() if mode == "tap" else self.open_chat()):
                    print(f"{name}: no saved chat to open", flush=True)
                    bad += 1
                    continue
                time.sleep(3)
                for selector in taps[what]:
                    self.click(selector)
                    time.sleep(2)
                if what == "gone":
                    bad += not self.lost_chat(name)
                    continue
                self.layer_state(f"{name}-0-open", shot=True)
                for step, want in enumerate(wanted.get(what, [chat, home]), 1):
                    self.go_back(way, f"{name}-{step}")
                    row = self.layer_state(f"{name}-{step}-back", shot=True)
                    got = " ".join(["chat" if row.get("path") == "/project" and row.get("chat") else str(row.get("path"))]
                                   + [part for part in ("panel", "menu", "account", "dialog") if row.get(part)])
                    # Below a chat opened by script Safari skips the pages too, with any client.
                    verdict = "ok" if got == want else "not judged" if mode == "script" and want == home and what != "closed" else "WRONG"
                    bad += verdict == "WRONG"
                    print(f"{verdict}: {name} Back {step}: {got}, wanted {want}", flush=True)
                self.driver.refresh()
                time.sleep(5)
                self.layer_state(f"{name}-9-reloaded")
            except Exception as error:
                bad += 1
                print(f"{name} failed: {type(error).__name__} {str(error)[:200]}", flush=True)
        print(f"{tag}: wrong {bad} of {len(cases)} cases", flush=True)

    def swipes(self, tag: str) -> None:
        """BG-0564: the account menu is open. What Safari tells the page during the edge swipe, a tap and a scroll, at the edge and away from it, and what is left open."""
        self.swap(tag)
        record = """window.__ev = []; for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'touchstart', 'touchend', 'touchcancel', 'click', 'scroll', 'popstate'])
          window.addEventListener(t, (e) => { const p = (e.changedTouches && e.changedTouches[0]) || e, last = window.__ev[window.__ev.length - 1], open = document.querySelector('.m1d-user-dropdown') ? 'open' : 'closed';
            const row = {t, at: Math.round(performance.now()), x: Math.round(p.clientX ?? -1), y: Math.round(p.clientY ?? -1), open, n: 1};
            if (last && last.t === t && t !== 'popstate') { last.n += 1; last.to = [row.x, row.y]; } else window.__ev.push(row); }, true);"""
        drag = lambda x, y, to_x, to_y: self.driver.execute_script("mobile: dragFromToForDuration", {"duration": 0.1, "fromX": x, "fromY": y, "toX": to_x, "toY": to_y})
        acts = {"swipe": lambda: drag(1, 420, 330, 420), "tap at the edge": lambda: self.driver.execute_script("mobile: tap", {"x": 12, "y": 420}), "tap": lambda: self.driver.execute_script("mobile: tap", {"x": 200, "y": 420}),
                "scroll at the edge": lambda: drag(20, 300, 20, 480), "scroll": lambda: drag(200, 300, 200, 480)}
        for name, act in acts.items():
            try:
                self.load(False)
                if not self.open_chat_by_taps():
                    print(f"{tag} {name}: no saved chat to open", flush=True)
                    continue
                time.sleep(2)
                self.click('[aria-label^="Меню аккаунта"]')
                time.sleep(1)
                self.driver.execute_script(record)
                before = json.loads(self.driver.execute_script(LAYER))
                act()
                time.sleep(2.5)
                after = json.loads(self.driver.execute_script(LAYER))
                events = self.driver.execute_script("return (window.__ev || []).map((e) => `${e.at} ${e.t} ${e.x},${e.y}${e.to ? ` … ${e.to} (${e.n})` : ''} ${e.open}`).join('; ')")
                print(f"{tag} {name}: layer {before['layer']}, account {before['account']} -> {after['path']} chat {bool(after['chat'])}, layer {after['layer']}, account {after['account']} | {events}", flush=True)
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{name.replace(' ', '-')}.png"))
            except Exception as error:
                print(f"{tag} {name} failed: {type(error).__name__} {str(error)[:200]}", flush=True)

    def can_go(self, label: str) -> bool | None:
        """Whether Safari's own Back or Forward button is active; None when it is not on the screen."""
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            found = self.driver.find_elements("accessibility id", label)
            return found[0].get_attribute("enabled") == "true" if found else None
        finally:
            self.driver.switch_to.context(web)

    def page_in_front(self, address: str) -> str | None:
        """Switch to the tab on the screen that was opened with this address: taps go to the screen, not to the chosen context."""
        for _ in range(20):
            time.sleep(1.5)
            for name in reversed(self.driver.contexts):
                if name == "NATIVE_APP" or name in self.blank:
                    continue
                try:
                    self.driver.switch_to.context(name)
                    opened, state = self.driver.execute_script("return [performance.getEntriesByType('navigation')[0].name, document.visibilityState]")
                except Exception as error:  # noqa: BLE001 — a page that is still loading
                    print(f"  {name}: {type(error).__name__} {str(error)[:120]}", flush=True)
                    continue
                if opened == address and state == "visible":
                    return name
        return None

    def first_page(self, tag: str) -> None:
        """BG-0564: the site opened from another app is the first page of its tab: what was closed there takes no Back, Forward still works."""
        self.swap(tag)
        menu, label, files, close = '[aria-label="Открыть меню"]', ".m1d-sidebar--mobile-open button.m1d-project-label", '[aria-label="Файлы"]', '[aria-label="Закрыть: Файлы"]'
        settings = "//aside[contains(@class,'m1d-sidebar--mobile-open')]//button[contains(normalize-space(),'Настройки')]"
        services = settings.replace("Настройки", "Сервисы")
        main = "//aside[contains(@class,'m1d-sidebar--mobile-open')]//button[@aria-label='На главную' or contains(normalize-space(),'На главную')]"
        shut = '[aria-label="Закрыть настройки"]'
        home, chat = "/home", "/project"
        flows = {
            "settings, X": [(menu, "/home menu"), (settings, "/home/settings dialog"), (shut, home), ("look", home)],
            "chat, home, settings, X": [(menu, "/home menu"), (label, chat), (menu, "/project menu"), (main, home), (menu, "/home menu"), (settings, "/home/settings dialog"), (shut, home),
                                        ("Back", chat), ("Back", home), ("look", home)],
            "services, settings, X": [(menu, "/home menu"), (services, "/project/services"), (menu, "/project/services menu"), (settings, "/home/settings dialog"), (shut, home),
                                      ("Back", "/project/services"), ("Back", home), ("look", home)],
            "files, reload": [(menu, "/home menu"), (label, chat), (files, "/project panel"), ("reload", chat), ("Back", home), ("look", home)],
            "menu, reload": [(menu, "/home menu"), ("reload", home), ("look", home)],
            "nothing opened": [("look", home)],
            "menu, X": [(menu, "/home menu"), (".m1d-sidebar--mobile-open .m1d-mobile-menu", home), ("look", home)],
            "menu, Back": [(menu, "/home menu"), ("Back", home), ("look", home)],
            "chat, files, X": [(menu, "/home menu"), (label, chat), (files, "/project panel"), (close, chat), ("Back", home), ("look", home), ("Forward", chat), ("Back", home), ("look", home)],
            "settings": [(menu, "/home menu"), (settings, "/home/settings dialog"), ("Back", home), ("look", home), ("Forward", "/home/settings dialog"), ("Back", home), ("look", home)],
        }
        bad = 0
        for number, (flow, steps) in enumerate(flows.items()):
            name = f"{tag}-{number}"
            try:
                # Safari shows the tab that already has this address instead of opening one: every flow has its own.
                address = f"{URL}home?qa={tag}-{number}"
                subprocess.run(["xcrun", "simctl", "openurl", "booted", address], check=True, timeout=60)
                page = self.page_in_front(address)
                self.driver.get_screenshot_as_file(str(self.out / f"{name}-opened.png"))
                print(f"{name}: tab {page}, all {self.driver.contexts}", flush=True)
                if page is None:
                    raise RuntimeError("no new tab")
                self.wait_for("#home-message")
                time.sleep(3)
                start = self.driver.execute_script("return history.length")
                print(f"{'ok' if start == 1 else 'WRONG'}: {name} {flow}: history.length {start}, wanted 1", flush=True)
                bad += start != 1
                for step, (action, want) in enumerate(steps, 1):
                    if action in ("Back", "Forward"):
                        self.native((f"{action}Button", action), f"{name}-{step}")
                    elif action == "reload":
                        self.driver.refresh()
                        time.sleep(5)
                    elif action.startswith("//"):
                        self.driver.find_element(By.XPATH, action).click()
                    elif action != "look":
                        self.click(action)
                    time.sleep(2.5)
                    row = self.layer_state(f"{name}-{step}", shot=True)
                    got = " ".join([str(row.get("path"))] + [part for part in ("panel", "menu", "dialog") if row.get(part)])
                    if action == "look":  # at rest on the first page there is nothing to go back to, as without the fix
                        got += f", layer {row.get('layer')}, Back {self.can_go('BackButton')}"
                        want += ", layer 0, Back False"
                    bad += got != want
                    print(f"{'ok' if got == want else 'WRONG'}: {name} {flow} {step} {action[-30:]}: {got}, wanted {want}", flush=True)
                    if action == menu:
                        print("  button:", self.driver.execute_script("return [...document.querySelectorAll('.m1d-mobile-menu')].map((e) => e.outerHTML).join(' ')")[:300], flush=True)
            except Exception as error:
                bad += 1
                print(f"{name} {flow} failed: {type(error).__name__} {str(error)[:200]}", flush=True)
            finally:  # the proxy speaks HTTP/1.1: six tabs with an open event stream take every connection Safari allows to one host
                try:
                    self.driver.get("about:blank")
                    self.blank += (self.driver.current_context,)
                except Exception as error:  # noqa: BLE001
                    print(f"{name}: about:blank {type(error).__name__}", flush=True)
        print(f"{tag}: wrong {bad}, {len(flows)} flows", flush=True)

    def look(self, marker: str) -> dict:
        return json.loads(self.driver.execute_script(LOOK, marker))

    def network(self, up: bool) -> None:
        """Cut or restore the site for the whole runner: packets of open connections are reset, as when a phone loses its network."""
        rules = "" if up else f"block return quick to {self.site}\nblock return quick from {self.site}\n"
        done = subprocess.run(["sudo", "pfctl", "-d"] if up else ["sudo", "pfctl", "-ef", "-"], input=rules, text=True, capture_output=True)
        code = subprocess.run(["curl", "-so", "/dev/null", "-m", "5", "-w", "%{http_code}", URL], capture_output=True, text=True).stdout
        print(f"network {'up' if up else 'cut'}: pfctl {done.returncode}, site answers {code}", flush=True)

    def away(self, tag: str) -> None:
        """The phone leaves Safari in the middle of a turn (home screen, lock, lost network, another page and Back); the answer must show without a reload."""
        self.site = subprocess.check_output(["dig", "+short", "chat.deh.deeppavlov.ai"], text=True).split()[-1]
        self.swap(tag)
        self.load(False)
        before = json.loads(self.state())["tmp"]
        mark = f"away-{int(time.time()) % 100000:05d}"
        quick = []
        try:
            print(f"{tag} first message sent {self.post('#home-message', f'{mark}: ответь одним словом РАЗ.')}", flush=True)
            try:
                self.wait_for("#project-message", 60)
            finally:
                quick = [ref for ref in json.loads(self.state())["tmp"] if ref not in before]
                print(f"{tag} quick chat {quick}", flush=True)
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-first.png"))
            self.turn(f"{tag}-first")
            for n, (leg, seconds) in enumerate((("home", 90), ("lock", 90), ("cut", 90), ("cutlate", 90), ("back", 75))):
                try:
                    self.leg(f"{tag}-{leg}", leg, seconds, n)
                except Exception as error:
                    print(f"{tag}-{leg} failed: {type(error).__name__} {str(error)[:200]}", flush=True)
                    self.network(True)
                    self.driver.execute_script("mobile: activateApp", {"bundleId": "com.apple.mobilesafari"})
        finally:
            self.network(True)
            for ref in quick:  # the account holds five projects with quick chats
                self.driver.set_script_timeout(30)
                done = self.driver.execute_async_script(
                    "const done = arguments[arguments.length - 1]; fetch('/api/v1/session').then((r) => r.json()).then((s) => fetch('/api/v1/cloud', {method: 'POST',"
                    " headers: {'Content-Type': 'application/json', 'X-M1-CSRF': s.csrf_token}, body: JSON.stringify({op: 'delete', project_id: arguments[0]})}))"
                    ".then((r) => r.text()).then((t) => done(t.slice(0, 120)), (e) => done(String(e)));", ref)
                print(f"{tag} cleanup {ref}: {done}", flush=True)

    def post(self, selector: str, text: str) -> bool:
        """Fill the field and press send from the page: WebDriver typing loses characters in the React field, and a native tap misses the button on a zoomed page (BG-0516)."""
        self.driver.execute_script(POST_FILL, selector, text)
        time.sleep(1)
        return self.driver.execute_script(POST_SEND)

    def leg(self, name: str, leg: str, seconds: int, n: int) -> None:
        marker = f"42ГОТОВО{n}"
        self.driver.execute_script(LIFE)
        sent = self.post("#project-message", f"Выполни команду: sleep 45; echo $((40+2))ГОТОВО{n} — и напиши её вывод.")
        end = time.time() + 60
        while time.time() < end and not self.look(marker)["busy"]:
            time.sleep(1)
        if not self.look(marker)["busy"]:
            print(f"{name}: turn did not start, send pressed {sent}", flush=True)
            self.driver.get_screenshot_as_file(str(self.out / f"{name}-nostart.png"))
            return
        time.sleep(8)
        start = self.look(marker)
        self.driver.get_screenshot_as_file(str(self.out / f"{name}-before.png"))
        if leg == "lock":
            self.driver.execute_script("mobile: lock")
        elif leg == "back":
            self.driver.get("https://example.org/")
        else:
            self.driver.execute_script("mobile: pressButton", {"name": "home"})
        time.sleep(5)
        if leg.startswith("cut"):
            self.network(False)
        time.sleep(seconds)
        if leg == "cut":
            self.network(True)
        if leg == "lock":
            self.driver.execute_script("mobile: unlock")
        if leg == "back":
            self.driver.back()
        else:
            self.driver.execute_script("mobile: activateApp", {"bundleId": "com.apple.mobilesafari"})
        back, looks, restored = time.time(), [], leg != "cutlate"
        while time.time() - back < 150:
            try:
                seen = self.look(marker)
            except Exception as error:
                seen = {"error": f"{type(error).__name__} {str(error)[:120]}"}
            at = round(time.time() - back, 1)
            if not looks or {k: v for k, v in looks[-1][1].items() if k != "now"} != {k: v for k, v in seen.items() if k != "now"}:
                looks.append([at, seen])
                self.driver.get_screenshot_as_file(str(self.out / f"{name}-{len(looks)}.png"))
            if not restored and at > 20:
                self.network(True)
                restored = True
            if seen.get("done") and not seen.get("busy") and restored:
                break
            time.sleep(1)
        life = json.loads(self.driver.execute_script("return JSON.stringify(window.__qaLife || null)"))
        row = {"step": name, "start": start, "seconds": round(time.time() - back, 1), "looks": looks, "life": life}
        if not looks[-1][1].get("done"):
            self.driver.refresh()
            time.sleep(15)
            row["reloaded"] = self.look(marker)
            self.driver.get_screenshot_as_file(str(self.out / f"{name}-reloaded.png"))
        self.rows.append(row)
        print(name, json.dumps({**row, "life": (life or [])[-40:]}, ensure_ascii=False)[:3500], flush=True)

    def inject(self, tag: str) -> None:
        css, js = VARIANTS[tag]
        self.driver.execute_script("if (!document.getElementById('qa-css')) { const s = document.createElement('style'); s.id = 'qa-css'; s.textContent = arguments[0]; document.head.append(s); }", css)
        if js:
            self.driver.execute_script("if (!window.__qa) { window.__qa = 1; " + js + " }")
        time.sleep(1)

    def cloud(self, **request) -> dict:
        self.driver.set_script_timeout(40)
        return json.loads(self.driver.execute_async_script(CLOUD, json.dumps(request)))

    def close_step(self, step: str, name: str = "", timeout: float = 25) -> str | bool:
        """Repeat one page step until its control is there."""
        end = time.time() + timeout
        while time.time() < end:
            if done := self.driver.execute_script(CLOSE_STEP, step, name):
                time.sleep(1.5)
                return done
            time.sleep(1)
        raise RuntimeError(f"step {step}: no control")

    def sheet(self, name: str, seconds: float = 8) -> dict | None:
        """The browser's window over the page, if one shows within this time; it is answered with the button that keeps the page.

        For Appium it is plain buttons inside the web view, so it is told by their English labels: the site has Russian ones.
        """
        web = self.driver.current_context
        self.driver.switch_to.context("NATIVE_APP")
        try:
            end = time.time() + seconds
            while time.time() < end:
                found = self.driver.find_elements("-ios predicate string", "type == 'XCUIElementTypeButton' AND (label IN {'Cancel', 'OK'} OR label BEGINSWITH 'Stay' OR label BEGINSWITH 'Leave')")
                if found:
                    buttons = {b.get_attribute("label"): b for b in found}
                    self.driver.get_screenshot_as_file(str(self.out / f"{name}-asks.png"))
                    (self.out / f"{name}-tree.xml").write_text(self.driver.page_source)
                    keep = next((b for label, b in buttons.items() if label.startswith(("Stay", "Cancel"))), found[0])
                    keep.click()
                    time.sleep(2)
                    return {"buttons": list(buttons)}
                time.sleep(0.5)
            self.driver.get_screenshot_as_file(str(self.out / f"{name}-noask.png"))
            (self.out / f"{name}-tree.xml").write_text(self.driver.page_source)
        finally:
            self.driver.switch_to.context(web)
        return {"unknown window": True} if self.unstick() else None

    def unstick(self) -> bool:
        """Close a window of the browser that is still open: it blocks every later step."""
        try:
            self.driver.execute_script("return 1")
            return False
        except UnexpectedAlertPresentException:
            self.driver.switch_to.alert.dismiss()
            time.sleep(2)
            return True

    def close_try(self, name: str, way: str, own: bool = False) -> dict:
        """Reload the page by Safari's own button or from a script and look whether Safari asks first."""
        self.driver.execute_script(CLOSE_LISTEN, own)
        before = json.loads(self.driver.execute_script(CLOSE_LOOK))
        pressed = True
        if way == "button":
            pressed = self.native(("ReloadButton",), f"{name}-toolbar")
        else:
            self.driver.execute_script("setTimeout(() => location.reload(), 0)")
        asked = self.sheet(name)
        time.sleep(3)
        after = json.loads(self.driver.execute_script(CLOSE_LOOK))
        row = {"step": name, "way": way, "pressed": pressed, "asked": asked, "before": before, "after": after}
        self.rows.append(row)
        print(name, json.dumps(row, ensure_ascii=False), flush=True)
        return row

    def closes(self, tag: str) -> None:
        """BG-0537: reload during an upload. Controls first: the native window of confirm() is seen; a bare beforeunload handler of our own, no upload."""
        self.swap(tag)
        project = f"cs-{int(time.time()) % 1000000:06d}"
        own = lambda: [p for p in self.cloud(op="list")["projects"] if p["name"] == project and not p.get("deleting")]
        files = lambda: [e.get("name") or e.get("path") for p in own() for e in (lambda r: r.get("entries") or r.get("files") or [])(self.cloud(op="files", project_id=p["project_id"], path="", query=""))]

        def dialog(way: str) -> None:
            self.load(False)
            self.driver.execute_script(CLOSE_HOOK)
            self.close_step("dialog")
            self.close_step("fill", project)
            self.driver.find_element(By.CSS_SELECTOR, self.close_step("submit")).click()
            self.running("dialog[open]")
            self.finish(self.close_try(f"{tag}-dialog-{way}", way), files)

        def panel(way: str) -> None:
            self.load(False)
            self.driver.execute_script(CLOSE_HOOK)
            self.driver.execute_script(OPEN_CHAT, "project")
            for step in ("menu", "chat", "files"):
                self.close_step(step, project)
            self.driver.find_element(By.CSS_SELECTOR, self.close_step("send")).click()
            self.running(".m1d-cloud-upload")
            self.finish(self.close_try(f"{tag}-panel-{way}", way), files)

        def control() -> None:
            self.load(False)
            self.driver.execute_script("setTimeout(() => confirm('qa control'), 0)")
            print(f"{tag} control confirm:", json.dumps(self.sheet(f"{tag}-confirm"), ensure_ascii=False), flush=True)
            for way in ("button", "script"):
                self.load(False)
                self.tap("#home-message")
                self.dismiss_native("Done")
                self.close_try(f"{tag}-own-{way}", way, own=True)

        try:
            for step, args in ((control, ()), (dialog, ("button",)), (panel, ("button",))):
                try:
                    step(*args)
                except Exception as error:
                    print(f"{tag} {step.__name__} {args} failed: {type(error).__name__} {str(error)[:200]}", flush=True)
                    self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{step.__name__}-failed.png"))
                    print("a window was left open:", self.unstick(), flush=True)
        finally:
            for item in own():
                print(f"{tag} cleanup", json.dumps(self.cloud(op="delete", project_id=item["project_id"]))[:120], flush=True)

    def running(self, selector: str) -> None:
        """One file is up, the second is held."""
        end = time.time() + 60
        while time.time() < end:
            if self.driver.execute_script("const e = document.querySelector(arguments[0]); return !!e && /1 из 3/.test(e.innerText) && window.__qaClose.puts > 1", selector):
                return
            time.sleep(1)
        raise RuntimeError("the upload did not reach the second file")

    def finish(self, row: dict, files) -> None:
        """Files on the server; when the page stayed, the held upload is let go and must end."""
        row["files"] = files()
        if row["after"]["kept"]:
            self.driver.execute_script("window.__qaClose.free()")
            time.sleep(12)
            row["let_go"], row["files_after"] = json.loads(self.driver.execute_script(CLOSE_LOOK)), files()
        print(row["step"], "files", row["files"], "| after the page stayed", row.get("files_after"), flush=True)
        self.driver.get_screenshot_as_file(str(self.out / f"{row['step']}-end.png"))
        if not row["after"]["kept"]:
            row["notice"] = self.notice(row["step"])
            print(row["step"], "notice", json.dumps(row["notice"], ensure_ascii=False), flush=True)

    def notice(self, name: str) -> dict:
        """The notice after the reload: its text and place, then «Закрыть» by touch, then one more reload."""
        find = "return [...document.querySelectorAll('[role=alert]')].find((e) => /прервалась/.test(e.innerText))"
        shown = lambda: self.driver.execute_script(find + "?.innerText.replace(/\\s+/g, ' ') ?? null")
        end = time.time() + 15
        while time.time() < end and not shown():
            time.sleep(1)
        out = {"text": shown()}
        self.driver.get_screenshot_as_file(str(self.out / f"{name}-notice.png"))
        if out["text"]:
            self.driver.execute_script(find + "?.querySelector('button')").click()
            time.sleep(1)
            out["closed"] = shown() is None
            self.driver.refresh()
            time.sleep(8)
            out["after_reload"] = shown()
            self.driver.get_screenshot_as_file(str(self.out / f"{name}-notice-closed.png"))
        return out

    def native_items(self) -> list[tuple[str, str, str]]:
        """Type, name and label of every named native element, from one tree dump."""
        found = re.findall(r"<XCUIElementType(\w+)([^>]*)>", self.driver.page_source)
        return [(kind, *(html.unescape((re.search(rf' {key}="([^"]*)"', rest) or [0, ""])[1]) for key in ("name", "label"))) for kind, rest in found]

    def page_zoom(self, percent: int, name: str) -> int | None:
        """Safari's own text size from the page menu (aA); the percentage the menu shows in the end, None when it has no such control."""
        web, shows = self.driver.current_context, None
        self.driver.switch_to.context("NATIVE_APP")
        try:
            self.driver.find_element("accessibility id", "PageFormatMenuButton").click()
            time.sleep(2)
            for turn in range(14):
                items = self.native_items()
                if turn < 3:
                    (self.out / f"{name}-menu{turn}.xml").write_text(self.driver.page_source)
                    self.driver.get_screenshot_as_file(str(self.out / f"{name}-menu{turn}.png"))
                size = self.driver.find_elements("accessibility id", "Text size")  # its value is the percentage, its two halves are the buttons
                shows = int(size[0].get_attribute("value").rstrip("%")) if size else shows
                if shows == percent:
                    break
                want = r"zoom ?in|larger|increase|bigger" if (shows or 100) < percent else r"zoom ?out|smaller|decrease"
                buttons = [a or b for kind, a, b in items if kind == "Button" and re.search(want, f"{a} {b}", re.I)]
                more = [a or b for kind, a, b in items if kind == "Button" and re.fullmatch(r"more.*|page settings|text size|zoom", a or b, re.I)]
                if not buttons and (turn > 1 or not more):
                    print(f"{name}: no zoom control among", [i for i in items if i[0] == "Button"], flush=True)
                    break
                self.driver.find_elements("accessibility id", (buttons or more)[0])[0].click()
                time.sleep(1.2)
            for label in ("Close", "Done", "PopoverDismissRegion", "dismiss popup"):
                if found := self.driver.find_elements("accessibility id", label):
                    found[0].click()
                    break
            else:
                self.driver.execute_script("mobile: tap", {"x": 195, "y": 120})
            time.sleep(2)
        finally:
            self.driver.switch_to.context(web)
        print(f"{name}: Safari text size {shows}", flush=True)
        return shows

    def big_note(self, name: str) -> None:
        row = self.measure(name)
        row |= json.loads(self.driver.execute_script(BIG))
        print(f"  line {row['line']} dpr {row['dpr']} inner {row['inner']} docW {row['docW']} {row['path']} {row['root']}", *row["found"], sep="\n    ", flush=True)

    def big_go(self, path: str) -> None:
        self.driver.get(URL + path)
        self.wait_for("#home-message, #project-message, .m1d-app main", 40)
        time.sleep(4)
        if self.extra:
            self.inject(self.extra)

    def big_screens(self, tag: str) -> None:
        """Every main screen at the text size set now: what leaves the screen, is cut or covered; the fields with the keyboard."""
        def home() -> None:
            self.big_go("home")
            self.big_note(f"{tag}-home")
            self.driver.execute_script(HOOKS)
            self.tap("#home-message")
            self.big_note(f"{tag}-home-keys")
            self.dismiss_native("Done")
        def drawer() -> None:
            self.big_go("home")
            self.driver.execute_script(OPEN_CHAT, "menu")
            time.sleep(2)
            self.big_note(f"{tag}-drawer")
            self.driver.execute_script(OPEN_CHAT, "project")
            time.sleep(3)
            self.driver.execute_script(OPEN_CHAT, "menu")
            time.sleep(2)
            if trigger := self.visible('[aria-label^="Меню проекта:"]'):
                self.click(f"#{trigger}")
                row = {"step": f"{tag}-project-menu", **self.popover()}
                self.rows.append(row)
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-project-menu.png"))
                print(json.dumps(row, ensure_ascii=False), flush=True)
        def dialog() -> None:
            self.big_go("home")
            if not any(self.driver.execute_script(CLICK_TEXT, text) for text in ("Создать проект", "Новый проект", "Загрузить проект")):
                raise RuntimeError("no button of the new project dialog")
            time.sleep(2)
            self.big_note(f"{tag}-dialog")
            self.tap("input[data-initial-focus]")
            self.big_note(f"{tag}-dialog-keys")
            self.dismiss_native("Done")
        def chat() -> None:
            if not self.fresh(tag):
                raise RuntimeError("no saved chat to open")
            self.big_note(f"{tag}-chat")
            self.tap("#project-message")
            self.driver.execute_script(POST_FILL, "#project-message", "Проверка крупного шрифта: первая строка, вторая строка, третья строка и ещё немного текста")
            time.sleep(1)
            self.big_note(f"{tag}-chat-keys")
            self.dismiss_native("Done")
            self.driver.execute_script(POST_FILL, "#project-message", "")
            self.driver.execute_script("document.querySelector('.m1d-project-actions [aria-label=\"Файлы\"]').click()")
            time.sleep(4)
            self.big_note(f"{tag}-panel")
        def page(path: str):
            def step() -> None:
                self.big_go(path)
                self.big_note(f"{tag}-{path.replace('/', '-')}")
            return step
        for step in (home, drawer, dialog, chat, page("home/settings"), page("project/skills"), page("project/services"), page("project/files")):
            try:
                step()
            except Exception as error:
                print(f"{tag} {step.__name__} failed: {type(error).__name__} {str(error)[:200]}", flush=True)
                self.driver.get_screenshot_as_file(str(self.out / f"{tag}-{step.__name__}-failed.png"))
        self.extra = ""

    def big(self, tag: str) -> None:
        """Large text on the main screens: text alone (CSS) and Safari's page menu. The system text size does not change the page (run 51434447059)."""
        self.swap(tag)
        self.driver.orientation = "PORTRAIT"
        levels = [("text", 150), ("safari", 150), ("safari", 200)] if tag.startswith("site") else [("text", 100), ("text", 150), ("text", 200)]
        for kind, percent in levels:  # text — CSS text-size-adjust at Safari's 100 %; safari — the page menu, which zooms the whole page
            self.extra = ""
            self.big_go("home")
            try:
                shows = self.page_zoom(percent if kind == "safari" else 100, f"{tag}-{kind}-{percent}")
            except Exception as error:
                print(f"page menu failed: {type(error).__name__} {str(error)[:200]}", flush=True)
                shows = None
            if shows != (percent if kind == "safari" else 100):
                print(f"{tag}-{kind}-{percent}: skipped, Safari shows {shows}", flush=True)
                continue
            self.extra = f"ts{percent}" if kind == "text" and percent != 100 else ""
            self.big_screens(f"{tag}-{kind}-{percent}")
        self.extra = ""
        self.big_go("home")
        self.page_zoom(100, f"{tag}-end")

    def variant(self, tag: str) -> None:
        self.load(False)
        self.inject(tag)
        if not self.open_chat():
            print(f"{tag}: no saved chat to open", flush=True)
            return
        self.inject(tag)
        self.measure(f"{tag}-chat")
        self.tap("#project-message")
        self.measure(f"{tag}-chat-focus")
        self.driver.find_element(By.CSS_SELECTOR, "#project-message").send_keys("qa")
        time.sleep(2)
        self.measure(f"{tag}-chat-typed")
        self.dismiss_native("Done")
        time.sleep(2)
        self.measure(f"{tag}-chat-done")
        self.driver.execute_script("const e = document.querySelector('#project-message'); const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', {bubbles: true}));")


def main() -> int:
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    auth = json.loads(os.environ.pop("QA_AUTH"))
    udid, name, version = simulator()
    print("simulator", name, version, flush=True)
    for attempt in (1, 2, 3):  # A start that hangs once took the whole 45 minutes of the job.
        try:
            subprocess.run(["xcrun", "simctl", "boot", udid], check=False, timeout=300)
            subprocess.run(["xcrun", "simctl", "bootstatus", udid, "-b"], check=True, stdout=subprocess.DEVNULL, timeout=420)
            break
        except subprocess.TimeoutExpired:
            print(f"the simulator did not start, attempt {attempt}", flush=True)
            subprocess.run(["killall", "-9", "com.apple.CoreSimulator.CoreSimulatorService"], check=False)
            time.sleep(10)
    else:
        raise SystemExit("the simulator does not start")
    if os.environ.get("PROXY_CA"):
        subprocess.run(["xcrun", "simctl", "keychain", udid, "add-root-cert", os.environ["PROXY_CA"]], check=True)
    if "-rk" in os.environ.get("VARIANTS", "") or "-acc" in os.environ.get("VARIANTS", ""):
        photos(udid, out)
    options = XCUITestOptions()
    options.browser_name = "Safari"
    options.udid, options.device_name, options.platform_version = udid, name, version
    options.set_capability("appium:nativeWebTap", True)
    options.set_capability("appium:connectHardwareKeyboard", False)
    options.set_capability("appium:wdaLaunchTimeout", 600_000)
    options.set_capability("appium:simulatorStartupTimeout", 600_000)
    options.set_capability("appium:newCommandTimeout", 600)
    options.set_capability("appium:webviewConnectTimeout", 120_000)
    driver = webdriver.Remote("http://127.0.0.1:4723", options=options)
    run = Run(out, driver)
    run.udid = udid

    def save() -> None:
        (out / "measure.json").write_text(json.dumps(run.rows, ensure_ascii=False, indent=1))
        log = out / "appium.log"  # it keeps the arguments of every script, the password too
        if log.exists():
            log.write_text(log.read_text(errors="replace").replace(auth["password"], "***"))

    def late() -> None:  # the job's own limit would throw the screenshots away
        print("time is up", flush=True)
        save()
        os._exit(0)

    limit = threading.Timer(28 * 60, late)
    limit.daemon = True
    limit.start()
    try:
        tags = os.environ.get("VARIANTS", "stage,fix").split(",")
        if os.environ.get("SWAP_FLAG"):
            for tag in (t for t in tags if t in ("build", "site")):
                try:
                    run.registration(tag)
                except Exception as error:
                    print(f"{tag} registration failed: {type(error).__name__}", flush=True)
                    (out / f"{tag}-reg-error.txt").write_text(repr(error))
            run.swap("site")
        driver.get(URL)
        run.wait_for("#username, #home-message, button, a")
        time.sleep(3)
        for attempt in range(3):  # one refused sign-in must not cost the whole run
            if not driver.execute_script("return !!document.querySelector('#username, #home-message')"):
                driver.execute_script(SIGN_IN)
                end = time.time() + 60
                while time.time() < end and not driver.execute_script("return !!document.querySelector('#username, #home-message')"):
                    if len(driver.window_handles) > 1:
                        driver.switch_to.window(driver.window_handles[-1])
                    time.sleep(1)
            if driver.execute_script("return !!document.querySelector('#username')"):
                driver.execute_script(
                    "document.querySelector('#username').value = arguments[0]; document.querySelector('#password').value = arguments[1];"
                    " (document.querySelector('#kc-form-login') || document.forms[0]).submit();", auth["username"], auth["password"])
            try:
                run.wait_for("#home-message", 60)
                break
            except RuntimeError:
                print(f"sign-in {attempt + 1} refused:", driver.execute_script("return location.pathname + ' ' + (new URLSearchParams(location.search).get('error') || '')"), flush=True)
                driver.get(URL)
                time.sleep(5)
        run.wait_for("#home-message")
        print("signed in", flush=True)
        time.sleep(3)
        run.dismiss_native("Not Now")
        for tag in tags:
            try:
                if tag.endswith("-rk"):
                    run.recheck(tag)
                elif tag.endswith("-type"):
                    run.typing_native(tag)
                elif tag.endswith("-acc"):
                    run.acceptance(tag)
                elif tag.endswith("-hdr"):
                    run.header(tag)
                elif tag.endswith("-dl"):
                    run.downloads(tag)
                elif tag.endswith("-ctx"):
                    run.context_items(tag)
                elif tag.endswith("-away"):
                    run.away(tag)
                elif tag.endswith("-back"):
                    run.backs(tag)
                elif tag.endswith("-layer"):
                    run.layers(tag)
                elif tag.endswith("-swipe"):
                    run.swipes(tag)
                elif tag.endswith("-first"):
                    run.first_page(tag)
                elif tag.endswith("-land"):
                    run.land(tag)
                elif tag.endswith("-turn"):
                    run.turns(tag)
                elif tag.endswith("-set"):
                    run.settings(tag)
                elif tag.endswith("-reload"):
                    run.reloads(tag)
                elif tag.endswith("-close"):
                    run.closes(tag)
                elif tag.endswith("-big"):
                    run.big(tag)
                elif tag.endswith("-menu"):
                    run.menus(tag)
                elif tag.startswith(("build", "site")):
                    run.paths(tag)
                else:
                    run.variant(tag)
            except Exception as error:  # keep the other variant
                print(f"{tag} failed: {type(error).__name__}", flush=True)
                (out / f"{tag}-error.txt").write_text(repr(error))
    except Exception:
        driver.get_screenshot_as_file(str(out / "failure.png"))
        (out / "failure.txt").write_text(driver.execute_script("return location.href + '\\n' + document.body.innerText.slice(0, 2000)"))
        raise
    finally:
        limit.cancel()
        driver.quit()
        save()
    return 0


if __name__ == "__main__":
    sys.exit(main())
