"""Does a page load crash Safari after Back to a pushState entry? A bare page runs the steps itself and reports to this server: Safari on the mac, then in iOS simulators.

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


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE.encode())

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


def main() -> int:
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8123), Handler).serve_forever, daemon=True).start()
    check("mac Safari", lambda url: subprocess.run(["open", "-a", "Safari", url], check=False))
    runtimes = json.loads(subprocess.check_output(["xcrun", "simctl", "list", "devices", "available", "-j"]))["devices"]
    for runtime in sorted((r for r in runtimes if "iOS-26" in r and runtimes[r]), reverse=True)[:1]:
        phone = next(d for d in runtimes[runtime] if "iPhone" in d["name"])
        print("simulator", runtime, phone["name"], flush=True)
        subprocess.run(["xcrun", "simctl", "boot", phone["udid"]], check=False)
        subprocess.run(["xcrun", "simctl", "bootstatus", phone["udid"], "-b"], check=True, stdout=subprocess.DEVNULL)
        check(runtime.split(".")[-1], lambda url: subprocess.run(["xcrun", "simctl", "openurl", phone["udid"], url], check=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
