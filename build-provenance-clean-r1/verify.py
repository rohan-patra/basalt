#!/usr/bin/env python3
import json, hashlib
from pathlib import Path
R=Path(__file__).resolve().parent
rb=lambda p:(R/p).read_bytes()
rj=lambda p:json.loads(rb(p))
sha=lambda b:hashlib.sha256(b).hexdigest()
ok=0
def chk(x,n):
    global ok
    if not x: raise SystemExit('FAIL '+n)
    ok+=1
m=rj('manifest.json'); b=rj('builds.json'); f=rj('filtering.json')
want=['verify.py','builds.json','filtering.json','baseline/configure.log','baseline/CMakeCache.txt','baseline/configure.json','baseline/sha256sum.txt','baseline/source-status.txt','candidate/configure.log','candidate/CMakeCache.txt','candidate/configure.json','candidate/sha256sum.txt','candidate/source-status.txt']
chk(set(m['files'])==set(want),'manifest file set')
for k,v in m['files'].items(): chk(v['path']==k and v['sha256']==sha(rb(k)),'hash '+k)
chk(list(b)==['baseline','candidate'],'build arms')
for arm in ('baseline','candidate'):
    c=b[arm]
    chk(c['source_commit']==m['sources'][arm]['commit'],arm+' revision')
    chk(c['binary_sha256']==m['sources'][arm]['binary_sha256'],arm+' binary hash')
    chk(c['bench_sha256']==m['sources'][arm]['bench_sha256'],arm+' bench hash')
    chk(c['source_tree_clean'] is True and c['local_patches']==[] and c['untracked_source_files']==[],arm+' clean')
    cache=(R/arm/'CMakeCache.txt').read_text(); chk('CMAKE_CUDA_ARCHITECTURES:STRING=120' in cache,arm+' cache arch')
    chk(sha(rb(arm+'/CMakeCache.txt'))==c['cmake_cache_sha256'],arm+' cache hash')
    chk(sha(rb(arm+'/configure.log'))==c['configure_log_sha256'],arm+' log hash')
    chk(sha(rb(arm+'/sha256sum.txt'))==sha((c['binary_sha256']+'  '+c['binary']+'\n'+c['bench_sha256']+'  '+c['bench_binary']+'\n').encode()),arm+' sha256sum file')
    st=(R/arm/'source-status.txt').read_text(); chk(c['source_commit'] in st and 'status --porcelain=v1 --untracked-files=all\n' in st,arm+' source status')
    seg=st.split('status --porcelain=v1 --untracked-files=all\n',1)[1].split('$ git -C ')[0]; chk(seg=='',arm+' porcelain')
print(f'checks={ok} failures=0 VERIFY OK')
