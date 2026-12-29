# bgrep with GNU grep mode

This directory patches upstream `bgrep` 0.1.9 (from the pinned Blood 0.0.19 source
archive) so the same executable can be used as a drop-in `grep` replacement.

## Invocation

- `bgrep` / `rg`: keeps ripgrep's flags and output.
- `grep`, `egrep`, `fgrep`: parses GNU grep's flags and output conventions.

The mode is selected from `argv[0]`, so a symlink named `grep` is enough:

```sh
ln -s /path/to/bgrep /tmp/grep
/tmp/grep -rn 'pattern' src
```

## GNU grep mode

Supported flags include:

- Pattern selection: `-E`, `-F`, `-G`, `-P`, `-e`, `-f`, `-i`, `-y`,
  `--no-ignore-case`, `-w`, `-x`, `-v`.
- Input: `-r`, `-R`, `-d read|recurse|skip`, `-D read|skip`, `--include`,
  `--exclude`, `--exclude-dir`, `--exclude-from`, `-a`, `-I`,
  `--binary-files=binary|text|without-match`, `-z`, `--null-data`.
- Output: `-c`, `-l`, `-L`, `-m`, `-o`, `-q`, `-s`, `-n`, `-H`, `-h`, `-b`,
  `-A`, `-B`, `-C`, `-NUM`, `-T`, `-Z`, `--label`, `--color`/`--colour`,
  `--group-separator`, `--no-group-separator`, `--line-buffered`,
  `--no-messages`, `--help`, `--version`.

GNU grep's default basic regular expressions are translated to the Rust regex
engine; backreferences switch to the PCRE2 engine. `-E` uses extended regular
expression syntax, `-F` uses literal strings, and `-P` uses PCRE2 directly.

## Fuzzing and known edge cases

`tests/grep_compat.py` is the curated compatibility suite. `tests/fuzz_grep.py`
generates random flag, pattern, file and stdin combinations and compares stdout,
stderr and exit status against GNU grep. A 50,000+ case campaign across seeds
1–27 found and fixed mismatches in matcher conflicts, `-P` pattern counts,
directory `-c`/`-L` output, `-m0 -L`, binary-file handling, `-T` padding,
`-v -o`, `-C -o`, include/exclude ordering, regex warnings, color separators,
`-x` highlighting and `-q` error precedence.

One obscure combination remains different:

- `-w ''` with `--null-data` on NUL-delimited input can differ from GNU grep's
  empty-pattern handling.

Regex diagnostics for unsupported syntax may also use bgrep's wording rather
than GNU grep's. These do not affect the usual `grep -rn`, `grep -E`, `grep -F`,
`grep -P`, `grep -i`, `grep -v`, `grep -l`, `grep -c`, `grep -A/-B/-C`, or
`grep --include/--exclude` workflows.
