#!/usr/bin/env python3
"""Verify every invariant of the clock fixture packet."""
import calendar, hashlib, json, os, sys, tarfile, time

R = os.path.dirname(os.path.abspath(__file__))
fails = []; n = 0
def chk(cond, msg):
    global n; n += 1
    if not cond: fails.append(msg)
rb = lambda p: open(os.path.join(R, p), "rb").read()
rj = lambda p: json.loads(rb(p))
sha = lambda b: hashlib.sha256(b).hexdigest()

m = rj("manifest.json"); env = rj("environment.json"); builds = rj("builds.json")
prompts = rj("prompts.json"); clk = rj("clock_resolution.json")
chk(list(m) == ["capture_id", "host", "files", "builds", "run_plan"], "manifest key order")
chk(m["capture_id"] == "basalt-pr3997-clock-capture-r2" and m["host"] == "wrx80-bench", "manifest identity")
chk(env["capture_id"] == "basalt-pr3997-clock-capture-r2" and env["host"] == "wrx80-bench", "environment identity")
want = ["provenance.json", "driver.py", "runner.py", "verify.py", "prompts.json", "builds.json", "environment.json", "nvidia-smi.txt", "clock_resolution.json"]
chk(list(m["files"]) == want, "manifest file set")
cand = builds["candidate"]
pv = rj("provenance.json")
chk(pv["source_commit"] == cand["commit"] and pv["source_tree_clean"] is True and pv["local_patches"] == []
    and pv["untracked_source_files"] == [] and pv["transcript_transformations"] == [], "provenance clean")
chk(pv["build_command"] == cand["build_command"] and pv["binary_sha256"] == cand["binary_sha256"]
    and pv["cmake_cache_sha256"] == cand["cmake_cache_sha256"], "provenance build/hash")
for k, v in m["files"].items():
    chk(v["path"] == k and v["sha256"] == sha(rb(k)), f"manifest hash {k}")
chk(m["builds"] == builds, "manifest builds")
plan = m["run_plan"]
chk(plan == [{"run_id": "00-clock-r2-A1", "workload": "stable", "round": 1, "slot": "A", "arm": "candidate"}], "run_plan")
chk(env["model"]["path"] == "/models/Mistral-5-Nano-Preview-MXFP4.basalt" and env["model"]["bytes"] == 59214119810, "model path/bytes")
chk(env["model"]["sha256"] == "a4112e8130f4ac34979a4e3b41ef93327786e5cb85a8ccc64d8a25a653fcc200", "model sha256")

# clock resolution
chk(clk["clock"] == "CLOCK_MONOTONIC" and clk["clock_getres_ns"] == 1, "clock_getres")
pi = clk["python_time_get_clock_info"]
chk(pi["resolution"] == 1e-09 and pi["monotonic"] is True and pi["adjusted"] is False, "clock info")
s = clk["samples_ns"]
chk(len(s) == 64 and all(isinstance(x, int) for x in s), "64 int samples")
chk(all(b > a for a, b in zip(s, s[1:])), "samples strictly increasing")
chk(any(x % 1000 for x in s) and not all(x % 1000000 == 0 for x in s), "samples unrounded")
drv = rb("driver.py").decode()
for tok in ["clock_getres", "ctypes", "range(64)", "time.monotonic_ns()", "read_samples.jsonl", "stderr=stderr_f", "%f"]:
    chk(tok in drv, f"driver contains {tok}")
chk("round(time.monotonic_ns" not in drv and "// 1000000" not in drv, "driver does not round mono")
chk("driver.py" in rb("runner.py").decode() and "run_plan" in rb("runner.py").decode(), "runner invokes driver")

rid = plan[0]["run_id"]; rd = f"runs/{rid}"
names = ["stdout", "stdin", "stderr", "proc.json", "timing.json", "hashes.json", "read_samples.jsonl"]
chk(sorted(os.listdir(os.path.join(R, rd))) == sorted(names), "run dir file set")
so = rb(f"{rd}/stdout").decode(); si = rb(f"{rd}/stdin").decode(); se = rb(f"{rd}/stderr")
rsb = rb(f"{rd}/read_samples.jsonl")
lines = so.split("\n"); chk(lines[-1] == "", "stdout trailing newline"); lines = lines[:-1]
chk(len(lines) == 6 + 1 + 16 + 1, "stdout line count")
chk(lines[:6] == ["INFO logit_bias=131072 context=2048 spec=0 mtp_max=0 lookup=0 engine=0.11.0",
    "INFO eos_ids=2", "INFO text_prompt=1", "INFO commit=9d7d647775",
    "INFO quant=mxfp4 gpus=0000:01:00.0 expert_slots=672 expert_slots_primary=672 ram_experts_mib=17920 kv=fp8 spill_experts=9184 spill_total=14336 spill_bytes=38520524672 media_cache=1",
    "READY 2048 stop"], "startup lines")
