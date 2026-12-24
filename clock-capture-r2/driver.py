#!/usr/bin/env python3
"""Native Basalt stdin/stdout driver for one short independent request.

All event timestamps are raw time.monotonic_ns() integers. UTC strings keep
microsecond precision. Engine stderr is redirected byte for byte into
run_dir/stderr, and every write/flush and stdout.readline() is bracketed by
raw monotonic samples in run_dir/read_samples.jsonl. A CLOCK_MONOTONIC
clock_getres probe and 64 repeated clock samples are written to
clock_resolution.json before the child starts.
"""
import argparse
import ctypes
import ctypes.util
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CLOCK_MONOTONIC = 1
COMMON = [
    "--serve", "--gpu", "0", "--max-context", "2048", "--max-running", "1",
    "--spec", "0", "--diag-tier-frozen", "--diag-tier-ram", "160",
    "--diag-tier-vram", "24", "--conversation-cache-mib", "0",
    "--prompt-cache", "0", "--pool-workers", "15", "--reproducible",
]
INFO_COMMIT = re.compile(r"^INFO commit=(\S+)\s*$")
INFO_ENGINE = re.compile(r"\bengine=(\S+)\s*$")


class Timespec(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def stream_entry(path):
    return {"sha256": sha256_file(path), "bytes": os.path.getsize(path)}


def probe_clock(root):
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    ts = Timespec()
    if libc.clock_getres(CLOCK_MONOTONIC, ctypes.byref(ts)) != 0:
        raise OSError(ctypes.get_errno(), "clock_getres failed")
    info = time.get_clock_info("monotonic")
    samples = [time.monotonic_ns() for _ in range(64)]
    out = {
        "clock": "CLOCK_MONOTONIC",
        "clock_getres_ns": ts.tv_sec * 1_000_000_000 + ts.tv_nsec,
        "python_time_get_clock_info": {
            "resolution": info.resolution,
            "monotonic": info.monotonic,
            "adjusted": info.adjusted,
            "implementation": info.implementation,
        },
        "samples_ns": samples,
    }
    with open(os.path.join(root, "clock_resolution.json"), "w") as f:
        json.dump(out, f, indent=2)
        f.write("\n")


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def proc_start_ticks(pid):
    stat = Path(f"/proc/{pid}/stat").read_text()
    return int(stat.rsplit(") ", 1)[1].split()[19])


def field(words, name):
    for w in words:
        if w.startswith(name + "="):
            return int(w.split("=", 1)[1])
    return None


def parse_done(line):
    f = line.split()
    if len(f) != 18 or f[0] != "DONE":
        raise RuntimeError("unexpected DONE line: " + line)
    return {
        "generated": int(f[1]), "prompt_tokens": int(f[2]),
        "prompt_ms": float(f[3]), "decode_ms": float(f[4]),
        "finish": f[5], "accepted": int(f[6]), "offered": int(f[7]),
        "reused": int(f[8]), "hits": int(f[9]), "lookups": int(f[10]),
        "ram_blobs": int(f[11]), "file_blobs": int(f[12]),
        "file_mb": float(f[13]), "read_tokens": int(f[14]),
        "offloaded": int(f[15]), "windows": int(f[16]),
        "read_ms": float(f[17]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--workload", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--max-tokens", type=int, default=16)
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    manifest = json.loads(Path(root, "manifest.json").read_text())
    builds = json.loads(Path(root, "builds.json").read_text())
    env = json.loads(Path(root, "environment.json").read_text())
    prompts = json.loads(Path(root, "prompts.json").read_text())
    build = builds[args.arm]
    prompt = prompts[args.workload][0]
    run_dir = Path(root, "runs", args.run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    probe_clock(root)

    command = [build["binary"], "--model", env["model"]["path"]] + COMMON
    stdout_path = run_dir / "stdout"
    stdin_path = run_dir / "stdin"
    stderr_path = run_dir / "stderr"
    samples_path = run_dir / "read_samples.jsonl"

    with open(stdout_path, "xb") as out, open(stdin_path, "xb") as stdinf, \
            open(stderr_path, "xb") as stderr_f, open(samples_path, "w") as samples:
        def sample(rec):
            samples.write(json.dumps(rec, separators=(",", ":")) + "\n")
            samples.flush()

        events = []
        spawn_ns = time.monotonic_ns()
        spawn_utc = utc_now()
        proc = subprocess.Popen(command, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=stderr_f,
                                bufsize=0)
        events.append({"event": "spawn", "mono_ns": spawn_ns, "utc": spawn_utc})
        proc_info = {
            "pid": proc.pid,
            "exe": os.readlink(f"/proc/{proc.pid}/exe"),
            "exe_sha256": sha256_file(os.readlink(f"/proc/{proc.pid}/exe")),
            "expected_binary": build["binary"],
            "expected_binary_sha256": build["binary_sha256"],
            "start_ticks": proc_start_ticks(proc.pid),
            "boot_id": boot_id(),
        }

        engine_version = None
        commit = None
        placement = None
        startup_info = []
        while True:
            raw = proc.stdout.readline()
            if not raw:
                raise RuntimeError("engine exited before READY")
            out.write(raw)
            line = raw.decode("utf-8").rstrip("\n")
            startup_info.append(line)
            if line == "READY 2048 stop":
                break
            if line.startswith("INFO "):
                if (m := INFO_COMMIT.match(line)):
                    commit = m.group(1)
                if (m := INFO_ENGINE.search(line)):
                    engine_version = m.group(1)
                if "expert_slots=" in line:
                    w = line.split()
                    placement = {k: field(w, k) for k in (
                        "expert_slots", "expert_slots_primary",
                        "ram_experts_mib", "spill_experts", "spill_total",
                        "spill_bytes")}
        ready_ns = time.monotonic_ns()
        events.append({"event": "ready", "mono_ns": ready_ns, "utc": utc_now()})
        startup_ms = round((ready_ns - spawn_ns) / 1e6, 3)

        request = "GEN %d temperature=0 %s\n" % (
            args.max_tokens, ",".join(map(str, prompt["input"])))
        send_ns = time.monotonic_ns()
        sample({"stage": "before_write", "mono_ns": time.monotonic_ns()})
        proc.stdin.write(request.encode())
        stdinf.write(request.encode())
        stdinf.flush()
        proc.stdin.flush()
        sample({"stage": "after_flush", "mono_ns": time.monotonic_ns()})

        tokens = []
        expected_kind = "REUSED"
        line_index = 0
        done = None
        while True:
            sample({"stage": "before_readline", "line_index": line_index,
                    "kind": expected_kind, "mono_ns": time.monotonic_ns()})
            raw = proc.stdout.readline()
            sample({"stage": "after_readline", "line_index": line_index,
                    "kind": expected_kind, "mono_ns": time.monotonic_ns()})
            if not raw:
                raise RuntimeError("engine exited before DONE")
            out.write(raw)
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("T "):
                tokens.append(int(line.split()[1]))
                expected_kind = "DONE" if len(tokens) >= args.max_tokens else "T"
            elif line.startswith("DONE "):
                done = parse_done(line)
                break
            elif line.startswith("ERR "):
                raise RuntimeError(line)
            elif line.startswith("REUSED "):
                if line_index == 0 and line != "REUSED 0":
                    raise RuntimeError("unexpected " + line)
                expected_kind = "T"
            elif line.startswith("INFO ") or line.startswith("STATS"):
                pass
            else:
                raise RuntimeError("unexpected engine line: " + line)
            line_index += 1
        done_ns = time.monotonic_ns()
        sample({"stage": "after_one_request", "mono_ns": done_ns})
        duration_ms = round((done_ns - send_ns) / 1e6, 3)
        events.append({"event": "request", "index": 0, "send_ns": send_ns,
                       "mono_ns": done_ns, "done_ns": done_ns,
                       "duration_ms": duration_ms})

        proc.stdin.write(b"QUIT\n")
        proc.stdin.flush()
        stdinf.write(b"QUIT\n")
        stdinf.flush()
        proc.stdin.close()
        out.write(proc.stdout.read())
        rc = proc.wait(timeout=120)
        exit_ns = time.monotonic_ns()
        events.append({"event": "exit", "mono_ns": exit_ns, "utc": utc_now()})

    streams = {
        "stdout": stream_entry(stdout_path),
        "stdin": stream_entry(stdin_path),
        "stderr": stream_entry(stderr_path),
        "read_samples": stream_entry(samples_path),
    }
    timing = {"clock": "CLOCK_MONOTONIC", "boot_id": proc_info["boot_id"],
              "events": events}
    (run_dir / "proc.json").write_text(json.dumps(proc_info, indent=2) + "\n")
    (run_dir / "timing.json").write_text(json.dumps(timing, indent=2) + "\n")
    (run_dir / "hashes.json").write_text(json.dumps(streams, indent=2) + "\n")

    actual_sha = hashlib.sha256(",".join(map(str, tokens)).encode()).hexdigest()
    request_row = {
        "request_index": 0, "prompt_id": prompt["id"], "command": request.rstrip("\n"),
        "generated": done["generated"], "prompt_ms": done["prompt_ms"],
        "decode_ms": done["decode_ms"], "file_blobs": done["file_blobs"],
        "hits": done["hits"], "lookups": done["lookups"],
        "ram_blobs": done["ram_blobs"], "offloaded": done["offloaded"],
        "windows": done["windows"], "read_ms": done["read_ms"],
        "token_match": tokens == prompt["output"][:args.max_tokens],
        "actual_sha256": actual_sha,
    }
    summary = {
        "run_id": args.run_id, "workload": args.workload, "round": 1,
        "slot": "A", "arm": args.arm, "pid": proc.pid, "exit": rc,
        "command": " ".join(command), "utc_start": spawn_utc,
        "utc_end": events[-1]["utc"],
        "driver_sha256": manifest["files"]["driver.py"]["sha256"],
        "binary_sha256": sha256_file(build["binary"]),
        "engine_version": engine_version, "commit": commit,
        "boot_id": proc_info["boot_id"],
        "proc_start_ticks": proc_info["start_ticks"], "streams": streams,
        "startup_ms": startup_ms, "prompt_ms": round(done["prompt_ms"], 3),
        "decode_ms": round(done["decode_ms"], 3),
        "generated_tokens": done["generated"],
        "matched_tokens": done["generated"] if request_row["token_match"] else 0,
        "placement": placement, "unbuffered_reads": done["file_blobs"],
        "requests": [request_row], "run_dir": f"runs/{args.run_id}",
    }
    with open(Path(root, "log.jsonl"), "a") as lf:
        lf.write(json.dumps(summary, separators=(",", ":")) + "\n")
    token_row = {
        "run_id": args.run_id, "pid": proc.pid, "request_index": 0,
        "prompt_id": prompt["id"], "expected": prompt["output"][:args.max_tokens],
        "actual": tokens, "match": request_row["token_match"],
    }
    with open(Path(root, "token-comparison.jsonl"), "a") as tf:
        tf.write(json.dumps(token_row, separators=(",", ":")) + "\n")
    return 0 if rc == 0 and request_row["token_match"] else 1


if __name__ == "__main__":
    sys.exit(main())
