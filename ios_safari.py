"""iPhone Safari (simulator, real taps) on chat.deh: field zoom and the layout under the keyboard, stage CSS against the BG-0516 fix CSS.

QA_AUTH supplies the QA account as JSON with username and password. Measurements and screenshots go to the output folder only.
"""
import json
import os
import pathlib
import subprocess
import sys
import time

from appium import webdriver
from appium.options.ios import XCUITestOptions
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
    "lock": (FIX_CSS + " html, body { height: 100%; min-height: 0; overflow: hidden; }",
             SYNC + " vv.addEventListener('resize', () => { if (Math.abs(vv.scale - 1) < 0.01) window.scrollTo(0, 0); });"),
}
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
        raise RuntimeError(f"{selector} did not appear")

    extra = ""

    def load(self, fix: bool) -> None:
        self.driver.get(URL)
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
        """build — the page and assets come from the branch build through site_proxy.py; site — the real server."""
        flag = pathlib.Path(os.environ["SWAP_FLAG"])
        if tag.startswith("build"):
            flag.touch()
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

    def inject(self, tag: str) -> None:
        css, js = VARIANTS[tag]
        self.driver.execute_script("if (!document.getElementById('qa-css')) { const s = document.createElement('style'); s.id = 'qa-css'; s.textContent = arguments[0]; document.head.append(s); }", css)
        if js:
            self.driver.execute_script("if (!window.__qa) { window.__qa = 1; " + js + " }")
        time.sleep(1)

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
    if os.environ.get("PROXY_CA"):
        subprocess.run(["xcrun", "simctl", "boot", udid], check=False)
        subprocess.run(["xcrun", "simctl", "bootstatus", udid, "-b"], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["xcrun", "simctl", "keychain", udid, "add-root-cert", os.environ["PROXY_CA"]], check=True)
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
        run.wait_for("#home-message")
        print("signed in", flush=True)
        time.sleep(3)
        run.dismiss_native("Not Now")
        for tag in tags:
            try:
                run.paths(tag) if tag.startswith(("build", "site")) else run.variant(tag)
            except Exception as error:  # keep the other variant
                print(f"{tag} failed: {type(error).__name__}", flush=True)
                (out / f"{tag}-error.txt").write_text(repr(error))
    except Exception:
        driver.get_screenshot_as_file(str(out / "failure.png"))
        (out / "failure.txt").write_text(driver.execute_script("return location.href + '\\n' + document.body.innerText.slice(0, 2000)"))
        raise
    finally:
        (out / "measure.json").write_text(json.dumps(run.rows, ensure_ascii=False, indent=1))
        driver.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
