#!/usr/bin/env python3
"""Interoperability and extraction-boundary tests for the release executable."""

import argparse
import gzip
import hashlib
import random
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import zlib

CANDIDATE: Path
GNU: Path
ENV = {**os.environ, "LC_ALL": "C"}
ENV.pop("TAR_OPTIONS", None)


def run(executable, *args, cwd, data=None):
    return subprocess.run(
        [executable, *args], cwd=cwd, input=data, env=ENV,
        capture_output=True, timeout=20,
    )


def archive(*members):
    """Generate deterministic, disposable ustar inputs, including rejected types."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as output:
        for name, kind, value in members:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            if kind == tarfile.REGTYPE:
                entry.size = len(value)
                output.addfile(entry, io.BytesIO(value))
            else:
                entry.linkname = value
                output.addfile(entry)
    return stream.getvalue()


class Cli(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="blood-tar-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "src"
        self.output = self.root / "out"
        self.sentinel = self.root / "outside"
        for path in [self.source, self.output, self.sentinel]:
            path.mkdir()
        (self.sentinel / "keep").write_bytes(b"sentinel")

    def ok(self, executable, *args, cwd=None, data=None):
        result = run(executable, *args, cwd=cwd or self.root, data=data)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def reject(self, *args, data=None):
        result = run(CANDIDATE, *args, cwd=self.root, data=data)
        self.assertGreater(result.returncode, 0, result)
        self.assertEqual(list(self.sentinel.iterdir()), [self.sentinel / "keep"])
        self.assertEqual((self.sentinel / "keep").read_bytes(), b"sentinel")

    def make_tree(self):
        long_name = "p" * 80 + "/" + "q" * 85
        files = {
            "tree/ordinary file": b"hello\n",
            "tree/empty": b"",
            "tree/" + long_name: bytes(range(256)) * 17 + b"\x00",
        }
        for name, content in files.items():
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        (self.source / "tree/empty-dir").mkdir()
        return files

    def assert_tree(self, root, files):
        actual = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(actual, files)
        self.assertTrue((root / "tree/empty-dir").is_dir())

    def test_gnu_create_blood_list_and_extract_from_stdin(self):
        files = self.make_tree()
        data = self.ok(GNU, "--format=ustar", "-cf", "-", "-C", self.source, "tree")
        expected = self.ok(GNU, "-tf", "-", data=data)
        self.assertEqual(self.ok(CANDIDATE, "tf", "-", data=data), expected)
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, data=data)
        self.assert_tree(self.output, files)

    def test_blood_create_to_stdout_gnu_list_and_extract(self):
        files = self.make_tree()
        data = self.ok(CANDIDATE, "-cf", "-", "-C", self.source, "tree")
        listing = self.ok(GNU, "-tf", "-", data=data).decode().splitlines()
        self.assertTrue(set(files).issubset(listing))
        self.ok(GNU, "-xf", "-", "-C", self.output, data=data)
        self.assert_tree(self.output, files)

    def test_default_gnu_and_pax_long_names(self):
        (self.source / "short").write_bytes(b"gnu")
        gnu = self.ok(GNU, "-cf", "-", "short", cwd=self.source)
        self.assertEqual(self.ok(CANDIDATE, "-tf", "-", data=gnu), b"short\n")
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, data=gnu)
        self.assertEqual((self.output / "short").read_bytes(), b"gnu")

        name = "p" * 120
        (self.source / name).write_bytes(b"pax")
        pax = self.ok(GNU, "--format=pax", "-cf", "-", name, cwd=self.source)
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, data=pax)
        self.assertEqual((self.output / name).read_bytes(), b"pax")

    def test_gzip_interoperability_in_both_directions(self):
        files = self.make_tree()
        try:
            gnu = self.ok(GNU, "--format=ustar", "-czf", "-", "-C", self.source, "tree")
        except AssertionError as error:
            if "gzip: Cannot exec" in str(error):
                self.skipTest("GNU tar gzip helper unavailable")
            raise
        expected = self.ok(GNU, "-tzf", "-", data=gnu)
        self.assertEqual(self.ok(CANDIDATE, "-tzf", "-", data=gnu), expected)
        self.ok(CANDIDATE, "-xzf", "-", "-C", self.output, data=gnu)
        self.assert_tree(self.output, files)
        output = self.root / "gnu-out"
        output.mkdir()
        blood = self.ok(CANDIDATE, "czf", "-", "-C", self.source, "tree")
        self.ok(GNU, "-xzf", "-", "-C", output, data=blood)
        self.assert_tree(output, files)

    def test_invalid_gzip_trailer_is_rejected_before_extraction(self):
        data = gzip.compress(archive(("item", tarfile.REGTYPE, b"content")))
        wrong_checksum = data[:-8] + bytes([data[-8] ^ 1]) + data[-7:]
        for invalid in (data[:-1], wrong_checksum, data + b"junk"):
            self.reject("-xzf", "-", "-C", self.output, data=invalid)
            self.assertEqual(list(self.output.iterdir()), [])

    def test_large_single_member_and_corrupt_tail(self):
        compressor = zlib.compressobj(wbits=31)
        zeros = bytes(1024 * 1024)
        header = tarfile.TarInfo("zeros")
        header.size = 80 * len(zeros)
        data = compressor.compress(header.tobuf())
        data += b"".join(compressor.compress(zeros) for _ in range(80))
        data += compressor.compress(bytes(1024)) + compressor.flush()
        self.assertEqual(self.ok(CANDIDATE, "-tzf", "-", data=data), b"zeros\n")
        self.reject("-xzf", "-", "-C", self.output, data=data[:-2])
        self.assertEqual(list(self.output.iterdir()), [])
        self.ok(CANDIDATE, "-xzf", "-", "-C", self.output, data=data)
        self.assertEqual((self.output / "zeros").stat().st_size, header.size)

    def test_above_both_old_limits(self):
        random_bytes = random.Random(1337)
        expected = hashlib.sha256()
        with (self.source / "data").open("wb") as stream:
            for _ in range(76):
                block = random_bytes.randbytes(1024 * 1024)
                stream.write(block)
                expected.update(block)
        path = self.root / "large.tgz"
        self.ok(CANDIDATE, "-caf", path, "-C", self.source, "data")
        self.assertGreater(path.stat().st_size, 72 * 1024 * 1024)
        self.assertEqual(self.ok(CANDIDATE, "-tf", path), b"data\n")
        for reader in [GNU, CANDIDATE]:
            self.ok(reader, "-xf", path, "-C", self.output)
            with (self.output / "data").open("rb") as f:
                self.assertEqual(hashlib.file_digest(f, "sha256").digest(), expected.digest())
            (self.output / "data").unlink()

    def test_selection_stdout_and_strip(self):
        data = archive(("top/sub/one", tarfile.REGTYPE, b"A" * 65539),
                       ("top/two", tarfile.REGTYPE, b"B"),
                       ("top/sub/three", tarfile.REGTYPE, b"C"))
        for args in [("-xOf", "-", "top/sub"), ("-tf", "-", "top/sub"),
                     ("-tf", "-", "--exclude=sub"), ("-tvf", "-", "--numeric-owner"),
                     ("-xOf", "-", "--wildcards", "top/*/one")]:
            with self.subTest(args=args):
                self.assertEqual(self.ok(CANDIDATE, *args, data=data), self.ok(GNU, *args, data=data))
        self.reject("-tf", "-", "missing", data=data)
        self.ok(CANDIDATE, "-xf", "-", "--strip-components=2", "-C", self.output, data=data)
        self.assertEqual(sorted(p.name for p in self.output.iterdir()), ["one", "three"])
        self.assertEqual((self.output / "one").read_bytes(), b"A" * 65539)

    def test_new_formats_and_exclusions(self):
        leaf = "a" * 160
        (self.source / leaf).write_bytes(b"1")
        (self.source / "drop.tmp").write_bytes(b"2")
        for fmt in ("pax", "gnu", "posix"):
            data = self.ok(CANDIDATE, "-c", "--format=" + fmt, "--exclude=*.tmp",
                           "-C", self.source, leaf, "drop.tmp")
            self.assertEqual(self.ok(GNU, "-tf", "-", data=data), leaf.encode() + b"\n")
            self.assertEqual(self.ok(CANDIDATE, "-xO", data=data), b"1")

    def test_skip_and_atomic_overwrite(self):
        existing = self.output / "item"
        existing.symlink_to(self.sentinel / "keep")
        data = archive(("item", tarfile.REGTYPE, b"new"))
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, "--skip-old-files", data=data)
        self.assertTrue(existing.is_symlink())
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, "--overwrite", data=data)
        self.assertFalse(existing.is_symlink())
        self.assertEqual(existing.read_bytes(), b"new")
        self.assertEqual((self.sentinel / "keep").read_bytes(), b"sentinel")

    def test_preserve_regular_metadata(self):
        path = self.source / "tool"
        path.write_bytes(b"data")
        path.chmod(0o751)
        os.utime(path, (1700000000, 1700000000))
        data = self.ok(CANDIDATE, "-cf", "-", "-C", self.source, "tool")
        self.ok(CANDIDATE, "-xpf", "-", "-C", self.output, data=data)
        st = (self.output / "tool").stat()
        self.assertEqual(st.st_mode & 0o777, 0o751)
        self.assertEqual(st.st_mtime, 1700000000)

    def test_named_archive_and_dot_operand(self):
        (self.source / "a").write_bytes(b"abc")
        path = self.root / "data.tar"
        self.ok(CANDIDATE, "cf", path, ".", cwd=self.source)
        self.ok(CANDIDATE, "-xf", path, "-C", self.output)
        self.assertEqual((self.output / "a").read_bytes(), b"abc")

    def test_unsupported_flag_fails_before_archive_creation(self):
        path = self.root / "untouched.tar"
        self.reject("-cf", path, "--unsupported", "src")
        self.assertFalse(path.exists())

    def test_create_refuses_preexisting_archive_and_source_links(self):
        path = self.root / "existing.tar"
        path.write_bytes(b"keep")
        self.reject("-cf", path, "src")
        self.assertEqual(path.read_bytes(), b"keep")
        (self.source / "link").symlink_to(self.sentinel / "keep")
        self.reject("-cf", "-", "-C", self.source, "link")

    def test_invalid_archive_never_exits_successfully(self):
        valid = archive(("item", tarfile.REGTYPE, b"x" * 700))
        damaged = bytearray(valid)
        damaged[0] ^= 1
        for name, data in {
            "empty stream": b"",
            "header checksum": bytes(damaged),
            "partial header": valid[:511],
            "partial payload": valid[:1024],
            "partial padding": valid[:1535],
            "missing trailer": valid[:1536],
            "one trailer block": valid[:2048],
            "nonzero after end marker": valid[:2560] + b"X" + b"\0" * 511,
        }.items():
            with self.subTest(name=name):
                self.reject("-tf", "-", data=data)

    def test_truncated_payload_leaves_no_partial_file(self):
        data = archive(("item", tarfile.REGTYPE, b"x" * 700))[:1024]
        self.reject("-xf", "-", "-C", self.output, data=data)
        self.assertFalse((self.output / "item").exists())

    def test_rejects_outside_paths(self):
        for name in ["../outside/new", str(self.sentinel / "new"), "a/../../outside/new"]:
            with self.subTest(name=name):
                self.reject("-xf", "-", "-C", self.output, data=archive((name, tarfile.REGTYPE, b"write")))

    def test_rejects_archive_links_and_special_types(self):
        for kind, value in [
            (tarfile.SYMTYPE, "../outside"), (tarfile.LNKTYPE, "../outside/keep"),
            (tarfile.FIFOTYPE, ""), (tarfile.CHRTYPE, ""), (tarfile.BLKTYPE, ""),
        ]:
            with self.subTest(kind=kind):
                data = archive(("link", kind, value), ("link/new", tarfile.REGTYPE, b"write"))
                self.reject("-xf", "-", "-C", self.output, data=data)
                self.assertFalse(os.path.lexists(self.output / "link"))

    def test_directory_entry_does_not_follow_existing_symlink(self):
        (self.output / "directory").symlink_to(self.sentinel, target_is_directory=True)
        data = archive(("directory", tarfile.DIRTYPE, ""))
        self.reject("-xf", "-", "-C", self.output, data=data)

    def test_rejects_names_reserved_for_extraction_staging(self):
        data = archive(("item", tarfile.REGTYPE, b"ok"), ("./.BTAR-STAGE-reserved/file", tarfile.REGTYPE, b"write"))
        self.reject("-xf", "-", "-C", self.output, data=data)
        self.assertEqual(list(self.output.iterdir()), [self.output / "item"])

    def test_named_archive_symlinks_are_rejected(self):
        named = self.root / "data.tar"
        named.write_bytes(archive(("item", tarfile.REGTYPE, b"ok")))
        (self.output / "archive").symlink_to(named)
        (self.root / "alias").symlink_to(self.output, target_is_directory=True)
        self.reject("-tf", self.output / "archive")
        self.reject("-cf", self.root / "alias" / "new.tar", "src")
        self.assertFalse((self.output / "new.tar").exists())

    def test_rejects_existing_symlinks_and_extraction_root_symlink(self):
        (self.output / "link").symlink_to(self.sentinel, target_is_directory=True)
        (self.output / "leaf").symlink_to(self.sentinel / "keep")
        for name in ["link/new", "leaf"]:
            self.reject("-xf", "-", "-C", self.output, data=archive((name, tarfile.REGTYPE, b"write")))
        self.reject("-xf", "-", "-C", self.output / "link", data=archive(("new", tarfile.REGTYPE, b"write")))
        (self.sentinel / "sub").mkdir()
        data = archive(("nested", tarfile.REGTYPE, b"write"))
        result = run(CANDIDATE, "-xf", "-", "-C", self.output / "link" / "sub", cwd=self.root, data=data)
        self.assertGreater(result.returncode, 0, result)
        self.assertEqual(list((self.sentinel / "sub").iterdir()), [])

    def test_existing_and_duplicate_regular_files_are_preserved(self):
        item = self.output / "item"
        item.write_bytes(b"keep")
        new = ("item", tarfile.REGTYPE, b"write")
        self.reject("-xf", "-", "-C", self.output, data=archive(new))
        self.assertEqual(item.read_bytes(), b"keep")
        item.unlink()
        self.reject("-xf", "-", "-C", self.output, data=archive(new, ("./item", tarfile.REGTYPE, b"overwrite")))
        self.assertEqual(item.read_bytes(), b"write")

    def test_existing_hardlink_does_not_modify_its_referent(self):
        os.link(self.sentinel / "keep", self.output / "existing")
        data = archive(("existing", tarfile.REGTYPE, b"write"))
        self.reject("-xf", "-", "-C", self.output, data=data)
        self.assertEqual((self.output / "existing").read_bytes(), b"sentinel")

    def test_large_payload_boundaries_and_following_header(self):
        for size in (3583, 3584, 3585, 8192, 65537, 1048579):
            payload = (bytes(range(256)) * (size // 256 + 1))[:size]
            data = archive(("first", tarfile.REGTYPE, payload),
                           ("last", tarfile.REGTYPE, b"end"))
            for compressed in (False, True):
                path = self.root / "archive"
                path.write_bytes(gzip.compress(data) if compressed else data)
                args = ["-z"] if compressed else []
                self.assertEqual(self.ok(CANDIDATE, *args, "-tf", path), b"first\nlast\n")
                self.ok(CANDIDATE, *args, "-xf", path, "-C", self.output)
                for name, expected in (("first", payload), ("last", b"end")):
                    member = self.output / name
                    self.assertEqual(member.read_bytes(), expected)
                    member.unlink()

    def test_truncated_large_named_member(self):
        data = archive(("partial", tarfile.REGTYPE, b"x" * 131072))[:90000]
        for compressed in (False, True):
            path = self.root / "archive"
            path.write_bytes(gzip.compress(data) if compressed else data)
            args = ["-z"] if compressed else []
            self.reject(*args, "-tf", path)
            self.reject(*args, "-xf", path, "-C", self.output)
            self.assertEqual(list(self.output.iterdir()), [])

    def test_append_descriptor_forces_buffered_creation(self):
        payload = bytes(range(256)) * 1025
        (self.source / "large").write_bytes(payload)
        path = self.root / "stream"
        with path.open("ab") as stream:
            subprocess.run([CANDIDATE, "-cf", "-", "large"], stdout=stream,
                           cwd=self.source, env=ENV, check=True, timeout=20)
        self.assertEqual(self.ok(GNU, "-xOf", path, "large"), payload)

    def test_creation_rejects_output_inside_input_tree(self):
        self.reject("-cf", self.source / "inside.tar", "src")

    def test_entry_metadata_survives_recursive_walk(self):
        files = self.make_tree()
        for index, name in enumerate(files):
            path = self.source / name
            path.chmod(0o600 + index)
            os.utime(path, (1700000000, 1700000000 + index))
        data = self.ok(CANDIDATE, "-cf", "-", "tree", cwd=self.source)
        with tarfile.open(fileobj=io.BytesIO(data)) as stream:
            for index, name in enumerate(files):
                self.assertEqual(stream.getmember(name).mode, 0o600 + index)
                self.assertEqual(stream.getmember(name).mtime, 1700000000 + index)

    def test_relative_links_and_exclusive_hard_links(self):
        (self.source / "original").write_bytes(b"bytes")
        (self.source / "sym").symlink_to("original")
        os.link(self.source / "original", self.source / "hard")
        for writer, reader in ((CANDIDATE, GNU), (GNU, CANDIDATE)):
            directory = self.output / writer.name
            directory.mkdir()
            data = self.ok(writer, "-cf", "-", "original", "sym", "hard", cwd=self.source)
            self.assertEqual(self.ok(CANDIDATE, "-tvf", "-", data=data), self.ok(GNU, "-tvf", "-", data=data))
            self.ok(reader, "-xf", "-", "-C", directory, data=data)
            self.assertEqual(os.readlink(directory / "sym"), "original")
            self.assertEqual((directory / "sym").read_bytes(), b"bytes")
            self.assertTrue((directory / "original").samefile(directory / "hard"))

    def test_hard_link_cannot_target_an_unselected_host_file(self):
        (self.output / "victim").write_bytes(b"before")
        data = archive(("victim", tarfile.REGTYPE, b"new"), ("alias", tarfile.LNKTYPE, "victim"))
        self.reject("-xf", "-", "-C", self.output, "alias", data=data)
        self.assertFalse((self.output / "alias").exists())
        self.assertEqual((self.output / "victim").read_bytes(), b"before")

    def test_standalone_codec_paths(self):
        content = bytes(range(256)) * 17000
        (self.source / "data").write_bytes(content)
        for flag in ["--gzip", "--zstd", "--xz"]:
            def standalone(args, data=None):
                return subprocess.run([CANDIDATE, flag, *args], cwd=self.source,
                                      env={**ENV, "PATH": "/nonexistent"}, input=data,
                                      capture_output=True, check=True, timeout=30).stdout
            data = standalone(["-cf", "-", "data"])
            self.assertEqual(standalone(["-xOf", "-"], data), content)
            self.reject(flag, "-tf", "-", data=data[:-4])

    def test_zstd_interoperability(self):
        (self.source / "file").write_bytes(b"example" * 2048)
        for writer, reader in ((CANDIDATE, GNU), (GNU, CANDIDATE)):
            data = self.ok(writer, "--zstd", "-cf", "-", "file", cwd=self.source)
            self.assertEqual(self.ok(reader, "--zstd", "-xOf", "-", data=data), b"example" * 2048)

    def test_compare_modes(self):
        (self.source / "member").write_bytes(b"before")
        path = self.root / "test.tar.gz"
        self.ok(CANDIDATE, "-czf", path, "member", cwd=self.source)
        self.ok(CANDIDATE, "-df", path, cwd=self.source)
        st = (self.source / "member").stat()
        (self.source / "member").write_bytes(b"edited")
        os.utime(self.source / "member", ns=(st.st_atime_ns, st.st_mtime_ns))
        changed = run(CANDIDATE, "--compare", "-f", path, cwd=self.source)
        self.assertEqual(changed.returncode, 1)
        self.assertIn(b"Contents differ", changed.stdout)
        (self.source / "member").unlink()
        self.assertEqual(run(CANDIDATE, "-df", path, cwd=self.source).returncode, 1)

    def test_xz_interoperability(self):
        content = b"example" * 2048
        (self.source / "file").write_bytes(content)
        for writer, reader in ((CANDIDATE, GNU), (GNU, CANDIDATE)):
            data = self.ok(writer, "-cJf", "-", "file", cwd=self.source)
            self.assertEqual(self.ok(reader, "-xJOf", "-", data=data), content)
            path = self.root / "no-extension"
            path.write_bytes(data)
            self.assertEqual(self.ok(CANDIDATE, "-tf", path), b"file\n")

    def test_lists_and_null_names(self):
        for name in ("one", "two", "-n", "embedded\nnewline"):
            (self.source / name).write_bytes(name.encode())
        data = self.ok(CANDIDATE, "-cf", "-", "--null", "-T", "-", cwd=self.source,
                       data=b"-n\0embedded\nnewline\0one")
        self.assertEqual(self.ok(GNU, "-tf", "-", data=data), b"-n\nembedded\\nnewline\none\n")
        (self.source / "paths").write_bytes(b"one\ntwo")
        (self.source / "exclude").write_bytes(b"two\n")
        data = self.ok(CANDIDATE, "-cf", "-", "-Tpaths", "-X", "exclude", cwd=self.source)
        self.assertEqual(self.ok(GNU, "-tf", "-", data=data), b"one\n")

    def test_edit_operations(self):
        long_name = "p" * 140
        path = self.root / "edit.tar"
        other = self.root / "other.tar"
        (self.source / long_name).write_bytes(b"X" * 90001)
        (self.source / "two").write_bytes(b"Y")
        (self.source / "three").write_bytes(b"Z")
        self.ok(GNU, "--format=pax", "-cf", path, long_name, cwd=self.source)
        self.ok(CANDIDATE, "-rf", path, "two", cwd=self.source)
        self.ok(CANDIDATE, "-uf", path, "two", cwd=self.source)
        self.assertEqual(self.ok(GNU, "-tf", path), (long_name + "\ntwo\n").encode())
        (self.source / "two").write_bytes(b"new")
        os.utime(self.source / "two", (2000000000, 2000000000))
        self.ok(CANDIDATE, "--update", "-f", path, "two", cwd=self.source)
        for reader in (GNU, CANDIDATE):
            self.assertEqual(self.ok(reader, "-xOf", path, "two"), b"Ynew")
        self.ok(GNU, "-cf", other, "three", cwd=self.source)
        self.ok(CANDIDATE, "-Af", path, other)
        self.ok(CANDIDATE, "--delete", "-f", path, "two")
        self.assertEqual(self.ok(GNU, "-tf", path), (long_name + "\nthree\n").encode())
        self.assertEqual(self.ok(GNU, "-xOf", path, long_name), b"X" * 90001)

    def test_failed_edits_preserve_existing_archive(self):
        path = self.root / "edit.tar"
        data = archive(("file", tarfile.REGTYPE, b"keep"))
        for content, args in [(data, ["--delete", "-f", path, "missing"]),
                              (data, ["-rf", path, "missing"]),
                              (data[:-9500], ["-rf", path, "src"]),
                              (gzip.compress(data), ["-rf", path, "src"])]:
            path.write_bytes(content)
            self.reject(*args)
            self.assertEqual(path.read_bytes(), content)
            self.assertFalse(list(self.root.glob(".btar-stage-*")))

    def test_empty_archive_and_trailing_zero_blocks(self):
        data = bytes(512 * 5)
        self.assertEqual(self.ok(CANDIDATE, "-tf", "-", data=data), b"")
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, data=data)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_existing_directory_and_implicit_parents_can_be_used(self):
        (self.output / "dir").mkdir()
        data = archive(("dir", tarfile.DIRTYPE, ""), ("dir/sub/item", tarfile.REGTYPE, b"ok"))
        self.ok(CANDIDATE, "-xf", "-", "-C", self.output, data=data)
        self.assertEqual((self.output / "dir/sub/item").read_bytes(), b"ok")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--gnu", type=Path, default=Path("/usr/bin/tar"))
    args = parser.parse_args()
    CANDIDATE, GNU = args.candidate.resolve(strict=True), args.gnu.resolve(strict=True)
    unittest.main(argv=[__file__], verbosity=2)
