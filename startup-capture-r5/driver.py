#!/usr/bin/env python3
"""Native Basalt startup driver: capture READY and complete original stderr.

Every readline is bracketed by raw time.monotonic_ns() samples. stderr is redirected byte for byte.
"""
import argparse, ctypes, ctypes.util, datetime, hashlib, json, os, platform, subprocess, sys, time
from pathlib import Path
CLOCK_MONOTONIC = 1
COMMON = ["--serve", "--gpu", "0", "--max-context", "2048", "--max-running", "1", "--spec", "0",
          "--diag-tier-frozen", "--diag-tier-ram", "160", "--diag-tier-vram", "24",
          "--conversation-cache-mib", "0", "--prompt-cache", "0", "--pool-workers", "15", "--reproducible"]
INFO_COMMIT = __import__('re').compile(r"^INFO commit=(\S+)\s*$")
INFO_ENGINE = __import__('re').compile(r"\bengine=(\S+)\s*$")
class Timespec(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]
def utc_now(): return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
def stream_entry(path): return {"sha256": sha256_file(path), "bytes": os.path.getsize(path)}
def probe_clock(root):
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    ts = Timespec()
    if libc.clock_getres(CLOCK_MONOTONIC, ctypes.byref(ts)) != 0:
        raise OSError(ctypes.get_errno(), "clock_getres failed")
    info = time.get_clock_info("monotonic")
    out = {"clock": "CLOCK_MONOTONIC", "clock_getres_ns": ts.tv_sec * 1000000000 + ts.tv_nsec,
           "python_time_get_clock_info": {"resolution": info.resolution, "monotonic": info.monotonic,
                                            "adjusted": info.adjusted, "implementation": info.implementation},
           "samples_ns": [time.monotonic_ns() for _ in range(64)]}
    with open(os.path.join(root, "clock_resolution.json"), "w") as f: json.dump(out, f, indent=2); f.write("\n")
