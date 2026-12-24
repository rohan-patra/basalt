#!/usr/bin/env python3
"""Invoke driver.py once per manifest run_plan entry (single run)."""
import json, os, subprocess, sys

root = os.path.dirname(os.path.abspath(__file__))
manifest = json.load(open(os.path.join(root, "manifest.json")))
plan = manifest["run_plan"]
assert len(plan) == 1, "fixture plan has exactly one run"
for run in plan:
    cmd = [sys.executable, os.path.join(root, "driver.py"), "--root", root,
           "--run-id", run["run_id"], "--workload", run["workload"], "--arm", run["arm"]]
    rc = subprocess.call(cmd)
    if rc != 0:
        sys.exit(rc)
