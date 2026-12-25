#!/usr/bin/env python3
import hashlib, json, re, sys
from pathlib import Path

OUT = Path(__file__).resolve().parent
SRC = OUT
ARMS = {"baseline": "42206052f0f55cbbf46b0a6ab837b74856c967f6", "candidate": "569bd7bf5d940d1c2b679fffaaccd40f1fab69d2"}
METRICS = ("decode_ms", "ms_per_window", "passes_per_s", "tok_s")
checks = failures = 0


def check(ok, what):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", what)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sums(root, skip):
    listed = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        listed[name.removeprefix("./")] = digest
    actual = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()} - skip
    check(set(listed) == actual, f"{root}: SHA256SUMS file list")
    for name, digest in listed.items():
        check((root / name).is_file() and sha(root / name) == digest, f"{root}: hash {name}")


def close(a, b):
    # both sides rounded or one rounded: within 6-significant-digit rounding
    return abs(a - b) <= 5.01e-6 * max(abs(a), abs(b))


def preserved(raw, new, path):
    if isinstance(raw, dict):
        check(isinstance(new, dict) and set(raw) == set(new), f"{path}: keys")
        for k in raw:
            preserved(raw[k], new.get(k), f"{path}.{k}")
    elif isinstance(raw, list):
        check(isinstance(new, list) and len(raw) == len(new), f"{path}: length")
        for i, (a, b) in enumerate(zip(raw, new)):
            preserved(a, b, f"{path}[{i}]")
    elif isinstance(raw, float):
        check(float("%.6g" % raw) == new, f"{path}: {raw} -> {new}")
    else:
        check(raw == new, f"{path}: {raw!r} -> {new!r}")


mjson = json.loads((OUT / "manifest.json").read_text())
want = {str(x.relative_to(OUT)) for x in OUT.rglob("*") if x.is_file()} - {"manifest.json", "SHA256SUMS"}
check(set(mjson["files"]) == want, "manifest file list")
for k, v in mjson["files"].items():
    check(v["path"] == k and v["sha256"] == sha(OUT / k), f"manifest hash {k}")
sums(SRC, {"SHA256SUMS"})
sums(OUT, {"SHA256SUMS"})
names = sorted(p.name for p in (OUT / "runs").iterdir())
check(len(names) == 12 and names == sorted(p.name for p in (SRC / "runs").iterdir()), "run count and names")
check([n[:2] for n in names] == ["%02d" % i for i in range(12)], "run index order")

