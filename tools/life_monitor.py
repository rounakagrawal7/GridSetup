"""Poll a running GRID Life session, stop it at a cycle limit, and record the run."""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / "run" / "api_token"
BASE_URL = "http://127.0.0.1:8771"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def request(method: str, path: str, token: str, body=None):
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.request(
        method,
        f"{BASE_URL}{path}",
        headers=headers,
        json=body,
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


def max_cycle(events) -> int:
    value = 0
    for line in events or []:
        match = re.match(r"^Cycle (\d+)$", str(line).strip())
        if match:
            value = max(value, int(match.group(1)))
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-cycles", type=int, default=10)
    parser.add_argument("--interval", type=int, default=15)
    parser.add_argument("--timeout", type=int, default=5400)
    args = parser.parse_args()

    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    started = time.time()
    initial = request("GET", "/api/v1/life/status", token)
    if not initial.get("running"):
        print("Life is not running; nothing to monitor.")
        return 1
    print(f"Monitoring Life from {now()} until cycle {args.max_cycles}.")

    seen = 0
    last_cycle = 0
    last = initial
    stopped = False
    timed_out = False
    while True:
        status = request("GET", "/api/v1/life/status", token)
        last = status
        events = status.get("events") or []
        if len(events) < seen:
            seen = 0
        for line in events[seen:]:
            print(line)
        seen = len(events)
        cycle = max_cycle(events)
        if cycle and cycle != last_cycle:
            print(f"[monitor] max cycle: {cycle}")
            last_cycle = cycle
        if cycle >= args.max_cycles:
            print(f"[monitor] cycle {args.max_cycles} reached; stopping life.")
            request("POST", "/api/v1/life/stop", token, {})
            stopped = True
            break
        if not status.get("running"):
            print("[monitor] Life stopped before the cycle target.")
            break
        if time.time() - started > args.timeout:
            print("[monitor] timeout; stopping life for a partial report.")
            timed_out = True
            request("POST", "/api/v1/life/stop", token, {})
            stopped = True
            break
        time.sleep(max(5, args.interval))

    deadline = time.time() + 180
    while stopped and time.time() < deadline:
        status = request("GET", "/api/v1/life/status", token)
        last = status
        if not status.get("running"):
            break
        time.sleep(5)

    final = request("GET", "/api/v1/life/status", token)
    events = final.get("events") or []
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    report = {
        "started_at": initial.get("started_at") or "",
        "finished_at": now(),
        "max_cycles": args.max_cycles,
        "reached_cycle": max_cycle(events),
        "timed_out": timed_out,
        "stopped": stopped,
        "status": final.get("status"),
        "running": final.get("running"),
        "goal": final.get("goal"),
        "error": final.get("error"),
        "events": events,
        "status_text": final.get("status_text") or "",
        "goals_text": final.get("goals_text") or "",
        "diary_text": final.get("diary_text") or "",
    }
    json_path = log_dir / f"life-run-{stamp}.json"
    log_path = log_dir / f"life-run-{stamp}.log"
    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    log_path.write_text("\n".join(events) + "\n", encoding="utf-8")
    print(f"[monitor] report: {json_path}")
    print(f"[monitor] feed: {log_path}")
    print(f"[monitor] reached cycle {report['reached_cycle']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
