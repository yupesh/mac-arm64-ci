"""Which form of a name does a browser on a Mac give to a page: «й» as one code point (NFC) or as two (NFD)?
A bare page with a file input and a download link, real open panels driven by System Events of this machine. No sign-in, no other site.
With PICTURES=<how many> a step that fails prints a small picture of the screen of this machine (base64, between PICTURE lines); a long line of it may cut the log.
"""
import base64
import http.server
import json
import os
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
PICTURES = 0
BEGAN = time.time()
PAGE = """<!doctype html><meta charset="utf-8"><title>names</title><body style="font: 20px sans-serif; height: 90vh"><p>names<p><input type="file" id="f"><p><a id="d">download</a><script>
const run = new URLSearchParams(location.search).get('run'), tell = (what, name) => fetch('/say?' + new URLSearchParams({run, what, name: [...name].map((c) => c.codePointAt(0).toString(16)).join(' ')}), {method: 'POST'});
const f = document.getElementById('f'), d = document.getElementById('d');
d.href = URL.createObjectURL(new Blob(['text'], {type: 'text/plain'})); d.download = NAME;
f.onchange = () => tell('chosen', f.files[0].name);
document.onkeydown = (e) => { tell('key', e.key); if (e.key === 'o') f.click(); if (e.key === 'd') d.click(); };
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


def script(text: str, seconds: int = 20) -> str:
    try:
        done = subprocess.run(["osascript", "-e", text], capture_output=True, text=True, check=False, timeout=seconds)
    except subprocess.TimeoutExpired:
        return f"no answer in {seconds} s: {text[:90]}"
    return (done.stdout + done.stderr).strip()


def events(step: str) -> str:
    return script(f'tell application "System Events" to {step}')


def keys(*steps: str) -> None:
    for step in steps:
        answer = events(step)
        if answer:
            print("   System Events:", answer[:200], flush=True)
        time.sleep(1.5)


def step(text: str) -> None:
    print(f"{time.time() - BEGAN:6.1f}s {text}", flush=True)


def heard(run: str, what: str, seconds: float, name: str | None = None) -> str | None:
    end = time.time() + seconds
    while time.time() < end:
        for said in SEEN:
            if said["run"] == run and said["what"] == what and name in (None, said["name"]):
                return said["name"]
        time.sleep(0.3)
    return None


def picture(label: str) -> None:
    global PICTURES
    PICTURES += 1
    if PICTURES > int(os.environ.get("PICTURES", "0")):
        return
    try:
        subprocess.run(["screencapture", "-x", "-t", "jpg", "/tmp/shot.jpg"], check=False, timeout=10)
    except subprocess.TimeoutExpired:
        print("   no pictures on this machine", flush=True)
        PICTURES = 1000
        return
    subprocess.run(["sips", "-Z", "900", "-s", "formatOptions", "35", "/tmp/shot.jpg", "--out", "/tmp/small.jpg"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = pathlib.Path("/tmp/small.jpg")
    if data.exists():
        print(f"PICTURE {label}\n{base64.b64encode(data.read_bytes()).decode()}\nEND", flush=True)
        data.unlink()


def start(app: str, url: str) -> None:
    """Safari by LaunchServices, the others by their own program: «open» waits for Chrome for ever here."""
    if app == "Safari":
        subprocess.run(["open", "-a", app, url], check=False, timeout=60)
        return
    programs = {"Google Chrome": "Google Chrome", "Microsoft Edge": "Microsoft Edge", "Firefox": "firefox"}
    profile = f"/tmp/profile-{app.replace(' ', '')}"
    args = ["-profile", profile, "-url", url] if app == "Firefox" else [
        f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--use-mock-keychain", url]
    pathlib.Path(profile).mkdir(exist_ok=True)
    if app == "Firefox":
        wishes = {"browser.aboutwelcome.enabled": False, "browser.shell.checkDefaultBrowser": False, "datareporting.policy.dataSubmissionEnabled": False,
                  "startup.homepage_welcome_url": "", "browser.startup.page": 0, "trailhead.firstrun.didSeeAboutWelcome": True, "termsofuse.bypassNotification": True}
        pathlib.Path(profile, "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in wishes.items()))
    subprocess.Popen([f"/Applications/{app}.app/Contents/MacOS/{programs[app]}", *args],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show_page(app: str, run: str) -> bool:
    """The page is open, in front, and gets the keys."""
    step(f"{run}: open")
    start(app, f"http://127.0.0.1:8123/?run={run}")
    if heard(run, "open", 60) is None:
        print("  ", run, "has not opened", flush=True)
        picture(f"{run}-not-open")
        return False
    time.sleep(3)
    for spot in ("{500, 560}", "{700, 620}", "{420, 480}"):
        script(f'tell application "{app}" to activate')
        time.sleep(1)
        events(f"click at {spot}")
        time.sleep(1)
        events('keystroke "x"')
        if heard(run, "key", 3, "x"):
            step(f"{run}: the page gets the keys")
            return True
    print("  ", run, "gets no keys; in front:", events("name of first process whose frontmost is true"), flush=True)
    picture(f"{run}-no-keys")
    return False


def choose(app: str, label: str, folder: pathlib.Path) -> None:
    run = f"{app}-{label}".replace(" ", "")
    if not show_page(app, run):
        return
    keys('keystroke "o"')
    time.sleep(2)
    if label == "nfc":
        picture(f"{run}-panel")
    # The folder is typed (Latin letters only), the file itself is taken from the panel's own list.
    keys('keystroke "g" using {command down, shift down}', f'keystroke "{folder}/"', "key code 36")
    time.sleep(1.5)
    # The panel shows columns: to the right is the content of the folder, its only file becomes chosen.
    keys("key code 124")
    if label == "nfc":
        picture(f"{run}-chosen")
    keys("key code 36")
    name = heard(run, "chosen", 12)
    stored = [form(p.name) for p in folder.iterdir() if not p.name.startswith(".")]
    print(f"== {app}, {label}: on the disk {stored}, the page gets {form(name) if name else 'NOTHING'}", flush=True)
    if not name:
        picture(f"{run}-nothing")
        keys("key code 53", "key code 53")


def one_browser(app: str, downloads: pathlib.Path) -> None:
    if not pathlib.Path(f"/Applications/{app}.app").exists():
        print("==", app, "is not here", flush=True)
        return
    if time.time() - BEGAN > 800:
        print("==", app, "no time left", flush=True)
        return
    for folder in ("nfc", "nfd"):
        choose(app, folder, ROOT / folder)
    before = set(downloads.iterdir())
    run = f"{app}-download".replace(" ", "")
    if show_page(app, run):
        keys('keystroke "d"')
        time.sleep(3)
        if app == "Safari":
            print("   the question of Safari:", events('tell process "Safari" to click button "Allow" of sheet 1 of window 1')[:160], flush=True)
            time.sleep(3)
    fresh = [p for p in set(downloads.iterdir()) - before if not p.name.startswith(".")]
    print(f"== {app}, a downloaded file: {[form(p.name) for p in fresh]}", flush=True)
    if not fresh:
        picture(f"{run}-nothing")
    else:
        folder = ROOT / f"down-{app.replace(' ', '')}"
        folder.mkdir()
        fresh[0].rename(folder / fresh[0].name)
        choose(app, "downloaded", folder)
    script(f'tell application "{app}" to quit')


def main() -> int:
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8123), Handler).serve_forever, daemon=True).start()
    shutil.rmtree(ROOT, ignore_errors=True)
    (ROOT / "nfc").mkdir(parents=True)
    (ROOT / "nfd").mkdir()
    (ROOT / "nfc" / NAME).write_text("text")
    (ROOT / "nfd" / unicodedata.normalize("NFD", NAME)).write_text("text")
    downloads = pathlib.Path.home() / "Downloads"
    downloads.mkdir(exist_ok=True)
    subprocess.run(["defaults", "write", "com.google.Chrome", "DefaultBrowserSettingEnabled", "-bool", "false"], check=False)
    for app in ("Safari", "Google Chrome", "Firefox", "Microsoft Edge"):
        try:
            one_browser(app, downloads)
        except subprocess.TimeoutExpired as error:
            print("==", app, "gives up:", str(error)[:160], flush=True)
            picture(f"{app}-gives-up".replace(" ", ""))
    return 0