runs, previous_end, hashes, shared = [], "", {}, set()
for index, name in enumerate(names):
    d, s = OUT / "runs" / name, SRC / "runs" / name
    for f in ("run.json", "stderr.log"):
        check((d / f).read_bytes() == (s / f).read_bytes(), f"{name}/{f} copied")
    m = json.loads((d / "run.json").read_text())
    raw = json.loads((s / "stdout.json").read_text())
    text = (d / "stdout.json").read_text()
    new = json.loads(text)
    runs.append((m, raw))
    preserved(raw, new, name)
    for token in re.findall(r'(?<=[:\[,])-?\d+\.\d+(?:e[+-]?\d+)?(?=[,}\]])', text):
        check("%.6g" % float(token) == token, f"{name}: format {token}")
    for field, f in (("stdout_sha256", "stdout.md"), ("stdout_json_sha256", "stdout.json"), ("stderr_sha256", "stderr.log")):
        check(m[field] == sha(s / f), f"{name}: manifest {field} against raw")
    arm = ("baseline", "candidate", "candidate", "baseline")[index % 4]
    check(m["run_id"] == name and m["arm"] == arm and m["round"] == index // 4 + 1, f"{name}: ABBA order")
    check(previous_end <= m["started_at"] < m["finished_at"], f"{name}: time order")
    check("2026-12-25T00:20:00Z" <= m["started_at"] and m["finished_at"] <= "2026-12-25T00:37:25Z", f"{name}: capture window")
    previous_end = m["finished_at"]
    check(m["exit_code"] == 0, f"{name}: exit code")
    check(m["commit"] == ARMS[m["arm"]] == raw["commit"], f"{name}: commit")
    identity = (m["binary"], m["binary_sha256"], m["bench_binary"], m["bench_sha256"])
    check(hashes.setdefault(m["arm"], identity) == identity, f"{name}: binary and bench hashes")
    check(m["command"][0] == m["bench_binary"], f"{name}: command binary")
    log = (s / "stderr.log").read_text()
    shared.add(tuple(re.findall(r"SHA-256 ([0-9a-f]+)\)|(GPU-[0-9a-f-]+)", log)))

    check([r["test"] for r in raw["results"]] == ["tg conv", "tg struct", "tg prose"], f"{name}: fixtures")
    md = (d / "stdout.md").read_text()
    check(md == (s / "stdout.md").read_text(), f"{name}: stdout.md equals raw")
    table = [[c.strip() for c in l.strip("|").split("|")] for l in md.splitlines() if l.startswith("| tg ")]
    check(len(table) == 3, f"{name}: table rows")
    check(len({len(l) for l in md.splitlines() if l.startswith("|")}) == 1, f"{name}: table widths")
    for row, r, sm in zip(table, raw["results"], raw["summary"]):
        where = f"{name} {r['test']}"
        check(close(r["tok_s"], 1000 * r["tokens"] / r["decode_ms"]), f"{where}: tok_s")
        check(close(r["ms_per_window"], r["decode_ms"] / r["windows"]), f"{where}: ms_per_window")
        check(close(r["passes_per_s"], 1000 * r["windows"] / r["decode_ms"]), f"{where}: passes_per_s")
        check(close(r["acceptance_pct"], 100 * r["accepted"] / r["drafted"]), f"{where}: acceptance")
        check(close(r["tokens_per_pass"], r["tokens"] / (r["tokens"] - r["accepted"])), f"{where}: tokens_per_pass")
        check(close(r["mean_draft_len"], r["drafted"] / r["windows"]), f"{where}: draft length")
        check(close(r["hit_pct"], 100 * r["hits"] / r["lookups"]), f"{where}: hit_pct")
        check(row == [r["test"], "%.0f" % r["tok_s"], "%.1f" % r["acceptance_pct"], "%.2f" % r["mean_draft_len"]], f"{where}: table vs JSON")
        check(sm["test"] == r["test"] and close(sm["tok_s_mean"], r["tok_s"]) and sm["tok_s_stddev"] == 0
              and close(sm["accept_pct_mean"], r["acceptance_pct"]) and close(sm["draft_len_mean"], r["mean_draft_len"]), f"{where}: run summary")
        printed = re.search(r"run 1 %s\s+([\d.]+) tok/s, (\d+) tokens" % r["test"][3:], log)
        check(bool(printed) and printed[1] == "%.1f" % r["tok_s"] and int(printed[2]) == r["tokens"], f"{where}: stderr vs JSON")

check(hashes["baseline"][1] != hashes["candidate"][1] and hashes["baseline"][3] != hashes["candidate"][3], "arms use different binaries")
check(len(shared) == 1, "same model and GPU in every run")

summary = json.loads((OUT / "summary.json").read_text())
summary_md = (OUT / "summary.md").read_text()
check(summary["abba_rounds"] == 3, "abba_rounds")
for fixture in ("conv", "struct", "prose"):
    entry, means = summary["fixtures"][fixture], {}
    for arm in ARMS:
        rows = [r for m, d in runs if m["arm"] == arm for r in d["results"] if r["test"] == "tg " + fixture]
        check(entry[arm]["runs"] == len(rows) == 6, f"{fixture} {arm}: runs")
        means[arm] = {k: sum(r[k] for r in rows) / len(rows) for k in METRICS}
        for k in METRICS:
            check(close(entry[arm][k + "_mean"], means[arm][k]), f"{fixture} {arm}: {k}_mean")
    for k in METRICS:
        change = (means["candidate"][k] / means["baseline"][k] - 1) * 100
        check(close(entry["percent_change"][k], change), f"{fixture}: {k} change")
        line = "| %s | %s_mean | %.6g | %.6g | %.6g |" % (fixture, k, entry["baseline"][k + "_mean"], entry["candidate"][k + "_mean"], entry["percent_change"][k])
        check(line in summary_md, f"{fixture}: {k} summary.md row")

print(f"checks={checks} failures={failures} " + ("VERIFY OK" if not failures else "VERIFY FAILED"))
sys.exit(1 if failures else 0)