chk(lines[6] == "REUSED 0", "REUSED")
outs = prompts["stable"][0]["output"]; ins = prompts["stable"][0]["input"]
chk([l for l in lines[7:23]] == [f"T {t}" for t in outs], "T lines")
chk(lines[23] == "DONE 16 16 253.8 427.4 length 0 0 0 1233 4480 0 894 0.0 16 0 16 253.4", "DONE line")
gen = f"GEN 16 temperature=0 {','.join(map(str, ins))}"
chk(si == gen + "\nQUIT\n" and len(ins) == 16, "stdin")
chk(len(se) > 0, "stderr nonempty")
chk(sha(se) == "50e4077f3af334cfb4d7014fb27a8fc9b8166b4c1af355d61508fc936f09e7be", "stderr bytes")
sd = se.decode()
chk("basalt mistral5: RAM expert tier 17.5 GiB (160 of 512 experts per layer) loaded in 4.3 s" in sd, "stderr RAM tier source format")
chk("basalt loader: the cards' share is read (1.49 GiB in 2.4 s); RAM next" in sd, "stderr loader format")
chk("672 of 672" not in sd and "17.50 GiB" not in sd and "4.26 s" not in sd, "stderr corrected fields")

proc = rj(f"{rd}/proc.json"); tm = rj(f"{rd}/timing.json")
ev = {e["event"]: e for e in tm["events"]}
chk([e["event"] for e in tm["events"]] == ["spawn", "ready", "request", "exit"], "event order")
chk(proc["pid"] == 53612 and proc["exe"] == cand["binary"], "proc pid/exe")
chk(list(proc) == ["pid", "exe", "exe_sha256", "expected_binary", "expected_binary_sha256", "start_ticks", "boot_id"]
    and proc["exe_sha256"] == proc["expected_binary_sha256"] == cand["binary_sha256"]
    and proc["expected_binary"] == cand["binary"], "proc exe hashes")
