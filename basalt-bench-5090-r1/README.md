# basalt-bench RTX 5090 evidence r1

Standard basalt-bench comparison of clean main `42206052f0f55cbbf46b0a6ab837b74856c967f6` (baseline) and the adaptive RAM eviction candidate `569bd7bf5d940d1c2b679fffaaccd40f1fab69d2` on the Mistral5 MXFP4 pack `/models/Mistral-5-Nano-Preview-MXFP4.basalt` (59,214,119,810 bytes, SHA-256 `a4112e8130f4ac34979a4e3b41ef93327786e5cb85a8ccc64d8a25a653fcc200`).

The capture ran 3 ABBA rounds (baseline, candidate, candidate, baseline) for `-t conv,struct,prose` with automatic VRAM placement and `--diag-tier-ram 160`. The placement reported by the engine was 240 VRAM experts per layer (20.9 GiB), 160 RAM experts per layer (13.9 GiB), and 112 file experts per layer (9.8 GiB), 512 experts per layer over 28 layers. The card was an NVIDIA GeForce RTX 5090 32 GiB at 475 W, driver 580.105.08, CUDA 13.3. Every run generated 1,200 tokens with 300 windows, 1,200 drafted tokens, 900 accepted tokens, mean draft length 4.00, and `--seed 42`.

Each fixture has 6 baseline and 6 candidate runs. Means and changes from `summary.json`:

| fixture | decode_ms base | decode_ms cand | base ms/window | cand ms/window | change ms/window | base passes/s | cand passes/s | change passes/s | base tok/s | cand tok/s | change tok/s |
| --- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| conv | 6896.55 | 6851.2 | 22.9885 | 22.8373 | -0.6575% | 43.5004 | 43.7881 | +0.6614% | 174.001 | 175.152 | +0.6614% |
| struct | 7384.6 | 7411.6 | 24.6153 | 24.7053 | +0.3657% | 40.6257 | 40.4773 | -0.3652% | 162.503 | 161.909 | -0.3652% |
| prose | 7092.2 | 7047.5 | 23.6407 | 23.4917 | -0.6302% | 42.3004 | 42.5684 | +0.6336% | 169.201 | 170.273 | +0.6336% |

`conv` and `prose` gain about 0.64% to 0.66% tokens/s and 0.66% passes/s; `struct` is a small 0.37% regression. Raw Markdown and JSON outputs are under `runs/<run_id>/`; each `run.json` records commits, binary hashes, commands, timestamps and output hashes. `verify.py` checks checksums, ABBA ordering, per-result arithmetic, table/JSON agreement, summary arithmetic and build identity. `SHA256SUMS` covers the packet; `manifest.json` lists the same files and hashes.

Builds were clean Release builds with nvcc for `sm_120`, gcc 14.2.0 and CUDA 13.3. Engine binary hashes are `20c557892f3701fdf13427cc336577e17d63fc964dc769dbc7b6887b3a86147c` (baseline) and `51c0555ffc056bed4dcd3b621e0d98564e5f0b8c722793f5a45c5719c5e90ef2` (candidate); basalt-bench binary hashes are `442555783325aaff5f70635a863286cbc6af3adfcf845be16e9b98da19dbe976` (baseline) and `c72f6cd4095b8a88a07880c98e57a9b3d9261aff810f012e10ed8353d715829d` (candidate).
