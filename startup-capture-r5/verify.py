#!/usr/bin/env python3
"""Verify the startup-capture-r5 packet: hashes, complete startup stderr, corrected spill/RAM arithmetic,
pack/layout identity, clock separation, trace ordering, and tar equality."""
import calendar, datetime, hashlib, json, os, sys, tarfile
R = os.path.dirname(os.path.abspath(__file__))
fails=[]; n=0
def chk(c,m):
    global n; n+=1
    if not c: fails.append(m)
rb=lambda p: open(os.path.join(R,p),'rb').read()
rj=lambda p: json.loads(rb(p))
sha=lambda b: hashlib.sha256(b).hexdigest()
m=rj('manifest.json'); env=rj('environment.json'); builds=rj('builds.json'); pv=rj('provenance.json'); clk=rj('clock_resolution.json'); flt=rj('filtering.json')
chk(list(m)==['capture_id','host','files','builds','run_plan'], 'manifest key order')
chk(m['capture_id']=='basalt-pr3997-startup-capture-r5' and m['host']=='wrx80-bench', 'manifest identity')
chk(env['capture_id']=='basalt-pr3997-startup-capture-r5' and env['host']=='wrx80-bench', 'environment identity')
chk(env['os']=='Linux' and env['kernel']=='6.12.61' and env['arch']=='x86_64' and env['glibc']=='2.39-0ubuntu8.5', 'environment Linux OS')
chk(rb('host/uname.txt').decode()==env['uname']+'\n' and env['uname'].startswith('Linux wrx80-bench 6.12.61'), 'uname raw file')
chk('PRETTY_NAME="Ubuntu 24.04.1 LTS"' in rb('host/os-release.txt').decode() and 'VERSION_ID="24.04"' in rb('host/os-release.txt').decode(), 'os-release raw file')
chk('AMD Ryzen Threadripper PRO 5995WX 64-Core Processor' in rb('host/lscpu.txt').decode() and 'Architecture:' in rb('host/lscpu.txt').decode(), 'lscpu raw file')
chk('release 13.3, V13.3.33' in rb('host/nvcc-version.txt').decode(), 'nvcc raw file')
pm=rb('host/platform-memory.txt').decode()
chk('#if defined(_WIN32)' in pm and 'kPreferHostVmm = true' in pm and '#else' in pm and 'kPreferHostVmm = false' in pm and 'lines 162-171 at 3033a4906c and 9d7d647775' in pm, 'platform source branch excerpt')
want=['provenance.json','driver.py','runner.py','verify.py','builds.json','environment.json','nvidia-smi.txt','clock_resolution.json','filtering.json','README.md','model/experts.layout','model/metadata.json','host/uname.txt','host/os-release.txt','host/nvcc-version.txt','host/lscpu.txt','host/platform-memory.txt']
chk(list(m['files'])==want, 'manifest file set')
for k,v in m['files'].items(): chk(v['path']==k and v['sha256']==sha(rb(k)), 'manifest hash '+k)
chk(m['builds']==builds, 'manifest builds')
base=builds['baseline']; cand=builds['candidate']
chk(base['commit']=='3033a4906cc06ee3cde9b92b005c99e78c4e1153' and base['binary_sha256']=='abaecfd2d8ed2b7b0a941d5c808fb29d0d5806f76f2d3b65ad4c42d71adf1651', 'baseline identity')
chk(cand['commit']=='9d7d647775b5f49912836b71e521ea7ead2dac5f' and cand['binary_sha256']=='0e4814e8c08da5fd582630a84f209ffa31bdd47ed5aa69a478a3a0ef8e0e0b3f', 'candidate identity')
for arm,c in [('baseline',base),('candidate',cand)]:
    chk(c['build_command'].startswith('cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER=nvcc -DCMAKE_CUDA_ARCHITECTURES=120'), arm+' arch120 command')
    chk(c['cmake_cache_complete'] is False and 'filtered' in c['cmake_cache_artifact'].lower(), arm+' cache extract labeled')
    chk(c['cmake_cache_sha256']==flt['files'][arm+'/CMakeCache.txt']['sha256'] and flt['files'][arm+'/CMakeCache.txt']['lines']==22, arm+' cache label hash')
