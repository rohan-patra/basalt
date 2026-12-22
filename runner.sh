set -euo pipefail
umask 077
S=$HOME/wrx80-inference/1214-stage; H=$S/basalt-eval/ram-policy-4070-v3; cd "$H"
exec 6<"$S/quant-retention/stage-v2/job.lock" 7<"$S/quant-retention/iq2xs-basalt/job.lock" 8<"$S/transfer.lock"
for i in 6 7 8; do flock -n "$i"; done
image=sha256:b1f3fbbcb6a660e6ceb44e04ebddc32dd76c9e3f8ce9e29506423b291604db64
prod=cfa21917a3aac8b233032dcf873b1119006c51066e25e13794fe4a2ac3badf16
uuid=GPU-8a675fc5-d548-4f49-358b-0b013c34b8ae
swap(){ awk '$1=="pswpout"{print $2}' /proc/vmstat; }
start=$(swap)
check(){ test "$(swap)" = "$start";  test "$(df -B1 --output=avail . | tail -1)" -ge 1131723882496; test "$(awk '$1=="MemAvailable:"{print $2}' /proc/meminfo)" -gt 33554432; test "$(sudo -n docker inspect -f '{{.State.Running}}' "$prod")" = true; test "$(nvidia-smi -i 1 --query-gpu=uuid --format=csv,noheader)" = "$uuid"; test "$(nvidia-smi -i 1 --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 64; }
check
opts=(--network none --read-only --cap-drop ALL --security-opt=no-new-privileges --memory=12g --memory-swap=12g --pids-limit 256 --cpus=3 --user 1000:1000 --tmpfs /tmp:rw,size=512m --ulimit memlock=-1:-1 --log-driver none --restart=no --entrypoint /usr/bin/timeout)
run(){ local name=ram-policy-4070-v3-$1; shift; local id; id=$(sudo -n docker create --name "$name" "${opts[@]}" "$@"); [[ $id =~ ^[a-f0-9]{64}$ ]]; local rc=0; sudo -n docker start -a "$id" || rc=$?; local status; status=$(sudo -n docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}:{{.State.OOMKilled}}' "$id"); if [[ $status == exited:* ]]; then sudo -n docker rm "$id" >/dev/null; fi; echo "$name $status"; test "$status" = exited:0:false && test "$rc" = 0 || exit 1; check; }
if [[ $1 == build ]]; then
 sha256sum -c in.sha256
 run build -v "$H/in:/in:ro" -v "$H/out:/out:rw" "$image" -k 10 360 /bin/bash /in/buildbench.sh
else
 sha256sum -c out.sha256
 work=$(mktemp -d "$H/work.XXXXXXXX"); for task in A-expert_tier_test B-expert_tier_test A-large B-large B-large A-large; do
  run "$task" --device=nvidia.com/gpu=1 -v "$H/out:/out:ro" -v "$work:/work:rw" "$image" -k 8 480 /bin/bash -ec 'test -c /dev/nvidia0 && test ! -e /dev/nvidia1; test "$(nvidia-smi --query-gpu=uuid --format=csv,noheader)" = GPU-8a675fc5-d548-4f49-358b-0b013c34b8ae; exec /out/"$1"' bench "$task"
 done
fi
check; echo 'done; no host swap-out'
