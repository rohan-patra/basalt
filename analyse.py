from pathlib import Path
import re,statistics as st
s=Path('adaptive.log').read_text()
assert s.endswith('done; no host swap-out\n') and s.count('expert_tier_test: ok')==2
assert re.findall(r'ram-policy-5090-v3-([AB])-large exited:0:false',s)==list('ABBA')
assert s.count('experts read into the RAM tier (unbuffered)')==256
rows=re.findall(r'seed=(\d+) result cap=(\d+) pattern=(\d+) reads=(\d+) gpu=(\d+) verified=(\d+) blob=(\d+) lookup_us=([\d.]+)',s)
assert len(rows)==256
results={}
for i in range(64):
 a,b,c,d=rows[i::64]; assert a[:-1]==d[:-1] and b[:-1]==c[:-1] and a[:3]==b[:3] and a[4]==b[4] and a[6]==b[6]=='11059200'
 key=tuple(map(int,a[:3]));assert key not in results
 results[key]=(int(a[3]),int(b[3]),*[float(x[-1]) for x in (a,b,c,d)])
print('verified blobs',sum(int(x[5]) for x in rows))
def show(name,subset):
 a,b,t,u,v,w=map(sum,zip(*subset));print(name,'reads',a,b,'%.2f%%'%(100*(b/a-1)), 'ABBA us',[round(x/len(subset),2) for x in (t,u,v,w)],'%.2f%%'%(100*((u+v)/(t+w)-1)), 'fewer/equal/more', [sum((y[1]>y[0])-(y[1]<y[0])==i for y in subset) for i in (-1,0,1)])
for cap in (160,224):
 for p,name in enumerate(['stable','burst','switch','drift']):show((cap,name),[results[seed,cap,p] for seed in range(501,509)])
show('mix',list(results.values()))
