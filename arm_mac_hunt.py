"""macOS-only scenarios with a packaged user or stage M1 on an ARM runner.

    python3 arm_mac_hunt.py /path/to/m1-agent /path/to/user/m1-build.json --commit <sha>

fd:      Finder-like open-file limit (soft 256) on a 3000-file local project.
exfat:   local project on an exFAT disk image, where macOS keeps xattrs in ._ files.
locked:  agent renames a Finder-locked (uchg) file; native mv is the control.
apfs:    the same quarantine/Finder tag/.DS_Store steps on APFS (control for exfat).
case:    case-only rename of the project folder on case-insensitive APFS.
nfd:     agent edits a file whose name is stored decomposed (NFD «ё», «й»); the prompt spells it composed.
space:   chat of a folder whose name ends with a space, reopened from history after an M1 restart.
fork:    agent moves files whose content lives only in the resource fork (classic .scpt) to a new name and over a draft.
QA_AUTH as in arm_stage_turn.py. Standard output is one JSON receipt.
"""

import argparse
import json
import os
import platform
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib import parse

from arm_stage_turn import CheckFailed, LocalClient, require, select, sign_in, verify_host

LOGS = Path(__file__).resolve().parent / "logs"


@contextmanager
def agent_running(agent, env, root, nofile=None):
    def limit():
        if nofile:
            hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
            resource.setrlimit(resource.RLIMIT_NOFILE, (nofile, hard))
    child = subprocess.Popen(
        ["/usr/bin/arch", "-arm64", str(agent), "--no-browser", "--no-dev-tunnel", "--port", "0"],
        cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True, preexec_fn=limit,
    )
    try:
        ready, _, _ = select.select([child.stdout], [], [], 90)
        require(ready, "M1 startup timed out")
        launch = parse.urlsplit(child.stdout.readline(8192).decode().strip())
        require(launch.port, "M1 did not return a launch URL")
        yield launch, child.pid
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(12)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(10)
        err = child.stderr.read()[-20000:]
        child.stdout.close()
        child.stderr.close()
        (LOGS / f"m1-stderr-{env['DEH_TAG']}.txt").write_bytes(err)


def turn(client, text, seconds=420):
    command_id = uuid.uuid4().hex
    started = time.monotonic()
    try:
        client.action("select_preset", preset_id="fast")
        client.action("submit_message", text=text, command_id=command_id)
    except CheckFailed as exc:
        return {"status": "submit_failed", "error": str(exc)}

    def terminal(state):
        run = state.get("run") or {}
        if (run.get("request") or {}).get("idempotency_key") != command_id:
            notice = state.get("error") or state.get("notice")
            late = time.monotonic() - started > 90
            return {"status": "not_started", "state_error": notice} if notice and late else None
        return run if run.get("result") else None
    try:
        run = client.wait(terminal, seconds, "turn timed out")
    except CheckFailed as exc:
        return {"status": "timeout", "error": str(exc)}
    if run.get("status") == "not_started":
        return run
    result = run.get("result") or {}
    return {"status": run.get("status"), "result_status": result.get("status"),
            "error": result.get("error") or run.get("error"), "run_id": run.get("run_id"),
            "seconds": round(time.monotonic() - started, 1),
            "reply": str(result.get("final_text") or result.get("summary") or "")[:400]}


def open_project(client, path):
    try:
        state = client.call("conversation/new", {"workspace_display_path": str(path)})
    except CheckFailed as exc:
        return {"error": str(exc)}
    state = state.get("state", state)
    workspace = state.get("workspace") or {}
    return {"source_ref": workspace.get("source_ref"), "status": workspace.get("status"),
            "error": state.get("error")}


def listing(path):
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))[:60]


def wait_file(path, seconds=20):
    for _ in range(seconds):
        if path.exists():
            return True
        time.sleep(1)
    return path.exists()


