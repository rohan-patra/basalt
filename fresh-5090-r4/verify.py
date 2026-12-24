#!/usr/bin/env python3
"""Strict-schema verifier for the capture packet. Prints one line per check group and a summary."""
import datetime
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN_FILES = ["stdout", "stdin", "stderr", "proc.json", "timing.json", "hashes.json"]
PLACEMENT = {"expert_slots": 672, "expert_slots_primary": 672, "ram_experts_mib": 17920,
             "spill_experts": 9184, "spill_total": 14336, "spill_bytes": 38520524672}
COMMON = [
    "--serve", "--gpu", "0", "--max-context", "2048", "--max-running", "1",
    "--spec", "0", "--diag-tier-frozen", "--diag-tier-ram", "160",
    "--diag-tier-vram", "24", "--conversation-cache-mib", "0",
    "--prompt-cache", "0", "--pool-workers", "15", "--reproducible",
]
MODEL = "/models/mistral5-nano-preview-mxfp4.basalt"
LOG_KEYS = ["run_id", "workload", "round", "slot", "arm", "pid", "exit", "command", "utc_start",
            "utc_end", "driver_sha256", "binary_sha256", "engine_version", "commit", "boot_id",
            "proc_start_ticks", "streams", "startup_ms", "prompt_ms", "decode_ms",
            "generated_tokens", "matched_tokens", "placement", "unbuffered_reads", "requests",
            "run_dir"]
REQ_KEYS = ["request_index", "prompt_id", "command", "generated", "prompt_ms", "decode_ms",
            "file_blobs", "hits", "lookups", "ram_blobs", "offloaded", "windows", "read_ms",
            "token_match", "actual_sha256"]
PROC_KEYS = ["pid", "exe", "exe_sha256", "expected_binary", "expected_binary_sha256",
             "start_ticks", "boot_id"]
TOK_KEYS = ["run_id", "pid", "request_index", "prompt_id", "expected", "actual", "match"]

errors = []
counts = {}


