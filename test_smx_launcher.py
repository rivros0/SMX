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

    @unittest.skipUnless(os.name == "posix", "Richiede link simbolici POSIX")
    def test_release_archive_contains_no_symlinks_for_old_launcher(self):
        """Le build Linux devono restare installabili anche dal launcher 0.9.3."""
        import build_release

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old_dist = build_release.DIST
            old_packages = build_release.PACKAGES
            try:
                build_release.DIST = root / "dist"
                build_release.PACKAGES = root / "release-assets"
                source = build_release.DIST / "SMX" / "_internal"
                source.mkdir(parents=True)
                (source / "lib.so.1").write_bytes(b"library")
                (source / "lib.so").symlink_to("lib.so.1")
                build_release.PACKAGES.mkdir()
                (build_release.DIST / "SMX-Launcher").write_bytes(b"launcher")

                build_release.archive_linux()
                archive_path = build_release.PACKAGES / "SMX-linux-x64.tar.gz"
                with tarfile.open(archive_path, "r:gz") as archive:
                    names = archive.getnames()
                    self.assertIn("SMX/_internal/lib.so", names)
                    for member in archive.getmembers():
                        self.assertFalse(member.issym())
                        self.assertFalse(member.islnk())
            finally:
                build_release.DIST = old_dist
                build_release.PACKAGES = old_packages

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



class LauncherRefreshTests(unittest.TestCase):
    def run_launcher(self, responses, check):
        from unittest.mock import patch
        import smx_launcher

        widgets = []
        callbacks = []

        class Widget:
            def __init__(self, *args, **kwargs):
                self.options = kwargs
                widgets.append(self)

            def pack(self, **kwargs):
                pass

            def configure(self, **kwargs):
                self.options.update(kwargs)

            def title(self, *args):
                pass

            geometry = title
            resizable = title

            def after(self, delay, callback):
                callbacks.append(callback)

            def mainloop(self):
                callbacks.pop(0)()
                check(widgets, callbacks)

        class ImmediateThread:
            def __init__(self, target, **kwargs):
                self.target = target

            def start(self):
                self.target()

        with tempfile.TemporaryDirectory() as folder:
            with patch.object(smx_launcher, 'user_application_directory', return_value=Path(folder)), \
                 patch.object(smx_launcher, 'current_version', return_value='v0.9.4'), \
                 patch.object(smx_launcher, 'previous_version', return_value=''), \
                 patch.object(smx_launcher, 'local_executable', return_value=Path(folder) / 'SMX'), \
                 patch.object(smx_launcher, 'latest_release', side_effect=responses) as fetch, \
                 patch.object(smx_launcher.threading, 'Thread', ImmediateThread), \
                 patch.object(smx_launcher.tk, 'Tk', Widget), \
                 patch.object(smx_launcher.tk, 'Label', Widget), \
                 patch.object(smx_launcher.tk, 'Frame', Widget), \
                 patch.object(smx_launcher.tk, 'Button', Widget):
                smx_launcher.main()
                self.assertEqual(fetch.call_count, 2)

    def test_manual_check_detects_release_published_after_startup(self):
        def check(widgets, callbacks):
            update = next(w for w in widgets if w.options.get('text') == 'Aggiorna / Installa')
            refresh = next(w for w in widgets if w.options.get('text') == 'Controlla aggiornamenti')
            self.assertEqual(update.options['state'], 'disabled')
            refresh.options['command']()
            self.assertEqual(refresh.options['state'], 'disabled')
            callbacks.pop(0)()
            self.assertEqual(update.options['state'], 'normal')
            self.assertEqual(refresh.options['state'], 'normal')
            self.assertTrue(any(w.options.get('text') == 'Disponibile la versione v0.9.5' for w in widgets))
        self.run_launcher([{'version': 'v0.9.4', 'assets': {}}, {'version': 'v0.9.5', 'assets': {}}], check)

    def test_failed_check_shows_reason_and_can_be_retried(self):
        def check(widgets, callbacks):
            self.assertTrue(any('HTTP Error 403' in w.options.get('text', '') for w in widgets))
            refresh = next(w for w in widgets if w.options.get('text') == 'Controlla aggiornamenti')
            self.assertEqual(refresh.options['state'], 'normal')
            refresh.options['command']()
            callbacks.pop(0)()
            self.assertTrue(any(w.options.get('text') == 'Disponibile la versione v0.9.5' for w in widgets))
        self.run_launcher([RuntimeError('HTTP Error 403'), {'version': 'v0.9.5', 'assets': {}}], check)


if __name__ == "__main__":
    unittest.main()
