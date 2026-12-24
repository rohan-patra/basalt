#!/usr/bin/env python3
"""Invoke driver.py for each manifest run_plan entry, sequentially."""
import json, os, subprocess, sys
root = os.path.dirname(os.path.abspath(__file__))
manifest = json.load(open(os.path.join(root, "manifest.json")))
for run in manifest["run_plan"]:
    rc = subprocess.call([sys.executable, os.path.join(root, "driver.py"), "--root", root,
                          "--run-id", run["run_id"], "--arm", run["arm"]])
    if rc != 0: sys.exit(rc)
