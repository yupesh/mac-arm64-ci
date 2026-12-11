"""Check the diagnostics page backend (BG-0416, BG-0417, BG-0418) with a packaged user M1 on an ARM runner.

    python3 arm_diag.py /path/to/m1-agent /path/to/user/m1-build.json --commit <sha>

QA_AUTH as in arm_stage_turn.py. The heavy regex runs only against the local
M1 journal (service m1), so the deployment's servers are not loaded by it.
Standard output is one JSON receipt.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib import error, request

from arm_stage_turn import (CheckFailed, LocalClient, output, require, run_turn, running_agent,
                            sign_in, verify_host, verify_volume)

HEAVY = ".*щ|.*ж|.*ф|.*ъ|.*э|.*ю|.*б|.*ь|.*т|.*и|.*м|.*с|.*ч|.*я|.*ё"
SERVICES = ("", "m1", "m2", "m3", "m4", "m7", "m8")


class SlowClient(LocalClient):
    """LocalClient with a long timeout for scans that take minutes."""

    def call(self, path, body=None, timeout=900):
        headers = {"Content-Type": "application/json"}
        if self.csrf:
            headers["X-M1-CSRF"] = self.csrf
        payload = None if body is None else json.dumps(body).encode()
        try:
            with self.opener.open(request.Request(self.base + path, data=payload, headers=headers),
                                  timeout=timeout) as response:
                return json.load(response)
        except error.HTTPError as exc:
            detail = ""
            try:
                detail = json.load(exc).get("error", {}).get("code", "")
            except Exception:
                pass
            raise CheckFailed(f"M1 {path} returned HTTP {exc.code} {detail}") from None


def query(client, **filters):
    values = {"limit": 200, **{k: v for k, v in filters.items() if v not in ("", None)}}
    started = time.monotonic()
    logs = client.action("query_diagnostics", **values)["diagnostic_logs"]
    return logs, round(time.monotonic() - started, 2)


def cpu_seconds(pid):
    text = output("/bin/ps", "-o", "time=", "-p", str(pid)).decode().strip()
    parts = [float(p) for p in re.split("[:]", text.replace("-", ":"))]
    total = 0.0
    for part in parts:
        total = total * 60 + part
    return round(total, 1)


def service_lists(client, evidence):
    rows = {}
    for service in SERVICES:
        logs, seconds = query(client, service=service)
        sources = sorted(s["service"] for s in logs["sources"])
        rows[service or "all"] = {"total": logs["total"], "sources": sources, "seconds": seconds,
                                  "ui_options": sorted(set(sources) | {"m3", "m4"})}
    evidence["bg0418"] = rows
    evidence["bg0417"] = {s: rows[s]["total"] for s in ("m2", "m3", "m4")}


def flood(client, count):
    def one(_):
        try:
            client.call("history", timeout=60)
            return 1
        except Exception:
            return 0
    with ThreadPoolExecutor(8) as pool:
        return sum(pool.map(one, range(count)))


def heavy_scan(client, pid, evidence, count):
    sent = flood(client, count)
    base, _ = query(client, service="m1")
    result = {"history_requests": sent, "m1_records": base["total"]}
    for name, pattern in (("control", "щ"), ("heavy", HEAVY)):
        latencies = []
        done = threading.Event()

        def probe():
            while not done.wait(2):
                started = time.monotonic()
                try:
                    client.call("history", timeout=120)
                    latencies.append(round(time.monotonic() - started, 2))
                except Exception:
                    latencies.append(-1)
        thread = threading.Thread(target=probe, daemon=True)
        cpu_before = cpu_seconds(pid)
        thread.start()
        try:
            logs, seconds = query(client, service="m1", query=pattern, query_mode="regex")
            outcome = logs["total"]
        except Exception as exc:
            seconds, outcome = None, str(exc) or type(exc).__name__
        done.set()
        thread.join(130)
        result[name] = {"seconds": seconds, "total": outcome,
                        "cpu_seconds": round(cpu_seconds(pid) - cpu_before, 1),
                        "history_latency_max": max(latencies, default=None),
                        "history_latency_n": len(latencies)}
    idle = []
    for _ in range(5):
        started = time.monotonic()
        client.call("history", timeout=60)
        idle.append(round(time.monotonic() - started, 3))
    result["history_latency_idle"] = idle
    evidence["bg0416"] = result


def check(args, evidence):
    raw_auth = os.environ.pop("QA_AUTH", "")
    verify_host()
    credentials = json.loads(raw_auth or "{}")
    require(set(credentials) == {"username", "password"}, "Invalid QA_AUTH format")
    agent, metadata = args.agent.resolve(), args.metadata.resolve()
    meta = json.loads(metadata.read_text())
    require(meta.get("environment") == "user" and meta.get("commit_sha") == args.commit,
            "Build metadata does not match")
    with tempfile.TemporaryDirectory(prefix="deh-qa-", dir=args.scratch_parent) as tmp:
        root = Path(tmp).resolve()
        work, home = root / "project", root / "home"
        work.mkdir()
        home.mkdir()
        verify_volume(work)
        env = {"PATH": os.defpath, "HOME": str(home), "TMPDIR": str(root), "M1_SERVER": "main",
               "SSL_CERT_FILE": "/etc/ssl/cert.pem", "REQUESTS_CA_BUNDLE": "/etc/ssl/cert.pem"}
        evidence.update(arch="arm64", macos=subprocess.check_output(["sw_vers", "-productVersion"])
                        .decode().strip(), commit=args.commit)
        with running_agent(agent, env, root) as (launch, pid):
            client = SlowClient(launch)
            sign_in(client, credentials, pid)
            evidence["sso"] = "authenticated"
            try:
                turn = {}
                try:
                    run_turn(client, work, turn)
                    turn["status"] = "succeeded"
                except CheckFailed as exc:
                    turn["status"] = str(exc)
                evidence["turn"] = {k: turn[k] for k in ("status", "run_id") if k in turn}
                time.sleep(5)
                service_lists(client, evidence)
                heavy_scan(client, pid, evidence, args.flood)
            finally:
                client.action("logout")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("agent", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--flood", type=int, default=9000, help="history requests to grow the M1 journal")
    parser.add_argument("--scratch-parent", type=Path)
    evidence = {"status": "failed"}
    try:
        check(parser.parse_args(), evidence)
        evidence["status"] = "passed"
    except CheckFailed as exc:
        evidence["reason"] = str(exc)
    except (Exception, KeyboardInterrupt) as exc:
        evidence["reason"] = type(exc).__name__ + ": " + str(exc)[:200]
    evidence["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(json.dumps(evidence, ensure_ascii=False))
    return 0 if evidence["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