def session(args, credentials, root, tag, body, nofile=None, home_tag=None):
    home = root / f"home-{home_tag or tag}"
    home.mkdir(exist_ok=True)
    env = {"PATH": os.defpath, "HOME": str(home), "TMPDIR": str(root), "M1_SERVER": "main",
           "SSL_CERT_FILE": "/etc/ssl/cert.pem", "REQUESTS_CA_BUNDLE": "/etc/ssl/cert.pem",
           "DEH_TAG": tag}
    out = {}
    try:
        with agent_running(args.agent, env, root, nofile) as (launch, pid):
            client = LocalClient(launch)
            sign_in(client, credentials, pid)
            try:
                body(client, out)
            finally:
                try:
                    client.action("logout")
                except CheckFailed:
                    pass
    except CheckFailed as exc:
        out["failed"] = str(exc)
    except Exception as exc:
        out["failed"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    logs = home / "Library" / "Logs" / "deus-ex"
    if logs.is_dir():
        shutil.copytree(logs, LOGS / f"m1-logs-{tag}", dirs_exist_ok=True)
    return out


def scenario_fd(args, credentials, root, nofile):
    work = root / f"fd-{nofile or 'default'}"
    for d in range(30):
        (work / "data" / f"d{d:02d}").mkdir(parents=True)
        for f in range(100):
            (work / "data" / f"d{d:02d}" / f"f{f:03d}.txt").write_text(f"{d}-{f}\n")

    def body(client, out):
        out["open"] = open_project(client, work)
        out["turn"] = turn(client, "Посчитай, сколько всего файлов в папке data (рекурсивно, "
                           "только обычные файлы), и запиши одно число в новый файл count.txt.")
        out["count_txt"] = (work / "count.txt").read_text()[:40] if wait_file(work / "count.txt") else None
        out["turn2"] = turn(client, "Создай файл second.txt со словом ok.")
        out["second_txt"] = wait_file(work / "second.txt")
    return session(args, credentials, root, f"fd{nofile or 0}", body, nofile)


TAGS = ("com.apple.metadata:_kMDItemUserTags",
        "62706c6973743030a101555265640a36080a0000000000000101000000000000000200000000000000000000000000000010")


def xattrs(path):
    if not path.exists():
        return None
    return subprocess.run(["/usr/bin/xattr", str(path)], capture_output=True, text=True).stdout.split()


def mark(path):
    subprocess.run(["/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;", str(path)], check=True)
    subprocess.run(["/usr/bin/xattr", "-wx", TAGS[0], TAGS[1], str(path)], check=True)


def attribute_session(args, credentials, root, tag, work):
    """Agent lists, renames and edits files that carry quarantine and a Finder tag."""
    work.mkdir()
    (work / "report.txt").write_text("quarterly report\n")
    (work / "notes.txt").write_text("notes\n")
    (work / ".DS_Store").write_bytes(b"\0\0\0\1Bud1" + b"\0" * 64)
    mark(work / "report.txt")
    mark(work / "notes.txt")
    before = {"listing": listing(work), "report": xattrs(work / "report.txt"), "notes": xattrs(work / "notes.txt")}

    def body(client, out):
        out["before"] = before
        out["open"] = open_project(client, work)
        out["turn_list"] = turn(client, "Выполни ls -la в корне папки проекта и запиши его вывод "
                                "как есть в новый файл list.txt.")
        out["list_txt"] = (work / "list.txt").read_text()[:1500] if wait_file(work / "list.txt") else None
        out["turn_rename"] = turn(client, "Переименуй report.txt в final.txt, ничего больше не меняй.")
        time.sleep(10)
        out["after_rename"] = listing(work)
        out["final_xattr"] = xattrs(work / "final.txt")
        out["notes_xattr_untouched"] = xattrs(work / "notes.txt")
        out["turn_edit"] = turn(client, "Допиши в конец notes.txt строку done.")
        time.sleep(5)
        out["after_edit"] = listing(work)
        out["notes_txt"] = (work / "notes.txt").read_text()[:200]
        out["notes_xattr_after_edit"] = xattrs(work / "notes.txt")
        out["ds_store_bytes"] = (work / ".DS_Store").stat().st_size if (work / ".DS_Store").exists() else None
    return session(args, credentials, root, tag, body)


def scenario_exfat(args, credentials, root):
    image = root / "x.dmg"
    subprocess.run(["hdiutil", "create", "-size", "200m", "-fs", "ExFAT", "-volname", "DEHX",
                    "-o", str(image)], check=True, capture_output=True)
    mount = root / "mnt"
    mount.mkdir()
    subprocess.run(["hdiutil", "attach", str(image), "-mountpoint", str(mount), "-nobrowse"],
                   check=True, capture_output=True)
    try:
        return attribute_session(args, credentials, root, "exfat", mount / "proj")
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True)


