#!/usr/bin/env python3
"""Serial runner: invokes driver.py once per manifest run_plan entry, in order."""
import json
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    manifest = json.loads((root / "manifest.json").read_text())
    for plan in manifest["run_plan"]:
        cmd = [sys.executable, str(root / "driver.py"),
               "--manifest", str(root / "manifest.json"),
               "--run-id", plan["run_id"],
               "--summary-log", str(root / "log.jsonl"),
               "--token-comparison", str(root / "token-comparison.jsonl")]
        rc = subprocess.run(cmd, stdout=subprocess.DEVNULL).returncode
        if rc != 0:
            print(f"run {plan['run_id']} failed rc={rc}", file=sys.stderr)
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
