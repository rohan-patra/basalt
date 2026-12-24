#!/usr/bin/env python3
"""Replay the stored stdout transcripts against model-5090.log and token comparison."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
rows = [json.loads(x) for x in (ROOT / "model-5090.log").read_text().splitlines()]
comparison = [json.loads(x) for x in (ROOT / "model-5090-token-comparison.jsonl").read_text().splitlines()]
assert len(rows) == 24 and len(comparison) == 72
assert len({r["run_id"] for r in rows}) == 24
assert len({r["pid"] for r in rows}) == 24
tokens = 0
builds = json.loads((ROOT / "model-5090-builds.json").read_text())
for row in rows:
    lines = (ROOT / row["transcript"]).read_text().splitlines()
    assert sum(l == "READY 2048 stop" for l in lines) == 1
    assert row["engine_version"] == "0.11.0"
    assert builds[row["arm"]]["version"] == "0.11.0" and builds[row["arm"]]["clean"] and row["binary_sha256"] == builds[row["arm"]]["binary_sha256"]
    assert "--model /models/mistral5-nano-preview-mxfp4.basalt --serve --gpu 0" in row["command"]
    assert " engine=0.11.0" in next(l for l in lines if l.startswith("INFO "))
    assert sum(l.startswith("REUSED 0") for l in lines) == 3
    tlines = [l for l in lines if l.startswith("T ")]
    dlines = [l.split() for l in lines if l.startswith("DONE ")]
    assert len(tlines) == 288 and len(dlines) == 3
    assert row["generated_tokens"] == 288 and row["matched_tokens"] == 288
    assert row["unbuffered_reads"] == sum(int(d[12]) for d in dlines)
    assert row["prompt_ms"] == round(sum(float(d[3]) for d in dlines), 3)
    assert row["decode_ms"] == round(sum(float(d[4]) for d in dlines), 3)
    for q, d in zip(row["requests"], dlines):
        assert q["prompt_ms"] == float(d[3])
        assert q["decode_ms"] == float(d[4])
        assert q["read_ms"] == float(d[17])
        assert q["file_blobs"] == int(d[12])
        assert q["hits"] == int(d[9]) and q["lookups"] == int(d[10])
        assert q["offloaded"] == int(d[15]) and q["windows"] == int(d[16])
        assert q["generated"] == int(d[1])
    tokens += len(tlines)
    startup = [l for l in lines if l.startswith("INFO ")]
    assert any("expert_slots=672" in l and "ram_experts_mib=18032" in l and "spill_experts=9184" in l and "spill_total=14336" in l and "spill_bytes=38520524672" in l for l in startup)
for rec in comparison:
    assert rec["match"] and rec["expected"] == rec["actual"] and len(rec["actual"]) == 96
print(f"verified {len(rows)} transcripts, {len(comparison)} requests, {tokens} token IDs")