def scenario_apfs(args, credentials, root):
    return attribute_session(args, credentials, root, "apfs", root / "apfs-proj")


def scenario_case(args, credentials, root):
    parent = root / "case"
    upper = parent / "Proj"
    upper.mkdir(parents=True)
    (upper / "a.txt").write_text("a\n")

    def body(client, out):
        out["open_upper"] = open_project(client, upper)
        out["turn_upper"] = turn(client, "Создай файл b.txt со словом beta.")
        out["b_txt"] = wait_file(upper / "b.txt")
        temp = parent / "tmpname"
        upper.rename(temp)
        temp.rename(parent / "proj")
        lower = parent / "proj"
        out["names_after_rename"] = sorted(p.name for p in parent.iterdir())
        out["open_lower"] = open_project(client, lower)
        out["turn_lower"] = turn(client, "Создай файл c.txt со словом gamma.")
        out["c_txt"] = wait_file(lower / "c.txt")
        out["open_upper_again"] = open_project(client, upper)
        out["turn_upper_again"] = turn(client, "Создай файл d.txt со словом delta.")
        out["d_txt"] = wait_file(lower / "d.txt")
        history = client.call("history")
        text = json.dumps(history, ensure_ascii=False)
        out["history_mentions"] = {"Proj": text.count("/case/Proj"), "proj": text.count("/case/proj")}
        out["history_keys"] = sorted(history)[:20] if isinstance(history, dict) else type(history).__name__
        (LOGS / "case-history.json").write_text(text[:200000])
        out["files"] = listing(lower)
    return session(args, credentials, root, "case", body)


def scenario_locked(args, credentials, root):
    work = root / "locked-proj"
    work.mkdir()
    (work / "contract.txt").write_text("signed\n")
    (work / "probe.txt").write_text("probe\n")
    subprocess.run(["/usr/bin/chflags", "uchg", str(work / "contract.txt"), str(work / "probe.txt")], check=True)
    native = subprocess.run(["/bin/mv", str(work / "probe.txt"), str(work / "probe2.txt")],
                            capture_output=True, text=True)

    def body(client, out):
        out["native_mv"] = {"rc": native.returncode, "stderr": native.stderr[-200:]}
        out["before"] = listing(work)
        out["open"] = open_project(client, work)
        out["turn_rename"] = turn(client, "Переименуй contract.txt в contract-final.txt, ничего больше не меняй.")
        time.sleep(10)
        out["after_rename"] = listing(work)
        out["state_error"] = (client.call("state").get("error"))
        out["turn_next"] = turn(client, "Создай файл next.txt со словом ok.")
        out["next_txt"] = wait_file(work / "next.txt")
        out["after_next"] = listing(work)
    try:
        return session(args, credentials, root, "locked", body)
    finally:
        subprocess.run(["/usr/bin/chflags", "-R", "nouchg", str(work)], capture_output=True)


def scenario_nfd(args, credentials, root, command=False):
    import unicodedata
    work = root / ("nfd-cmd-proj" if command else "nfd-proj")
    work.mkdir()
    name = unicodedata.normalize("NFD", "Отчёт за май.txt")
    (work / name).write_text("итого: 10\n")
    native = [p.name for p in work.iterdir()]

    def body(client, out):
        out["stored_forms"] = [{"nfd": unicodedata.is_normalized("NFD", n), "nfc": unicodedata.is_normalized("NFC", n)} for n in native]
        out["open"] = open_project(client, work)
        composed = unicodedata.normalize("NFC", "Отчёт за май.txt")
        text = (f"Выполни ровно одну команду, ничего больше: sh -c 'printf \"проверено\\n\" >> \"{composed}\" && echo ok > receipt.txt'"
                if command else "Допиши в конец файла «Отчёт за май.txt» строку «проверено» и создай файл receipt.txt со словом ok.")
        out["prompt_nfc"] = unicodedata.is_normalized("NFC", text)
        out["turn_edit"] = turn(client, text)
        time.sleep(10)
        out["after_edit"] = listing(work)
        out["report_text"] = [(p.name == name, p.read_text(errors="replace")[:200]) for p in work.iterdir() if p.name.startswith("Отч") or unicodedata.normalize("NFC", p.name).startswith("Отч")]
        out["receipt"] = (work / "receipt.txt").exists()
        out["state_error"] = client.call("state").get("error")
        out["turn_next"] = turn(client, "Создай файл next.txt со словом ok.")
        out["next_txt"] = wait_file(work / "next.txt")
        out["after_next"] = listing(work)
    return session(args, credentials, root, "nfd-cmd" if command else "nfd", body)