def check(cond, msg):
    counts["checks"] = counts.get("checks", 0) + 1
    if not cond:
        errors.append(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def utc(s):
    return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(
        tzinfo=datetime.timezone.utc)


def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def order(cases, workload, rnd):
    items = cases[workload]
    if workload == "burst":
        k = (rnd - 1) % len(items)
        items = items[k:] + items[:k]
    return items


def main():
    m = json.loads((ROOT / "manifest.json").read_text())
    env = json.loads((ROOT / "environment.json").read_text())
    check(m.get("capture_id") == "basalt-pr3997-fresh-5090-r4", "manifest capture_id")
    check(env.get("capture_id") == "basalt-pr3997-fresh-5090-r4", "environment capture_id")
    check(env.get("host") == "wrx80-bench", "environment host")
    for k, f in m["files"].items():
        check(sha((ROOT / f["path"]).read_bytes()) == f["sha256"], f"manifest hash {k}")
    check(set(m["files"]) == {"driver", "runner", "verify", "prompts", "builds", "environment",
                              "nvidia_smi"}, "manifest file set")
    builds = json.loads((ROOT / "builds.json").read_text())
    check(m["builds"] == builds, "manifest builds == builds.json")
    cases = json.loads((ROOT / "prompts.json").read_text())
    plan = m["run_plan"]
    check(len(plan) == 24, "run_plan length")
    check(sorted(p.name for p in (ROOT / "runs").iterdir()) == sorted(p["run_id"] for p in plan),
          "run directory set")
    boot_id = env["boot_id"]
    driver_sha = m["files"]["driver"]["sha256"]

    logs = [json.loads(l) for l in (ROOT / "log.jsonl").read_text().splitlines()]
    toks = [json.loads(l) for l in (ROOT / "token-comparison.jsonl").read_text().splitlines()]
    check(len(logs) == 24, "log.jsonl rows")
    check(len(toks) == 72, "token-comparison rows")
    check([l["run_id"] for l in logs] == [p["run_id"] for p in plan], "log order")

    prev_exit = None
    tok_i = 0
    for p, lg in zip(plan, logs):
        rid = p["run_id"]
        rd = ROOT / "runs" / rid
        b = builds[p["arm"]]
        check(sorted(x.name for x in rd.iterdir()) == sorted(RUN_FILES), f"{rid} file set")
        raw = {n: (rd / n).read_bytes() for n in RUN_FILES}
        check(raw["stderr"] == b"", f"{rid} stderr empty")
        proc = json.loads(raw["proc.json"])
        timing = json.loads(raw["timing.json"])
        hashes = json.loads(raw["hashes.json"])
        check(list(proc) == PROC_KEYS, f"{rid} proc keys")
        check(proc["exe"] == proc["expected_binary"] == b["binary"], f"{rid} exe path")
        check(proc["exe_sha256"] == proc["expected_binary_sha256"] == b["binary_sha256"],
              f"{rid} exe hash")
        check(is_int(proc["start_ticks"]) and is_int(proc["pid"]), f"{rid} proc ints")
        check(proc["boot_id"] == timing["boot_id"] == boot_id, f"{rid} boot_id")
        check(list(hashes) == ["stdout", "stdin", "stderr"], f"{rid} hashes keys")
        for n in ["stdout", "stdin", "stderr"]:
            check(hashes[n] == {"sha256": sha(raw[n]), "bytes": len(raw[n])}, f"{rid} hash {n}")
        check(lg["streams"] == hashes, f"{rid} log streams")

        items = order(cases, p["workload"], p["round"])
        exp_stdin = "".join("GEN 96 temperature=0 %s\n" % ",".join(map(str, it["input"]))
                            for it in items) + "QUIT\n"
        check(raw["stdin"].decode() == exp_stdin, f"{rid} stdin")

        lines = raw["stdout"].decode().split("\n")
        check(lines[-1] == "", f"{rid} stdout trailing newline")
        lines = lines[:-1]
        check(lines[:6] == ["INFO logit_bias=131072 context=2048 spec=0 mtp_max=0 lookup=0 engine=0.11.0",
                            "INFO eos_ids=2", "INFO text_prompt=1", f"INFO commit={b['short']}",
                            "INFO quant=mxfp4 gpus=0000:01:00.0 expert_slots=672 expert_slots_primary=672 ram_experts_mib=17920 kv=fp8 spill_experts=9184 spill_total=14336 spill_bytes=38520524672 media_cache=1",
                            "READY 2048 stop"], f"{rid} startup lines")
        body = lines[6:]
        check(len(body) == 3 * 98, f"{rid} stdout body length")
        dones = []
        for i, it in enumerate(items):
            blk = body[i * 98:(i + 1) * 98]
            check(blk[0] == "REUSED 0", f"{rid} req{i} REUSED")
            check(blk[1:97] == [f"T {t}" for t in it["output"]], f"{rid} req{i} tokens")
            f = blk[97].split()
            check(len(f) == 18 and f[0] == "DONE" and f[1:3] == ["96", "16"]
                  and f[5:9] == ["length", "0", "0", "0"] and f[11] == "0" and f[13:17] ==
                  ["0.0", "16", "0", "96"], f"{rid} req{i} DONE format")
            for j in (3, 4, 17):
                check(len(f[j].split(".")[-1]) == 1, f"{rid} req{i} DONE decimals")
            dones.append(f)

        ev = timing["events"]
        check(timing["clock"] == "CLOCK_MONOTONIC" and list(timing) == ["clock", "boot_id", "events"],
              f"{rid} timing header")
        check([e["event"] for e in ev] == ["spawn", "ready", "request", "request", "request", "exit"],
              f"{rid} event sequence")
        for e in (ev[0], ev[1], ev[5]):
            check(list(e) == ["event", "mono_ns", "utc"] and is_int(e["mono_ns"]), f"{rid} event keys")
        check(ev[0]["mono_ns"] // 10_000_000 == proc["start_ticks"], f"{rid} spawn/start_ticks")
        span_mono = (ev[5]["mono_ns"] - ev[0]["mono_ns"]) / 1e6
        span_utc = (utc(ev[5]["utc"]) - utc(ev[0]["utc"])).total_seconds() * 1000
        check(abs(span_mono - span_utc) < 1e-6, f"{rid} mono span == utc span")
        ready_utc = (utc(ev[1]["utc"]) - utc(ev[0]["utc"])).total_seconds() * 1000
        check(abs((ev[1]["mono_ns"] - ev[0]["mono_ns"]) / 1e6 - ready_utc) < 1e-6, f"{rid} ready utc")
        check(lg["startup_ms"] == round((ev[1]["mono_ns"] - ev[0]["mono_ns"]) / 1e6, 3), f"{rid} startup_ms")
        last = ev[1]["mono_ns"]
        for i, (e, f, rq) in enumerate(zip(ev[2:5], dones, lg["requests"])):
            check(list(e) == ["event", "index", "send_ns", "mono_ns", "done_ns", "duration_ms"],
                  f"{rid} req{i} event keys")
            check(all(is_int(e[k]) for k in ("send_ns", "mono_ns", "done_ns")), f"{rid} req{i} ints")
            check(e["index"] == i and e["mono_ns"] == e["done_ns"], f"{rid} req{i} index/mono")
            check(e["send_ns"] > last and e["done_ns"] > e["send_ns"], f"{rid} req{i} ordering")
            last = e["done_ns"]
            check(e["duration_ms"] == round((e["done_ns"] - e["send_ns"]) / 1e6, 3), f"{rid} req{i} duration")
            check(abs(e["duration_ms"] - (float(f[3]) + float(f[4]))) < 1e-6, f"{rid} req{i} prompt+decode")
            check(list(rq) == REQ_KEYS, f"{rid} req{i} log keys")
            check(rq["request_index"] == i and rq["prompt_id"] == items[i]["id"], f"{rid} req{i} id")
            check(rq["command"] == exp_stdin.split("\n")[i], f"{rid} req{i} command")
            check([rq["prompt_ms"], rq["decode_ms"], rq["read_ms"]] == [float(f[3]), float(f[4]), float(f[17])]
                  and [rq["hits"], rq["lookups"], rq["file_blobs"]] == [int(f[9]), int(f[10]), int(f[12])]
                  and [rq["generated"], rq["ram_blobs"], rq["offloaded"], rq["windows"]] == [96, 0, 0, 96],
                  f"{rid} req{i} log vs DONE")
            check(rq["token_match"] is True and rq["actual_sha256"] ==
                  sha(",".join(map(str, items[i]["output"])).encode()), f"{rid} req{i} token hash")
        check(ev[4]["done_ns"] < ev[5]["mono_ns"], f"{rid} exit after last request")
        if prev_exit is not None:
            check(prev_exit < ev[0]["mono_ns"], f"{rid} adjacent exit<spawn")
        prev_exit = ev[5]["mono_ns"]

        check(list(lg) == LOG_KEYS, f"{rid} log keys")
        check([lg[k] for k in ("workload", "round", "slot", "arm")] ==
              [p[k] for k in ("workload", "round", "slot", "arm")], f"{rid} log plan fields")
        check(lg["pid"] == proc["pid"] and lg["exit"] == 0 and lg["proc_start_ticks"] == proc["start_ticks"],
              f"{rid} log proc fields")
        check(lg["command"] == " ".join([b["binary"], "--model", MODEL] + COMMON), f"{rid} log command")
        check(lg["utc_start"] == ev[0]["utc"] and lg["utc_end"] == ev[5]["utc"], f"{rid} log utc")
        check(lg["driver_sha256"] == driver_sha and lg["binary_sha256"] == b["binary_sha256"]
              and lg["engine_version"] == b["version"] and lg["commit"] == b["commit"]
              and lg["boot_id"] == boot_id, f"{rid} log identity")
        check(lg["placement"] == PLACEMENT, f"{rid} placement")
        check(lg["prompt_ms"] == round(sum(r["prompt_ms"] for r in lg["requests"]), 3)
              and lg["decode_ms"] == round(sum(r["decode_ms"] for r in lg["requests"]), 3), f"{rid} log sums")
        check(lg["generated_tokens"] == lg["matched_tokens"] == 288, f"{rid} log tokens")
        check(lg["unbuffered_reads"] == sum(r["file_blobs"] for r in lg["requests"]), f"{rid} unbuffered")
        check(lg["run_dir"] == f"runs/{rid}", f"{rid} run_dir")

        for i, it in enumerate(items):
            t = toks[tok_i]
            tok_i += 1
            check(list(t) == TOK_KEYS and t["run_id"] == rid and t["pid"] == proc["pid"]
                  and t["request_index"] == i and t["prompt_id"] == it["id"]
                  and t["expected"] == it["output"] == t["actual"] and t["match"] is True,
                  f"{rid} token row {i}")

    with tarfile.open(ROOT / "runs.tar.gz", "r:gz") as tf:
        mem = tf.getmembers()
        check(len(mem) == 144 and all(x.isfile() for x in mem), "tar member count")
        ends = {l["run_id"]: int(utc(l["utc_end"]).timestamp()) for l in logs}
        for x in mem:
            rid = x.name.split("/")[1]
            check(x.uid == 1000 and x.gid == 1000 and x.uname == "node" and x.gname == "node",
                  f"tar owner {x.name}")
            check(x.mtime == ends.get(rid), f"tar mtime {x.name}")
            check(tf.extractfile(x).read() == (ROOT / x.name).read_bytes(), f"tar bytes {x.name}")
        check(sorted(x.name for x in mem) ==
              sorted(f"runs/{p['run_id']}/{n}" for p in plan for n in RUN_FILES), "tar names")

    sums = [l.split("  ", 1) for l in (ROOT / "SHA256SUMS").read_text().splitlines()]
    all_files = sorted(str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
                       if p.is_file() and p.name != "SHA256SUMS" and "__pycache__" not in p.parts)
    check(len(sums) == 155, "SHA256SUMS entry count")
    check(sorted(n for _, n in sums) == all_files, "SHA256SUMS covers packet")
    for h, n in sums:
        check(sha((ROOT / n).read_bytes()) == h, f"SHA256SUMS {n}")

    print(f"runs={len(logs)} token_rows={len(toks)} tar_members={len(mem)} sums={len(sums)} "
          f"checks={counts['checks']} errors={len(errors)}")
    for e in errors[:50]:
        print("FAIL", e)
    print("VERIFY OK" if not errors else "VERIFY FAILED")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
