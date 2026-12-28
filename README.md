# blood-utils

Twelve CLI utilities for noninteractive use on x86-64-v3 Linux. This is an
independent collection built with [Blood](https://blood-lang.org/) 0.0.19.
The default package installs prefixed commands so you can compare them with
the tools you already use.

## Try it

With Nix flakes enabled:

```sh
nix run github:LikelyLucid/blood-utils#head -- -n 5 /etc/os-release
nix shell github:LikelyLucid/blood-utils -c bjq -r '.name' <<< '{"name":"Blood"}'
```

From a checkout, run `nix build` for the complete bundle or `nix build .#head`
for one package. Executables appear under `result/bin`. The
`replacements` output provides the same tools under their conventional names.
Try it for a single command with `nix shell .#replacements -c head -n 5 README.md`.
Review the limits below before putting these names ahead of system tools.

## Home Manager

Add the following input to your flake and pass the flake inputs into your
Home Manager module.

```nix
inputs.blood-utils = {
  url = "github:LikelyLucid/blood-utils";
  inputs.nixpkgs.follows = "nixpkgs";
};
```

```nix
home.packages = [ inputs.blood-utils.packages.x86_64-linux.default ];
```

## Scope

The local packages are in `src/`. The compiler and upstream source archive
are pinned in [flake.nix](flake.nix). The flake builds eleven tools from
source and uses the pinned upstream Linux baseline release for bsort.

| Command | Intended use and known limits |
| --- | --- |
| bbase64 | Binary encode and decode. Memory use grows with input size. |
| bcat | Plain copies and continuous line numbering. Uses Linux splice and sendfile with buffered fallback. |
| bcut | Byte ranges and single-byte delimiters. Empty field complements follow coreutils 9.12 in the tested C-locale cases. |
| bfind | Read-only traversal with type, name, depth and print predicates. No exec or delete. |
| bhead | Byte and line prefixes. Negative counts can buffer the input. |
| bjq | Upstream bjq with ThinLTO. Test each filter before relying on exact diagnostics or colors. |
| bls | Noninteractive directory listings under the C locale. |
| bnl | Source line numbering. Pattern-based numbering is unsupported. |
| bsed | Patched upstream bsed. Range reads can exit before EOF. Debug and sandbox flags are unsupported. |
| bsort | C-locale ordering. Locale-aware results can differ from GNU sort. |
| btail | One-shot byte and line suffixes. No follow mode. |
| bwc | Upstream counts. Use `-- -` for stdin and `./-` for a literal dash. Total modes differ from GNU wc. |

## Testing and profiling

```sh
nix flake check
nix build
nix develop -c python3 tests/compare.py result --profile --tool head
nix develop -c bash -ec 'cd bench && blood test --release && blood bench --samples 15 --hw'
```

The flake checks compare small and large synthetic workloads with the installed
Nix reference packages. They are smoke tests for supported forms. The native
benchmark in `bench/` isolates the head scan. For the full comparison workflow,
see [AGENTS.md](AGENTS.md) and the [benchmark skill](.agents/skills/benchmark/SKILL.md).
Performance depends on CPU, input, output destination and process startup.
Hardware counters may require host support.

## Standalone tar package

Run `nix run github:LikelyLucid/blood-utils#tar -- -tf archive.tar` or use
`nix shell github:LikelyLucid/blood-utils#tar -c tar --version`. The separate
package provides `tar` and `btar` without a GNU fallback. Both bundles omit it.
Gzip has no fixed size cap. Disk extraction validates gzip into temporary
storage first. See [supported commands and limits](src/tar/README.md).
The [0.1 benchmark results](docs/tar-performance.md) predate streaming gzip.

For repeatable CLI compatibility testing, see the [coverage-guided test guide](tests/fuzz/README.md).

## GNU grep-compatible bgrep

The separate `bgrep` package patches upstream bgrep 0.1.9 so the same executable
keeps ripgrep's flags when invoked as `bgrep` or `rg`, and accepts GNU grep's
flags when invoked as `grep`, `egrep` or `fgrep`.

```sh
nix build .#bgrep
ln -s "$PWD/result/bin/bgrep" /tmp/grep
/tmp/grep -rn 'pattern' src
```

The patch lives in [src/grep/grep-mode.patch](src/grep/grep-mode.patch) and the
compatibility suite is [tests/grep_compat.py](tests/grep_compat.py). See
[src/grep/README.md](src/grep/README.md) for supported flags and known edge
cases.
