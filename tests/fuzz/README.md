# Coverage-guided CLI compatibility tests

Run on x86-64 Linux from the repository root. Use a fresh output directory for
each campaign and keep the unprefixed replacements off PATH.

```sh
mkdir -p measurements
nix build .#coverage -o measurements/coverage
nix build .#default -o measurements/bundle
nix build .#tar -o measurements/tar
nix develop -c python3 tests/fuzz/run.py \
  --coverage measurements/coverage --bundle measurements/bundle \
  --tar measurements/tar --output measurements/run-1 \
  --iterations 1024 --seed 20261225 --jobs 6
```

Each tool starts with 12 seeds. The QEMU plugin records transitions between
translated blocks in the packaged executable, including linked runtime code.
Shared libraries are excluded. Only inputs that add a slot to the 262,144-slot
map become mutation parents. Hash collisions are possible. Slot counts measure
growth within a binary and do not estimate source coverage.

Every case compares stdout bytes and exit status across emulated Blood, native
Blood and the native reference on PATH in the C locale. Diagnostics are outside
this comparison. The generator varies command templates and bytes, builds small
directory trees and JSON documents, and exercises tar listing and extraction
to stdout on synthetic archives. It does not exercise every option, filesystem
extraction, interactive use or all pipe schedules.

Inspect each tool's `summary.json`, `corpus.json` and `cases.json`. Differences
produce a nonzero campaign exit. A timeout or missing trace stops the worker
and records `interrupted.json`. To reproduce, use the same builds, Python
version, seed and iteration count with e.g. `--tools cut` and a new output
directory. The per-tool random stream is independent of job scheduling, but
observed edges can vary across environments. Reduce a difference to a native
test in `regressions.py` and run `nix flake check` before publishing a fix.
