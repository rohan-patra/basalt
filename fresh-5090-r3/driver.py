#!/usr/bin/env python3
"""Native Basalt stdin/stdout capture driver.

Each invocation owns one new run directory and writes its raw stdout, stdin,
stderr, process metadata, monotonic timing sidecar and summary row. Existing
files are never appended or overwritten: run directories and sidecars use
exclusive creation, while the shared log and token comparison are appended by
the serial parent runner only after a run completes.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

INFO_COMMIT = re.compile(r"^INFO commit=(\S+)\s*$")
INFO_ENGINE = re.compile(r"\bengine=(\S+)\s*$")
COMMON = [
    "--serve", "--gpu", "0", "--max-context", "2048", "--max-running", "1",
    "--spec", "0", "--diag-tier-frozen", "--diag-tier-ram", "160",
    "--diag-tier-vram", "24", "--conversation-cache-mib", "0",
    "--prompt-cache", "0", "--pool-workers", "15", "--reproducible",
]
MODEL = "/models/mistral5-nano-preview-mxfp4.basalt"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def utc_now():
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def field(words, name):
    for w in words:
        if w.startswith(name + "="):
            return int(w.split("=", 1)[1])
    return None


def request_order(cases, workload, round_no):
    items = cases[workload]
    if workload == "burst":
        k = (round_no - 1) % len(items)
        items = items[k:] + items[:k]
    return items


def proc_identity(pid, exe_path, binary_sha256):
    stat = Path(f"/proc/{pid}/stat").read_text()
    # field 22 is starttime; comm may contain spaces/parens, so split after ')'
    ticks = int(stat.rsplit(") ", 1)[1].split()[19])
    exe = os.readlink(f"/proc/{pid}/exe")
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return {
        "pid": pid, "exe": exe, "exe_sha256": sha256_file(exe),
        "expected_binary": exe_path, "expected_binary_sha256": binary_sha256,
        "start_ticks": ticks, "boot_id": boot_id,
    }


def wait_ready(proc, out, startup_info, ready_deadline):
    while True:
        if time.monotonic_ns() > ready_deadline:
            raise RuntimeError("timeout waiting for READY")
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


def one_request(proc, out, stdin_log, prompt_ids, expected_ids, max_new):
    cmd = "GEN %d temperature=0 %s" % (max_new, ",".join(str(i) for i in prompt_ids))
    payload = (cmd + "\n").encode()
    proc.stdin.write(payload)
    stdin_log.write(payload)
    stdin_log.flush()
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


def run(args):
    root = Path(args.manifest).resolve().parent
    manifest = json.loads(Path(args.manifest).read_text())
    plan = next(x for x in manifest["run_plan"] if x["run_id"] == args.run_id)
    arm, workload, round_no, slot = plan["arm"], plan["workload"], plan["round"], plan["slot"]
    prompts_path = root / manifest["files"]["prompts"]["path"]
    cases = json.loads(prompts_path.read_text())
    build = manifest["builds"][arm]
    binary = build["binary"]
    binary_sha256 = sha256_file(binary)
    if binary_sha256 != build["binary_sha256"]:
        raise RuntimeError("binary hash differs from preregistered manifest")
    run_dir = root / "runs" / args.run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    stdout_path = run_dir / "stdout"
    stdin_path = run_dir / "stdin"
    stderr_path = run_dir / "stderr"
    command = [binary, "--model", MODEL] + COMMON
    engine_version = None
    commit = None
    placement = None
    startup_info = []
    request_records = []
    token_records = []
    events = []
    utc_start = utc_now()
    boot_ticks = time.monotonic_ns()
    events.append({"event": "spawn", "mono_ns": boot_ticks, "utc": utc_start})
    with open(stdout_path, "xb") as out, open(stdin_path, "xb") as stdin_log, open(stderr_path, "xb") as err:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, bufsize=0)
        identity = proc_identity(proc.pid, binary, binary_sha256)
        with open(run_dir / "proc.json", "x") as pf:
            json.dump(identity, pf, separators=(",", ":"))
            pf.write("\n")
        ready_deadline = time.monotonic_ns() + 60_000_000_000
        wait_ready(proc, out, startup_info, ready_deadline)
        ready_ticks = time.monotonic_ns()
        events.append({"event": "ready", "mono_ns": ready_ticks, "utc": utc_now()})
        startup_ms = round((ready_ticks - boot_ticks) / 1_000_000.0, 3)
        for line in startup_info:
            if line.startswith("INFO "):
                if (m := INFO_COMMIT.match(line)):
                    commit = m.group(1)
                if (m := INFO_ENGINE.search(line)):
                    engine_version = m.group(1)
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
        for idx, item in enumerate(request_order(cases, workload, round_no)):
            send_ns = time.monotonic_ns()
            cmd, actual, done = one_request(proc, out, stdin_log, item["input"], item["output"], args.max_new)
            done_ns = time.monotonic_ns()
            events.append({"event": "request", "index": idx, "send_ns": send_ns, "mono_ns": done_ns, "done_ns": done_ns, "duration_ms": round((done_ns - send_ns) / 1e6, 3)})
            matched = actual == item["output"]
            request_records.append({
                "request_index": idx, "prompt_id": item["id"], "command": cmd,
                "generated": done["generated"], "prompt_ms": done["prompt_ms"],
                "decode_ms": done["decode_ms"], "file_blobs": done["file_blobs"],
                "hits": done["hits"], "lookups": done["lookups"], "ram_blobs": done["ram_blobs"],
                "offloaded": done["offloaded"], "windows": done["windows"],
                "read_ms": done["read_ms"], "token_match": matched,
                "actual_sha256": hashlib.sha256(",".join(map(str, actual)).encode()).hexdigest(),
            })
            token_records.append({
                "run_id": args.run_id, "pid": proc.pid, "request_index": idx,
                "prompt_id": item["id"], "expected": item["output"], "actual": actual,
                "match": matched,
            })
        quit_payload = b"QUIT\n"
        proc.stdin.write(quit_payload)
        stdin_log.write(quit_payload)
        stdin_log.flush()
        proc.stdin.close()
        proc.wait(timeout=120)
        utc_end = utc_now()
        events.append({"event": "exit", "mono_ns": time.monotonic_ns(), "utc": utc_end})
    stream_hash = lambda p: {"sha256": sha256_file(p), "bytes": p.stat().st_size}
    streams = {"stdout": stream_hash(stdout_path), "stdin": stream_hash(stdin_path), "stderr": stream_hash(stderr_path)}
    with open(run_dir / "timing.json", "x") as tf:
        json.dump({"clock": "CLOCK_MONOTONIC", "boot_id": identity["boot_id"], "events": events}, tf, separators=(",", ":"))
        tf.write("\n")
    with open(run_dir / "hashes.json", "x") as hf:
        json.dump(streams, hf, separators=(",", ":"))
        hf.write("\n")
    summary = {
        "run_id": args.run_id, "workload": workload, "round": round_no,
        "slot": slot, "arm": arm, "pid": proc.pid, "exit": proc.returncode,
        "command": " ".join(command), "utc_start": utc_start, "utc_end": utc_end,
        "driver_sha256": manifest["files"]["driver"]["sha256"],
        "binary_sha256": binary_sha256, "engine_version": engine_version, "commit": commit,
        "boot_id": identity["boot_id"], "proc_start_ticks": identity["start_ticks"],
        "streams": streams, "startup_ms": startup_ms,
        "prompt_ms": round(sum(r["prompt_ms"] for r in request_records), 3),
        "decode_ms": round(sum(r["decode_ms"] for r in request_records), 3),
        "generated_tokens": sum(r["generated"] for r in request_records),
        "matched_tokens": sum(r["generated"] for r in request_records if r["token_match"]),
        "placement": placement, "unbuffered_reads": sum(r["file_blobs"] for r in request_records),
        "requests": request_records, "run_dir": str(run_dir.relative_to(root)),
    }
    with open(args.summary_log, "a") as lf:
        lf.write(json.dumps(summary, separators=(",", ":")) + "\n")
        lf.flush()
    with open(args.token_comparison, "a") as tf:
        for rec in token_records:
            tf.write(json.dumps(rec, separators=(",", ":")) + "\n")
        tf.flush()
    print(json.dumps(summary, separators=(",", ":")))
    return 0 if proc.returncode == 0 and summary["matched_tokens"] == summary["generated_tokens"] else 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--summary-log", required=True)
    p.add_argument("--token-comparison", required=True)
    p.add_argument("--max-new", type=int, default=96)
    raise SystemExit(run(p.parse_args()))


if __name__ == "__main__":
    main()
