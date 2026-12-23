# btar 0.2.0

The standalone Linux package exposes the same executable as `tar` and
`btar`. Blood implements archive parsing, writing, editing and compression.
The C layer handles Linux filesystem calls, glob matching and timestamps.
No command invokes GNU tar or a compression helper. GNU tar is a test reference.

## Examples

From the repository root, run `nix build .#tar`. Use a fresh output directory.

```sh
result/bin/tar -czf backup.tar.gz -C input data
result/bin/tar -tvf backup.tar.gz
result/bin/tar -xf backup.tar.gz -C output
result/bin/tar -xOf backup.tar.gz data/example.txt
result/bin/tar -czf - -C input data | result/bin/tar -tzf -
```

## Supported workflows

- Create, list, extract and compare with `-c`, `-t`, `-x` and `-d`.
  Use `-f` to name an archive. An omitted name or `-` means standard I/O.
  Use one `-C` for the whole invocation. Both `xzf` and `-xzf` work.
- Creation defaults to GNU format. Choose `--format=ustar`, `--format=gnu`
  or `--format=pax`. Use `-v` for verbose output and `--numeric-owner`
  for numeric listings. Comparison returns 1 for differences and 2 for errors.
- Select paths and directory prefixes, use `--wildcards`, `--exclude`,
  `-X`, `--no-recursion`, `-T` and `--null`. File lists accept UTF-8
  names up to 4096 bytes. Use NUL delimiters for leading dashes or newlines.
  Use `-O` for regular file contents or `--strip-components=N` to remove
  leading path components on extraction.
- Append (`-r`), update (`-u`), concatenate (`-A`) and `--delete` work
  on existing, uncompressed, singly linked regular archives owned by the
  caller. Update checks whole-second timestamps for explicitly named files.
  Directory updates append the tree. Edits preserve retained member bytes
  and stage an entire replacement in the archive directory before renaming.
  Allow space for both copies. Global PAX defaults are rejected for edits.
  Avoid concurrent changes. The replacement inode loses extended attributes
  and ACLs. Deleting a target can leave dangling archive links.

## Compression and resource use

Gzip (`-z`) has no fixed compressed or uncompressed archive size cap.
Creation emits concatenated gzip members from 4 MiB chunks. The incremental
decoder accepts single and concatenated members, checks CRC and length, and
drains output in 256 KiB steps. Listing and stdout extraction stream data.
A later checksum failure can follow output already sent to a pipe.

Use `--zstd` for Zstandard or `-J` for XZ. Named archives are detected by
magic on read. Specify the codec on stdin. Use `-a` on creation to infer
compression from .gz, .tgz, .zst, .tzst, .xz or .txz. XZ uses the upstream
in-memory LZMA2 codec with a 512 MiB limit each on encoded and decoded
input and a 64 MiB dictionary limit. Zstandard uses an 8 MiB history window.

Gzip extraction to disk and all XZ and Zstandard reads validate into an
anonymous temporary file before processing tar entries. Allow temporary
space for the full uncompressed archive. A tmpfs consumes memory. Set
resource limits when handling untrusted compressed data. Extraction still
tracks archive paths and retains separate limits on metadata and path counts.

## Compatibility and safety

Use a destination under your control without concurrent writers. Extraction
refuses absolute paths, traversal, duplicate output names, symlink parents
and special devices. New regular files are privately staged. Existing leaves
are refused by default. Choose `--skip-old-files` to leave existing regular
file targets alone or `--overwrite` to replace the directory entry atomically.
A later failure may leave earlier files and directories in place. Creation
requires a new archive name and can leave partial output after a failure.

Regular files restore modification times and basic mode bits subject to
umask. Use `-m` to omit timestamps or `-p` to ignore umask for those bits.
New directories use 0700 subject to umask. Ownership and directory metadata
are not restored. Relative symlink targets without parent components are
supported. Hard links require a prior archived regular file and unfiltered
exclusive extraction. The prefix `.btar-stage-` is reserved.

This does not implement every GNU tar behavior. Other gaps include non-UTF-8
names, positional directory changes, duplicate-member extraction to disk,
sparse and incremental archives, multi-volume media, external filters,
bzip2, SELinux labels, ACLs, xattrs and GNU-specific diagnostics.
Use GNU tar directly when those features are required.

## Build and verify

Use Blood 0.0.19 with its standard library store and a Clang 16+ toolchain. The
package includes the tar and XZ codecs from anomalyco/blood v0.0.19 under its MIT license.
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
and GNU tar with gzip, XZ and Zstandard. `tests/sandbox.sh` additionally uses Linux Bubblewrap. The positive
and rejection checks can also be run in an existing disposable sandbox with
`python3 tests/test_cli.py ./btar --gnu "$(command -v tar)"`. The benchmark runner needs Python 3.11+ and
GNU tar with a gzip helper. Set `--gnu /absolute/path/to/tar` to choose a GNU
tar executable. `--plain-only` skips gzip timings.