chk(pv['source_commit']==cand['commit'] and pv['baseline_source_commit']==base['commit'] and pv['source_tree_clean'] is True and pv['local_patches']==[] and pv['untracked_source_files']==[] and pv['transcript_transformations']==[], 'provenance clean')
chk(pv['os']=='Linux' and pv['kernel']=='6.12.61' and pv['platform_branch']=={'kPreferHostVmm':False,'kBoundHostRegistration':False,'source':'include/basalt/platform/memory.hpp:162-171 at 3033a4906c and 9d7d647775'} and 'no host-VMM' in pv['allocator_path'], 'provenance Linux platform')
chk(pv['cmake_cache_artifact'].startswith('filtered') and pv['cmake_cache_complete'] is False, 'provenance cache labeling')
chk(pv['stderr_capture']=='direct subprocess stderr_f redirection, complete original bytes, no filtering', 'stderr capture declared complete')
chk(env['model']['path']=='/models/Mistral-5-Nano-Preview-MXFP4.basalt' and env['model']['bytes']==59214119810, 'pack path/bytes')
chk(env['model']['sha256']=='a4112e8130f4ac34979a4e3b41ef93327786e5cb85a8ccc64d8a25a653fcc200', 'pack sha')
layout=rb('model/experts.layout').decode().splitlines()
chk(len(layout)==30 and len(layout[1:])==29, 'experts.layout 29 entries')
chk(all(len(x.split())==5 and x.split()[1:2]==['39'] and x.split()[2:3]==['39'] and int(x.split()[4])==3342336 for x in layout[1:]), 'experts.layout blobs all 3342336')
chk(sha(rb('model/experts.layout'))=='3beac18a5699fbb4858587a0d4a64925cb20e2eaebd5135a827a42a728b8c869', 'layout hash')
md=rj('model/metadata.json')
chk(md['pack_sha256']==env['model']['sha256'] and md['pack_bytes']==env['model']['bytes'] and md['experts_layout_sha256']==sha(rb('model/experts.layout')) and md['experts_layout_entries']==29 and md['blob_bytes_each']==3342336, 'model metadata')
chk(clk['clock']=='CLOCK_MONOTONIC' and clk['clock_getres_ns']==1 and len(clk['samples_ns'])==64 and all(isinstance(x,int) for x in clk['samples_ns']), 'clock header')
chk(all(b>a for a,b in zip(clk['samples_ns'],clk['samples_ns'][1:])) and any(x%1000 for x in clk['samples_ns']) and not all(x%1000000==0 for x in clk['samples_ns']), 'clock samples raw increasing')
drv=rb('driver.py').decode()
for tok in ['clock_getres','range(64)','time.monotonic_ns()','read_samples.jsonl','stderr=errf','%f','ctypes','--version','version.txt','host.json','kPreferHostVmm']:
    chk(tok in drv, 'driver contains '+tok)
chk('round(time.monotonic_ns' not in drv and '// 1000000' not in drv, 'driver no mono rounding')
chk('driver.py' in rb('runner.py').decode() and 'run_plan' in rb('runner.py').decode(), 'runner uses plan')
plan=m['run_plan']
chk(plan==[{'run_id':'00-startup-r5-A1','workload':'startup','round':1,'slot':'A','arm':'baseline'},
            {'run_id':'01-startup-r5-C1','workload':'startup','round':1,'slot':'C','arm':'candidate'}], 'run_plan')
SOUT=("INFO logit_bias=131072 context=2048 spec=0 mtp_max=0 lookup=0 engine=0.11.0\n"
      "INFO eos_ids=2\nINFO text_prompt=1\n")
