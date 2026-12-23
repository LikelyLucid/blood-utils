"""Replay reduced CLI compatibility differences using native binaries."""

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

bundle = Path(sys.argv[1]).resolve()
failures = []
env = dict(os.environ, LC_ALL="C")
env.pop("POSIXLY_CORRECT", None)


def compare(tool, args, data):
    reference = Path(shutil.which(tool))
    candidate = bundle / "bin" / ("b" + tool)
    if candidate.samefile(reference):
        raise RuntimeError("candidate shadows reference")

    def run(path):
        p = subprocess.run(
            [path, *args],
            input=data,
            capture_output=True,
            check=False,
            timeout=5,
            env=env,
        )
        return p.returncode, p.stdout

    expected, actual = run(reference), run(candidate)
    if expected != actual:
        failures.append((tool, args, data, expected, actual))


with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    Path("-").write_bytes(b"literal\n")
    for path in ("-", "./-"):
        compare("wc", ["--", path], b"one two\nthree\n")
    for arg in ("-n=1", "-c=0", "--lines=1", "--bytes=0", "-n1", "-c0"):
        compare("tail", [arg], b"one\ntwo\n")
    for flags in ([], ["-z"], ["-s"]):
        for data in (b"x", b"a\nb", b"a\nlong", b"a,b\nx\n", b"x\0a,b\0"):
            compare("cut", ["-d,", "-f1-", "--complement", *flags], data)
if failures:
    raise SystemExit("\n".join(map(repr, failures)))