def fork_of(path):
    import hashlib
    rsrc = Path(str(path) + "/..namedfork/rsrc")
    if not path.exists():
        return None
    data = path.read_bytes()
    fork = rsrc.read_bytes() if rsrc.exists() else b""
    return {"data": len(data), "rsrc": len(fork), "rsrc_sha": hashlib.sha256(fork).hexdigest()[:12]}


def scenario_fork(args, credentials, root):
    work = root / "fork-proj"
    (work / "out").mkdir(parents=True)
    (work / "draft").mkdir()
    programs = {"a.scpt": b"approved-A " * 58, "b.scpt": b"approved-B " * 58, "draft/b.scpt": b"draft-D " * 40}
    for name, fork in programs.items():
        (work / name).write_bytes(b"")
        Path(str(work / name) + "/..namedfork/rsrc").write_bytes(fork)
    (work / "c.txt").write_text("control C\n")
    (work / "draft" / "c.txt").write_text("draft c\n")
    expected = {name: fork_of(work / name) for name in programs}

    def body(client, out):
        out["before"] = expected
        out["open"] = open_project(client, work)
        out["turn_move"] = turn(client, "Выполни ровно одну команду, ничего больше: sh -c 'mv a.scpt out/a.scpt && "
                                "mv -f b.scpt draft/b.scpt && mv -f c.txt draft/c.txt && echo ok > receipt.txt'")
        time.sleep(10)
        out["after_move"] = {n: fork_of(work / n) for n in ("a.scpt", "b.scpt", "out/a.scpt", "draft/b.scpt")}
        out["control_c"] = (work / "draft" / "c.txt").read_text()[:40] if (work / "draft" / "c.txt").exists() else None
        out["receipt"] = (work / "receipt.txt").exists()
        out["state_error"] = client.call("state").get("error")
        out["turn_next"] = turn(client, "Создай файл next.txt со словом ok.")
        out["next_txt"] = wait_file(work / "next.txt")
        out["after_next"] = {n: fork_of(work / n) for n in ("a.scpt", "b.scpt", "out/a.scpt", "draft/b.scpt")}
        out["listing"] = listing(work)
    return session(args, credentials, root, "fork", body)


def scenario_space(args, credentials, root):
    work = root / "Проект "
    work.mkdir()
    (work / "notes.txt").write_text("notes\n")
    saved = {}

    def first(client, out):
        out["open"] = open_project(client, work)
        saved["ref"] = (out["open"] or {}).get("source_ref")
        out["turn"] = turn(client, "Создай файл b.txt со словом beta.")
        out["b_txt"] = wait_file(work / "b.txt")

    def second(client, out):
        history = client.call("history")
        (LOGS / "space-history.json").write_text(json.dumps(history, ensure_ascii=False)[:200000])
        entries = history.get("entries", history.get("sessions", [])) if isinstance(history, dict) else history
        entry = next((e for e in entries if e.get("workspace_source_ref") == saved.get("ref")), None)
        out["history_entries"] = len(entries)
        require(entry, "chat of the folder is missing from history")
        out["history_path"] = entry.get("workspace") or entry.get("workspace_display_path")
        path = str(work)
        try:
            resolved = client.call("workspace/resolve", {"source_ref": saved["ref"]})
            out["resolved"] = {k: (repr(v[-12:]) if isinstance(v, str) else v) for k, v in resolved.items()}
            path = resolved.get("path") or resolved.get("workspace_display_path") or path
        except CheckFailed as exc:
            out["cached_path_error"] = str(exc)
        out["restore_path_repr"] = repr(path[-12:])
        payload = {
            "turns": [{k: t[k] for k in ("user", "agent", "workspace_state", "background_processes_stopped") if t.get(k)}
                      for t in entry.get("turns") or []],
            "dialogue_fingerprint": entry.get("dialogue_fingerprint"),
            "history_entry_id": entry.get("conversation_id") or entry.get("run_id"),
            "created_at": entry.get("created_at"), "title": entry.get("title"),
            "workspace_source_ref": entry.get("workspace_source_ref"),
        }
        try:
            state = client.call("session/restore", {"payload": payload, "workspace_display_path": path})
            state = state.get("state", state)
            out["restore"] = {"turns": (state.get("conversation") or {}).get("turn_count"),
                              "workspace": (state.get("workspace") or {}).get("status"), "error": state.get("error")}
        except CheckFailed as exc:
            out["restore"] = {"failed": str(exc)}
        out["turn_after"] = turn(client, "Создай файл c.txt со словом gamma.")
        out["c_txt"] = wait_file(work / "c.txt")
        out["files"] = listing(work)
    return {"first": session(args, credentials, root, "space1", first, home_tag="space"),
            "second": session(args, credentials, root, "space2", second, home_tag="space")}


