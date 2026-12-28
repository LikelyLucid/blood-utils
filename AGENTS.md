# Working on blood-utils

The default bundle contains twelve Linux CLI tools. The default flake bundle uses a
`b` prefix so that a benchmark can still find its reference executable.

## Build and verify

- Run `nix develop` at the repository root for Blood, Clang, LLD, Python and the
  reference tools. Run `nix build .#head` to build just `result/bin/bhead`.
  Nix sees Git-tracked files. Include new source files in the index when testing.
- Eight applications live in `src/<tool>`. The flake fetches Blood sources for
  jq, wc and sed, patches wc and sed and pins a release archive for sort. Keep hashes
  and source provenance explicit. Never edit a Nix store path.
- For a local package, work inside its directory and use `blood test --release`
  for tests, then `blood check`, `blood lint` and `blood build --release`.
  Some packages only have executable tests. Finish with `nix flake check`.
- Keep binary data intact. Check stdout, exit status, stderr, empty input,
  unterminated lines and pipes as applicable. Test early exit with a writer
  that stays open. For file transfers check partial writes and fallback offsets.
  Reject unsupported destructive flags before touching files.
- Distinguish compatibility with the previous Blood binary from compatibility
  with GNU or jq. Document any change to flags, output, memory use or CPU target.

## Performance work

Use [the benchmark skill](.agents/skills/benchmark/SKILL.md) for performance
claims. It also works as a manual guide for agents without skill discovery.
Keep measurements in `measurements/`. Publish only reviewed synthetic fixtures
and portable commands. Do not install the unprefixed bundle globally to run tests.

The separate tar package lives in `src/tar`. Keep it outside both bundles.
Run `nix flake check` for GNU interoperability and extraction rejection tests.
Use the tar section of the benchmark skill for archive workloads.

The separate `bgrep` package lives in `src/grep` as a patch against the pinned
upstream Blood source. It keeps ripgrep mode under `bgrep`/`rg` and adds GNU
grep mode under `grep`/`egrep`/`fgrep`. Run `nix build .#bgrep` and
`nix build .#checks.x86_64-linux.grep` after changing the patch. Keep
`tests/grep_compat.py` in step with the supported GNU grep flags.
