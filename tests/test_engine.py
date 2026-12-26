from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gfs import backend as b
from gfs.backend import Conflict, GFSError, LabBackend, Pending
from gfs.desktop_entry import FormatError, parse, set_icon

PROJECT = Path(__file__).absolute().parent.parent


class EditorTests(unittest.TestCase):
    def test_create(self):
        self.assertEqual(set_icon(None, "folder-red"), b"[Desktop Entry]\nIcon=folder-red\n")

    def test_comment_crlf_bom_other_group(self):
        data = b"\xef\xbb\xbf# comentario\r\n[Desktop Entry]\r\nComment=Prueba GEOFRONT\r\nIcon =folder-blue\r\n[Dolphin]\r\nViewMode=1\r\n"
        self.assertEqual(set_icon(data, "folder-red"), data.replace(b"folder-blue", b"folder-red"))

    def test_insert_before_next_group(self):
        data = b"[Desktop Entry]\nComment=Hola\n[Dolphin]\nViewMode=2"
        self.assertEqual(set_icon(data, "folder-green"), data.replace(b"[Dolphin]", b"Icon=folder-green\n[Dolphin]"))

    def test_append_missing_section(self):
        data = b"[Dolphin]\nViewMode=2"
        self.assertEqual(set_icon(data, "folder-red"), data + b"\n[Desktop Entry]\nIcon=folder-red\n")

    def test_no_final_newline(self):
        self.assertEqual(set_icon(b"[Desktop Entry]\nIcon=folder", "folder-red"), b"[Desktop Entry]\nIcon=folder-red")

    def test_empty_value(self):
        self.assertEqual(parse(b"[Desktop Entry]\nIcon=\n").icon, "")

    def test_other_group_icon_ignored(self):
        self.assertEqual(parse(b"[Dolphin]\nIcon=untouched\n").icon, None)

    def test_reject_ambiguous(self):
        inputs = [
            b"[Desktop Entry]\nIcon=1\nIcon=2",
            b"[Desktop Entry]\n[Desktop Entry]\n",
            b"[Desktop Entry]\nEmptyIcon=folder\n",
            b"[Desktop Entry]\nIcon[$i]=x\n",
            b"[Desktop Entry]\nIcon[es]=x\n",
            b"[Desktop Entry][$i]\nIcon=x\n",
            b"[$i]\n[Desktop Entry]\nIcon=x\n",
            b"[Desktop Entry]\nI\\con=x\n",
            b"[Desktop Entry]\nmalformed\n",
            b"\xff", b"\x00", b"[Desktop Entry]\rIcon=x",
        ]
        for data in inputs:
            with self.subTest(data=data), self.assertRaises(FormatError):
                set_icon(data, "folder-red")


