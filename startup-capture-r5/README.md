# startup-capture-r5

Fresh clean Linux startup captures from both timed executables (baseline 3033a4906c and candidate 9d7d647775), with
the pack SHA-256 and experts.layout from the same model path, and host/OS/version details recorded inside each run
directory (host.json, version.txt). This overlay supersedes startup-capture-r4 and keeps startup-capture-r3, r4, and
all earlier packets byte-untouched. Its clock probe samples precede spawn.

Each runs/*/stderr file is complete original Linux process stderr (13 lines), with no filtering or transcript edits.
The Linux path sets kPreferHostVmm=false, so no Windows host-VMM allocation_pinned span line is emitted; pinning on
Linux goes through the ordinary CUDA host-registration path. The CMakeCache hashes are the 22-line filtered extracts
labeled in filtering.json and build-provenance/filtering.json.