chk(proc["start_ticks"] == ev["spawn"]["mono_ns"] // 10000000, "start_ticks")
chk(proc["boot_id"] == tm["boot_id"] == env["boot_id"], "boot_id")
chk(tm["clock"] == "CLOCK_MONOTONIC", "timing clock")
for k in ["spawn", "ready", "exit"]:
    chk(list(ev[k]) == ["event", "mono_ns", "utc"], f"{k} keys")
    u = ev[k]["utc"]; chk(len(u) == 27 and u[19] == "." and u.endswith("Z"), f"{k} utc microseconds")
rq = ev["request"]
chk(list(rq) == ["event", "index", "send_ns", "mono_ns", "done_ns", "duration_ms"], "request keys")
chk(rq["mono_ns"] == rq["done_ns"], "request mono_ns equals done_ns")
mono = [ev["spawn"]["mono_ns"], ev["ready"]["mono_ns"], rq["send_ns"], rq["done_ns"], ev["exit"]["mono_ns"]]
chk(all(b > a for a, b in zip(mono, mono[1:])), "events increasing")
chk(all(x % 1000000 != 0 for x in mono), "raw ns not ms-aligned")
dur = rq["done_ns"] - rq["send_ns"]
chk(rq["duration_ms"] == round(dur / 1e6, 3) == 681.257, "duration_ms")
chk(round(253.8 + 427.4, 3) == 681.2, "prompt+decode")
over = (dur - 681200000) / 1e6
chk(over > 0 and abs(over - 0.057349) < 1e-9, "positive overhead 0.057349")

hs = rj(f"{rd}/hashes.json")
for k, b in [("stdout", so.encode()), ("stdin", si.encode()), ("stderr", se), ("read_samples", rsb)]:
    chk(hs[k] == {"sha256": sha(b), "bytes": len(b)}, f"hashes {k}")

tr = [json.loads(l) for l in rsb.decode().splitlines()]
chk(rsb.endswith(b"\n") and len(tr) == 2 + 18 * 2 + 1, "trace count")
tv = [e["mono_ns"] for e in tr]
chk(all(b > a for a, b in zip(tv, tv[1:])), "trace increasing")
chk(tr[0]["stage"] == "before_write" and tr[1]["stage"] == "after_flush" and tr[-1]["stage"] == "after_one_request", "trace stages")
chk(tv[-1] == rq["done_ns"] and tv[0] > rq["send_ns"], "trace endpoints")
for i in range(18):
    kind = "REUSED" if i == 0 else ("DONE" if i == 17 else "T")
    b, a = tr[2 + 2 * i], tr[3 + 2 * i]
    chk(b["stage"] == "before_readline" and a["stage"] == "after_readline" and b["line_index"] == a["line_index"] == i
        and b["kind"] == a["kind"] == kind, f"trace line {i}")

logs = [json.loads(l) for l in rb("log.jsonl").decode().splitlines()]
chk(len(logs) == 1, "log rows"); L = logs[0]
keys = ["run_id", "workload", "round", "slot", "arm", "pid", "exit", "command", "utc_start", "utc_end", "driver_sha256",
        "binary_sha256", "engine_version", "commit", "boot_id", "proc_start_ticks", "streams", "startup_ms", "prompt_ms",
        "decode_ms", "generated_tokens", "matched_tokens", "placement", "unbuffered_reads", "requests", "run_dir"]
chk(list(L) == keys, "log keys")
chk({k: L[k] for k in ["run_id", "workload", "round", "slot", "arm"]} == plan[0], "log plan fields")
chk(L["pid"] == proc["pid"] and L["exit"] == 0 and L["boot_id"] == env["boot_id"], "log pid/exit/boot")
chk(L["command"] == f"{cand['binary']} --model {env['model']['path']} " + " ".join(
    ["--serve", "--gpu", "0", "--max-context", "2048", "--max-running", "1", "--spec", "0", "--diag-tier-frozen",
     "--diag-tier-ram", "160", "--diag-tier-vram", "24", "--conversation-cache-mib", "0", "--prompt-cache", "0",
     "--pool-workers", "15", "--reproducible"]), "log command")
chk(L["utc_start"] == ev["spawn"]["utc"] and L["utc_end"] == ev["exit"]["utc"], "log utc")
chk(L["driver_sha256"] == sha(rb("driver.py")) and L["binary_sha256"] == cand["binary_sha256"], "log hashes")
chk(L["engine_version"] == cand["version"] and L["commit"] == cand["commit"], "log version/commit")
chk(L["proc_start_ticks"] == proc["start_ticks"] and L["streams"] == hs, "log ticks/streams")
chk(L["startup_ms"] == round((ev["ready"]["mono_ns"] - ev["spawn"]["mono_ns"]) / 1e6, 3) == 14621.437, "startup_ms")
chk(L["prompt_ms"] == 253.8 and L["decode_ms"] == 427.4 and L["generated_tokens"] == L["matched_tokens"] == 16
    and L["unbuffered_reads"] == 894, "log metrics")
chk(L["placement"] == {"expert_slots": 672, "expert_slots_primary": 672, "ram_experts_mib": 17920, "spill_experts": 9184,
    "spill_total": 14336, "spill_bytes": 38520524672}, "placement")
chk(L["placement"]["ram_experts_mib"] == 160 * 28 * 4 and L["placement"]["expert_slots"] == 24 * 28
    and L["placement"]["spill_experts"] == (512 - 160 - 24) * 28 and L["placement"]["spill_total"] == 512 * 28, "placement model arithmetic")
chk(L["run_dir"] == rd, "run_dir")
rr = L["requests"]; chk(len(rr) == 1, "requests rows"); q = rr[0]
chk(q == {"request_index": 0, "prompt_id": "stable-0", "command": gen, "generated": 16, "prompt_ms": 253.8,
    "decode_ms": 427.4, "file_blobs": 894, "hits": 1233, "lookups": 4480, "ram_blobs": 0, "offloaded": 0,
    "windows": 16, "read_ms": 253.4, "token_match": True, "actual_sha256": sha(",".join(map(str, outs)).encode())}, "request row")
tc = [json.loads(l) for l in rb("token-comparison.jsonl").decode().splitlines()]
chk(tc == [{"run_id": rid, "pid": 53612, "request_index": 0, "prompt_id": "stable-0", "expected": outs,
    "actual": [int(l[2:]) for l in lines[7:23]], "match": True}], "token-comparison")

mt = calendar.timegm(time.strptime(ev["exit"]["utc"][:19], "%Y-%m-%dT%H:%M:%S"))
with tarfile.open(os.path.join(R, "runs.tar.gz")) as tf:
    mem = tf.getmembers()
    chk([x.name for x in mem] == [f"{rd}/{x}" for x in names], "tar members")
    for x in mem:
        chk(x.isfile() and x.uid == x.gid == 1000 and x.uname == x.gname == "node" and x.mtime == mt, f"tar meta {x.name}")
        chk(tf.extractfile(x).read() == rb(x.name), f"tar bytes {x.name}")

sums = {}
for l in rb("SHA256SUMS").decode().splitlines():
    h, p = l.split("  ", 1); sums[p] = h
allf = sorted(os.path.relpath(os.path.join(d, f), R) for d, _, fs in os.walk(R) for f in fs if f != "SHA256SUMS")
chk(sorted(sums) == allf, "SHA256SUMS coverage")
for p, h in sums.items():
    chk(sha(rb(p)) == h, f"sum {p}")

print(f"checks={n} failures={len(fails)}")
for f in fails: print("FAIL", f)
print("VERIFY OK" if not fails else "VERIFY FAILED")
sys.exit(1 if fails else 0)
