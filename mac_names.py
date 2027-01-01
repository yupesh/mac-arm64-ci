"""Which form of a name does a browser on a Mac give to a page: «й» as one code point (NFC) or as two (NFD)?
A bare page with a file input and a download link, real open panels driven by System Events of this machine. No sign-in, no other site.
"""
import http.server
import pathlib
import shutil
import subprocess
import threading
import time
import unicodedata
import urllib.parse

SEEN: list[dict[str, str]] = []
NAME = unicodedata.normalize("NFC", "Отчёт за май.txt")
ROOT = pathlib.Path("/tmp/names")
PAGE = """<!doctype html><meta charset="utf-8"><title>names</title><body style="font: 20px sans-serif"><p>names<p><input type="file" id="f"><p><a id="d">download</a><script>
const run = new URLSearchParams(location.search).get('run'), tell = (what, name) => fetch('/say?' + new URLSearchParams({run, what, name: [...name].map((c) => c.codePointAt(0).toString(16)).join(' ')}), {method: 'POST'});
const f = document.getElementById('f'), d = document.getElementById('d');
d.href = URL.createObjectURL(new Blob(['text'], {type: 'text/plain'})); d.download = NAME;
f.onchange = () => tell('chosen', f.files[0].name);
document.onkeydown = (e) => { if (e.key === 'o') f.click(); if (e.key === 'd') { tell('download', d.download); d.click(); } };
tell('open', document.hasFocus() ? 'focus' : 'no focus');
</script></body>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = PAGE.replace("= NAME", f'= "{NAME}"').encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        said = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.split("?")[1]).items()}
        said["name"] = "".join(chr(int(c, 16)) for c in said.get("name", "").split())
        SEEN.append(said)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def form(name: str) -> str:
    nfc, nfd = unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name)
    return f"{'NFC' if name == nfc else 'NFD' if name == nfd else 'mixed'} «{nfc}»"


def script(text: str) -> str:
    done = subprocess.run(["osascript", "-e", text], capture_output=True, text=True, check=False, timeout=60)
    return (done.stdout + done.stderr).strip()


def keys(*steps: str) -> None:
    for step in steps:
        answer = script(f'tell application "System Events" to {step}')
        if answer:
            print("   System Events:", answer[:200], flush=True)
        time.sleep(1.2)


def heard(run: str, what: str, seconds: float) -> str | None:
    end = time.time() + seconds
    while time.time() < end:
        for said in SEEN:
            if said["run"] == run and said["what"] == what:
                return said["name"]
        time.sleep(0.3)
    return None


def shot(label: str) -> None:
    subprocess.run(["screencapture", "-x", f"/tmp/shots/{label}.png"], check=False)


def choose(app: str, label: str, folder: pathlib.Path) -> None:
    run = f"{app}-{label}".replace(" ", "")
    script(f'tell application "{app}" to open location "http://127.0.0.1:8123/?run={run}"')
    opened = heard(run, "open", 40)
    script(f'tell application "{app}" to activate')
    time.sleep(2)
    keys('keystroke "o"')
    time.sleep(2)
    shot(f"{run}-panel")
    # The folder is typed (Latin letters only), the file itself is taken from the panel's own list.
    keys('keystroke "g" using {command down, shift down}', f'keystroke "{folder}/"', "key code 36", "key code 125", "key code 36")
    name = heard(run, "chosen", 15)
    shot(f"{run}-after")
    stored = [form(p.name) for p in folder.iterdir() if not p.name.startswith(".")]
    print(f"== {app}, {label}: on the disk {stored}, the page gets {form(name) if name else 'NOTHING'} (page {opened})", flush=True)
    if not name:
        keys("key code 53", "key code 53")


def main() -> int:
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8123), Handler).serve_forever, daemon=True).start()
    shutil.rmtree(ROOT, ignore_errors=True)
    pathlib.Path("/tmp/shots").mkdir(exist_ok=True)
    (ROOT / "nfc").mkdir(parents=True)
    (ROOT / "nfd").mkdir()
    (ROOT / "nfc" / NAME).write_text("text")
    (ROOT / "nfd" / unicodedata.normalize("NFD", NAME)).write_text("text")
    downloads = pathlib.Path.home() / "Downloads"
    for app in ("Safari", "Google Chrome", "Firefox", "Microsoft Edge"):
        if not pathlib.Path(f"/Applications/{app}.app").exists():
            print("==", app, "is not here", flush=True)
            continue
        for folder in ("nfc", "nfd"):
            try:
                choose(app, folder, ROOT / folder)
            except subprocess.TimeoutExpired as error:
                print("==", app, folder, "no answer:", str(error)[:200], flush=True)
        before = set(downloads.iterdir()) if downloads.exists() else set()
        keys('keystroke "d"')
        time.sleep(3)
        shot(f"{app.replace(' ', '')}-download")
        if app == "Safari":
            print("   the question of Safari:", script('tell application "System Events" to tell process "Safari" to click button "Allow" of sheet 1 of window 1')[:200], flush=True)
            time.sleep(3)
        fresh = [p for p in (set(downloads.iterdir()) if downloads.exists() else set()) - before if not p.name.startswith(".")]
        print(f"== {app}, a downloaded file: {[form(p.name) for p in fresh]}", flush=True)
        if fresh:
            folder = ROOT / f"down-{app.replace(' ', '')}"
            folder.mkdir()
            fresh[0].rename(folder / fresh[0].name)
            try:
                choose(app, "downloaded", folder)
            except subprocess.TimeoutExpired as error:
                print("==", app, "downloaded, no answer:", str(error)[:200], flush=True)
        script(f'tell application "{app}" to quit')
    return 0