class EngineTests(unittest.TestCase):
    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        self.temp = tempfile.TemporaryDirectory(prefix="geofront-test-", dir=Path(__file__).absolute().parent.parent)
        self.addCleanup(self.temp.cleanup)
        env=patch.dict(os.environ, {"HOME":self.temp.name});env.start();self.addCleanup(env.stop)
        self.root = Path(self.temp.name) / "GFS-PRUEBA"
        self.root.mkdir()
        self.engine = LabBackend(self.root)
        self.dot = self.root / ".directory"

    def journal(self):
        return json.loads((self.root / b.STATE / b.JOURNAL).read_text())

    def test_inspect_pure(self):
        plan = self.engine.inspect(None, "folder-red")
        self.assertTrue(plan["would_change"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_create_restore_absent(self):
        self.assertEqual(self.engine.apply(None, "folder-green")["status"], "Aplicado")
        self.assertEqual(self.dot.read_bytes(), b"[Desktop Entry]\nIcon=folder-green\n")
        self.assertEqual(self.engine.restore(None)["status"], "Restaurado")
        self.assertFalse(self.dot.exists())
        self.assertEqual([x["phase"] for x in self.journal()["operations"]], ["Applied", "Restored"])

    def test_preserve_comment_original_bytes(self):
        data = b"[Desktop Entry]\nComment=Prueba GEOFRONT\n[Dolphin]\nViewMode=1\n"
        self.dot.write_bytes(data)
        self.engine.apply(None, "folder-red")
        self.assertIn(b"Comment=Prueba GEOFRONT\n", self.dot.read_bytes())
        self.engine.restore(None)
        self.assertEqual(self.dot.read_bytes(), data)

    def test_restore_custom_after_multiple_styles(self):
        data = b"\xef\xbb\xbf[Desktop Entry]\r\nIcon=folder-blue\r\nComment=Texto\r\n"
        self.dot.write_bytes(data)
        self.engine.apply(None, "folder-red")
        self.engine.apply(None, "folder-green")
        self.engine.restore(None)
        self.assertEqual(self.dot.read_bytes(), data)
        self.assertEqual(self.engine.restore(None)["status"], "Sin historial")

    def test_original_absent_after_repeated(self):
        self.engine.apply(None, "folder-red")
        self.engine.apply(None, "folder-green")
        self.engine.restore(None)
        self.assertFalse(self.dot.exists())

    def test_original_empty_file(self):
        self.dot.write_bytes(b"")
        self.engine.apply(None, "folder-green")
        self.engine.restore(None)
        self.assertTrue(self.dot.exists())
        self.assertEqual(self.dot.read_bytes(), b"")

    def test_exact_mode_owner_xattr_and_mtime(self):
        self.dot.write_bytes(b"[Desktop Entry]\nIcon=folder\n")
        self.dot.chmod(0o640)
        os.setxattr(self.dot, "user.gfs-test", b"\x00bytes")
        os.utime(self.dot, ns=(1700000000000000000, 1700000011223344556))
        before = self.dot.stat()
        self.engine.apply(None, "folder-red")
        now = self.dot.stat()
        self.assertEqual((now.st_uid, now.st_gid, stat.S_IMODE(now.st_mode)),
                         (before.st_uid, before.st_gid, stat.S_IMODE(before.st_mode)))
        self.assertEqual(os.getxattr(self.dot, "user.gfs-test"), b"\x00bytes")
        self.engine.restore(None)
        after = self.dot.stat()
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(after.st_atime_ns, before.st_atime_ns)
        self.assertEqual(stat.S_IMODE(after.st_mode), 0o640)
        self.assertEqual(os.getxattr(self.dot, "user.gfs-test"), b"\x00bytes")

    def test_external_change_refused(self):
        self.engine.apply(None, "folder-red")
        external = b"[Desktop Entry]\nIcon=folder-blue\nComment=Externo\n"
        self.dot.write_bytes(external)
        with self.assertRaises(Conflict):
            self.engine.restore(None)
        with self.assertRaises(Conflict):
            self.engine.apply(None, "folder-green")
        self.assertEqual(self.dot.read_bytes(), external)

    def test_external_metadata_change_refused(self):
        self.engine.apply(None, "folder-red")
        self.dot.chmod(0o644)
        with self.assertRaises(Conflict):
            self.engine.restore(None)
        self.assertEqual(stat.S_IMODE(self.dot.stat().st_mode), 0o644)

    def test_changed_since_plan(self):
        self.dot.write_bytes(b"[Desktop Entry]\nComment=uno\n")
        plan = self.engine.inspect(None, "folder-red")
        self.dot.write_bytes(b"[Desktop Entry]\nComment=dos\n")
        with self.assertRaises(Conflict):
            self.engine.apply(None, "folder-red", expected_revision=plan["revision"])
        self.assertEqual(self.dot.read_bytes(), b"[Desktop Entry]\nComment=dos\n")

    def test_symlink_dot(self):
        victim = Path(self.temp.name) / "outside"
        victim.write_bytes(b"NO TOCAR")
        self.dot.symlink_to(victim)
        with self.assertRaises(GFSError):
            self.engine.apply(None, "folder-red")
        self.assertEqual(victim.read_bytes(), b"NO TOCAR")

    def test_hardlink_dot(self):
        victim = Path(self.temp.name) / "outside"
        victim.write_bytes(b"NO TOCAR")
        os.link(victim, self.dot)
        with self.assertRaises(GFSError):
            self.engine.apply(None, "folder-red")
        self.assertEqual(victim.read_bytes(), b"NO TOCAR")

    def test_special_file(self):
        os.mkfifo(self.dot)
        with self.assertRaises(GFSError):
            self.engine.apply(None, "folder-red")

    def test_target_symlink_and_outside(self):
        victim = Path(self.temp.name) / "outside"
        victim.mkdir()
        (self.root / "alias").symlink_to(victim, target_is_directory=True)
        for target in ("alias", "../outside", victim):
            with self.subTest(target=target), self.assertRaises((GFSError, OSError)):
                self.engine.apply(target, "folder-red")
        self.assertEqual(list(victim.iterdir()), [])

    def test_root_symlink(self):
        alias_parent = Path(self.temp.name) / "other"
        alias_parent.mkdir()
        alias = alias_parent / "GFS-PRUEBA"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            LabBackend(alias).apply(None, "folder-red")

    def test_no_arbitrary_root(self):
        with self.assertRaises(GFSError):
            LabBackend(Path(self.temp.name))

    def test_readonly_file(self):
        self.dot.write_bytes(b"[Desktop Entry]\nComment=seguro\n")
        self.dot.chmod(0o400)
        with self.assertRaises(GFSError):
            self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.read_bytes(), b"[Desktop Entry]\nComment=seguro\n")

    def test_readonly_folder(self):
        folder = self.root / "RO"
        folder.mkdir(mode=0o500)
        self.addCleanup(folder.chmod, 0o700)
        with self.assertRaises(GFSError):
            self.engine.apply("RO", "folder-red")
        self.assertFalse((folder / ".directory").exists())

    def test_ambiguous_metadata(self):
        data = b"[Desktop Entry]\nEmptyIcon=folder\n"
        self.dot.write_bytes(data)
        with self.assertRaises(FormatError):
            self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.read_bytes(), data)

    def test_absolute_icon_and_unicode_path(self):
        icon = self.root / "icono ñ.svg"
        icon.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" fill="#ff0000"/></svg>')
        folder = self.root / "Fotos de España"
        folder.mkdir()
        self.engine.apply(folder, str(icon))
        managed = Path(parse((folder / ".directory").read_bytes()).icon)
        self.assertEqual(managed.parent, self.root / b.STATE / "icons")
        self.assertTrue(managed.exists())
        self.assertNotEqual(managed, icon)
        self.engine.restore(folder)
        self.assertFalse((folder / ".directory").exists())
        self.assertTrue(icon.exists())

    def test_noop_does_not_create_history(self):
        self.dot.write_bytes(b"[Desktop Entry]\nIcon=folder-red\n")
        self.assertEqual(self.engine.apply(None, "folder-red")["status"], "Sin cambios")
        self.assertEqual(self.engine.history(), [])
        self.assertFalse((self.root / b.STATE).exists())

    def test_moved_target_not_restored_wrong_folder(self):
        folder = self.root / "A"
        folder.mkdir()
        self.engine.apply("A", "folder-red")
        folder.rename(self.root / "B")
        folder.mkdir()
        with self.assertRaises(Conflict):
            self.engine.restore("A")
        self.assertFalse((folder / ".directory").exists())
        self.assertTrue((self.root / "B" / ".directory").exists())

    def test_fault_disk_full_stage(self):
        self.dot.write_bytes(b"[Desktop Entry]\nComment=seguro\n")
        original = self.dot.read_bytes()
        with patch("gfs.backend._write_all", side_effect=OSError(errno.ENOSPC, "simulado")):
            with self.assertRaises(OSError):
                self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.read_bytes(), original)
        self.assertFalse(list(self.root.glob(".gfs-*.tmp")))

    def test_fault_replace_permission_aborted(self):
        self.dot.write_bytes(b"[Desktop Entry]\nComment=seguro\n")
        original = self.dot.read_bytes()
        real = os.replace
        def fail_only_directory(src, dst, **kwargs):
            if dst == b.DOT:
                raise PermissionError(errno.EACCES, "simulado")
            return real(src, dst, **kwargs)
        with patch("gfs.backend.os.replace", side_effect=fail_only_directory):
            with self.assertRaises(GFSError):
                self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.read_bytes(), original)
        self.assertEqual(self.journal()["operations"][-1]["phase"], "Aborted")
        self.assertFalse(list(self.root.glob(".gfs-*.tmp")))

    def test_pending_before_write_recover_aborted(self):
        self.dot.write_bytes(b"[Desktop Entry]\nComment=seguro\n")
        original = self.dot.read_bytes()
        with patch.object(LabBackend, "_verify_location", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.engine.apply(None, "folder-red")
        self.assertEqual(self.journal()["operations"][-1]["phase"], "Pending")
        self.assertEqual(self.dot.read_bytes(), original)
        self.assertEqual(self.engine.recover()[0]["status"], "Aborted")
        self.assertFalse(list(self.root.glob(".gfs-*.tmp")))

    def test_pending_after_write_recover_applied(self):
        real = b.Journal.save
        def fail_second(self):
            if self.data["operations"][-1]["phase"] == "Applied":
                raise OSError(errno.ENOSPC, "simulado")
            return real(self)
        with patch.object(b.Journal, "save", fail_second):
            with self.assertRaises(Pending):
                self.engine.apply(None, "folder-red")
        self.assertEqual(parse(self.dot.read_bytes()).icon, "folder-red")
        self.assertEqual(self.journal()["operations"][-1]["phase"], "Pending")
        self.assertEqual(self.engine.recover()[0]["status"], "Applied")
        self.engine.restore(None)
        self.assertFalse(self.dot.exists())

    def test_pending_creation_interrupted_between_link_unlink(self):
        real = os.unlink
        def fail_only_temp(name, **kwargs):
            if b.TEMP_RX.fullmatch(name):
                raise KeyboardInterrupt
            return real(name, **kwargs)
        with patch("gfs.backend.os.unlink", side_effect=fail_only_temp):
            with self.assertRaises(KeyboardInterrupt):
                self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.stat().st_nlink, 2)
        self.assertEqual(self.engine.recover()[0]["status"], "Applied")
        self.assertEqual(self.dot.stat().st_nlink, 1)
        self.engine.restore(None)
        self.assertFalse(self.dot.exists())

    def test_pending_recover_conflict(self):
        self.dot.write_bytes(b"[Desktop Entry]\nIcon=folder\n")
        with patch.object(LabBackend, "_verify_location", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.engine.apply(None, "folder-red")
        data = b"[Desktop Entry]\nIcon=external\n"
        self.dot.write_bytes(data)
        self.assertEqual(self.engine.recover()[0]["status"], "Conflict")
        self.assertEqual(self.dot.read_bytes(), data)
        with self.assertRaises(Pending):
            self.engine.apply(None, "folder-green")

    def test_pending_restore_recovery(self):
        self.engine.apply(None, "folder-red")
        real = b.Journal.save
        def fail_second(self):
            if self.data["operations"][-1]["phase"] == "Restored":
                raise OSError(errno.ENOSPC, "simulado")
            return real(self)
        with patch.object(b.Journal, "save", fail_second):
            with self.assertRaises(Pending):
                self.engine.restore(None)
        self.assertFalse(self.dot.exists())
        self.assertEqual(self.engine.recover()[0]["status"], "Restored")
        self.assertEqual(self.engine.restore(None)["status"], "Sin historial")

    def test_journal_corrupt_refused(self):
        self.engine.apply(None, "folder-red")
        original = self.dot.read_bytes()
        (self.root / b.STATE / b.JOURNAL).write_text("basura")
        with self.assertRaises(GFSError):
            self.engine.restore(None)
        self.assertEqual(self.dot.read_bytes(), original)

    def test_batch_cli_dryrun_and_partial(self):
        (self.root / "A").mkdir()
        (self.root / "B").mkdir()
        cmd = [sys.executable, str(PROJECT / "gfs.py"), "--lab-root", str(self.root), "--json"]
        preview = subprocess.run(cmd + ["apply", "--icon", "folder-red", "A", "B"], capture_output=True, text=True)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertFalse((self.root / "A" / ".directory").exists())
        run = subprocess.run(cmd + ["apply", "--icon", "folder-red", "--yes", "A", "A", "missing", "B"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 1, run.stderr)
        rows = json.loads(run.stdout)
        self.assertEqual(rows[1]["status"], "Duplicado omitido")
        self.assertIn("error", rows[2])
        self.assertTrue((self.root / "A" / ".directory").exists())
        self.assertTrue((self.root / "B" / ".directory").exists())
        self.assertEqual(self.journal()["operations"][0]["batch"], self.journal()["operations"][1]["batch"])

    def test_folder_replaced_since_plan(self):
        target = self.root / "A"
        target.mkdir()
        plan = self.engine.inspect(target, "folder-red")
        target.rename(self.root / "B")
        target.mkdir()
        with self.assertRaises(Conflict):
            self.engine.apply(target, "folder-red", expected_revision=plan["revision"])
        self.assertFalse((target / ".directory").exists())

    def test_file_appears_before_create_never_overwritten(self):
        external = b"[Desktop Entry]\nComment=Otro programa\n"
        real = os.link
        def race(src, dst, **kwargs):
            if dst == b.DOT:
                self.dot.write_bytes(external)
            return real(src, dst, **kwargs)
        with patch("gfs.backend.os.link", side_effect=race):
            with self.assertRaises(Pending):
                self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.read_bytes(), external)
        self.assertEqual(self.engine.recover()[0]["status"], "Conflict")

    def test_xattr_copy_failure_refuses_write(self):
        original = b"[Desktop Entry]\nComment=Prueba GEOFRONT\n"
        self.dot.write_bytes(original)
        os.setxattr(self.dot, "user.gfs-test", b"important")
        with patch("gfs.backend.os.setxattr", side_effect=OSError(errno.EPERM, "simulado")):
            with self.assertRaises(OSError):
                self.engine.apply(None, "folder-red")
        self.assertEqual(self.dot.read_bytes(), original)
        self.assertEqual(os.getxattr(self.dot, "user.gfs-test"), b"important")

    def test_journal_symlink_refused(self):
        outsider = Path(self.temp.name) / "outside-state"
        outsider.mkdir()
        (self.root / b.STATE).symlink_to(outsider, target_is_directory=True)
        with self.assertRaises(OSError):
            self.engine.apply(None, "folder-red")
        self.assertFalse(self.dot.exists())
        self.assertEqual(list(outsider.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
