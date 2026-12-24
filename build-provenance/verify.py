#!/usr/bin/env python3
# Verify the build provenance packet: file hashes, clean source records, configure logs,
# CMAKE_CUDA_ARCHITECTURES cache entries, and the binary/revision/hash mapping.
import json, hashlib, re
from pathlib import Path
R = Path(__file__).resolve().parent
OK = 0
def rb(p): return (R/p).read_bytes()
def rj(p): return json.loads(rb(p))
def sha(b): return hashlib.sha256(b).hexdigest()
def chk(x, name):
    global OK
    assert x, name
    OK += 1
m = rj('manifest.json')
b = rj('builds.json')
want = ['verify.py','builds.json','baseline/configure.log','baseline/CMakeCache.txt','baseline/configure.json','baseline/sha256sum.txt','baseline/source-status.txt','candidate/configure.log','candidate/CMakeCache.txt','candidate/configure.json','candidate/sha256sum.txt','candidate/source-status.txt']
chk(list(m['files']) == want, 'manifest file set')
for k,v in m['files'].items(): chk(v['path']==k and v['sha256']==sha(rb(k)), f'hash {k}')
chk(list(b) == ['baseline','candidate'], 'build arms')
chk(list(m['sources']) == ['baseline','candidate'], 'sources arms')
for arm in ['baseline','candidate']:
    c = b[arm]; p = arm + '/'
    chk(c['source_commit'] == m['sources'][arm]['commit'], arm+' manifest revision')
    chk(c['binary_sha256'] == m['sources'][arm]['binary_sha256'], arm+' manifest binary')
    chk(c['source_tree_clean'] is True and c['local_patches'] == [] and c['untracked_source_files'] == [], arm+' clean')
    chk(c['configure_exit'] == 0 and c['build_exit'] == 0, arm+' exits')
    chk(c['cmake_cuda_architectures'] == '120' and c['cmake_cuda_architectures_cache_entry'] == 'CMAKE_CUDA_ARCHITECTURES:STRING=120', arm+' arch record')
    log = rb(p+'configure.log').decode()
    chk('CMAKE_CUDA_ARCHITECTURES' not in log and 'fatal' not in log.lower(), arm+' log no fatal')
    chk('-- basalt: x86-64, AVX2 / AVX-512 CPU kernels; CUDA arch 120' in log, arm+' target arch line')
    chk('-- basalt: CUDA arch 120' in log, arm+' CUDA arch line')
    chk('-- Build files have been written to: ' + c['configure_cwd'] + '/build' if 'configure_cwd' in c else '-- Build files have been written' in log, arm+' configure finished')
    chk('-- Configuring done' in log and '-- Generating done' in log, arm+' configure done')
    cache = rb(p+'CMakeCache.txt').decode()
    chk('CMAKE_CUDA_ARCHITECTURES:STRING=120' in cache, arm+' cache arch entry')
    chk(sha(rb(p+'CMakeCache.txt')) == c['cmake_cache_sha256'], arm+' cache hash')
    chk(sha(rb(p+'configure.log')) == c['configure_log_sha256'], arm+' log hash')
    chk(sha(rb(p+'sha256sum.txt')) == sha((c['binary_sha256']+'  '+c['binary']+'\n').encode()), arm+' sha256sum file')
    st = rb(p+'source-status.txt').decode()
    chk(c['source_commit'] in st and 'status --porcelain=v1 --untracked-files=all\n' in st and st.endswith('\n'), arm+' source status')
    # clean status means no porcelain output between the status command and the next command
    seg = st.split('status --porcelain=v1 --untracked-files=all\n', 1)[1].split('$ git -C ')[0]
    chk(seg == '', arm+' porcelain empty')
    chk(c['configure_command'] == 'cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER=nvcc -DCMAKE_CUDA_ARCHITECTURES=120', arm+' configure command')
    chk(c['build_command'].startswith(c['configure_command'] + ' && cmake --build build -j 32 --target basalt'), arm+' build command')
print(f'checks={OK} failures=0 VERIFY OK')
