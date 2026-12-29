"""Does Safari get each event of a compressed event stream at once? An nginx with gzip for the events, one without, and a control that holds events back (proxy_buffering on), all with TLS and HTTP/2.
A bare page reads the three streams side by side and reports to this server: Safari on the mac, then in iOS simulators. No sign-in, no other site.
`serve` only starts the servers; NGINX=<command> replaces the nginx of the machine.
"""
import base64
import http.server
import json
import os
import pathlib
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

SEEN: list[tuple[float, str]] = []
BASE = int(os.environ.get("BASE", "8443"))
WAYS = {BASE: "gzip", BASE + 1: "plain", BASE + 2: "held back"}
STATE = json.dumps({"state": [f"{n} {base64.b64encode(os.urandom(30)).decode()} шаг" for n in range(6000)]}, ensure_ascii=False).encode()
PAGE = """<!doctype html><meta name="viewport" content="width=device-width"><title>e</title><body>events<script>
const run = new URLSearchParams(location.search).get('run'), v = navigator.userAgent.match(/Version\\/[\\d.]+/)?.[0] ?? navigator.userAgent.match(/Chrome\\/\\d+/)?.[0] ?? '?';
const tell = (what) => fetch('/say?' + new URLSearchParams({run, v, what}), {method: 'POST'});
let hidden = document.hidden; document.addEventListener('visibilitychange', () => { hidden ||= document.hidden; });
const line = (list) => { const s = [...list].sort((a, b) => a - b); return s.length ? `${s[s.length >> 1]} / ${s.at(-1)} ms (${s.length})` : 'none'; };
const read = (port) => new Promise((done) => {
  const late = {big: [], tiny: [], silent: []}, source = new EventSource(`https://localhost:${port}/events`); let sent = 0;
  source.addEventListener('state', (e) => { const now = Date.now(), d = JSON.parse(e.data); late[d.kind].push(now - d.sent); sent = d.sent; if (d.pad.length !== d.size) late.big.push(1e6); });
  source.onerror = () => { source.close(); done(`${hidden ? 'IN THE BACKGROUND ' : ''}big ${line(late.big)}, tiny ${line(late.tiny)}, after the silence ${line(late.silent)}, the end after ${Date.now() - sent} ms`); };
});
(async () => {
  await tell('open');
  const first = await fetch('/state', {cache: 'no-store'}), text = await first.text(), tag = first.headers.get('etag');
  const again = await fetch('/state', {cache: 'no-store', headers: {'If-None-Match': tag}});
  await tell(`/state: ${text.length} characters, whole ${JSON.parse(text).state.length === 6000}, tag ${tag}, asked again ${again.status}`);
  await Promise.all(WAYS.map(async ([port, name]) => tell(`${name}: ${await read(port)}`)));
  await tell('done');
})().catch((error) => tell('failed: ' + error).then(() => tell('done')));
</script></body>""".replace("WAYS.map", json.dumps(list(WAYS.items())) + ".map")


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def answer(self, status: int, kind: str, body: bytes, **headers: str) -> None:
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/state"):
            if '"s1"' in (self.headers.get("if-none-match") or ""):
                return self.answer(304, "application/json", b"", etag='"s1"')
            return self.answer(200, "application/json", STATE, etag='"s1"')
        if not self.path.startswith("/events"):
            return self.answer(200, "text/html; charset=utf-8", PAGE.encode())
        self.send_response(200)
        self.send_header("content-type", "text/event-stream; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("access-control-allow-origin", "*")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        pad = STATE.decode()[:80_000]
        # As M1 does: the whole state after each step, then short answers, then silence with one comment.
        for kind, text, pause in [("big", pad, 0.25)] * 24 + [("tiny", "x", 1.0)] * 8 + [("", "", 15.0), ("", "", 3.0), ("silent", "x", 0.2)]:
            time.sleep(pause)
            event = f"event: state\ndata: {json.dumps({'kind': kind, 'size': len(text), 'pad': text, 'sent': int(time.time() * 1000)}, ensure_ascii=False)}\n\n" if kind else ": keep-alive\n\n"
            self.chunk(event.encode())
        self.chunk(b"")

    def chunk(self, data: bytes) -> None:
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    def do_POST(self) -> None:
        SEEN.append((time.time(), self.path))
        self.answer(200, "text/plain", b"")

    def log_message(self, *args: object) -> None:
        pass


def nginx(folder: pathlib.Path) -> None:
    """One server for each way."""
    ssl = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-keyout", "key.pem", "-out", "cert.pem", "-subj", "/CN=localhost",
           "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "extendedKeyUsage=serverAuth"]
    subprocess.run(ssl, cwd=folder, check=True, stderr=subprocess.DEVNULL)
    gzip = "gzip on; gzip_min_length 1000; gzip_types application/json text/css text/event-stream text/javascript;"
    servers = "".join(f"""server {{ listen {port} ssl http2; server_name localhost; ssl_certificate {folder}/cert.pem; ssl_certificate_key {folder}/key.pem; {'' if name == 'plain' else gzip}
  location / {{ proxy_pass http://127.0.0.1:8123; proxy_http_version 1.1; proxy_set_header Connection ""; proxy_buffering {'on' if name == 'held back' else 'off'}; proxy_read_timeout 7200s; }} }}
""" for port, name in WAYS.items())
    (folder / "nginx.conf").write_text(f"""daemon off; pid {folder}/nginx.pid; error_log {folder}/error.log;
events {{}}
http {{ log_format seen '$server_port $uri $status $server_protocol encoding=$sent_http_content_encoding ratio=$gzip_ratio bytes=$bytes_sent';
access_log {folder}/access.log seen;
{servers}}}
""")
    if "NGINX" not in os.environ and not shutil.which("nginx"):
        subprocess.run(["brew", "install", "-q", "nginx"], check=True, env={**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1"}, stdout=subprocess.DEVNULL)
    subprocess.Popen([*shlex.split(os.environ.get("NGINX", "nginx")), "-p", str(folder), "-c", str(folder / "nginx.conf")])
    time.sleep(2)


def ask(name: str, open_url) -> None:
    said: list[str] = []
    for _ in range(4):  # The first address after the start of a simulator may time out.
        start = time.time()
        open_url(f"https://localhost:{BASE}/page?run=n{int(start)}")
        while time.time() - start < 100 and "done" not in said:  # One page at a time: a second one would send the first to the background.
            time.sleep(0.5)
            here = [urllib.parse.parse_qs(p.split("?")[1]) for t, p in SEEN if t > start]
            said = [s["what"][0] for s in here]
            version = here[0]["v"][0] if here else ""
        if said:
            break
    print(f"== {name}, {version if said else 'said nothing'}, pages {len({s['run'][0] for s in here})}", *said, sep="\n   ", flush=True)


def main() -> int:
    folder = pathlib.Path(tempfile.mkdtemp()).resolve()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 8123), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    nginx(folder)
    if "serve" in sys.argv:
        while not any("what=done" in p for _, p in SEEN):
            time.sleep(0.5)
        print(*(urllib.parse.parse_qs(p.split("?")[1])["what"][0] for _, p in SEEN), sep="\n")
        print((folder / "access.log").read_text())
        return 0
    runtimes = json.loads(subprocess.check_output(["xcrun", "simctl", "list", "devices", "available", "-j"]))["devices"]
    print("runtimes", *(f"{r.split('.')[-1]} {len(d)}" for r, d in runtimes.items()), flush=True)
    began, own = time.time(), "iOS-18" if platform.mac_ver()[0].startswith("15") else "iOS-26"
    for runtime in sorted((r for r in runtimes if "iOS-" in r and any("iPhone" in d["name"] for d in runtimes[r])), key=lambda r: [own in r, *(int(x) for x in r.split("iOS-")[1].split("-"))], reverse=True):
        if time.time() - began > 660:
            print("no time for", runtime, flush=True)
            continue
        phone = next(d for d in runtimes[runtime] if "iPhone" in d["name"])
        subprocess.run(["xcrun", "simctl", "boot", phone["udid"]], check=False)
        subprocess.run(["xcrun", "simctl", "bootstatus", phone["udid"], "-b"], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["xcrun", "simctl", "keychain", phone["udid"], "add-root-cert", str(folder / "cert.pem")], check=True)
        ask(f"{runtime.split('.')[-1]} {phone['name']}", lambda url: subprocess.run(["xcrun", "simctl", "openurl", phone["udid"], url], check=False))
        subprocess.run(["xcrun", "simctl", "shutdown", phone["udid"]], check=False)
    print((folder / "access.log").read_text(), (folder / "error.log").read_text()[-1500:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