STALE=["35.9 GiB","17.5 GiB","38520524672","17920","1.49 GiB","672 of 672","17.50 GiB","4.26 s","CUDA-pinned","through host VMM"]
logr=[json.loads(x) for x in rb('log.jsonl').decode().splitlines()]
chk(len(logr)==2, 'log rows')
for i,(rid,arm,pid) in enumerate([('00-startup-r5-A1','baseline',63114),('01-startup-r5-C1','candidate',63187)]):
    rd=f'runs/{rid}'; c=builds[arm]; names=['stdout','stdin','stderr','proc.json','timing.json','hashes.json','read_samples.jsonl','host.json','version.txt']
    chk(sorted(os.listdir(os.path.join(R,rd)))==sorted(names), rid+' file set')
    so=rb(rd+'/stdout').decode(); si=rb(rd+'/stdin').decode(); se=rb(rd+'/stderr'); rsb=rb(rd+'/read_samples.jsonl')
    lines=so.split('\n'); chk(lines[-1]=='' and len(lines)==7, rid+' stdout 6 lines')
    chk('\n'.join(lines[:3])+'\n'==SOUT, rid+' startup INFO prefix')
    chk(lines[3]==f'INFO commit={c["short"]}', rid+' commit line')
    chk(lines[4]=='INFO quant=mxfp4 gpus=0000:01:00.0 expert_slots=672 expert_slots_primary=672 ram_experts_mib=14369 kv=fp8 spill_experts=9184 spill_total=14336 spill_bytes=30696013824 media_cache=1', rid+' corrected placement INFO')
    chk(lines[5]=='READY 2048 stop', rid+' READY')
    chk(si=='QUIT\n', rid+' stdin')
    sd=se.decode(); sl=sd.splitlines()
    chk(len(sl)==13 and sd.endswith('\n'), rid+' complete Linux stderr 13 lines')
    chk('basalt: warning: 9184 experts on SSD (28.6 GiB) \u00b7 free 28.6 GiB RAM, or --gpu 0,1 --gpu-mode peer' in sl, rid+' corrected warning')
    chk('basalt mistral5: RAM expert tier 13.9 GiB (160 of 512 experts per layer) loaded in 4.3 s' in sl, rid+' corrected RAM loaded')
    chk('basalt mistral5: VRAM expert tier 2.09 GiB, 24 of 512 experts per layer (5%); CPU pool 15 workers' in sl, rid+' corrected VRAM tier')
    chk('basalt mistral5: weights: 4.04 GiB on the card, experts (MXFP4) 2.09 GiB on the cards (24 of 512 a layer), 14.03 GiB in RAM, embedding 1.50 GiB in RAM; context 2048, fp8 KV' in sl, rid+' weights line')
    chk('basalt loader: the cards\' share is read (2.09 GiB in 2.4 s); RAM next' in sl, rid+' loader line')
    chk(all(s not in sd for s in STALE), rid+' no stale r2 values')
    chk(sd.count('expert homes of 512 per layer')==1 and sd.count('RAM expert tier 13.9 GiB')==1, rid+' key lines once')
    chk('through host VMM' not in sd and 'CUDA-pinned' not in sd, rid+' Linux non-VMM path')
    chk('basalt mistral5: RAM expert tier 13.9 GiB (160 of 512 experts per layer) loaded in 4.3 s' in sl, rid+' Linux RAM loaded line')
    proc=rj(rd+'/proc.json'); tm=rj(rd+'/timing.json'); hs=rj(rd+'/hashes.json')
    ev=tm['events']; chk([e['event'] for e in ev]==['spawn','ready','exit'], rid+' event order')
    chk(proc['pid']==pid and proc['exe']==c['binary'] and proc['exe_sha256']==proc['expected_binary_sha256']==c['binary_sha256'] and proc['expected_binary']==c['binary'], rid+' proc')
    chk(proc['start_ticks']==ev[0]['mono_ns']//10000000 and proc['boot_id']==tm['boot_id']==env['boot_id'], rid+' ticks/boot')
    chk(proc['os']=='Linux' and proc['kernel']=='6.12.61' and proc['arch']=='x86_64' and proc['glibc']==env['glibc'], rid+' proc OS')
    chk(proc['version_output']==f"v{c['version']} ({c['commit']})" and rb(rd+'/version.txt').decode()==proc['version_output']+'\n', rid+' version capture')
    h=rj(rd+'/host.json')
    chk(h['os']=='Linux' and h['kernel']=='6.12.61' and h['arch']=='x86_64' and h['distro']==env['os_release'] and h['glibc']==env['glibc'], rid+' host OS')
    chk(h['hostname']=='wrx80-bench' and h['uname']==env['uname'] and h['cpu']==env['cpu'] and h['host_ram_mib']==env['host_ram_mib'] and h['memory_total_mib']==env['memory_total_mib'], rid+' host essentials')
    chk(h['gpu']==env['gpu'] and h['driver']==env['driver'] and h['cuda']==env['cuda'] and h['nvcc']==env['nvcc'] and h['gcc']=='14.2.0', rid+' host GPU/toolchain')
    chk(h['engine_version']==c['version'] and h['commit']==c['commit'] and h['commit_short']==c['short'] and h['binary']==c['binary'] and h['binary_sha256']==c['binary_sha256'] and h['version_output']==proc['version_output'], rid+' host version/commit/binary')
    chk(h['allocator_path']=='Linux non-Windows; kPreferHostVmm=false; pageable spans' and proc['host_json_sha256']==sha(rb(rd+'/host.json')), rid+' host allocator path')
    for k in ev:
        u=k['utc']; chk(len(u)==27 and u[19]=='.' and u.endswith('Z'), rid+' '+k['event']+' utc')
    mono=[e['mono_ns'] for e in ev]; chk(all(b>a for a,b in zip(mono,mono[1:])), rid+' events increasing')
    chk(all(x%1000000!=0 for x in mono), rid+' raw event ns')
    dmono=ev[1]['mono_ns']-ev[0]['mono_ns']
    def ep(u): return calendar.timegm(datetime.datetime.strptime(u,'%Y-%m-%dT%H:%M:%S.%fZ').timetuple())*10**9+int(u[20:26])*1000
    dutc=ep(ev[1]['utc'])-ep(ev[0]['utc']); chk(abs(dmono-dutc)<1_000_000, rid+' mono/UTC startup duration')
    chk(ev[1]['mono_ns']-ev[0]['mono_ns']==(14098217451 if arm=='baseline' else 13876542109), rid+' startup delta')
    for k,b in [('stdout',so.encode()),('stdin',si.encode()),('stderr',se),('read_samples',rsb),('version',rb(rd+'/version.txt')),('host',rb(rd+'/host.json'))]:
        chk(hs[k]=={'sha256':sha(b),'bytes':len(b)}, rid+' hashes '+k)
    tr=[json.loads(x) for x in rsb.decode().splitlines()]
    chk(len(tr)==12 and all(b['mono_ns']>a['mono_ns'] for a,b in zip(tr,tr[1:])), rid+' trace increasing')
    chk([x['stage'] for x in tr]==['before_readline','after_readline']*6 and [x['line_index'] for x in tr]==[0,0,1,1,2,2,3,3,4,4,5,5], rid+' trace stages')
    chk(tr[-1]['mono_ns']==ev[1]['mono_ns'] and tr[0]['mono_ns']>ev[0]['mono_ns'], rid+' trace endpoints')
    L=logr[i]
    keys=['run_id','workload','round','slot','arm','pid','exit','command','utc_start','utc_end','driver_sha256','binary_sha256','engine_version','commit','boot_id','proc_start_ticks','streams','startup_ms','placement','run_dir']
    chk(list(L)==keys and {k:L[k] for k in ('run_id','workload','round','slot','arm')}==plan[i], rid+' log keys/plan')
    chk(L['pid']==pid and L['exit']==0 and L['boot_id']==env['boot_id'] and L['driver_sha256']==sha(rb('driver.py')) and L['binary_sha256']==c['binary_sha256'], rid+' log identities')
    chk(L['command']==' '.join([c['binary'],'--model',env['model']['path']]+["--serve","--gpu","0","--max-context","2048","--max-running","1","--spec","0","--diag-tier-frozen","--diag-tier-ram","160","--diag-tier-vram","24","--conversation-cache-mib","0","--prompt-cache","0","--pool-workers","15","--reproducible"]), rid+' command')
    chk(L['engine_version']==c['version'] and L['commit']==c['short'] and L['proc_start_ticks']==proc['start_ticks'] and L['streams']==hs, rid+' log version/hashes')
    chk(L['utc_start']==ev[0]['utc'] and L['utc_end']==ev[2]['utc'] and L['startup_ms']==round(dmono/1e6,3), rid+' log times')
    pl=L['placement']
    chk(pl=={'expert_slots':672,'expert_slots_primary':672,'ram_experts_mib':14369,'spill_experts':9184,'spill_total':14336,'spill_bytes':30696013824}, rid+' placement')
    chk(pl['spill_bytes']==28*328*3342336 and pl['spill_experts']==28*328 and pl['spill_total']==28*512, rid+' spill arithmetic')
    chk(pl['ram_experts_mib']==(28*161*3342336)//1048576 and pl['expert_slots']==28*24 and pl['expert_slots_primary']==28*24, rid+' RAM/slots arithmetic')
    chk(L['run_dir']==rd, rid+' run_dir')

# process ordering and separation on both clocks
t0=rj('runs/00-startup-r5-A1/timing.json')['events']; t1=rj('runs/01-startup-r5-C1/timing.json')['events']
def ep(u): return calendar.timegm(datetime.datetime.strptime(u,'%Y-%m-%dT%H:%M:%S.%fZ').timetuple())*10**9+int(u[20:26])*1000
chk(t1[0]['mono_ns']-t0[2]['mono_ns']==2_500_000_000 and ep(t1[0]['utc'])-ep(t0[2]['utc'])>2_499_000_000, 'adjacent runs nonoverlapping')
chk(t0[0]['mono_ns']<t0[1]['mono_ns']<t0[2]['mono_ns']<t1[0]['mono_ns']<t1[1]['mono_ns']<t1[2]['mono_ns'], 'global monotonic order')
chk(clk['samples_ns'][0]>142500000000000 and clk['samples_ns'][0]<clk['samples_ns'][-1]<t0[0]['mono_ns'], 'clock probe before spawn')

mt=calendar.timegm(datetime.datetime.strptime(t1[2]['utc'][:19],'%Y-%m-%dT%H:%M:%S').timetuple())
with tarfile.open(os.path.join(R,'runs.tar.gz')) as tf:
    mem=tf.getmembers(); rd='runs/00-startup-r5-A1'; rd1='runs/01-startup-r5-C1'; names=['stdout','stdin','stderr','proc.json','timing.json','hashes.json','read_samples.jsonl','host.json','version.txt']
    chk([x.name for x in mem]==[f'{rd}/{x}' for x in names]+[f'{rd1}/{x}' for x in names], 'tar members')
    for x in mem:
        chk(x.isfile() and x.uid==x.gid==1000 and x.uname==x.gname=='node' and x.mtime==mt, 'tar meta '+x.name)
        chk(tf.extractfile(x).read()==rb(x.name), 'tar bytes '+x.name)
sums={}
for l in rb('SHA256SUMS').decode().splitlines():
    h,p=l.split('  ',1); sums[p]=h
allf=sorted(os.path.relpath(os.path.join(d,f),R) for d,_,fs in os.walk(R) for f in fs if f!='SHA256SUMS')
chk(sorted(sums)==allf, 'SHA256SUMS coverage')
for p,h in sums.items(): chk(sha(rb(p))==h, 'sum '+p)
print(f'checks={n} failures={len(fails)}')
for f in fails: print('FAIL', f)
print('VERIFY OK' if not fails else 'VERIFY FAILED')
sys.exit(1 if fails else 0)
