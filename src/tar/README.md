# btar

`btar` is a standalone Blood tar CLI. It creates POSIX ustar archives and lists
or extracts ordinary files and directories from plain ustar, GNU and PAX
archives. Archive parsing, checksum verification, writing, and gzip are in Blood.
A POSIX C layer handles file descriptors, directory enumeration, and safe file
publication. The CLI runs without GNU tar or a gzip helper.

## Examples

```sh
./btar -cf backup.tar -C input data
./btar -tf backup.tar
./btar -xf backup.tar -C output
./btar -czf - -C input data | ./btar -tzf -
```

Use one operation (`-c`, `-t`, or `-x`) and specify an archive with `-f`. An
archive name of `-` uses stdout for creation and stdin for reading. Old-style
bundles such as `cf`, modern short bundles such as `-czf`, their documented long
forms (`--create`, `--list`, `--extract`, `--file`, `--directory`, `--gzip`), and
`--` are supported. `--format=ustar` is accepted on create. One `-C` selects the
base directory for the whole create or extract invocation. Use `-z` explicitly
on gzip inputs. Gzip operations buffer input and output with a 64 MiB limit on
the uncompressed tar stream and a 72 MiB limit on compressed input. Plain tar
payloads stream in bounded chunks.

## Extraction behavior

- Use an existing destination directory under your control. Directory walks use
  descriptor-relative opens and refuse symlinks. Keep other processes from
  renaming or modifying the destination tree during extraction.
- New files are staged privately and published only after the member payload and
  padding have passed validation. Each publication is exclusive. Existing real
  directories are reusable. Absolute and parent-traversing member paths, links,
  devices, FIFOs, duplicate members, and other unsupported entries are refused.
  Publication uses renameat2 with RENAME_NOREPLACE or an exclusive hard link.
  The top-level prefix `.btar-stage-` is reserved for staging.
- A malformed archive returns an error. Completed files and created directories
  can remain after a later failure. Gzip is validated before tar extraction begins.
  Plain tar requires two end blocks, followed only by optional zeros through EOF.
  The tar header checksum validates the header. Plain tar has no payload checksum.
- Extraction creates files with mode 0600 and directories with mode 0700, subject
  to the caller's umask. It does not restore archived ownership, permissions,
  timestamps, or other metadata. The two built-in gzip trailer checks validate
  CRC-32 and the uncompressed member size.

## Compatibility

Creation accepts UTF-8 relative paths and emits whole-second timestamps and basic
mode bits. Ustar path, file-size, and timestamp bounds apply. Named archives are
regular files opened without following symlinks. Creation requires a new archive
path and may leave an incomplete archive after an error. Listing prints names
with control and non-ASCII bytes escaped. Tests cover a subset of GNU and PAX
metadata, including long paths. Member selection, verbose output, append/update,
sparse files, symlink and hardlink creation or extraction, permission restoration,
additional compression methods, and automatic gzip detection are outside this
CLI's scope. Unsupported flags fail.

## Build and verify

Use Blood 0.0.19 with its standard library store and a Clang 16+ toolchain. The
package includes the tar codec from anomalyco/blood v0.0.19 under its MIT license.
Source builds require no download of a separate Blood package. Build and tests
were verified on Linux x86-64 with Clang 21.1.8. The filesystem layer uses Linux sendfile and POSIX
interfaces. The Nix package uses static PIE linkage. Other targets are unverified.

```sh
./build.sh
blood check
blood lint
blood test --release --engine native
./tests/sandbox.sh ./btar --gnu "$(command -v tar)"
blood bench --hw --samples 20 --warmup-ms 100 --min-ms 100 -k scan_ustar
python3 bench.py ./btar --gnu "$(command -v tar)" --profile
```

Set `BLOOD_CC` if Clang is outside PATH. Nix-linked builds can set `PATCHELF` so
the build uses the libc matching its interpreter. The tests require Python 3
and GNU tar. `tests/sandbox.sh` additionally uses Linux Bubblewrap. The positive
and rejection checks can also be run in an existing disposable sandbox with
`python3 tests/test_cli.py ./btar`. The benchmark runner needs Python 3.11+ and
GNU tar with a gzip helper. Set `--gnu /absolute/path/to/tar` to choose a GNU
tar executable. `--plain-only` skips gzip timings.
