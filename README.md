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
| bcut | Byte ranges and single-byte delimiters. Field complements have known differences. |
| bfind | Read-only traversal with type, name, depth and print predicates. No exec or delete. |
| bhead | Byte and line prefixes. Negative counts can buffer the input. |
| bjq | Upstream bjq with ThinLTO. Test each filter before relying on exact diagnostics or colors. |
| bls | Noninteractive directory listings under the C locale. |
| bnl | Source line numbering. Pattern-based numbering is unsupported. |
| bsed | Patched upstream bsed. Range reads can exit before EOF. Debug and sandbox flags are unsupported. |
| bsort | C-locale ordering. Locale-aware results can differ from GNU sort. |
| btail | One-shot byte and line suffixes. No follow mode. |
| bwc | Upstream counts. Total modes and some stdin argument forms differ from GNU wc. |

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

## Optional tar package

Run `nix run github:LikelyLucid/blood-utils#tar -- -tf archive.tar` or build
`nix build .#tar` for `result/bin/btar`. Both bundles exclude this experimental
package. Extraction refuses overwrites, links and special entries. Use a fresh
directory under your control. Gzip mode caps uncompressed archives at 64 MiB.
Read the [format and extraction limits](src/tar/README.md) before use.

See the [tar benchmark results](docs/tar-performance.md) for timing and output details.