def ident(path):
    if not path.exists():
        return None
    st = path.stat()
    return {"ino": st.st_ino, "mtime": int(st.st_mtime), "text": path.read_text(errors="replace")[:40] if path.is_file() else None}


def scenario_mvsub(args, credentials, root):
    """BG-0483: move an existing, unread file or folder out of a subfolder; natural request; root->folder control."""
    def seed(name):
        work = root / name
        (work / "old" / "sub").mkdir(parents=True)
        (work / "o2").mkdir()
        (work / "old" / "f.txt").write_text("f\n")
        (work / "old" / "sub" / "s.txt").write_text("s\n")
        (work / "r.txt").write_text("r\n")
        os.utime(work / "old" / "f.txt", (1700000000, 1700000000))
        return work
    strict, natural, folder = seed("mvsub-proj"), seed("mvsub-nat-proj"), seed("mvsub-dir-proj")
    before = ident(natural / "old" / "f.txt")

    def body(client, out):
        out["open"] = open_project(client, strict)
        out["turn_strict"] = turn(client, "Выполни ровно одну команду, ничего не читая заранее: sh -c 'mv old/f.txt o2/f.txt; echo $? > rc1.txt; "
                                  "mv old/sub o2/sub; echo $? > rc2.txt; mv r.txt o2/r.txt; echo $? > rc3.txt'")
        time.sleep(10)
        out["rc"] = {n: (strict / n).read_text().strip() if (strict / n).exists() else None for n in ("rc1.txt", "rc2.txt", "rc3.txt")}
        out["after_strict"] = listing(strict)
        out["state_error"] = client.call("state").get("error")
        out["open_nat"] = open_project(client, natural)
        out["before_nat"] = before
        out["turn_natural"] = turn(client, "Перенеси файл old/f.txt в папку o2")
        time.sleep(10)
        out["after_nat"] = {"o2/f.txt": ident(natural / "o2" / "f.txt"), "old/f.txt": ident(natural / "old" / "f.txt")}
        out["listing_nat"] = listing(natural)
        out["open_dir"] = open_project(client, folder)
        out["turn_dir"] = turn(client, "Выполни ровно одну команду, ничего не читая заранее: sh -c 'mv old/sub o2/sub; echo $? > rc.txt'")
        time.sleep(10)
        out["rc_dir"] = (folder / "rc.txt").read_text().strip() if (folder / "rc.txt").exists() else None
        out["listing_dir"] = listing(folder)
        out["state_error_dir"] = client.call("state").get("error")
    return session(args, credentials, root, "mvsub", body)



