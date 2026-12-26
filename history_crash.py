"""Does a page load crash Safari after Back to a pushState entry? Does its `navigation` see the entries a page adds? A bare page runs the steps itself and reports to this server:
Safari on the mac, then in iOS simulators.

Playwright's WebKit 26.0 for Linux stops there on an assertion. No sign-in, no other site.
"""
import http.server
import json
import pathlib
import subprocess
import sys
import threading
import time
import urllib.parse

SEEN: list[tuple[float, str]] = []
PAGE = """<!doctype html><title>t</title><body>page<script>
const q = new URLSearchParams(location.search), run = q.get('run'), way = q.get('way');
const say = (what) => navigator.sendBeacon('/say?' + new URLSearchParams({run, way, what, v: navigator.userAgent.match(/Version\\/[\\d.]+/)?.[0] ?? '?'}));
if (location.pathname === '/done') say('done');
else if (location.pathname === '/start') {
  say('start');
  const here = location.search, end = () => setTimeout(() => { say('leaving'); way === 'reload' && sessionStorage.left !== run ? (sessionStorage.left = run, location.reload()) : location.assign('/done' + here); }, 300);
  setTimeout(() => {
    history.pushState({}, '', '/project' + here);
    history.pushState({layer: 1}, '');
    if (way === 'noback') return end();
    addEventListener('popstate', end, {once: true});
    history.back();
  }, 300);
} else say('loaded ' + location.pathname);
</script></body>"""
# What `navigation` tells at each step; the steps after the reload go on from sessionStorage.
NAV = """<!doctype html><title>n</title><body>navigation<script>
const run = new URLSearchParams(location.search).get('run');
const tell = (step, same) => { const n = window.navigation, e = n?.currentEntry; return fetch('/say?' + new URLSearchParams({run, way: 'nav', v: navigator.userAgent.match(/Version\\/[\\d.]+/)?.[0] ?? '?',
  what: `${step}: ${n ? `index ${e?.index} of ${n.entries().length}` : 'no navigation'}, length ${history.length}, layer ${history.state?.layer ?? '-'}${same === undefined ? '' : same ? ', at once the same entry' : ', at once another entry'}`}), {method: 'POST'}); };
const write = (step, action) => { const e = window.navigation?.currentEntry; action(); return tell(step, window.navigation ? navigation.currentEntry === e : undefined); };
const later = (ms) => new Promise((done) => setTimeout(done, ms));
const step = (delta) => new Promise((done) => { addEventListener('popstate', () => setTimeout(done, 100), {once: true}); history.go(delta); setTimeout(done, 3000); });
const same = () => write('replaceState', () => history.replaceState(history.state, ''));
(async () => {
  await later(300);
  if (sessionStorage.nav !== run) {
    sessionStorage.nav = run; await tell('opened'); await same();
    await write('pushState 1', () => history.pushState({layer: 1}, '')); await write('pushState 2', () => history.pushState({layer: 2}, '')); await same();
    await step(-1); await tell('back'); await same(); await step(1); await tell('forward'); location.reload(); return;
  }
  await tell('reload'); await same(); await write('pushState 3', () => history.pushState({layer: 3}, '')); await step(-2); await tell('go(-2)'); await same(); await tell('done');
})();
</script></body>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/html")
        self.end_headers()
        self.wfile.write((NAV if self.path.startswith("/nav") else PAGE).encode())

    def do_POST(self) -> None:
        SEEN.append((time.time(), self.path))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def crashes() -> set[str]:
    folder = pathlib.Path.home() / "Library/Logs/DiagnosticReports"
    return {p.name for p in folder.glob("*WebKit*")} | {p.name for p in folder.glob("*Safari*")}


def check(name: str, open_url) -> None:
    for way in ("noback", "assign", "reload"):
        for turn in range(3):
            run, before, start = f"{way}{turn}", crashes(), time.time()
            open_url(f"http://127.0.0.1:8123/start?run={run}&way={way}")
            while time.time() - start < 25 and not any(f"run={run}&" in p and ("what=done" in p or "loaded" in p) for t, p in SEEN if t > start):
                time.sleep(0.3)
            time.sleep(1)
            said = [urllib.parse.parse_qs(p.split("?")[1]) for t, p in SEEN if t > start]
            print(json.dumps({"browser": name, "run": run, "said": [s["what"][0] for s in said], "version": said[0]["v"][0] if said else None, "new crash reports": sorted(crashes() - before)}), flush=True)


def navigation(name: str, open_url) -> None:
    said: list[dict[str, list[str]]] = []
    for _ in range(4):  # The first address after the start of a simulator may time out.
        start = time.time()
        open_url(f"http://127.0.0.1:8123/nav?run=n{int(start)}")
        asked = time.time()
        while time.time() - asked < 30 and not any("way=nav" in p and "what=done" in p for t, p in SEEN if t > start):
            time.sleep(0.3)
        said = [urllib.parse.parse_qs(p.split("?")[1]) for t, p in SEEN if t > start and "way=nav" in p]
        if said:
            break
    print(f"== {name}, {said[0]['v'][0] if said else 'said nothing'}", *(s["what"][0] for s in said), sep="\n   ", flush=True)


def main() -> int:
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8123), Handler).serve_forever, daemon=True).start()
    mac = lambda url: subprocess.run(["open", "-a", "Safari", url], check=False)
    navigation("mac Safari", mac)
    runtimes = json.loads(subprocess.check_output(["xcrun", "simctl", "list", "devices", "available", "-j"]))["devices"]
    print("runtimes", *(f"{r.split('.')[-1]} {len(d)}" for r, d in runtimes.items()), flush=True)
    began = time.time()
    for n, runtime in enumerate(sorted((r for r in runtimes if "iOS-2" in r and any("iPhone" in d["name"] for d in runtimes[r])), key=lambda r: [int(x) for x in r.split("iOS-")[1].split("-")], reverse=True)):
        if time.time() - began > 600:
            print("no time for", runtime, flush=True)
            continue
        phone = next(d for d in runtimes[runtime] if "iPhone" in d["name"])
        print("simulator", runtime, phone["name"], flush=True)
        subprocess.run(["xcrun", "simctl", "boot", phone["udid"]], check=False)
        subprocess.run(["xcrun", "simctl", "bootstatus", phone["udid"], "-b"], check=True, stdout=subprocess.DEVNULL)
        open_url = lambda url: subprocess.run(["xcrun", "simctl", "openurl", phone["udid"], url], check=False)
        navigation(runtime.split(".")[-1], open_url)
        if n == 0 and "crash" in sys.argv:
            check(runtime.split(".")[-1], open_url)
        subprocess.run(["xcrun", "simctl", "shutdown", phone["udid"]], check=False)
    if "crash" in sys.argv:
        check("mac Safari", mac)
    return 0


if __name__ == "__main__":
    sys.exit(main())
