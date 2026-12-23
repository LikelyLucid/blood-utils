"""Coverage-guided black-box differential tests for the Nix release binaries."""

import argparse
import array
import base64
import concurrent.futures
import gzip
import io
import json
import os
import random
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

TOOLS = [
    "base64",
    "cat",
    "cut",
    "find",
    "head",
    "jq",
    "ls",
    "nl",
    "sed",
    "sort",
    "tail",
    "tar",
    "wc",
]
SEEDS = [
    b"",
    b"a",
    b"\n",
    b"a,b\n",
    b"\0",
    b"\n\n",
    b"\t1\t\n",
    b"a,a,b\n1\n",
    b"\\:\\:\\:\n\n1\n",
    b"\xff\xc3\xa9\0",
    b"\r\n",
    b"a" * 127 + b"\n",
]
TOKENS = SEEDS + [b"\n", b"\0", b"\t", b",", b"=", b"0", b"-1", b"\\:", b"\x1b", b" "]
ENV = dict(os.environ, LC_ALL="C", TZ="UTC")
for key in ("TAR_OPTIONS", "QUOTING_STYLE", "POSIXLY_CORRECT", "GZIP", "LS_COLORS"):
    ENV.pop(key, None)


def mutate(seed, rng):
    value = bytearray(seed)
    for _ in range(rng.randint(1, 4)):
        i = rng.randrange(len(value))
        j = min(len(value), i + rng.randrange(1, 12))
        op = rng.randrange(6)
        if op == 0:
            value[i] ^= 1 << rng.randrange(8)
        elif op == 1:
            del value[i:j]
        elif op == 2:
            value[i:i] = rng.choice(TOKENS)
        elif op == 3:
            value[i:j] = value[i:j] * rng.choice([2, 4, 16])
        elif op == 4:
            value[rng.randrange(min(3, len(value)))] = rng.randrange(256)
        else:
            value[i:j] = rng.randbytes(2)
        value = value[:4096]
        if len(value) < 3:
            value.extend(bytes(3 - len(value)))
    return bytes(value)


