import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gfs.backend import GFSError, Pending
from gfs.designs import Design
from gfs.ui_controller import Studio

ASSETS = Path(__file__).absolute().parent.parent / "assets"

class StudioTests(unittest.TestCase):
    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).absolute().parent.parent)
        self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ, {"HOME":temp.name});env.start();self.addCleanup(env.stop)
        self.root = Path(temp.name) / "GFS-PRUEBA"
        self.root.mkdir()
        (self.root / "A").mkdir()
        (self.root / "B").mkdir()
        self.studio = Studio(self.root)

    def test_preview_cancel_write_nothing(self):
        self.studio.change_design(Design("tecnica","ambar","gfs"))
        self.studio.load_icon(str(ASSETS/"geofront-muestra.ico"))
        plan = self.studio.plan("apply",["A","B"])
        self.assertEqual(self.studio.execute(plan), [])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["A","B"])
        self.assertFalse((self.root/"A"/".directory").exists())

    def test_restore_cancel_write_nothing(self):
        self.studio.execute(self.studio.plan("apply",["A"]),confirmed=True)
        self.assertEqual(self.studio.execute(self.studio.plan("restore",["A"])),[])
        self.assertTrue((self.root/"A"/".directory").exists())

    def test_multiple_restore_original(self):
        original = b"[Desktop Entry]\nIcon=folder-blue\nComment=Prueba GEOFRONT\n"
        dot = self.root/"A"/".directory"
        dot.write_bytes(original)
        self.assertEqual([r["status"] for r in self.studio.execute(self.studio.plan("apply",["A","B","A"]),confirmed=True)],["Aplicado","Aplicado"])
        self.assertIn(b"Comment=Prueba GEOFRONT",dot.read_bytes())
        self.studio.change_design(Design("vertical","azul","foto"))
        self.studio.execute(self.studio.plan("apply",["A","B"]),confirmed=True)
        self.assertEqual([r["status"] for r in self.studio.execute(self.studio.plan("restore",["A","B"]),confirmed=True)],["Restaurado","Restaurado"])
        self.assertEqual(dot.read_bytes(),original)
        self.assertFalse((self.root/"B"/".directory").exists())
        history=self.studio.history()
        self.assertEqual(len(history),6)
        self.assertEqual(history[0]["batch"],history[1]["batch"])

    def test_no_outside_or_symlink(self):
        outside=self.root.parent/"outside"
        outside.mkdir()
        (self.root/"link").symlink_to(outside,target_is_directory=True)
        (self.root/".gfs-evil").mkdir()
        self.assertEqual(self.studio.children("."),["A","B"])
        results=self.studio.execute(self.studio.plan("apply",[str(outside),"link","../outside",".gfs-evil","A"]),confirmed=True)
        self.assertEqual([r["status"] for r in results],["Omitido"]*4+["Aplicado"])
        self.assertEqual(list(outside.iterdir()),[])

    def test_reject_arbitrary_root(self):
        with self.assertRaises(GFSError):
            Studio(self.root.parent)

    def test_no_recursive_apply(self):
        (self.root/"A"/"Nested").mkdir()
        self.studio.execute(self.studio.plan("apply",["A"]),confirmed=True)
        self.assertFalse((self.root/"A"/"Nested"/".directory").exists())

    def test_stale_plan_conflict(self):
        plan=self.studio.plan("apply",["A","B"])
        dot=self.root/"A"/".directory"
        dot.write_text("[Desktop Entry]\nComment=externo\n")
        results=self.studio.execute(plan,confirmed=True)
        self.assertEqual([r["status"] for r in results],["Conflicto","Aplicado"])
        self.assertNotIn("Icon=",dot.read_text())

    def test_restore_external_conflict(self):
        self.studio.execute(self.studio.plan("apply",["A"]),confirmed=True)
        plan=self.studio.plan("restore",["A"])
        dot=self.root/"A"/".directory"
        dot.write_text("[Desktop Entry]\nIcon=folder-blue\n")
        self.assertEqual(self.studio.execute(plan,confirmed=True)[0]["status"],"Conflicto")
        self.assertEqual(dot.read_text(),"[Desktop Entry]\nIcon=folder-blue\n")

    def test_restore_conflict_before_plan(self):
        self.studio.execute(self.studio.plan("apply",["A"]),confirmed=True)
        dot=self.root/"A"/".directory"
        dot.write_text("[Desktop Entry]\nIcon=folder-blue\n")
        plan=self.studio.plan("restore",["A"])
        self.assertEqual(self.studio.execute(plan,confirmed=True)[0]["status"],"Conflicto")

    def test_import_copy_independent(self):
        file=self.root.parent/"input.svg"
        file.write_bytes((ASSETS/"geofront-lab.svg").read_bytes())
        self.studio.load_icon(str(file))
        filename=self.studio.asset.filename
        file.unlink()
        self.studio.execute(self.studio.plan("apply",["A"]),confirmed=True)
        self.assertTrue((self.root/".gfs-lab-state"/"icons"/filename).is_file())

    def test_invalid_import_retains_previous(self):
        old=self.studio.asset
        file=self.root.parent/"bad.svg"
        file.write_text("<svg><script>alert(1)</script></svg>")
        with self.assertRaises(ValueError):
            self.studio.load_icon(str(file))
        self.assertEqual(self.studio.asset,old)

    def test_write_error_per_folder(self):
        (self.root/"A").chmod(0o500)
        self.addCleanup((self.root/"A").chmod,0o700)
        results=self.studio.execute(self.studio.plan("apply",["A","B"]),confirmed=True)
        self.assertEqual([r["status"] for r in results],["Error","Aplicado"])
        self.assertFalse((self.root/"A"/".directory").exists())

    def test_pending_explicit(self):
        with patch.object(self.studio.engine,"apply",side_effect=Pending("Revisar journal")):
            result=self.studio.execute(self.studio.plan("apply",["A"]),confirmed=True)
        self.assertEqual(result[0]["status"],"Pendiente")
        with patch.object(self.studio.engine,"recover") as recovery:
            self.studio.recover()
            recovery.assert_not_called()
            self.studio.recover(confirmed=True)
            recovery.assert_called_once()

    def test_empty_selection_refused(self):
        with self.assertRaises(GFSError):
            self.studio.plan("apply",[])

    def test_replaced_target_after_plan(self):
        plan=self.studio.plan("apply",["A"])
        (self.root/"A").rename(self.root/"Old")
        (self.root/"A").mkdir()
        self.assertEqual(self.studio.execute(plan,confirmed=True)[0]["status"],"Conflicto")
        self.assertFalse((self.root/"A"/".directory").exists())
