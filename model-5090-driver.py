#!/usr/bin/env python3
"""Native Basalt stdin/stdout driver for the Mistral 5 Nano stable/burst runs.

The engine is driven only through its documented line protocol: startup emits
INFO fields followed by READY, each request is a GEN command on stdin, decoded
tokens arrive as T lines, and the request ends with DONE.  The driver copies
stdout byte for byte into the transcript, checks every returned token ID
against the expected greedy output for that prompt, and records startup,
prompt, and decode time separately.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import time

COMMON = [
    "--serve", "--gpu", "0", "--max-context", "2048", "--max-running", "1",
    "--spec", "0", "--diag-tier-frozen", "--diag-tier-ram", "160",
    "--diag-tier-vram", "24", "--conversation-cache-mib", "0",
    "--prompt-cache", "0", "--pool-workers", "15", "--reproducible",
]
MODEL = "/models/mistral5-nano-preview-mxfp4.basalt"
BIN = {
    "baseline": "/opt/basalt/pr3997/base/bin/basalt",
    "candidate": "/opt/basalt/pr3997/candidate/bin/basalt",
}


def field(words, name):
    for w in words:
        if w.startswith(name + "="):
            return int(w.split("=", 1)[1])
    return None


def request_order(cases, workload, round_no):
    key = "stable" if workload == "stable" else "burst"
    items = cases[key]
    if workload == "burst":
        k = (round_no - 1) % len(items)
        items = items[k:] + items[:k]
    return items


def wait_ready(proc, out, startup_info):
    while True:
        raw = proc.stdout.readline()
        if not raw:
            raise RuntimeError("engine exited before READY")
        out.write(raw)
        line = raw.decode("utf-8").rstrip("\n")
        startup_info.append(line)
        if line.startswith("INFO "):
            continue
        if line == "READY 2048 stop":
            return startup_info
        raise RuntimeError("unexpected startup line: " + line)


def one_request(proc, out, prompt_ids, expected_ids, max_new):
    cmd = "GEN %d temperature=0 %s" % (max_new, ",".join(str(i) for i in prompt_ids))
    proc.stdin.write((cmd + "\n").encode())
    proc.stdin.flush()
    actual = []
    while True:
        raw = proc.stdout.readline()
        if not raw:
            raise RuntimeError("engine exited before DONE")
        out.write(raw)
        line = raw.decode("utf-8").rstrip("\n")
        if line.startswith("T "):
            actual.append(int(line.split()[1]))
        elif line.startswith("DONE "):
            f = line.split()
            done = {
                "generated": int(f[1]), "prompt_tokens": int(f[2]),
                "prompt_ms": float(f[3]), "decode_ms": float(f[4]),
                "finish": f[5], "accepted": int(f[6]), "offered": int(f[7]),
                "reused": int(f[8]), "hits": int(f[9]), "lookups": int(f[10]),
                "ram_blobs": int(f[11]), "file_blobs": int(f[12]),
                "file_mb": float(f[13]), "read_tokens": int(f[14]),
                "offloaded": int(f[15]), "windows": int(f[16]),
                "read_ms": float(f[17]),
            }
            return cmd, actual, done
        elif line.startswith("ERR "):
            raise RuntimeError(line)
        elif line.startswith("REUSED ") or line.startswith("INFO ") or line.startswith("STATS"):
            continue


def utc_now():
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def run(args):
    cases = json.load(open(args.cases))
    placement = None
    engine_version = None
    startup_info = []
    request_records = []
    token_records = []
    utc_start = utc_now()
    t0 = time.monotonic()
    command = [BIN[args.arm], "--model", MODEL] + COMMON
    binary_sha256 = hashlib.sha256(open(BIN[args.arm], "rb").read()).hexdigest()
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)
    os.makedirs(os.path.dirname(args.transcript), exist_ok=True)
    with open(args.transcript, "wb") as out:
        wait_ready(proc, out, startup_info)
        startup_ms = round((time.monotonic() - t0) * 1000.0, 3)
        for line in startup_info:
            if line.startswith("INFO ") and " engine=" in line:
                engine_version = line.rsplit("engine=", 1)[1].strip()
            if "expert_slots=" in line:
                w = line.split()
                placement = {
                    "expert_slots": field(w, "expert_slots"),
                    "expert_slots_primary": field(w, "expert_slots_primary"),
                    "ram_experts_mib": field(w, "ram_experts_mib"),
                    "spill_experts": field(w, "spill_experts"),
                    "spill_total": field(w, "spill_total"),
                    "spill_bytes": field(w, "spill_bytes"),
                }
        for idx, item in enumerate(request_order(cases, args.workload, args.round)):
            cmd, actual, done = one_request(proc, out, item["input"], item["output"], args.max_new)
            matched = actual == item["output"]
            request_records.append({
                "request_index": idx, "prompt_id": item["id"], "command": cmd,
                "generated": done["generated"], "prompt_ms": done["prompt_ms"],
                "decode_ms": done["decode_ms"], "file_blobs": done["file_blobs"],
                "hits": done["hits"], "lookups": done["lookups"],
                "offloaded": done["offloaded"], "windows": done["windows"],
                "read_ms": done["read_ms"], "token_match": matched,
                "actual_sha256": hashlib.sha256(",".join(map(str, actual)).encode()).hexdigest(),
            })
            token_records.append({
                "workload": args.workload, "round": args.round, "slot": args.slot,
                "arm": args.arm, "run_id": args.run_id, "pid": proc.pid,
                "request_index": idx, "prompt_id": item["id"], "command": cmd,
                "expected": item["output"], "actual": actual, "match": matched,
            })
        proc.stdin.write(b"QUIT\n")
        proc.stdin.close()
        proc.wait(timeout=120)
        utc_end = utc_now()
        out.write(b"")  # stdout stream is copied as read; no bytes are edited
    for rec in token_records:
        with open(args.token_comparison, "a") as tf:
            tf.write(json.dumps(rec, separators=(",", ":")) + "\n")
    summary = {
        "run_id": args.run_id, "workload": args.workload, "round": args.round,
        "slot": args.slot, "arm": args.arm, "pid": proc.pid, "exit": proc.returncode,
        "command": " ".join(command), "utc_start": utc_start, "utc_end": utc_end,
        "binary_sha256": binary_sha256, "engine_version": engine_version,
        "startup_ms": startup_ms,
        "prompt_ms": round(sum(r["prompt_ms"] for r in request_records), 3),
        "decode_ms": round(sum(r["decode_ms"] for r in request_records), 3),
        "generated_tokens": sum(r["generated"] for r in request_records),
        "matched_tokens": sum(r["generated"] for r in request_records if r["token_match"]),
        "placement": placement, "unbuffered_reads": sum(r["file_blobs"] for r in request_records),
        "requests": request_records, "transcript": args.transcript,
    }
    with open(args.summary_log, "a") as lf:
        lf.write(json.dumps(summary, separators=(",", ":")) + "\n")
        lf.flush()
    print(json.dumps(summary, separators=(",", ":")))
    return 0 if proc.returncode == 0 and summary["matched_tokens"] == summary["generated_tokens"] else 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arm", required=True, choices=["baseline", "candidate"])
    p.add_argument("--workload", required=True, choices=["stable", "burst"])
    p.add_argument("--round", type=int, required=True)
    p.add_argument("--slot", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--cases", required=True)
    p.add_argument("--transcript", required=True)
    p.add_argument("--token-comparison", required=True)
    p.add_argument("--summary-log", required=True)
    p.add_argument("--max-new", type=int, default=96)
    raise SystemExit(run(p.parse_args()))


if __name__ == "__main__":
    main()
