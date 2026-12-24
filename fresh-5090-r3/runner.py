#!/usr/bin/env python3
"""Serial ABBA runner for the preregistered capture with clock-order checks."""
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
def main():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    log = ROOT / "log.jsonl"; comparison = ROOT / "token-comparison.jsonl"
    previous = None
    for entry in manifest["run_plan"]:
        cmd = [sys.executable, str(ROOT / "driver.py"), "--manifest", str(ROOT / "manifest.json"),
               "--run-id", entry["run_id"], "--summary-log", str(log), "--token-comparison", str(comparison)]
        subprocess.run(cmd, check=True)
        timing = json.loads((ROOT / "runs" / entry["run_id"] / "timing.json").read_text())
        spawn = timing["events"][0]["mono_ns"]; exit_ns = timing["events"][-1]["mono_ns"]
        if previous is not None:
            assert timing["boot_id"] == previous["boot_id"]
            assert spawn > previous["exit_ns"], "next spawn overlaps previous exit on CLOCK_MONOTONIC"
        previous = {"boot_id": timing["boot_id"], "exit_ns": exit_ns}
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
