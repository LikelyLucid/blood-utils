#!/usr/bin/env python3
"""Compare bgrep's GNU grep mode against GNU grep on agent-facing workflows.

Usage: grep_compat.py /path/to/bgrep /path/to/gnu-grep
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    bgrep = pathlib.Path(sys.argv[1]).resolve()
    gnu = pathlib.Path(sys.argv[2]).resolve()

    with tempfile.TemporaryDirectory(prefix="bgrep-grep-compat-") as td:
        root = pathlib.Path(td)
        bindir = root / "bin"
        bindir.mkdir()
        grep = bindir / "grep"
        grep.symlink_to(bgrep)
        egrep = bindir / "egrep"
        egrep.symlink_to(bgrep)
        fgrep = bindir / "fgrep"
        fgrep.symlink_to(bgrep)

        work = root / "work"
        work.mkdir()
        (work / "a.txt").write_text("foo\nbar\nFOO\nfoobar\n")
        (work / "b.txt").write_text("bar\nbaz\n")
        (work / "empty.txt").write_text("")
        (work / "bin.dat").write_bytes(b"foo\x00bar\n")
        (work / "bin2.dat").write_bytes(b"foo\nbar\x00")
        (work / "nul.dat").write_bytes(b"foo\x00bar\x00baz\x00")
        (work / "lines.txt").write_text(
            "1\n2\nfoo 3\n4\n5\nfoo 6\n7\n8\nfoo 9\n10\n11\n12\n"
        )
        (work / "crlf.txt").write_bytes(b"foo\r\nbar\r\n")
        (work / "no.txt").write_text("nothing\n")
        (work / ".hidden").write_text("foo hidden\n")
        (work / ".gitignore").write_text("*.log\n")
        (work / "excludes.txt").write_text("*.log\nsub/deep/*\n")
        (work / "sub").mkdir()
        (work / "sub" / "c.txt").write_text("foo sub\n")
        (work / "sub" / "d.log").write_text("foo log\n")
        (work / "sub" / "deep").mkdir()
        (work / "sub" / "deep" / "e.txt").write_text("foo deep\n")
        (work / "symlink.txt").symlink_to(work / "a.txt")
        (work / "symlink_dir").symlink_to(work / "sub")

        stdin_data = b"foo\nbar\nFOO\nfoobar\n"
        cases = [
            # Basic output and prefixes.
            (["foo", str(work / "a.txt")], b""),
            (["-n", "foo", str(work / "a.txt")], b""),
            (["-Hn", "foo", str(work / "a.txt")], b""),
            (["-h", "foo", str(work / "a.txt"), str(work / "b.txt")], b""),
            (["-c", "foo", str(work / "a.txt"), str(work / "b.txt")], b""),
            (["-l", "foo", str(work / "a.txt"), str(work / "b.txt")], b""),
            (["-L", "foo", str(work / "a.txt"), str(work / "b.txt")], b""),
            (["-i", "foo", str(work / "a.txt")], b""),
            (["-v", "foo", str(work / "a.txt")], b""),
            (["-w", "foo", str(work / "a.txt")], b""),
            (["-x", "foo", str(work / "a.txt")], b""),
            (["-o", "foo", str(work / "a.txt")], b""),
            (["-n", "-o", "foo", str(work / "a.txt")], b""),
            (["-b", "foo", str(work / "a.txt")], b""),
            (["-n", "-b", "foo", str(work / "a.txt")], b""),
            (["-m", "1", "foo", str(work / "a.txt")], b""),
            (["-q", "foo", str(work / "a.txt")], b""),
            (["-q", "zzz", str(work / "a.txt")], b""),
            (["-s", "foo", str(work / "missing")], b""),
            (["-A", "1", "foo", str(work / "lines.txt")], b""),
            (["-B", "1", "foo", str(work / "lines.txt")], b""),
            (["-C", "1", "foo", str(work / "lines.txt")], b""),
            (["-1", "foo", str(work / "lines.txt")], b""),
            # Regex dialects.
            (["-E", "foo|bar", str(work / "a.txt")], b""),
            (["-F", "foo.", str(work / "a.txt")], b""),
            (["-G", "foo\\(bar\\)", str(work / "a.txt")], b""),
            (["-P", "foo(?=bar)", str(work / "a.txt")], b""),
            (["-E", "^foo$", str(work / "a.txt")], b""),
            (["-G", "^foo$", str(work / "a.txt")], b""),
            (["-G", "foo\\|bar", str(work / "a.txt")], b""),
            (["-G", "foo\\+", str(work / "a.txt")], b""),
            (["-G", "fo\\{1,2\\}", str(work / "a.txt")], b""),
            (["-E", "[[:alpha:]]+", str(work / "a.txt")], b""),
            (["-G", "\\(foo\\)\\1", str(work / "a.txt")], b""),
            (["-E", "(foo)\\1", str(work / "a.txt")], b""),
            (["-P", "(foo)\\1", str(work / "a.txt")], b""),
            (["-P", "(?<=foo)bar", str(work / "a.txt")], b""),
            (["-P", "foo(?!bar)", str(work / "a.txt")], b""),
            (["-G", "a^b", str(work / "a.txt")], b""),
            (["-G", "a$b", str(work / "a.txt")], b""),
            (["-G", "*foo", str(work / "a.txt")], b""),
            # Recursive search and filters.
            (["-r", "foo", str(work)], b""),
            (["-r", "-l", "foo", str(work)], b""),
            (["-r", "-c", "foo", str(work)], b""),
            (["-r", "-n", "foo", str(work)], b""),
            (["-r", "-i", "foo", str(work)], b""),
            (["-r", "--include=*.txt", "foo", str(work)], b""),
            (["-r", "--exclude=*.txt", "foo", str(work)], b""),
            (["-r", "--exclude-dir=sub", "foo", str(work)], b""),
            (["-r", "--exclude-dir=deep", "foo", str(work)], b""),
            (["-r", "--exclude-from", str(work / "excludes.txt"), "foo", str(work)], b""),
            (["-r", "-d", "skip", "foo", str(work)], b""),
            (["-r", "-d", "recurse", "foo", str(work)], b""),
            (["foo", str(work)], b""),
            (["-d", "skip", "foo", str(work)], b""),
            (["-r", "foo", str(work / "symlink.txt")], b""),
            (["-r", "foo", str(work / "symlink_dir")], b""),
            # Binary handling.
            (["-a", "foo", str(work / "bin.dat")], b""),
            (["-I", "foo", str(work / "bin.dat")], b""),
            (["-I", "-c", "foo", str(work / "bin.dat")], b""),
            (["-I", "-L", "foo", str(work / "bin.dat")], b""),
            (["--binary-files=text", "foo", str(work / "bin.dat")], b""),
            (["--binary-files=without-match", "foo", str(work / "bin.dat")], b""),
            (["--binary-files=binary", "foo", str(work / "bin.dat")], b""),
            (["-r", "-I", "foo", str(work)], b""),
            (["-r", "-a", "foo", str(work)], b""),
            (["-r", "--binary-files=without-match", "foo", str(work)], b""),
            # NUL data, NUL paths, tabs, labels, colors, context separators.
            (["-z", "foo", str(work / "nul.dat")], b""),
            (["--null-data", "foo", str(work / "nul.dat")], b""),
            (["-Z", "-H", "foo", str(work / "a.txt")], b""),
            (["-T", "-n", "foo", str(work / "lines.txt")], b""),
            (["-T", "-b", "foo", str(work / "lines.txt")], b""),
            (["--label=STDIN", "-H", "foo"], stdin_data),
            (["--label=STDIN", "-n", "-H", "foo"], stdin_data),
            (["--color=never", "foo", str(work / "a.txt")], b""),
            (["--color=always", "foo", str(work / "a.txt")], b""),
            (["--colour=never", "foo", str(work / "a.txt")], b""),
            (["--group-separator=XX", "-C", "1", "foo", str(work / "lines.txt")], b""),
            (["--no-group-separator", "-C", "1", "foo", str(work / "lines.txt")], b""),
            (["--line-buffered", "foo", str(work / "a.txt")], b""),
            # Multiple patterns and pattern files.
            (["-e", "foo", "-e", "bar", str(work / "a.txt")], b""),
            (["-e", "foo\nbar", str(work / "a.txt")], b""),
            (["-f", str(work / "b.txt"), str(work / "a.txt")], b""),
            (["-e", "-foo"], b"-foo\nbar\n"),
            (["--", "-foo"], b"-foo\nbar\n"),
            # Stdin defaults.
            (["foo"], stdin_data),
            (["-n", "foo"], stdin_data),
            (["-H", "foo"], stdin_data),
            (["-c", "foo"], stdin_data),
            (["-l", "foo"], stdin_data),
            (["-L", "foo"], stdin_data),
            (["-L", "bar"], stdin_data),
            (["-z", "foo"], b"foo\x00bar\x00"),
            (["--null-data", "foo"], b"foo\x00bar\x00"),
            (["-T", "-n", "foo"], b"1\n2\nfoo\n4\n"),
            (["-T", "-b", "foo"], b"1\n2\nfoo\n4\n"),
            (["--label=STDIN", "-H", "foo"], stdin_data),
            (["--label=STDIN", "-n", "-H", "foo"], stdin_data),
            (["--color=never", "foo"], stdin_data),
            (["--color=always", "foo"], stdin_data),
            (["--group-separator=XX", "-C", "1", "foo"], b"1\n2\nfoo\n4\n5\nfoo\n7\n"),
            (["--no-group-separator", "-C", "1", "foo"], b"1\n2\nfoo\n4\n5\nfoo\n7\n"),
            (["--line-buffered", "foo"], stdin_data),
            (["--binary-files=text", "foo"], b"foo\x00bar\n"),
            (["--binary-files=without-match", "foo"], b"foo\x00bar\n"),
            (["--binary-files=binary", "foo"], b"foo\x00bar\n"),
            (["-e", "foo", "-e", "bar"], stdin_data),
            (["-e", "foo\nbar"], stdin_data),
            (["-f", str(work / "b.txt")], stdin_data),
            (["-E", "foo|bar"], stdin_data),
            (["-F", "foo."], stdin_data),
            (["-G", "foo\\(bar\\)"], stdin_data),
            (["-P", "foo(?=bar)"], stdin_data),
            (["-G", "foo\\|bar"], stdin_data),
            (["-G", "foo\\+"], stdin_data),
            (["-G", "fo\\{1,2\\}"], stdin_data),
            (["-E", "[[:alpha:]]+"], stdin_data),
            (["-i", "foo"], stdin_data),
            (["-v", "foo"], stdin_data),
            (["-w", "foo"], stdin_data),
            (["-x", "foo"], stdin_data),
            (["-o", "foo"], stdin_data),
            (["-n", "-o", "foo"], stdin_data),
            (["-b", "foo"], stdin_data),
            (["-n", "-b", "foo"], stdin_data),
            (["-m", "1", "foo"], stdin_data),
            (["-q", "foo"], stdin_data),
            (["-q", "zzz"], stdin_data),
            (["-A", "1", "foo"], stdin_data),
            (["-B", "1", "foo"], stdin_data),
            (["-C", "1", "foo"], stdin_data),
            (["-1", "foo"], stdin_data),
            (["-s", "foo"], stdin_data),
            (["-a", "foo"], stdin_data),
            (["-I", "foo"], stdin_data),
            (["-I", "-c", "foo"], stdin_data),
            (["-I", "-L", "foo"], stdin_data),
            (["-Z", "-H", "foo"], stdin_data),
            (["-T", "-n", "foo"], stdin_data),
            (["--label=STDIN", "-H", "foo"], stdin_data),
            (["--label=STDIN", "-n", "-H", "foo"], stdin_data),
            (["--color=never", "foo"], stdin_data),
            (["--color=always", "foo"], stdin_data),
            (["--group-separator=XX", "-C", "1", "foo"], stdin_data),
            (["--no-group-separator", "-C", "1", "foo"], stdin_data),
            (["--line-buffered", "foo"], stdin_data),
            (["--null-data", "foo"], b"foo\x00bar\x00"),
            (["--binary-files=text", "foo"], b"foo\x00bar\n"),
            (["--binary-files=without-match", "foo"], b"foo\x00bar\n"),
            (["--binary-files=binary", "foo"], b"foo\x00bar\n"),
            (["-e", "foo", "-e", "bar"], stdin_data),
            (["-e", "foo\nbar"], stdin_data),
            (["-f", str(work / "b.txt")], stdin_data),
            # Recursive no-path cases run from the fixture directory.
            (["-r", "foo"], b""),
            (["-r", "-l", "foo"], b""),
            (["-r", "-c", "foo"], b""),
            (["-r", "-n", "foo"], b""),
            (["-r", "-i", "foo"], b""),
            (["-r", "--include=*.txt", "foo"], b""),
            (["-r", "--exclude=*.txt", "foo"], b""),
            (["-r", "--exclude-dir=sub", "foo"], b""),
            (["-r", "-d", "skip", "foo"], b""),
            (["-r", "-d", "recurse", "foo"], b""),
            (["-r", "-d", "read", "foo"], b""),
            (["-r", "-L", "foo"], b""),
            (["-r", "-l", "foo"], b""),
            (["-r", "-c", "foo"], b""),
            (["-r", "-n", "foo"], b""),
            (["-r", "-i", "foo"], b""),
            (["-r", "-H", "foo"], b""),
            (["-r", "-h", "foo"], b""),
            (["-r", "-b", "foo"], b""),
            (["-r", "-o", "foo"], b""),
            (["-r", "-v", "foo"], b""),
            (["-r", "-w", "foo"], b""),
            (["-r", "-x", "foo"], b""),
            (["-r", "-F", "foo"], b""),
            (["-r", "-E", "foo|bar"], b""),
            (["-r", "-G", "foo\\(bar\\)"], b""),
            (["-r", "-P", "foo(?=bar)"], b""),
            (["-r", "-e", "foo", "-e", "bar"], b""),
            (["-r", "-f", str(work / "b.txt")], b""),
            (["-r", "--exclude-from", str(work / "excludes.txt"), "foo"], b""),
            (["-r", "-m", "1", "foo"], b""),
            (["-r", "-q", "foo"], b""),
            (["-r", "--line-buffered", "foo"], b""),
            (["-r", "--no-messages", "foo"], b""),
            (["-r", "-s", "foo"], b""),
            (["-r", "-y", "foo"], b""),
            (["-r", "-U", "foo"], b""),
            (["-r", "--", "-foo"], b""),
            (["-r", "-e", "-foo"], b""),
            # Regression cases from the differential fuzz campaign.
            (["-E", "-F", "foo", str(work / "a.txt")], b""),
            (["-P", "-e", "foo", "-e", "bar", str(work / "a.txt")], b""),
            (["-P", "-e", "foo", "-e", "foo", str(work / "a.txt")], b""),
            (["-c", "foo", str(work / "sub")], b""),
            (["-L", "foo", str(work / "sub")], b""),
            (["-m0", "-L", "foo", str(work / "a.txt")], b""),
            (["-m0", "-L", "-q", "foo", str(work / "sub")], b""),
            (["-T", "-n", "foo", str(work / "sub")], b""),
            (["-v", "-o", "foo", str(work / "a.txt")], b""),
            (["-v", "-o", "-B1", "foo", str(work / "a.txt")], b""),
            (["-C1", "-o", "foo", str(work / "a.txt")], b""),
            (["-1", "-o", r"\bfoo\b", str(work / "a.txt")], b""),
            (["-r", "--exclude=*.log", "--include=*.txt", "foo", str(work)], b""),
            (["-r", "--include=*.txt", "--exclude=*.log", "foo", str(work)], b""),
            (["-E", "-e", r"\d+", "-e", "a^b", str(work / "a.txt")], b""),
            (["-G", "-e", r"\d+", "-e", "foo", str(work / "a.txt")], b""),
            (["-E", "-e", "foo(?=bar)", str(work / "a.txt")], b""),
            (["-G", "-e", r"(foo)\1", str(work / "a.txt")], b""),
            (["-P", "-e", r"\(foo\)\1", str(work / "a.txt")], b""),
            (["-c", "-o", "foo", str(work / "a.txt")], b""),
            (["-l", "-c", "foo", str(work / "a.txt")], b""),
            (["-c", "-l", "foo", str(work / "a.txt")], b""),
            (["-L", "-c", "foo", str(work / "a.txt")], b""),
            (["-c", "-L", "foo", str(work / "a.txt")], b""),
            (["-l", "-L", "foo", str(work / "a.txt")], b""),
            (["-L", "-l", "foo", str(work / "a.txt")], b""),
            (["-E", "-o", "", str(work / "a.txt")], b""),
            (["-F", "-I", "-o", "-e", "a(b)", "-e", "", str(work / "a.txt")], b""),
            (["-r", "-I", "foo", str(work)], b""),
            (["-r", "-c", "-v", "foo", str(work)], b""),
            (["-r", "-A1", "foo", str(work)], b""),
            (["-r", "-T", "-n", "foo", str(work)], b""),
            (["-r", "-o", "-v", "foo", str(work)], b""),
            (["-r", "-C1", "-o", "foo", str(work)], b""),
            (["-r", "-l", "-m2", "foo", str(work)], b""),
            (["-r", "-l", "-q", "-m2", "foo", str(work)], b""),
            (["-r", "-L", "-m2", "foo", str(work)], b""),
            (["-r", "-q", "-v", "-m2", "foo", str(work)], b""),
            (["-r", "-q", "-v", "-m1", "foo", str(work)], b""),
            (["-r", "-q", "-v", "foo", str(work)], b""),
            (["-w", "", str(work / "a.txt")], b""),
            (["-w", "-v", "", str(work / "a.txt")], b""),
            (["-w", "-l", "-v", "", str(work / "a.txt")], b""),
            (["-r", "-v", "-L", "", str(work)], b""),
            (["-r", "-v", "-c", "", str(work)], b""),
            (["-r", "-v", "-l", "", str(work)], b""),
            (["-E", "-x", "-w", "--color=always", "[a-z]+", str(work / "a.txt")], b""),
            (["-E", "-x", "-w", "--color=always", "[a-z]+", str(work)], b""),
        ]

        failures = 0
        for idx, (args, stdin) in enumerate(cases):
            cwd = work if args and args[0] == "-r" and not any(
                a.startswith("/") for a in args
            ) else root
            if args and args[0] == "-r" and not any(a.startswith("/") for a in args):
                cwd = work

            def run(cmd):
                return subprocess.run(
                    [str(cmd), *args],
                    input=stdin,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=cwd,
                    timeout=20,
                )

            expected = run(gnu)
            actual = run(grep)
            expected_err = expected.stderr.replace(str(gnu).encode(), b"grep")
            actual_err = actual.stderr.replace(str(grep).encode(), b"grep")
            if (
                expected.returncode,
                expected.stdout,
                expected_err,
            ) != (
                actual.returncode,
                actual.stdout,
                actual_err,
            ):
                failures += 1
                print(f"case {idx}: {args} (cwd={cwd})", file=sys.stderr)
                print(
                    f"  GNU rc={expected.returncode} out={expected.stdout[:300]!r} err={expected_err[:300]!r}",
                    file=sys.stderr,
                )
                print(
                    f"  BG  rc={actual.returncode} out={actual.stdout[:300]!r} err={actual_err[:300]!r}",
                    file=sys.stderr,
                )

        # egrep/fgrep aliases.
        for alias, expected_flag, args, stdin in [
            (egrep, "-E", ["foo|bar", str(work / "a.txt")], b""),
            (fgrep, "-F", ["foo.", str(work / "a.txt")], b""),
        ]:
            expected = subprocess.run(
                [str(gnu), expected_flag, *args],
                input=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=root,
            )
            actual = subprocess.run(
                [str(alias), *args],
                input=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=root,
            )
            if (expected.returncode, expected.stdout) != (actual.returncode, actual.stdout):
                failures += 1
                print(f"alias {alias.name}: {args}", file=sys.stderr)

        # bgrep/rg mode must keep working when invoked under its own name.
        bgrep_checks = [
            (["-n", "foo", str(work / "a.txt")], b"1:foo\n4:foobar\n"),
            (["-g", "*.txt", "foo", str(work)], b""),
            (["--json", "foo", str(work / "a.txt")], b""),
        ]
        for args, expected_out in bgrep_checks:
            res = subprocess.run(
                [str(bgrep), *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=root,
            )
            if res.returncode != 0:
                failures += 1
                print(f"bgrep mode failed: {args} rc={res.returncode}", file=sys.stderr)
            elif expected_out and res.stdout != expected_out:
                failures += 1
                print(f"bgrep mode output mismatch: {args}", file=sys.stderr)

        if failures:
            print(f"{failures} compatibility case(s) failed", file=sys.stderr)
            return 1
        print(f"grep compatibility: {len(cases)} cases passed")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
