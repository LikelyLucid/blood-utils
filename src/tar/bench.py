#!/usr/bin/env python3
"""Qualify and benchmark the tar CLI on synthetic trees."""

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import tempfile
import time

ENV = {**os.environ, "LC_ALL": "C"}
ENV.pop("TAR_OPTIONS", None)
ENV.pop("GZIP", None)
ENV.pop("QUOTING_STYLE", None)
OPERATIONS = ("create", "list", "extract", "create-file")
CODECS = ("plain", "gzip")
TOOLS = ("blood", "gnu")
FIXED_MTIME = 1_700_000_000


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def run(command, cwd, **kwargs):
    return subprocess.run(command, cwd=cwd, env=ENV, check=True, timeout=60, **kwargs)


def make_tree(root, size):
    rng = random.Random(7169)
    tree = root / "tree"
    paths = []
    if size == "tiny":
        paths = [("a", 16), ("sub/b", 513), ("empty", 0)]
    else:
        paths = [(f"chunks-{i // 16:02d}/f-{i:03d}", 64 * 1024 + i) for i in range(128)]
        paths.append(("large.bin", 8 * 1024 * 1024))
    for index, (name, count) in enumerate(paths):
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.startswith("chunks-") and index % 2 == 0:
            line = f"job={index:03d} status=ok city=sample elapsed_ms=27\n".encode()
            path.write_bytes((line * (count // len(line) + 1))[:count])
        else:
            path.write_bytes(rng.randbytes(count))
    (tree / "empty-dir").mkdir()
    for path in [tree, *tree.rglob("*")]:
        os.utime(path, (FIXED_MTIME, FIXED_MTIME))
    return tree


def inventory(tree):
    return {
        str(path.relative_to(tree)): None if path.is_dir() else digest(path)
        for path in tree.rglob("*")
    }


def commands(binary, baseline, operation, codec):
    compression = ["-z"] if codec == "gzip" else []
    if operation in ("create", "create-file"):
        return {
            "blood": [binary, *compression, "-cf", "-", "tree"],
            "gnu": [baseline, *compression, "--format=ustar", "-cf", "-", "tree"],
        }
    archive = "input.tar.gz" if codec == "gzip" else "input.tar"
    args = ["-tf", archive] if operation == "list" else ["-xf", archive, "-C", "out"]
    return {tool: [executable, *compression, *args] for tool, executable in [("blood", binary), ("gnu", baseline)]}


def prepare_output(root, operation):
    if operation == "extract":
        output = root / "out"
        if output.exists():
            shutil.rmtree(output)
        output.mkdir()


def qualify(root, binary, baseline, tree, codec):
    inventory_expected = inventory(tree)
    create = commands(binary, baseline, "create", codec)
    extension = ".tar.gz" if codec == "gzip" else ".tar"
    input_tar = root / f"input{extension}"
    candidate_tar = root / f"candidate{extension}"
    compression = ["-z"] if codec == "gzip" else []
    for writer, path in [("gnu", input_tar), ("blood", candidate_tar)]:
        with path.open("wb") as output:
            run(create[writer], root, stdout=output)
        for reader, executable in [("gnu", baseline), ("blood", binary)]:
            output = root / f"verify-{codec}-{writer}-{reader}"
            output.mkdir()
            run([executable, *compression, "-xf", path.name, "-C", output.name], root)
            actual = inventory(output / "tree")
            if list(output.iterdir()) != [output / "tree"] or actual != inventory_expected:
                raise RuntimeError(f"tree mismatch for {writer} creation and {reader} extraction")
    listing = commands(binary, baseline, "list", codec)
    outputs = {tool: run(command, root, capture_output=True).stdout for tool, command in listing.items()}
    if outputs["blood"] != outputs["gnu"]:
        raise RuntimeError("GNU archive listing mismatch")
    return {
        "source_files": sum(value is not None for value in inventory_expected.values()),
        "source_bytes": sum(path.stat().st_size for path in tree.rglob("*") if path.is_file()),
        "input_tar_bytes": input_tar.stat().st_size,
        "input_tar_sha256": digest(input_tar),
        "candidate_tar_bytes": candidate_tar.stat().st_size,
        "list_stdout_sha256": hashlib.sha256(outputs["gnu"]).hexdigest(),
    }


def measure(root, binary, baseline, size, codec, pairs, warmups):
    rows = []
    for operation in OPERATIONS:
        variants = commands(binary, baseline, operation, codec)
        for pair in range(-warmups, pairs):
            order = TOOLS if pair % 2 == 0 else tuple(reversed(TOOLS))
            for position, tool in enumerate(order):
                prepare_output(root, operation)
                # Keep the original null-sink test. GNU tar can elide payload
                # reads there, so also time the same command writing a real file.
                target = root / "timed-output"
                stream = target.open("wb") if operation == "create-file" else None
                start = time.perf_counter_ns()
                # A timeout uses Python's polling wait on this host and quantizes short samples.
                subprocess.run(variants[tool], cwd=root, env=ENV, check=True, stdout=stream or subprocess.DEVNULL)
                elapsed = time.perf_counter_ns() - start
                if stream is not None:
                    stream.close()
                    target.unlink()
                if pair >= 0:
                    rows.append({
                        "size": size, "codec": codec, "operation": operation, "pair": pair + 1,
                        "position": position + 1, "tool": tool, "wall_ns": elapsed,
                    })
    return rows


def summarize(rows):
    summary = []
    cases = dict.fromkeys((row["size"], row["codec"], row["operation"]) for row in rows)
    for size, codec, operation in cases:
        values = {}
        for tool in TOOLS:
            samples = sorted(
                row["wall_ns"] / 1_000_000 for row in rows
                if (row["size"], row["codec"], row["operation"], row["tool"]) == (size, codec, operation, tool)
            )
            values[tool] = (statistics.median(samples), samples[math.ceil(len(samples) * .95) - 1])
        summary.append({
            "size": size, "codec": codec, "operation": operation,
            "blood_median_ms": round(values["blood"][0], 3),
            "blood_p95_ms": round(values["blood"][1], 3),
            "gnu_median_ms": round(values["gnu"][0], 3),
            "gnu_p95_ms": round(values["gnu"][1], 3),
            "gnu_over_blood_median": round(values["gnu"][0] / values["blood"][0], 3),
        })
    return summary


def write_csv(path, rows):
    with path.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def profile(root, args):
    command = [
        args.blood, "profile", "--bin", args.candidate, "--against", args.gnu,
        "--runs", "30", "--warmup", "4", "--", "-tf", "input.tar",
    ]
    result = subprocess.run(command, cwd=root, env=ENV, capture_output=True, text=True, timeout=120)
    log = "$ " + " ".join(map(str, command)) + "\n" + result.stdout + result.stderr
    (args.evidence / "profile.log").write_text(log)
    result.check_returncode()
    if "ck=verified" not in log:
        raise RuntimeError("Blood profile did not confirm output checksum parity")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--gnu", type=Path, default=Path("/usr/bin/tar"))
    parser.add_argument("--evidence", type=Path, default=Path(__file__).resolve().parent / "evidence")
    parser.add_argument("--blood", default="blood")
    parser.add_argument("--pairs", type=int, default=30)
    parser.add_argument("--warmups", type=int, default=4)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--plain-only", action="store_true")
    args = parser.parse_args()
    if args.pairs < 15 or args.warmups < 1:
        parser.error("at least 15 pairs and one warm-up pair are required")
    args.candidate = args.candidate.resolve(strict=True)
    args.gnu = args.gnu.resolve(strict=True)
    args.evidence.mkdir(parents=True, exist_ok=True)
    metadata = {
        "candidate": str(args.candidate), "candidate_sha256": digest(args.candidate),
        "gnu": str(args.gnu), "gnu_sha256": digest(args.gnu),
        "gnu_version": subprocess.check_output([args.gnu, "--version"], env=ENV, text=True).splitlines()[0],
        "blood_version": subprocess.check_output([args.blood, "--version"], env=ENV, text=True).strip(),
        "platform": platform.platform(), "pairs": args.pairs, "warmup_pairs": args.warmups,
        "locale": "C", "sizes": {},
    }
    rows = []
    with tempfile.TemporaryDirectory(prefix=".bench-", dir=args.evidence) as temp:
        for size in ("tiny", "large"):
            root = Path(temp) / size
            root.mkdir()
            tree = make_tree(root, size)
            metadata["sizes"][size] = {}
            for codec in (("plain",) if args.plain_only else CODECS):
                metadata["sizes"][size][codec] = qualify(root, args.candidate, args.gnu, tree, codec)
                rows.extend(measure(root, args.candidate, args.gnu, size, codec, args.pairs, args.warmups))
        write_csv(args.evidence / "pairs.csv", rows)
        write_csv(args.evidence / "summary.csv", summarize(rows))
        (args.evidence / "benchmark.json").write_text(json.dumps(metadata, indent=2) + "\n")
        if args.profile:
            profile(Path(temp) / "large", args)


if __name__ == "__main__":
    main()
