#include "basalt/core/expert_tier.hpp"
#include "basalt/core/loader.hpp"
#include "basalt/kernels/iq_kernels.hpp"
#include "basalt/platform/file.hpp"
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <random>
#include <fstream>
#include <vector>
#include <cstdio>
#include <cstring>
using namespace basalt;
#define REQUIRE(x) do {if(!(x)){fprintf(stderr,"check line %d: %s\n",__LINE__,err.c_str());exit(1);}}while(0)
int main(){
 std::string err;int count=0;cudaDeviceProp prop{};
 REQUIRE(cudaGetDeviceCount(&count)==cudaSuccess&&count==1&&cudaGetDeviceProperties(&prop,0)==cudaSuccess&&std::string(prop.name)=="NVIDIA GeForce RTX 4070 SUPER");
 constexpr int N=384,K=6,L=1,D=2560,G=24;const auto layout=kernels::native_expert_layout(12,12,D,D);uint64_t bytes=layout.bytes;
 const std::string path="/work/large.bin";
 std::vector<uint8_t> data(bytes),back(bytes);std::mt19937 contents(100);
 for(auto &b:data)b=contents();
 auto mark=[&](int e){for(size_t i=0;i<bytes;i+=4096)std::memcpy(data.data()+i,&e,sizeof(e));};
 if(!std::ifstream(path).good()){
  std::ofstream f(path,std::ios::binary|std::ios::trunc);for(int e=0;e<N;e++){mark(e);f.write((char*)data.data(),data.size());REQUIRE(f.good());}f.close();REQUIRE(f.good());
 }
 REQUIRE(std::ifstream(path,std::ios::binary|std::ios::ate).tellg()==std::streampos(N*bytes));
 const int fd=platform::open_fd_utf8(path);REQUIRE(fd>=0);
 float *rows=nullptr;REQUIRE(cudaHostAlloc((void**)&rows,128*D*sizeof(float),cudaHostAllocMapped|cudaHostAllocPortable)==cudaSuccess);
 for(int seed=501;seed<509;seed++)for(int cap:{160,224})for(int pat=0;pat<4;pat++){
  core::ExpertTierSpec s;s.area="test";s.name="spill";s.n_layers=L;s.n_expert=N;s.top_k=K;s.n_embd=D;s.n_ff=D;
  s.path=path;s.fd=fd;s.range=core::FileRange(path,0,N*bytes);s.diag_tier_ram=cap;s.diag_tier_vram=G;s.victim_half_life=256;s.admit_uses=12;s.admit_margin=2;
  for(int l=0;l<L;l++)s.layers.push_back({12,12,l*N*bytes,bytes,0.f});
  core::ExpertTier tier(s);core::ExpertTier::Reserve reserve;core::LoadPlan plan;REQUIRE(tier.open(reserve,rows,plan,err));
  {core::Loader loader;REQUIRE(loader.run(plan,err)&&tier.attach(err));}
  REQUIRE(tier.slots()==G*L);std::mt19937 rng(seed);long long reads=0,checks=0,ns=0,hits=0;
  for(int t=0;t<2560;t++){
   tier.begin_token(1);
   for(int l=0;l<L;l++){
    int32_t ids[K];for(int i=0;i<K;i++){
     int e;do{int p=rng()%100;int off=pat==2&&(t/512)%2?176:0;
     e=p<54?rng()%G:p<96?G+off+rng()%128:G+rng()%360;
     if(pat==1&&t%256<24&&p>=54)e=G+rng()%360;
     if(pat==3&&p>=54)e=G+(rng()%144+unsigned(t/3))%360;
     }while(std::find(ids,ids+i,e)!=ids+i);ids[i]=e;
    }
    core::ExpertTier::Lookup lk;auto start=std::chrono::steady_clock::now();
    REQUIRE(tier.lookup(l,ids,K,lk,err)&&tier.await_reads(err));
    if(t>=512)ns+=std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now()-start).count();
    for(int i=0;i<K;i++){
     if(t>=512){reads+=lk.reading[i];hits+=lk.dev[i]!=nullptr;}
     const uint8_t *src=lk.host[i];
     if(lk.dev[i]){if(t%128!=0)continue;REQUIRE(cudaMemcpy(back.data(),lk.dev[i],bytes,cudaMemcpyDeviceToHost)==cudaSuccess);src=back.data();}
     REQUIRE(src);if(lk.reading[i]||t%128==0){mark(ids[i]);REQUIRE(!std::memcmp(src,data.data(),bytes));checks++;}
    }
    if(t%128==0){std::vector<int> slots;for(int e=0;e<N;e++){int v=tier.ram_table()[l*N+e];if(v>=0)slots.push_back(v);}std::sort(slots.begin(),slots.end());REQUIRE(!slots.empty()&&std::adjacent_find(slots.begin(),slots.end())==slots.end());}
   }
  }
  tier.settle();REQUIRE(reads>0&&hits>0);printf("seed=%d result cap=%d pattern=%d reads=%lld gpu=%lld verified=%lld blob=%llu lookup_us=%.3f\n",seed,cap,pat,reads,hits,checks,(unsigned long long)bytes,ns/2048000.);fflush(stdout);
 }
 REQUIRE(cudaFreeHost(rows)==cudaSuccess);
}
