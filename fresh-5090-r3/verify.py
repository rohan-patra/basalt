#!/usr/bin/env python3
"""Independent replay verifier for the fresh native capture."""
import hashlib, json, tarfile
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parent
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def epoch_ms(s):
    dt = datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)
def main():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    for item in manifest["files"].values():
        assert sha(ROOT / item["path"]) == item["sha256"], item["path"]
    rows = [json.loads(x) for x in (ROOT / "log.jsonl").read_text().splitlines()]
    plan = manifest["run_plan"]
    assert len(rows) == len(plan) == 24
    assert [r["run_id"] for r in rows] == [p["run_id"] for p in plan]
    comp = [json.loads(x) for x in (ROOT / "token-comparison.jsonl").read_text().splitlines()]
    assert len(comp) == 72
    builds = manifest["builds"]; boot_ids = set(); pids = set(); tokens = 0; prev_end = 0; end_by_run = {}
    prev_exit_ns = None; first_spawn_ns = None; last_exit_ns = None
    for row, entry in zip(rows, plan):
        rd = ROOT / row["run_dir"]
        stdout = (rd / "stdout").read_bytes(); stdin = (rd / "stdin").read_bytes(); stderr = (rd / "stderr").read_bytes()
        assert sha(rd / "stdout") == row["streams"]["stdout"]["sha256"]
        assert sha(rd / "stdin") == row["streams"]["stdin"]["sha256"]
        assert sha(rd / "stderr") == row["streams"]["stderr"]["sha256"] and len(stderr) == 0
        for stream, data in (("stdout", stdout), ("stdin", stdin), ("stderr", stderr)):
            assert len(data) == row["streams"][stream]["bytes"]
        assert json.loads((rd / "hashes.json").read_text()) == row["streams"]
        proc = json.loads((rd / "proc.json").read_text()); timing = json.loads((rd / "timing.json").read_text())
        assert type(row["proc_start_ticks"]) is int and type(proc["start_ticks"]) is int
        assert row["proc_start_ticks"] == proc["start_ticks"]
        assert proc["pid"] == row["pid"] and proc["exe_sha256"] == row["binary_sha256"]
        assert proc["boot_id"] == row["boot_id"] == timing["boot_id"]
        assert timing["events"][0]["event"] == "spawn" and timing["events"][1]["event"] == "ready"
        assert timing["events"][-1]["event"] == "exit"
        assert timing["events"][0]["mono_ns"] // 10_000_000 == proc["start_ticks"]
        assert all(type(e["mono_ns"]) is int for e in timing["events"])
        assert all(timing["events"][i]["mono_ns"] < timing["events"][i+1]["mono_ns"] for i in range(len(timing["events"])-1))
        spawn_ns = timing["events"][0]["mono_ns"]; exit_ns = timing["events"][-1]["mono_ns"]
        if prev_exit_ns is not None:
            assert spawn_ns > prev_exit_ns, (row["run_id"], spawn_ns, prev_exit_ns)
        else:
            first_spawn_ns = spawn_ns
        prev_exit_ns = exit_ns; last_exit_ns = exit_ns
        assert len(timing["events"]) == 6
        for ev in timing["events"][2:5]:
            assert ev["event"] == "request" and ev["send_ns"].__class__ is int
            assert ev["done_ns"] == ev["mono_ns"] and type(ev["done_ns"]) is int
            assert ev["done_ns"] > ev["send_ns"]
            assert round((ev["done_ns"] - ev["send_ns"]) / 1e6, 3) == ev["duration_ms"]
        for i in (2, 3, 4):
            assert timing["events"][i]["send_ns"] > timing["events"][i-1]["mono_ns"] if i == 2 else timing["events"][i]["send_ns"] > timing["events"][i-1]["mono_ns"]
        boot_ids.add(row["boot_id"]); assert row["pid"] not in pids; pids.add(row["pid"])
        build = builds[row["arm"]]
        assert row["binary_sha256"] == build["binary_sha256"]
        assert row["commit"] == build["short"] and row["engine_version"] == "0.11.0"
        assert row["driver_sha256"] == manifest["files"]["driver"]["sha256"]
        assert entry == {k: row[k] for k in ("run_id", "workload", "round", "slot", "arm")}
        start, end = epoch_ms(row["utc_start"]), epoch_ms(row["utc_end"])
        assert start >= prev_end and end > start; prev_end = end; end_by_run[row["run_id"]] = end
        assert end - start >= int(row["startup_ms"] + row["prompt_ms"] + row["decode_ms"])
        assert int((rd / "stdout").stat().st_mtime * 1000) + 2000 >= end
        lines = stdout.decode().splitlines()
        assert sum(l == "READY 2048 stop" for l in lines) == 1
        assert sum(l.startswith("REUSED 0") for l in lines) == 3
        assert any(l == f"INFO commit={build['short']}" for l in lines)
        assert any(l.startswith("INFO ") and "engine=0.11.0" in l for l in lines)
        assert any(l.startswith("INFO ") and "expert_slots=672" in l and "ram_experts_mib=17920" in l and
                   "spill_experts=9184" in l and "spill_total=14336" in l and "spill_bytes=38520524672" in l for l in lines)
        tlines = [l for l in lines if l.startswith("T ")]; dlines = [l.split() for l in lines if l.startswith("DONE ")]
        assert len(tlines) == 288 and len(dlines) == 3
        gens = [l for l in stdin.decode().splitlines() if l.startswith("GEN ")]
        assert len(gens) == 3 and stdin.decode().splitlines()[-1] == "QUIT"
        assert row["generated_tokens"] == 288 and row["matched_tokens"] == 288
        assert row["unbuffered_reads"] == sum(int(d[12]) for d in dlines)
        assert row["prompt_ms"] == round(sum(float(d[3]) for d in dlines), 3)
        assert row["decode_ms"] == round(sum(float(d[4]) for d in dlines), 3)
        placement = {"expert_slots": 672, "expert_slots_primary": 672,
                     "ram_experts_mib": (160 * 28 * 4194308) // (1 << 20),
                     "spill_experts": 9184, "spill_total": 14336, "spill_bytes": 9184 * 4194308}
        assert row["placement"] == placement == {"expert_slots": 672, "expert_slots_primary": 672,
            "ram_experts_mib": 17920, "spill_experts": 9184, "spill_total": 14336, "spill_bytes": 38520524672}
        for pos, (q, d, ev) in enumerate(zip(row["requests"], dlines, timing["events"][2:5])):
            assert q["request_index"] == pos and q["command"] == gens[pos]
            assert q["prompt_ms"] == float(d[3]) and q["decode_ms"] == float(d[4])
            assert ev["duration_ms"] == round(q["prompt_ms"] + q["decode_ms"], 3)
            assert ev["send_ns"] > timing["events"][pos + 1]["mono_ns"] if pos == 0 else ev["send_ns"] > timing["events"][pos + 1]["mono_ns"]
            assert q["read_ms"] == float(d[17]) and q["read_ms"] < q["prompt_ms"]
            assert q["file_blobs"] == int(d[12]) and q["ram_blobs"] == int(d[11]) == 0
            assert q["hits"] == int(d[9]) and q["lookups"] == int(d[10])
            assert q["generated"] == int(d[1]) and q["offloaded"] == int(d[15]) and q["windows"] == int(d[16])
            actual = tlines[pos * 96:(pos + 1) * 96]
            assert q["actual_sha256"] == hashlib.sha256(",".join(l.split()[1] for l in actual).encode()).hexdigest()
            tokens += q["generated"]
    assert len(boot_ids) == 1 and tokens == 6912
    mono_span = round((epoch_ms(rows[-1]["utc_end"]) - epoch_ms(rows[0]["utc_start"])) / 1000, 3)
    assert abs(round((last_exit_ns - first_spawn_ns) / 1e9, 3) - mono_span) <= 0.002
    for c in comp:
        assert c["match"] and c["expected"] == c["actual"] and len(c["actual"]) == 96
    seen = set()
    with tarfile.open(ROOT / "runs.tar.gz", "r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile(): continue
            seen.add(m.name); rel = m.name[len("runs/"):] if m.name.startswith("runs/") else m.name
            assert tf.extractfile(m).read() == (ROOT / "runs" / rel).read_bytes()
            assert m.uid == 1000 and m.gid == 1000 and m.uname == "node"
            assert m.mtime == end_by_run[rel.split("/", 1)[0]] // 1000
    assert len(seen) == 24 * 6
    print(f"verified {len(rows)} raw captures, 72 requests, 6912 token IDs, 24 integer start_ticks, 144 integer mono_ns, 23 exit-before-spawn gaps, {mono_span:.3f} s monotonic span equals UTC span")
if __name__ == "__main__":
    main()
