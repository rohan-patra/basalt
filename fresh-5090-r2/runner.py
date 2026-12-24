#!/usr/bin/env python3
"""Serial ABBA runner for the preregistered fresh capture."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    log = ROOT / "log.jsonl"
    comparison = ROOT / "token-comparison.jsonl"
    for entry in manifest["run_plan"]:
        cmd = [sys.executable, str(ROOT / "driver.py"), "--manifest", str(ROOT / "manifest.json"),
               "--run-id", entry["run_id"], "--summary-log", str(log), "--token-comparison", str(comparison)]
        subprocess.run(cmd, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
