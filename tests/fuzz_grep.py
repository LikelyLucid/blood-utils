#!/usr/bin/env python3
"""Randomized differential fuzzer for bgrep's GNU grep mode.

Usage: fuzz_grep.py /path/to/bgrep /path/to/gnu-grep [seed] [cases]
"""
import os
import pathlib
import random
import subprocess
import sys
import tempfile

PATTERNS = [
    "foo", "bar", "baz", "FOO", "foo|bar", "foo\\|bar", "^foo$", "^foo", "foo$",
    "f.o", "f.*o", "fo+", "fo*", "fo?", "fo\\+", "fo\\?", "fo\\{1,2\\}", "fo{1,2}",
    "\\(foo\\)", "(foo)", "\\(foo\\)\\1", "(foo)\\1", "[a-z]+", "[[:alpha:]]+",
    "[^a-z]+", "\\bfoo\\b", "\\<foo\\>", "\\w+", "\\d+", "\\s+", "foo(?=bar)",
    "foo(?!bar)", "(?<=foo)bar", "a.b", "a\\.b", "a+b", "a\\+b", "a*b", "a\\*b",
    "a?b", "a\\?b", "a|b", "a\\|b", "a(b)", "a\\(b\\)", "a[b]", "a\\[b\\]",
    "a^b", "a\\^b", "a$b", "a\\$b", "a\\\\b", "café", "é", "É", "foo\nbar", "",
    "-foo", "--foo",
]
FLAGS = [
    "-i", "-v", "-w", "-x", "-c", "-l", "-L", "-o", "-q", "-s", "-n", "-H", "-h",
    "-b", "-T", "-Z", "-a", "-I", "-U", "-y", "-E", "-F", "-G", "-P", "-r", "-R",
    "-m1", "-m2", "-m0", "-A1", "-B1", "-C1", "-1", "-2",
    "--include=*.txt", "--include=*.log", "--exclude=*.txt", "--exclude=*.log",
    "--exclude-dir=sub", "--exclude-dir=deep", "--binary-files=text",
    "--binary-files=binary", "--binary-files=without-match", "--color=never",
    "--color=always", "--color=auto", "--colour=never", "--group-separator=XX",
    "--no-group-separator", "--line-buffered", "--no-messages", "--label=STDIN",
    "--null-data", "-z", "--initial-tab", "--with-filename", "--no-filename",
    "--line-number", "--byte-offset", "--only-matching", "--quiet", "--silent",
    "--invert-match", "--word-regexp", "--line-regexp", "--ignore-case",
    "--no-ignore-case", "--fixed-strings", "--extended-regexp", "--basic-regexp",
    "--perl-regexp", "--text", "--recursive", "--dereference-recursive",
    "--files-with-matches", "--files-without-match", "--count", "--max-count=1",
    "--after-context=1", "--before-context=1", "--context=1", "--directories=skip",
    "--directories=recurse", "--directories=read", "--devices=skip", "--devices=read",
    "--null",
]


def make_tree(root: pathlib.Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "a.txt").write_text("foo\nbar\nFOO\nfoobar\nfoo bar\n")
    (root / "b.txt").write_text("bar\nbaz\nqux\n")
    (root / "c.log").write_text("foo log\nbar log\n")
    (root / "empty.txt").write_text("")
    (root / "lines.txt").write_text(
        "1\n2\nfoo 3\n4\n5\nfoo 6\n7\n8\nfoo 9\n10\n11\n12\n"
    )
    (root / "crlf.txt").write_bytes(b"foo\r\nbar\r\nFOO\r\n")
    (root / "bin.dat").write_bytes(b"foo\x00bar\n")
    (root / "bin2.dat").write_bytes(b"foo\nbar\x00")
    (root / "nul.dat").write_bytes(b"foo\x00bar\x00baz\x00")
    (root / "no.txt").write_text("nothing\n")
    (root / ".hidden").write_text("foo hidden\n")
    (root / "excludes.txt").write_text("*.log\nsub/deep/*\n")
    sub = root / "sub"
    sub.mkdir(exist_ok=True)
    (sub / "d.txt").write_text("foo sub\nbar sub\n")
    (sub / "e.log").write_text("foo log sub\n")
    deep = sub / "deep"
    deep.mkdir(exist_ok=True)
    (deep / "f.txt").write_text("foo deep\n")
    (root / "symlink.txt").symlink_to(root / "a.txt")
    (root / "symlink_dir").symlink_to(sub)


