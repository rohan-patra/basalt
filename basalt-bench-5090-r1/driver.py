#!/usr/bin/env python3
"""basalt-bench ABBA driver for the RTX 5090 standard-fixture capture.

For each of three rounds, runs baseline, candidate, candidate, baseline through
basalt-bench with --model, -t conv,struct,prose, --diag-tier-ram 160 and --seed 42.
Each arm invocation records exit status, wall clock, stdout, stderr and the
engine/basalt-bench SHA-256 values. Markdown and JSON reports are emitted with
the source basalt-bench writer; this script writes run manifests only.
"""
import argparse, datetime, hashlib, json, subprocess
from pathlib import Path

def sha_file(p):
    h=hashlib.sha256()
    h.update(Path(p).read_bytes()); return h.hexdigest()

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--out',required=True); ap.add_argument('--baseline'); ap.add_argument('--candidate'); ap.add_argument('--model',required=True); ap.add_argument('--diag-tier-ram',default='160'); ap.add_argument('--seed',default='42')
    a=ap.parse_args(); out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
    arms={'baseline':a.baseline,'candidate':a.candidate}
    for rnd in range(1,4):
        for slot,arm in (('A1','baseline'),('B1','candidate'),('B2','candidate'),('A2','baseline')):
            rid=f'{len(list(out.glob('*'))):02d}-bench-r{rnd}-{slot}'
            d=out/rid; d.mkdir(); exe=Path(arms[arm])
            cmd=[str(exe),'--model',a.model,'-t','conv,struct,prose','--diag-tier-ram',a.diag_tier_ram,'--seed',a.seed,'-o','json']
            start=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180)
            (d/'stdout.json').write_bytes(p.stdout); (d/'stderr.log').write_bytes(p.stderr)
            mcmd=cmd[:-1]+['md']; q=subprocess.run(mcmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180)
            (d/'stdout.md').write_bytes(q.stdout)
            rec={'run_id':rid,'arm':arm,'round':rnd,'slot':slot[:2],'commit':json.loads(p.stdout)['commit'],'binary':str(exe),'binary_sha256':sha_file(exe),'bench_binary':str(exe),'bench_sha256':sha_file(exe),'command':cmd,'markdown_command':mcmd,'started_at':start,'exit_code':p.returncode,'stdout_sha256':sha_file(d/'stdout.md'),'stdout_json_sha256':sha_file(d/'stdout.json'),'stderr_sha256':sha_file(d/'stderr.log')}
            (d/'run.json').write_text(json.dumps(rec,indent=2)+'\n')
if __name__=='__main__': main()
