"""Verify outputs before profiling. Preserve executable names for multicall tools."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

TOOLS = {
    "base64": ["-w0", "text"],
    "cat": ["text"],
    "cut": ["-d,", "-f2,3", "text"],
    "find": ["tree", "-type", "f", "-name", "*.txt"],
    "head": ["-n", "100", "text"],
    "jq": ["-r", ".[]|select(.ok)|.id", "data.json"],
    "ls": ["-1", "tree"],
    "nl": ["-ba", "text"],
    "sed": ["-n", "100,160p", "text"],
    "sort": ["-u", "text"],
    "tail": ["-n", "50", "text"],
    "wc": ["-l", "text"],
}


def fixtures(rows):
    Path("text").write_text("".join(
        f"{i * 773 % 1009:04d},Alpha,{i:07d}," + "a" * 48 + "\n" for i in range(rows)
    ))
    Path("data.json").write_text("[" + ",".join(
        '{"ok":true,"id":%d}' % i for i in range(rows)
    ) + "]")
    tree = Path("tree")
    tree.mkdir()
    for i in range(min(rows // 16, 4096)):
        (tree / f"file{i:05d}.txt").touch()


def checked(exe, args):
    proc = subprocess.run([exe, *args], capture_output=True, timeout=30, check=True)
    if proc.stderr:
        raise RuntimeError(proc.stderr[:200])
    return hashlib.sha256(proc.stdout).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--reference", type=Path, help="previous prefixed bundle")
    parser.add_argument("--tool", choices=TOOLS)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--large", action="store_true")
    parser.add_argument("--unprefixed", action="store_true")
    opts = parser.parse_args()
    os.environ.update(LC_ALL="C", TZ="UTC")
    root = opts.bundle.absolute() / "bin"
    ref = opts.reference.absolute() / "bin" if opts.reference else None
    original = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            fixtures(65536 if opts.large else 256)
            for name, args in TOOLS.items():
                if opts.tool and opts.tool != name:
                    continue
                exe = root / (name if opts.unprefixed else "b" + name)
                rival = ref / ("b" + name) if ref else Path(shutil.which(name)).absolute()
                if not ref and exe.samefile(rival):
                    raise RuntimeError(f"{name} reference points to the candidate")
                digest = checked(exe, args)
                if digest != checked(rival, args):
                    raise RuntimeError(f"{name} output differs")
                print(name, digest, exe, rival, flush=True)
                if opts.profile:
                    subprocess.run(["blood", "profile", "--bin", exe.resolve(), "--against", rival.resolve() if ref else rival,
                                    "--runs", "30", "--warmup", "4", "--", *args],
                                   check=True, timeout=180)
        finally:
            os.chdir(original)


if __name__ == "__main__":
    main()
