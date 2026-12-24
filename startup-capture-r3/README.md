# startup-capture-r3

Fresh startup captures from both timed executables (baseline 3033a4906c and candidate 9d7d647775), with the pack
SHA-256 and experts.layout taken from the same model path. This directory overlays clock-capture-r2; the r2 files
and the build-provenance packet retain their original bytes.

Each runs/*/stderr file is complete original process stderr (14 lines), with no filtering or transcript edits.
The raw client read samples and startup INFO spill_bytes lines are in each run directory. The CMakeCache hashes in
builds.json are the 22-line filtered extracts labeled in filtering.json and build-provenance/filtering.json.