def gen_case(rng: random.Random, root: pathlib.Path):
    args = []
    mode = rng.choice(["none", "-E", "-F", "-G", "-P"])
    if mode != "none":
        args.append(mode)
    for _ in range(rng.randint(0, 5)):
        f = rng.choice(FLAGS)
        if f in ("-E", "-F", "-G", "-P"):
            continue
        args.append(f)
    if rng.random() < 0.15:
        args += ["-e", rng.choice(PATTERNS)]
        if rng.random() < 0.3:
            args += ["-e", rng.choice(PATTERNS)]
    else:
        args.append(rng.choice(PATTERNS))
    r = rng.random()
    if r < 0.25:
        pass
    elif r < 0.45:
        args.append(str(root))
    elif r < 0.65:
        args.append(str(root / rng.choice([
            "a.txt", "b.txt", "lines.txt", "bin.dat", "bin2.dat", "nul.dat",
            "crlf.txt", "no.txt", ".hidden",
        ])))
    elif r < 0.8:
        args.append(str(root / "sub"))
    elif r < 0.9:
        args.append(str(root / "symlink.txt"))
    else:
        args.append(str(root / "symlink_dir"))
    if rng.random() < 0.15:
        args.append(str(root / rng.choice(["a.txt", "b.txt", "no.txt"])))
    stdin = rng.choice([
        b"", b"foo\nbar\n", b"foo\nbar\nFOO\nfoobar\n", b"foo\x00bar\n",
        b"foo\x00bar\x00", b"1\n2\nfoo\n4\n5\nfoo\n7\n", b"foo\r\nbar\r\n",
    ])
    return args, stdin


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    bgrep = pathlib.Path(sys.argv[1]).resolve()
    gnu = pathlib.Path(sys.argv[2]).resolve()
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    cases = int(sys.argv[4]) if len(sys.argv) > 4 else 500
    rng = random.Random(seed)
    env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")
    env.pop("GREP_OPTIONS", None)
    env.pop("GREP_COLOR", None)
    env.pop("GREP_COLORS", None)

    with tempfile.TemporaryDirectory(prefix="bgrep-fuzz-") as td:
        root = pathlib.Path(td) / "work"
        make_tree(root)
        bindir = pathlib.Path(td) / "bin"
        bindir.mkdir()
        grep = bindir / "grep"
        grep.symlink_to(bgrep)
        failures = 0
        for i in range(cases):
            args, stdin = gen_case(rng, root)
            cwd = root if args and any(
                a in ("-r", "-R", "--recursive", "--dereference-recursive")
                for a in args
            ) and not any(a.startswith(str(root)) for a in args) else pathlib.Path(td)
            if args and any(
                a in ("-r", "-R", "--recursive", "--dereference-recursive")
                for a in args
            ) and not any(a.startswith(str(root)) for a in args):
                cwd = root

            def run(cmd):
                return subprocess.run(
                    [str(cmd), *args],
                    input=stdin,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=cwd,
                    env=env,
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
                print(f"case {i}: {args} (cwd={cwd})", file=sys.stderr)
                print(
                    f"  GNU rc={expected.returncode} out={expected.stdout[:300]!r} err={expected_err[:300]!r}",
                    file=sys.stderr,
                )
                print(
                    f"  BG  rc={actual.returncode} out={actual.stdout[:300]!r} err={actual_err[:300]!r}",
                    file=sys.stderr,
                )
                if failures >= 20:
                    break
        if failures:
            print(f"{failures} fuzz case(s) failed", file=sys.stderr)
            return 1
        print(f"grep fuzz: {cases} cases passed (seed {seed})")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