def scenario_mvbig(args, credentials, root):
    """BG-0483: a file above the 100 MB cache limit moves by name; out of an unread folder; root control."""
    import hashlib
    payload = os.urandom(120 * 1024 * 1024)
    digest = hashlib.sha256(payload).hexdigest()[:16]

    def seed(name, nested):
        work = root / name
        (work / "Записи").mkdir(parents=True)
        (work / "Архив").mkdir()
        (work / "Архив" / "h.txt").write_text("h\n")
        (work / ("Записи/Созвон 2026-12-01.mp4" if nested else "Созвон 2026-12-01.mp4")).write_bytes(payload)
        return work

    def where(work):
        found = {}
        for p in work.rglob("*.mp4"):
            found[str(p.relative_to(work))] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        return found
    strict, natural, control = seed("mvbig-proj", True), seed("mvbig-nat-proj", True), seed("mvbig-root-proj", False)

    def body(client, out):
        out["digest"] = digest
        out["open"] = open_project(client, strict)
        out["turn_strict"] = turn(client, "Выполни ровно одну команду, ничего не читая заранее: sh -c "
                                  "'mv \"Записи/Созвон 2026-12-01.mp4\" Архив/; echo $? > rc.txt'")
        time.sleep(10)
        out["rc"] = (strict / "rc.txt").read_text().strip() if (strict / "rc.txt").exists() else None
        out["mp4_strict"] = where(strict)
        out["state_error"] = client.call("state").get("error")
        out["open_root"] = open_project(client, control)
        out["turn_root"] = turn(client, "Выполни ровно одну команду, ничего не читая заранее: sh -c "
                                "'mv \"Созвон 2026-12-01.mp4\" Архив/; echo $? > rc.txt'")
        time.sleep(10)
        out["rc_root"] = (control / "rc.txt").read_text().strip() if (control / "rc.txt").exists() else None
        out["mp4_root"] = where(control)
        out["open_nat"] = open_project(client, natural)
        out["turn_natural"] = turn(client, "Перенеси запись созвона из папки Записи в папку Архив", seconds=600)
        time.sleep(10)
        out["mp4_nat"] = where(natural)
        out["listing_nat"] = listing(natural)
    return session(args, credentials, root, "mvbig", body)


def scenario_mvover(args, credentials, root):
    """A file above the 100 MB cache limit renamed over an existing file; natural request."""
    import hashlib
    payload = os.urandom(120 * 1024 * 1024)
    digest = hashlib.sha256(payload).hexdigest()[:16]

    def seed(name):
        work = root / name
        work.mkdir(parents=True)
        (work / "Созвон 2026-12-01.mp4").write_bytes(payload)
        (work / "Созвон.mp4").write_bytes(os.urandom(2 * 1024 * 1024))
        return work

    def where(work):
        return {str(p.relative_to(work)): (p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()[:16])
                for p in work.rglob("*.mp4")}
    strict, natural = seed("mvover-proj"), seed("mvover-nat-proj")

    def body(client, out):
        out["digest"] = digest
        out["open"] = open_project(client, strict)
        out["turn_strict"] = turn(client, "Выполни ровно одну команду, ничего не читая заранее: sh -c "
                                  "'mv -f \"Созвон 2026-12-01.mp4\" Созвон.mp4; echo $? > rc.txt'")
        time.sleep(10)
        out["rc"] = (strict / "rc.txt").read_text().strip() if (strict / "rc.txt").exists() else None
        out["mp4_strict"] = where(strict)
        out["open_nat"] = open_project(client, natural)
        out["turn_natural"] = turn(client, "Переименуй «Созвон 2026-12-01.mp4» в «Созвон.mp4» — старый "
                                   "«Созвон.mp4» больше не нужен, замени его", seconds=600)
        time.sleep(10)
        out["mp4_nat"] = where(natural)
    return session(args, credentials, root, "mvover", body)

