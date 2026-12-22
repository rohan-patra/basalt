set -eu
cd /opt/basalt/build
CFLAGS='-std=c++20 -O3 -DNDEBUG -DBASALT_CUDA_CC=89 -DBASALT_NVTX=1 -I/opt/basalt/include -isystem /usr/local/cuda/targets/x86_64-linux/include'
LIBS='-Wl,--start-group *.a -Wl,--end-group -L/usr/local/cuda/lib64 -L/usr/local/cuda/lib64/stubs -lcudart -lcuda -lcublas -lcublasLt -ldl -pthread'
export TMPDIR=/tmp
for v in A B; do
 inc=''; src=../src/core
 if [ "$v" = B ]; then inc='-I/in/include'; src=/in; fi
 for o in expert_tier expert_tier_plan expert_tier_lookup expert_tier_ram tier_reports; do
  file=$src/$o.cpp; if [ ! -f "$file" ]; then file=../src/core/$o.cpp; fi
  c++ $inc $CFLAGS -I/opt/basalt/src/core -c "$file" -o /tmp/$o.o
 done
 for t in large expert_tier_test; do
  c++ $inc $CFLAGS -DBASALT_TEST_TMPDIR='"/work"' /in/$t.cpp /tmp/*.o $LIBS -o /out/$v-$t
 done
done
sha256sum /out/*