def case(name, seed):
    a, b, c = seed[:3]
    data = seed[3:]

    def pick(*items):
        return items[a % len(items)]

    if name == "cat":
        args = pick(
            [],
            ["-n"],
            ["--number"],
            ["-n", "-", "extra"],
            ["-n", "extra", "-"],
            ["-n", "extra", "extra"],
            ["--", "-"],
            ["-n", "--", "-"],
        )
    elif name == "base64":
        args = pick(
            [],
            ["-w0"],
            ["-w", str(b)],
            ["-d"],
            ["-di"],
            ["-d"],
            ["-w1"],
            ["-w3"],
            ["-w76"],
        )
        if b % 8 == 3:
            args += ["--", "-"]
        if args and args[0] in ("-d", "-di") and c % 2:
            data = base64.encodebytes(data)
            if data and b % 3 == 0:
                at = b % len(data)
                data = data[:at] + bytes([c]) + data[at:]
    elif name in ("head", "tail"):
        count = [0, 1, 2, 3, 9, 16, b][b % 7]
        sign = ["", "-", "+"][c % 3] if name == "tail" else ["", "-"][c % 2]
        args = pick(["-n"], ["-c"], ["-z", "-n"], ["-z", "-c"]) + [sign + str(count)]
        if c % 7 == 0:
            args = [("-n=" if a % 2 else "-c=") + str(count)]
        elif c % 7 == 1:
            args += ["--", "-"]
        elif b & 8:
            args = [("-v" if a & 1 else "-q"), *args, "extra", "-"]
        elif b & 16:
            args = [("--lines=" if a % 2 == 0 else "--bytes=") + sign + str(count)]
        if c % 23 == 0 and data:
            data = (data * (65538 // len(data) + 1))[: 65535 + b % 4]
    elif name == "wc":
        args = pick(
            [],
            ["-l"],
            ["-c"],
            ["-w"],
            ["-m"],
            ["-L"],
            ["-lc"],
            ["-Lwc"],
            ["-m", "extra", "-"],
            ["-l", "extra", "-"],
            ["-cmL", "extra", "-"],
            ["--", "-"],
            ["-l", "--", "-"],
            ["-c", "--", "extra", "-"],
            ["-w", "--", "./-"],
        )
    elif name == "sort":
        args = pick(
            [],
            ["-u"],
            ["-r"],
            ["-n"],
            ["-rn"],
            ["-f"],
            ["-k2,2"],
            ["-s", "-k1,1"],
            ["-z"],
            ["-fu"],
            ["-nu"],
            ["-d"],
            ["-b"],
            ["-i"],
            ["-t,", "-k2,2n"],
            ["-V"],
            ["-n", "-u"],
        )
    elif name == "cut":
        span = ["1", "2", "1-2", "1-", "1,3", "-2", "2-5", "1,2"][b % 8]
        args = pick(
            ["-b"],
            ["-c"],
            ["-d,", "-f"],
            ["-f"],
            ["-s", "-d,", "-f"],
            ["-d", "\n", "-f"],
            ["-d", "", "-f"],
        ) + [span]
        if c & 1:
            args.append("--complement")
        if c & 2:
            args.append("-z")
        if c & 4:
            args.append("--output-delimiter=:")
    elif name == "nl":
        args = pick(
            [],
            ["-ba"],
            ["-bt"],
            ["-bn"],
            ["-ba", "-s:"],
            ["-ba", "-l2"],
            ["-ba", "-w2", "-nrz"],
            ["-ba", "-nrn", "-v-2"],
            ["-ba", "-nln", "-i2"],
            ["-ba", "-w1", "-v9"],
            ["-ba", "-d:"],
            ["-ba", "-p"],
            ["-ba", "-l3", "-w3"],
            ["-ba", "-l0"],
            ["-ba", "-v-9", "-nrz"],
            ["-ba", "-i-1", "-v0"],
            ["-ba", "-s", "::"],
            ["-ba", "-ha", "-fa"],
        )
        if b & 4:
            data += b"\n\\:\\:\\:\nhead\n\\:\\:\nbody\n\\:\ntail"
        if b & 8:
            args += ["extra", "-"]
        elif a & 4:
            args += ["--", "-"]
    elif name == "sed":
        args = pick(
            ["-n", "1,3p"],
            ["s/a/X/g"],
            ["-n", "2,$p"],
            ["-n", "1p;3q"],
            ["-E", "s/([a-z]+)/[\\1]/g"],
            ["/^$/d"],
            ["-n", "1~2p"],
            ["s/./x/g"],
            ["-n", "$p"],
            ["-n", "2,2p"],
            ["s/^/A/"],
            ["s/$/B/"],
            ["-n", "/a/p"],
        )
    elif name == "jq":
        args = [
            "-c",
            pick(
                ".",
                ".[]",
                "map(.id)",
                "map(.text|length)",
                ".[] | select(.ok) | .id",
                "map(.text)",
                "map(.id) | sort",
                "length",
            ),
        ]
        data = json.dumps(
            [
                {"text": x.decode("latin1"), "id": len(x) - b, "ok": bool(len(x) % 2)}
                for x in data[:512].split(b"\n")
            ]
        ).encode()
    elif name in ("ls", "find"):
        root = Path("tree")
        root.mkdir()
        for i, token in enumerate(data[:200].split(b"\n")[:12]):
            path = root / (".d" if (c + i) % 4 == 0 else "dir") if (c + i) % 3 else root
            path.mkdir(exist_ok=True)
            leaf = "".join(
                chr(32 + x % 95) if x >= 127 or x < 32 else chr(x) for x in token[:40]
            )
            leaf = leaf.replace("/", "_")
            filename = (
                ("." if (b + i) % 3 == 0 else "")
                + str(i)
                + leaf
                + [".txt", "", ".c"][i % 3]
            )
            (path / filename).write_bytes(token)
        (root / "dir").mkdir(exist_ok=True)
        if b & 1:
            (root / "symbolic").symlink_to("dir")
        if name == "ls":
            args = pick(
                [],
                ["-1"],
                ["-a"],
                ["-A"],
                ["-1a"],
                ["-1A"],
                ["-1r"],
                ["-1d"],
                ["-1", "tree/dir"],
                ["-1", "extra"],
                ["-1", "tree/dir", "extra"],
                ["-1ar"],
            ) + ["tree"]
        else:
            args = ["tree"] + pick(
                [],
                ["-type", "f"],
                ["-type", "d"],
                ["-name", "*.txt"],
                ["-maxdepth", str(b % 4)],
                ["-name", "[0-9]*"],
                ["-print0"],
                ["-type", "d,f", "-name", "*", "-print0"],
                ["-type", "l"],
                ["-print", "-type", "f", "-print0"],
                ["-name", ".*"],
                ["-maxdepth", "1", "-type", "d", "-print0"],
                ["-name", "*[!0-9]*"],
                ["-name", "?.c"],
            )
            if b % 7 == 4:
                args[:1] = ["tree/dir", "tree/dir/.."]
            if b % 4 == 2:
                args.insert(0, "tree/.")
            if c % 5 == 2:
                args[0] += "/"
        data = b""
    elif name == "tar":
        buf = io.BytesIO()
        with tarfile.open(
            fileobj=buf,
            mode="w",
            format=[tarfile.GNU_FORMAT, tarfile.PAX_FORMAT][b % 2],
        ) as tf:
            for i, chunk in enumerate(data.split(b"\n")[:5]):
                leaf = "".join(
                    chr(v) if 0 < v < 128 and v != 47 else "_" for v in chunk[:50]
                )
                info = tarfile.TarInfo("d/" + str(i) + leaf + "a" * (c % 150))
                if c % 5 == 0:
                    info.type = tarfile.DIRTYPE
                    chunk = b""
                info.size = len(chunk)
                tf.addfile(info, io.BytesIO(chunk))
        data = buf.getvalue()
        args = pick(
            ["-tf", "-"],
            ["-xOf", "-"],
            ["-tvf", "-"],
            ["-tzf", "-"],
            ["-xzOf", "-"],
            ["-tf", "-", "d"],
            ["-tf", "-", "--exclude=*a"],
        )
        if "z" in args[0]:
            data = gzip.compress(data, mtime=0)
    return args, data


def execute(argv, data, env):
    proc = subprocess.run(
        argv, input=data, capture_output=True, check=False, env=env, timeout=5
    )
    return proc.returncode, proc.stdout


def campaign(job):
    name, opts = job
    rng = random.Random(opts.seed + TOOLS.index(name))
    binary = (opts.tar if name == "tar" else opts.bundle) / "bin" / ("b" + name)
    ref = Path(shutil.which(name)).absolute()
    if ref.samefile(binary):
        raise RuntimeError("reference is candidate")
    out = opts.output / name
    out.mkdir(parents=True, exist_ok=False)
    qemu = opts.coverage / "bin/qemu-x86_64"
    plugin = opts.coverage / "lib/edges.so"
    corpus, seen, failures = [], set(), []
    initial = 0
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        Path("-").write_bytes(b"literal file\n")
        Path("extra").write_bytes(b"second\nline")
        trace = Path(tmp) / "edges"
        env = dict(ENV, BLOOD_UTILS_COVERAGE=str(trace))
        for i in range(len(SEEDS) + opts.iterations):
            if i < len(SEEDS):
                seed = bytes([i, i * 7, i * 13]) + SEEDS[i]
            else:
                seed = mutate(rng.choice(corpus), rng)
                if i % 11 == 0:
                    seed = (
                        rng.randbytes(3)
                        + seed[3:]
                        + rng.choice(TOKENS) * rng.choice([1, 5, 16])
                    )
            seed = seed[:4096]
            args, data = case(name, seed)
            trace.unlink(missing_ok=True)
            try:
                emu = execute(
                    [qemu, "-cpu", "max", "-plugin", plugin, binary, *args], data, env
                )
                edges = set(array.array("I", trace.read_bytes()))
                if not edges:
                    raise RuntimeError(f"no coverage for {name}")
                if edges - seen:
                    seen.update(edges)
                    corpus.append(seed)
                if i == len(SEEDS) - 1:
                    initial = len(seen)
                actual = execute([binary, *args], data, ENV)
                expected = execute([ref, *args], data, ENV)
            except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
                (out / "interrupted.json").write_text(
                    json.dumps(
                        {
                            "index": i,
                            "seed": seed.hex(),
                            "args": args,
                            "error": str(exc),
                        }
                    )
                )
                raise
            if actual != expected or emu != actual:
                failures.append(
                    {
                        "index": i,
                        "seed": seed.hex(),
                        "args": args,
                        "emulator_diff": emu != actual,
                        "actual": [actual[0], repr(actual[1][:120])],
                        "expected": [expected[0], repr(expected[1][:120])],
                    }
                )
            if name in ("ls", "find"):
                shutil.rmtree("tree")
        os.chdir(opts.output)
    report = {
        "tool": name,
        "trials": i + 1,
        "seed": opts.seed,
        "binary": str(binary.resolve()),
        "reference": str(ref),
        "initial": initial,
        "slots": len(seen),
        "retained": len(corpus),
        "mismatches": len(failures),
    }
    for key, obj in (
        ("summary", report),
        ("cases", failures),
        ("corpus", [x.hex() for x in corpus]),
    ):
        (out / (key + ".json")).write_text(json.dumps(obj, indent=2) + "\n")
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("coverage", "bundle", "tar", "output"):
        p.add_argument("--" + key, type=lambda arg: Path(arg).absolute(), required=True)
    p.add_argument("--iterations", type=int, default=256)
    p.add_argument("--seed", type=int, default=20261223)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--tools", nargs="+", choices=TOOLS, default=TOOLS)
    options = p.parse_args()
    with concurrent.futures.ProcessPoolExecutor(options.jobs) as pool:
        results = list(pool.map(campaign, [(name, options) for name in options.tools]))
    print(json.dumps(results, indent=2))
    raise SystemExit(int(any(x["mismatches"] for x in results)))