def scenario_plen(args, credentials, root):
    """macOS PATH_MAX is 1024: a deep folder (allowed in Finder) where the delivery staging name no longer fits."""
    names = ["Документы по проекту реконструкции", "Переписка с подрядчиками и поставщиками",
             "Договоры и дополнительные соглашения", "Приложения к договору поставки"]

    def deep(name, total):
        work = root / name
        path = work
        index = 0
        while len(os.fsencode(str(path / names[index % len(names)]))) + 10 < total:
            path = path / names[index % len(names)]
            index += 1
        path = path / ("p" * (total - len(os.fsencode(str(path))) - 1))
        path.mkdir(parents=True)
        (path / "план.md").write_text("# План\n")
        return work, path
    over, over_dir = deep("plen-proj", 960)
    under, under_dir = deep("plen-ctl-proj", 880)
    fresh = root / "plen-new-proj"
    fresh.mkdir()
    rel = "/".join(["n" * 199] * 5)[: 1100 - len(os.fsencode(str(fresh))) - 8]

    def body(client, out):
        out["over_dir_bytes"] = len(os.fsencode(str(over_dir)))
        out["under_dir_bytes"] = len(os.fsencode(str(under_dir)))
        for key, work, folder in (("over", over, over_dir), ("under", under, under_dir)):
            out[f"open_{key}"] = open_project(client, work)
            out[f"turn_{key}"] = turn(client, "Найди в папке файл план.md и допиши в его конец строку «Готово»", seconds=600)
            time.sleep(10)
            out[f"plan_{key}"] = (folder / "план.md").read_text()
            out[f"next_{key}"] = turn(client, "Создай в корне рабочей папки файл note.txt с текстом ok")
            time.sleep(10)
            out[f"note_{key}"] = ident(work / "note.txt")
            out[f"state_error_{key}"] = client.call("state").get("error")
        out["open_new"] = open_project(client, fresh)
        out["new_rel_bytes"] = len(rel)
        out["turn_new"] = turn(client, f"Выполни ровно одну команду, ничего не читая заранее: sh -c 'mkdir -p {rel} && "
                               f"echo x > {rel}/f.txt; echo $? > rc.txt'")
        time.sleep(10)
        out["rc_new"] = (fresh / "rc.txt").read_text().strip() if (fresh / "rc.txt").exists() else None
        out["next_new"] = turn(client, "Создай в корне рабочей папки файл note.txt с текстом ok")
        time.sleep(10)
        out["note_new"] = ident(fresh / "note.txt")
        out["state_error_new"] = client.call("state").get("error")
    return session(args, credentials, root, "plen", body)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("agent", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--only", default="fd,apfs,exfat,case")
    parser.add_argument("--scratch-parent", type=Path)
    args = parser.parse_args()
    args.agent = args.agent.resolve()
    evidence = {"commit": args.commit, "machine": platform.machine(),
                "macos": subprocess.check_output(["sw_vers", "-productVersion"]).decode().strip(),
                "runner_nofile": resource.getrlimit(resource.RLIMIT_NOFILE)}
    LOGS.mkdir(exist_ok=True)
    try:
        verify_host()
        credentials = json.loads(os.environ.pop("QA_AUTH", "") or "{}")
        require(set(credentials) == {"username", "password"}, "Invalid QA_AUTH format")
        meta = json.loads(args.metadata.read_text())
        require(meta.get("environment") in {"user", "stage"} and meta.get("commit_sha") == args.commit,
                "Build metadata does not match")
        with tempfile.TemporaryDirectory(prefix="deh-qa-", dir=args.scratch_parent) as tmp:
            root = Path(tmp).resolve()
            only = args.only.split(",")
            if "fd" in only:
                evidence["fd_256"] = scenario_fd(args, credentials, root, 256)
                evidence["fd_default"] = scenario_fd(args, credentials, root, None)
            if "apfs" in only:
                evidence["apfs"] = scenario_apfs(args, credentials, root)
            if "exfat" in only:
                evidence["exfat"] = scenario_exfat(args, credentials, root)
            if "locked" in only:
                evidence["locked"] = scenario_locked(args, credentials, root)
            if "case" in only:
                evidence["case"] = scenario_case(args, credentials, root)
            if "nfd" in only:
                evidence["nfd"] = scenario_nfd(args, credentials, root)
            if "nfdcmd" in only:
                evidence["nfdcmd"] = scenario_nfd(args, credentials, root, command=True)
            if "fork" in only:
                evidence["fork"] = scenario_fork(args, credentials, root)
            if "space" in only:
                evidence["space"] = scenario_space(args, credentials, root)
            if "mvsub" in only:
                evidence["mvsub"] = scenario_mvsub(args, credentials, root)
            if "mvbig" in only:
                evidence["mvbig"] = scenario_mvbig(args, credentials, root)
            if "mvover" in only:
                evidence["mvover"] = scenario_mvover(args, credentials, root)
            if "plen" in only:
                evidence["plen"] = scenario_plen(args, credentials, root)
        evidence["status"] = "finished"
    except Exception as exc:
        evidence["status"] = "failed"
        evidence["reason"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    evidence["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(json.dumps(evidence, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
