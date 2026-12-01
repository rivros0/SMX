"""Test isolati del launcher; nessuna connessione o download richiesti."""

import io
import json
import os
import tarfile
from pathlib import Path
import tempfile
import unittest

from smx_launcher import (
    expected_sha256,
    restore_previous,
    safe_member_path,
    safe_symlink_target,
    unpack_archive,
    version_sort_key,
)


class LauncherTests(unittest.TestCase):
    def test_numeric_version_order(self):
        self.assertGreater(version_sort_key("v0.10.0"), version_sort_key("v0.9.9"))
        self.assertEqual(version_sort_key("v1.2.3"), (1, 2, 3))

    def test_manifest_checksum_lookup(self):
        digest = "a" * 64
        data = "{}  SMX-linux-x64.tar.gz\n".format(digest)
        self.assertEqual(
            expected_sha256(data, "SMX-linux-x64.tar.gz"),
            digest,
        )

    def test_rejects_parent_directory_traversal(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(RuntimeError):
                safe_member_path(root, "../../outside.txt")

    def test_rejects_absolute_path(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(RuntimeError):
                safe_member_path(root, "/tmp/outside.txt")

    def test_rejects_windows_drive(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(RuntimeError):
                safe_member_path(root, "C:/windows/system.ini")

    def test_normal_archive_path(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            candidate = safe_member_path(root, "SMX/lib/library.dll")
            self.assertEqual(candidate, root / "SMX" / "lib" / "library.dll")

    def test_relative_internal_symlink_is_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            link = root / "SMX" / "_internal" / "lib.so"
            target = safe_symlink_target(root, link, "lib.so.1")
            self.assertEqual(target, root / "SMX" / "_internal" / "lib.so.1")

    def test_symlink_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            link = root / "SMX" / "_internal" / "lib.so"
            with self.assertRaises(RuntimeError):
                safe_symlink_target(root, link, "../../../outside.txt")

    def test_archive_with_internal_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tar_path = root / "app.tar.gz"
            with tarfile.open(tar_path, "w:gz") as archive:
                content = b"library"
                info = tarfile.TarInfo("SMX/_internal/lib.so.1")
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
                link = tarfile.TarInfo("SMX/_internal/lib.so")
                link.type = tarfile.SYMTYPE
                link.linkname = "lib.so.1"
                archive.addfile(link)

            destination = root / "install"
            unpack_archive(tar_path, destination)
            self.assertTrue((destination / "SMX" / "_internal" / "lib.so").is_symlink())
            self.assertEqual(
                (destination / "SMX" / "_internal" / "lib.so").read_bytes(),
                b"library",
            )

    def test_archive_with_escaping_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tar_path = root / "bad.tar.gz"
            with tarfile.open(tar_path, "w:gz") as archive:
                link = tarfile.TarInfo("SMX/_internal/lib.so")
                link.type = tarfile.SYMTYPE
                link.linkname = "../../../outside.txt"
                archive.addfile(link)

            with self.assertRaises(RuntimeError):
                unpack_archive(tar_path, root / "install")

    def test_archive_with_hardlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tar_path = root / "hardlink.tar.gz"
            with tarfile.open(tar_path, "w:gz") as archive:
                link = tarfile.TarInfo("SMX/_internal/lib.so")
                link.type = tarfile.LNKTYPE
                link.linkname = "SMX/_internal/lib.so.1"
                archive.addfile(link)

            with self.assertRaises(RuntimeError):
                unpack_archive(tar_path, root / "install")

    def test_manual_restore_preserves_current_as_previous(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            if __import__("sys").platform == "win32":
                binary = root / "versions" / "v1.0.0" / "SMX" / "SMX.exe"
            else:
                binary = root / "versions" / "v1.0.0" / "SMX" / "SMX"
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.write_bytes(b"dummy")
            marker = root / "current.json"
            marker.write_text(
                json.dumps({"version": "v1.1.0", "previous": "v1.0.0"}),
                encoding="utf-8",
            )
            restored = restore_previous(root)
            self.assertEqual(restored, "v1.0.0")
            manifest = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(manifest["previous"], "v1.1.0")


if __name__ == "__main__":
    unittest.main()
