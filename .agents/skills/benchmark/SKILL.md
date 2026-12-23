---
name: benchmark
description: Benchmark blood-utils CLI changes against the previous Blood build and GNU or jq, run native Blood kernel benchmarks and investigate regressions.
---

# Benchmark a Blood CLI change

Run from the blood-utils repository root. Choose one real workload first.
Build a reference before editing and keep the symlink alive as a GC root.

```sh
mkdir -p measurements
nix build -o measurements/before
nix develop
export LC_ALL=C TZ=UTC BLOOD_JOBS=2 BLOOD_THREADS=2
```

If changes already exist, build the base commit with
`nix build "git+file://$PWD?rev=$(git rev-parse HEAD)" -o measurements/before`
only when HEAD is the intended reference. Record the revision and the diff.
After edits, run `nix flake check` and `nix build -o measurements/after`.

## Verify and profile

Choose the tool by its ordinary name. Omit `--tool` to cover all twelve.
The script creates deterministic files in a temporary directory, verifies
successful exit and matching stdout, and runs checksum-checked Blood duels.
Use the default development shell PATH with the original utilities first.
Do not resolve coreutils symlinks to the multicall executable.

```bash
set -eo pipefail
tool=head
for run in 1 2; do
  for size in small large; do
    args=(--tool "$tool" --profile)
    if [[ "$size" == large ]]; then args+=(--large); fi
    python3 tests/compare.py measurements/after "${args[@]}" \
      --reference measurements/before 2>&1 | tee "measurements/$tool-$size-$run-before.log"
    python3 tests/compare.py measurements/after "${args[@]}" \
      2>&1 | tee "measurements/$tool-$size-$run-system.log"
  done
done
```

For pipes, add a direct subprocess harness that alternates old and new order.
Report medians and p95 over at least 21 measured pairs after warmup. Include
producer and capture costs equally. Validate bytes and errors before timing.
A file redirected to /dev/null cannot establish agent pipe performance.

## Kernel work

```sh
(cd bench && blood test --release && blood bench --samples 15 --hw)
blood profile --bin "$(realpath measurements/after/bin/bhead)" --alloc -- -n 20 README.md
```

The included kernel suite models head line reads in memory. For other tools
extract the actual hot function into a separate package with a deterministic
fixture, a byte-exact oracle and a public `bench_*` function taking
`mut b: std.perf.Bencher` and returning `u64`. Build inputs outside
`while b.step()`, reset state inside, and consume the result. Verify checksums
against an independent reference. Use `blood profile ENTRY --static` on source
for code inspection. If hardware counters are restricted, record that limitation
and rerun without `--hw`. Do not weaken host security settings.

## Decide

Change one variable at a time. Test on an idle host with identical CPU targets,
locale and output sinks. Record Blood version, binary hashes, flags, fixture
sizes, repeated timings, profiler verdicts and any parity gaps. Use separate
training and holdout inputs for PGO. Investigate inconsistent trials, p95 or
memory regressions before promoting a candidate. Stop when further variants
fail to reproduce a gain. Report the best measured variant and uncertainty.

## Optional tar package

Run these separately from the twelve bundled tools in the development shell.
Check that `tar --version` identifies GNU tar and that gzip is available.

```sh
nix flake check
nix build .#tar -o measurements/tar
root=$PWD
cd src/tar
blood bench --hw --samples 20 --warmup-ms 100 --min-ms 100 -k scan_ustar
python3 bench.py "$root/measurements/tar/bin/btar" --gnu "$(command -v tar)" \
  --profile --evidence "$root/measurements/tar-run-1"
```

Repeat with a fresh evidence directory for each build and trial. Compare
creation, listing and extraction separately. Check extracted file hashes and
report compressed sizes alongside timings. Include gzip fixtures above 72 MiB
and check available temporary space.
Measure peak RSS and temporary storage separately. Test single-member input
and concatenated members, including a corrupt final trailer.