def boot_id(): return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
def ticks(pid):
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19])
def field(words, name):
    for w in words:
        if w.startswith(name + "="): return int(w.split("=", 1)[1])
    return None
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True); ap.add_argument("--run-id", required=True); ap.add_argument("--arm", required=True)
    a = ap.parse_args(); root = os.path.abspath(a.root)
    manifest = json.loads(Path(root, "manifest.json").read_text())
    builds = json.loads(Path(root, "builds.json").read_text())
    env = json.loads(Path(root, "environment.json").read_text())
    b = builds[a.arm]; run_dir = Path(root, "runs", a.run_id); run_dir.mkdir(parents=True, exist_ok=False)
    ver_run = subprocess.run([b["binary"], "--version"], capture_output=True)
    if ver_run.returncode != 0: raise RuntimeError("basalt --version failed: " + ver_run.stderr.decode("utf-8", "replace"))
    version_out = ver_run.stdout.decode("utf-8").strip()
    (run_dir/"version.txt").write_bytes(ver_run.stdout)
    import re as _re
    vm = _re.match(r"^v(\S+) \(([^)]+)\)$", version_out)
    if not vm: raise RuntimeError("unexpected --version output: " + version_out)
    u = os.uname()
    osrel = ""
    for ln in Path("/etc/os-release").read_text().splitlines():
        if ln.startswith("PRETTY_NAME="): osrel = ln.split("=",1)[1].strip().strip('\"')
    glibc = platform.libc_ver()[1]
    mem_kib = int(next(x.split()[1] for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemTotal:")))
    commit_full = vm.group(2)
    host_run = {"os":"Linux","kernel":u.release,"arch":u.machine,"hostname":u.nodename,"distro":osrel,"glibc":glibc,
                "uname":os.uname().sysname+" "+os.uname().nodename+" "+os.uname().release+" "+os.uname().version+" "+os.uname().machine,
                "cpu":env["cpu"],"host_ram_mib":mem_kib//1024,"memory_total_mib":env["memory_total_mib"],"gpu":env["gpu"],
                "gpu_uuid":env.get("gpu_uuid"),"driver":env["driver"],"cuda":env["cuda"],"nvcc":env.get("nvcc","13.3.33"),"gcc":"14.2.0",
                "engine_version":vm.group(1),"commit":commit_full,"commit_short":commit_full[:10],"binary":b["binary"],"binary_sha256":b["binary_sha256"],
                "version_output":version_out,"allocator_path":"Linux non-Windows; kPreferHostVmm=false; pageable spans"}
    (run_dir/"host.json").write_text(json.dumps(host_run, indent=2) + "\n")
    probe_clock(root)
    cmd = [b["binary"], "--model", env["model"]["path"]] + COMMON
    outp, inp, errp, sp = run_dir/"stdout", run_dir/"stdin", run_dir/"stderr", run_dir/"read_samples.jsonl"
    with open(outp,"xb") as out, open(inp,"xb") as stdinf, open(errp,"xb") as errf, open(sp,"w") as samples:
        def sample(r): samples.write(json.dumps(r, separators=(",", ":")) + "\n"); samples.flush()
        events=[]; spawn_ns=time.monotonic_ns(); spawn_utc=utc_now()
        p=subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf, bufsize=0)
        events.append({"event":"spawn","mono_ns":spawn_ns,"utc":spawn_utc})
        pi={"pid":p.pid,"exe":os.readlink(f"/proc/{p.pid}/exe"),"exe_sha256":sha256_file(os.readlink(f"/proc/{p.pid}/exe")),
            "expected_binary":b["binary"],"expected_binary_sha256":b["binary_sha256"],"start_ticks":ticks(p.pid),"boot_id":boot_id(),
            "os":"Linux","kernel":u.release,"arch":u.machine,"glibc":glibc,"version_output":version_out,
            "host_json_sha256":sha256_file(run_dir/"host.json")}
        placement=None; line_index=0; engine=None; commit=None
        while True:
            sample({"stage":"before_readline","line_index":line_index,"mono_ns":time.monotonic_ns()})
            raw=p.stdout.readline()
            sample({"stage":"after_readline","line_index":line_index,"mono_ns":time.monotonic_ns()})
            if not raw: raise RuntimeError("engine exited before READY")
            out.write(raw); line=raw.decode("utf-8").rstrip("\n")
            if line=="READY 2048 stop": break
            if line.startswith("INFO "):
                if (m:=INFO_COMMIT.match(line)): commit=m.group(1)
                if (m:=INFO_ENGINE.search(line)): engine=m.group(1)
                if "expert_slots=" in line:
                    w=line.split(); placement={k:field(w,k) for k in ("expert_slots","expert_slots_primary","ram_experts_mib","spill_experts","spill_total","spill_bytes")}
            elif not line.startswith(("STATS",)):
                raise RuntimeError("unexpected engine line: " + line)
            line_index += 1
        ready_ns=time.monotonic_ns(); events.append({"event":"ready","mono_ns":ready_ns,"utc":utc_now()})
        p.stdin.write(b"QUIT\n"); p.stdin.flush(); stdinf.write(b"QUIT\n"); stdinf.flush(); p.stdin.close()
        out.write(p.stdout.read()); rc=p.wait(timeout=120); exit_ns=time.monotonic_ns()
        events.append({"event":"exit","mono_ns":exit_ns,"utc":utc_now()})
    streams={"stdout":stream_entry(outp),"stdin":stream_entry(inp),"stderr":stream_entry(errp),"read_samples":stream_entry(sp),
             "version":stream_entry(run_dir/"version.txt"),"host":stream_entry(run_dir/"host.json")}
    (run_dir/"proc.json").write_text(json.dumps(pi,indent=2)+"\n")
    (run_dir/"timing.json").write_text(json.dumps({"clock":"CLOCK_MONOTONIC","boot_id":pi["boot_id"],"events":events},indent=2)+"\n")
    (run_dir/"hashes.json").write_text(json.dumps(streams,indent=2)+"\n")
    plan=next(r for r in manifest["run_plan"] if r["run_id"]==a.run_id)
    row={"run_id":a.run_id,"workload":plan["workload"],"round":plan["round"],"slot":plan["slot"],"arm":a.arm,"pid":p.pid,
         "exit":rc,"command":" ".join(cmd),"utc_start":spawn_utc,"utc_end":events[-1]["utc"],"driver_sha256":sha256_file(__file__),
         "binary_sha256":sha256_file(b["binary"]),"engine_version":engine,"commit":commit,"boot_id":pi["boot_id"],
         "proc_start_ticks":pi["start_ticks"],"streams":streams,"startup_ms":round((ready_ns-spawn_ns)/1e6,3),
         "placement":placement,"run_dir":f"runs/{a.run_id}"}
    with open(Path(root,"log.jsonl"),"a") as f: f.write(json.dumps(row,separators=(",",":"))+"\n")
    return 0 if rc==0 else 1
if __name__=="__main__": sys.exit(main())
