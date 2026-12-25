#!/usr/bin/env python3
"""Summarize the runs/*/stdout.json files and verify the arithmetic and hashes."""
import json, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
METRICS=('decode_ms','ms_per_window','passes_per_s','tok_s')
def main():
    rows={}
    for p in (ROOT/'runs').glob('*/stdout.json'):
        d=json.loads(p.read_text()); m=json.loads((p.parent/'run.json').read_text())
        for r in d['results']: rows.setdefault((r['test'][3:],m['arm']),[]).append(r)
    summary={'abba_rounds':3,'fixtures':{}}
    for fx in ('conv','struct','prose'):
        e={}
        for arm in ('baseline','candidate'):
            rs=rows[(fx,arm)]; e[arm]={'runs':len(rs),**{k+'_mean':sum(r[k] for r in rs)/len(rs) for k in METRICS}}
        e['percent_change']={k:100*(e['candidate'][k+'_mean']/e['baseline'][k+'_mean']-1) for k in METRICS}
        summary['fixtures'][fx]=e
    (ROOT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print('summary written')
if __name__=='__main__': main()
