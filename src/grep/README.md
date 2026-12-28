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

## Known edge cases

The common agent-facing workflows are covered by `tests/grep_compat.py`. A few
obscure GNU grep quirks are not byte-identical:

- `--exclude` followed by `--include` uses ripgrep's whitelist semantics rather
  than GNU grep's last-rule-wins semantics.
- `-T` padding in recursive walks can differ for files whose size digit count
  differs from GNU grep's per-file heuristic.
- `-v -o` suppresses output like GNU grep, but binary-file notices are also
  suppressed.
- `-c -v` on a binary file can report 0 where GNU grep reports 1.
- A context separator before the first group after a binary-file notice is
  omitted.

These do not affect the usual `grep -rn`, `grep -E`, `grep -F`, `grep -P`,
`grep -i`, `grep -v`, `grep -l`, `grep -c`, `grep -A/-B/-C`, or
`grep --include/--exclude` workflows.
