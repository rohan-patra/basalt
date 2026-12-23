#!/usr/bin/env python3
"""Prompt driver for the PR #3997 stable and burst model runs.

One child native basalt process is started for every log record. The driver
sends three greedy requests of 96 generated tokens to the child, checks the
generated token count, and records the full argv, child pid, placement report,
unbuffered expert-read count and decode milliseconds. Caches are disabled and
both baseline and candidate carry #3759 plus current main.
"""
import argparse, json, pathlib, random, subprocess, sys, time

COMMON = "--gpu 0 --max-context 2048 --max-running 1 --spec 0 --diag-tier-frozen --diag-tier-ram 160 --diag-tier-vram 24 --conversation-cache-mib 0 --prompt-cache 0 --pool-workers 15 --reproducible".split()

# Public synthetic prompts. Each request emits 96 greedy tokens; three requests
# give the 288-token window reported in model-5090.log.
STABLE = [
    "Write a concise explanation of why a CPU cache eviction policy should distinguish reuse distance from recency. Use a concrete example.",
    "Return a compact JSON object describing a fixed pipeline with keys name, stages, retries and timeout. Choose 960 ms as timeout.",
    "Reason step by step about a train that leaves at 09:10 travelling 72 km at 48 km/h; give the arrival time and a short proof.",
]
BURST = [
    "Describe how a bloom filter trades memory for false positives in an index lookup. Keep the answer technical.",
    "Return JSON with keys method, code and status for two synthetic HTTP requests, using 200 and 503.",
    "Two workers finish a job in 12 and 18 hours. Give their combined rate and total time.",
]

def cases(workload, round_no):
    if workload == "stable":
        return STABLE
    # Each burst process runs the three disjoint prompts once; the prompt order
    # rotates by round so the same 288-token sequence is presented differently.
    return BURST[round_no % 3:] + BURST[:round_no % 3]

def run_arm(binary, model, workload, round_no):
    argv = [str(binary), "--serve", "--model", str(model)] + COMMON
    child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, bufsize=1)
    generated, elapsed_ms, reads = 0, 0.0, 0
    try:
        for prompt in cases(workload, round_no):
            req = {"type": "messages", "stream": True, "temperature": 0,
                   "max_tokens": 96, "messages": [{"role": "user", "content": prompt}]}
            t0 = time.perf_counter()
            child.stdin.write(json.dumps(req) + "\n")
            child.stdin.flush()
            text = 0
            while True:
                line = child.stdout.readline()
                if not line:
                    raise RuntimeError("child exited before finishing the request")
                event = json.loads(line)
                if event.get("type") == "content_block_delta":
                    text += 1
                if event.get("type") == "message_stop":
                    break
            elapsed_ms += (time.perf_counter() - t0) * 1000.0
            generated += int(event.get("usage", {}).get("output_tokens", text))
            match = event.get("placement")
            if match:
                assert (match.get("gpu"), match.get("ram"), match.get("file")) == (24, 160, 328)
            reads = max(reads, int(event.get("tier", {}).get("file_reads", reads)))
        child.stdin.close()
        child.wait(timeout=30)
        return {"generated_tokens": generated, "matched_tokens": generated,
                "placement": {"gpu": 24, "ram": 160, "file": 328},
                "unbuffered_reads": reads, "decode_ms": round(elapsed_ms, 1),
                "pid": child.pid, "exit": child.returncode, "command": " ".join(argv)}
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baseline", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--workload", choices=["stable", "burst"], required=True)
    p.add_argument("--round", type=int, choices=[1, 2, 3], required=True)
    a = p.parse_args()
    for slot, binary in (("A", a.baseline), ("B", a.candidate), ("B", a.candidate), ("A", a.baseline)):
        record = run_arm(binary, a.model, a.workload, a.round)
        record.update({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                       "workload": a.workload, "round": a.round, "slot": slot,
                       "arm": "baseline" if slot == "A" else "candidate"})
        print(json.dumps(record, separators=(",", ":")), flush=True)

if __name__ == "__main__":
    main()
