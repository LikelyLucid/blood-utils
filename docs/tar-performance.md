# Tar performance on Linux

Blood 0.0.19, x86-64-v3 static PIE, Linux 6.18.67, GNU tar 1.35, C locale.
The two trials each used four warmup pairs and 51 alternating measured pairs
per workload. Times include process startup. Each cell shows median / p95
in milliseconds. The fixtures contain three files (529 bytes) or 129 files
(about 16 MiB). The create test discards stdout in /dev/null. GNU tar skipped
payload reads in a traced plain creation to that device. The create-file
test writes stdout to a fresh regular file, excluding opening, cleanup and
explicit disk synchronization. Listing reads
a named archive and extraction writes a fresh directory. These measurements
do not predict cold storage, other CPUs or arbitrary archives.

| Workload | Blood 1 | GNU 1 | Blood 2 | GNU 2 |
|---|---:|---:|---:|---:|
| tiny plain create | 0.487 / 0.621 | 1.174 / 1.477 | 0.538 / 0.829 | 1.243 / 1.63 |
| tiny plain list | 0.454 / 0.579 | 1.053 / 1.35 | 0.491 / 0.59 | 1.121 / 1.356 |
| tiny plain extract | 0.751 / 0.957 | 1.272 / 1.938 | 0.682 / 0.819 | 1.3 / 1.633 |
| tiny plain create-file | 0.586 / 0.705 | 1.272 / 1.714 | 0.541 / 0.758 | 1.107 / 1.526 |
| tiny gzip create | 0.783 / 1.201 | 2.52 / 2.952 | 0.704 / 0.956 | 2.239 / 2.856 |
| tiny gzip list | 0.538 / 0.734 | 1.782 / 2.325 | 0.519 / 0.671 | 1.669 / 2.172 |
| tiny gzip extract | 0.741 / 0.955 | 1.989 / 2.526 | 0.682 / 0.844 | 1.667 / 2.15 |
| tiny gzip create-file | 0.849 / 1.139 | 2.539 / 3.35 | 0.733 / 0.858 | 2.307 / 3.314 |
| large plain create | 1.419 / 2.074 | 1.731 / 2.437 | 1.196 / 1.548 | 1.118 / 1.665 |
| large plain list | 0.717 / 0.925 | 1.586 / 2.471 | 0.648 / 0.921 | 1.328 / 1.883 |
| large plain extract | 8.22 / 11.278 | 9.668 / 14.419 | 7.204 / 9.742 | 7.883 / 9.769 |
| large plain create-file | 6.088 / 7.805 | 10.06 / 12.444 | 5.623 / 7.906 | 7.053 / 9.287 |
| large gzip create | 32.211 / 42.198 | 232.813 / 262.86 | 31.954 / 38.344 | 230.112 / 242.858 |
| large gzip list | 17.449 / 25.371 | 24.81 / 28.229 | 18.011 / 19.834 | 23.755 / 30.239 |
| large gzip extract | 21.956 / 26.473 | 24.965 / 30.757 | 21.811 / 28.346 | 25.467 / 31.082 |
| large gzip create-file | 36.765 / 44.018 | 234.842 / 244.032 | 36.645 / 45.411 | 230.862 / 245.759 |

## What changed

At revision 833806e the 15-pair baseline took 3.33 ms to create and 3.52 ms
to list the large plain fixture. Seeking past regular file payloads allowed
the reader to keep validating headers, padding lengths and end markers.
Linux sendfile transfers payloads directly, with buffered recovery from the
current offsets. Gzip reads reuse inflated data directly. Static linking
reduced startup time. Creation reuses the file identity check for metadata.
Extraction retains one verified parent directory descriptor for adjacent
siblings. Staged files use exclusive rename with a hard-link fallback.

Earlier trials saw large plain extraction switch winners. Unnamed temporary
files and smaller reads did not consistently help. The benchmark verifies
cross-extraction and listing before timing. GNU restores more metadata.
See [compatibility limits](../src/tar/README.md) before comparing results.

## Reproduce

Run from the repository root with GNU tar and gzip available.

```sh
mkdir -p measurements
nix build .#tar -o measurements/tar
nix develop
for trial in 1 2; do
  python3 src/tar/bench.py measurements/tar/bin/btar --gnu "$(command -v tar)" \
    --pairs 51 --warmups 4 --profile --evidence "measurements/release$trial"
done
```

The [benchmark skill](../.agents/skills/benchmark/SKILL.md) includes the
native codec benchmark. Its scan measures in-memory parsing only.

Candidate SHA-256 `cde05b73fe00caa236453c26c0e2b4bc6795dc08ad64594b64a2ce532f4a94dd`

GNU SHA-256 `09e6131faa2effe7f3a75543e7fbc3941f8079f408051cdcca80cadb5741cee2`

## All trials with the same executable

These pooled samples include the two trials above, two 61-pair runs of the
original suite and four 81-pair plain-only trials. An explicit optimization
level of 3 produced identical bytes. The two extra file-output workloads
per size were added last. Large plain creation to /dev/null lost individual
trials, so treat a small lead there cautiously. P95 uses nearest rank.

| Workload | Pairs | Blood median / p95 (ms) | GNU median / p95 (ms) | GNU median ÷ Blood |
|---|---:|---:|---:|---:|
| tiny plain create | 548 | 0.519 / 0.704 | 1.211 / 1.549 | 2.33× |
| tiny plain list | 548 | 0.475 / 0.679 | 1.128 / 1.507 | 2.37× |
| tiny plain extract | 548 | 0.698 / 0.929 | 1.292 / 1.740 | 1.85× |
| tiny plain create-file | 102 | 0.570 / 0.712 | 1.186 / 1.683 | 2.08× |
| tiny gzip create | 224 | 0.754 / 0.985 | 2.404 / 2.986 | 3.19× |
| tiny gzip list | 224 | 0.512 / 0.671 | 1.674 / 2.111 | 3.27× |
| tiny gzip extract | 224 | 0.701 / 0.917 | 1.733 / 2.378 | 2.47× |
| tiny gzip create-file | 102 | 0.766 / 1.041 | 2.420 / 3.314 | 3.16× |
| large plain create | 548 | 1.248 / 1.632 | 1.390 / 2.090 | 1.11× |
| large plain list | 548 | 0.685 / 0.997 | 1.430 / 2.145 | 2.09× |
| large plain extract | 548 | 7.221 / 10.613 | 8.869 / 13.391 | 1.23× |
| large plain create-file | 102 | 5.970 / 7.805 | 8.083 / 12.133 | 1.35× |
| large gzip create | 224 | 32.351 / 40.646 | 229.535 / 241.864 | 7.10× |
| large gzip list | 224 | 17.637 / 21.190 | 23.865 / 27.996 | 1.35× |
| large gzip extract | 224 | 21.951 / 27.172 | 24.915 / 29.844 | 1.14× |
| large gzip create-file | 102 | 36.676 / 44.018 | 232.189 / 245.102 | 6.33× |

The large gzip archives were 12,622,428 bytes for Blood and 12,634,021
bytes for GNU at their respective defaults. The native codec scan used
20 hardware-counter samples and measured 2.44 µs per 32-member fixture.
Injected sendfile errors exercised buffered recovery after a partial transfer.
An injected ENOSYS on renameat2 exercised the hard-link fallback with a
new destination and an existing file. Existing content stayed intact.
