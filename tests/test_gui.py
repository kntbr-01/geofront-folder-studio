"""Pruebas reales de Qt Widgets; offscreen, laboratorio temporal."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from gfs.gui import MainWindow, FolderDialog, HistoryDialog, W, STYLE, CHECKED, UNCHECKED, pixmap
    HAVE_QT=True
except ImportError:
    HAVE_QT=False

from gfs.ui_controller import Studio
from gfs.designs import SHAPES, SYMBOLS
from gfs.icons import import_file

ASSETS=Path(__file__).absolute().parent.parent/"assets"

@unittest.skipUnless(HAVE_QT,"Qt Widgets no instalado; faltan pruebas GUI")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        temp=tempfile.TemporaryDirectory(dir=Path(__file__).absolute().parent.parent)
        self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ, {"HOME":temp.name});env.start();self.addCleanup(env.stop)
        self.root=Path(temp.name)/"GFS-PRUEBA"
        self.root.mkdir()
        (self.root/"A").mkdir()
        (self.root/"B").mkdir()
        self.win=MainWindow(Studio(self.root))
        self.addCleanup(self.win.close)
        self.win.show()
        self.app.processEvents()

    def test_all_shapes_symbols_render_and_preview_sizes(self):
        for shape in SHAPES:
            self.win.shape_buttons[shape].click()
            self.assertEqual(self.win.studio.design.shape,shape)
            self.assertFalse(self.win.preview.pixmap().isNull())
        for sym in SYMBOLS:
            self.win.symbol_buttons[sym].click()
            self.assertEqual(self.win.studio.design.symbol,sym)
        for size,preview in self.win.previews.items():
            self.assertEqual(preview.pixmap().width(),size)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),["A","B"])

    def test_colors(self):
        self.win.swatch_buttons["azul"].click()
        self.assertEqual(self.win.studio.design.color,"#748FDB")
        self.win.hex.setText("#7150BF")
        self.win.hex.editingFinished.emit()
        self.assertEqual(self.win.studio.design.color,"#7150BF")
        self.win.hex.setText("bad")
        self.win.hex.editingFinished.emit()
        self.assertEqual(self.win.studio.design.color,"#7150BF")

    def test_import_three_formats_and_return(self):
        for file in ("geofront-lab.svg","geofront-muestra.png","geofront-muestra.ico"):
            with patch.object(W.QFileDialog,"getOpenFileName",return_value=(str(ASSETS/file),"")):
                self.win.choose_icon()
            self.assertEqual(self.win.studio.source,file)
            self.assertFalse(self.win.preview.pixmap().isNull())
        self.win.design_button.click()
        self.assertIsNone(self.win.studio.source)

    def test_bad_import_keeps_preview(self):
        old=self.win.studio.asset
        with patch.object(W.QMessageBox,"warning") as warn:
            self.win.load_icon(str(self.root/"missing.svg"))
            warn.assert_called_once()
        self.assertEqual(self.win.studio.asset,old)

    def test_choose_multi_folders(self):
        (self.root/"escaped").symlink_to(self.root.parent,target_is_directory=True)
        (self.root/".gfs-lab-state").mkdir()
        dlg=FolderDialog(self.win.studio,self.win)
        top=dlg.tree.topLevelItem(0)
        self.assertEqual(top.childCount(),2)
        top.child(0).setSelected(True)
        top.child(1).setSelected(True)
        self.win.append_targets(dlg.selected())
        self.assertEqual(self.win.active_targets(),[".","A","B"])
        self.win.targets.item(0).setCheckState(UNCHECKED)
        self.assertEqual(self.win.active_targets(),["A","B"])

    def test_apply_cancel(self):
        with patch.object(self.win,"confirm",return_value=False):
            self.win.apply_button.click()
        self.assertFalse((self.root/".directory").exists())
        self.assertIn("cancelada",self.win.status.text())

    def test_multi_apply_restore_and_history(self):
        self.win.targets.item(0).setCheckState(UNCHECKED)
        self.win.append_targets(["A","B"])
        dot=self.root/"A"/".directory"
        original=b"[Desktop Entry]\nComment=Prueba GEOFRONT\nIcon=folder-blue\n"
        dot.write_bytes(original)
        with patch.object(self.win,"confirm",return_value=True), patch.object(self.win,"show_results") as result:
            self.win.apply_button.click()
            self.assertEqual([r["status"] for r in result.call_args.args[0]],["Aplicado","Aplicado"])
            self.assertIn(b"Comment=Prueba GEOFRONT",dot.read_bytes())
            self.assertFalse((self.root/".directory").exists())
            self.win.restore_button.click()
            self.assertEqual([r["status"] for r in result.call_args.args[0]],["Restaurado","Restaurado"])
        self.assertEqual(dot.read_bytes(),original)
        self.assertFalse((self.root/"B"/".directory").exists())
        dlg=HistoryDialog(self.win.studio,self.win)
        self.assertEqual(dlg.table.rowCount(),4)
        self.assertFalse(dlg.recover_button.isEnabled())

    def test_no_selection_disables_actions(self):
        self.win.targets.item(0).setCheckState(UNCHECKED)
        self.assertFalse(self.win.apply_button.isEnabled())
        self.assertFalse(self.win.restore_button.isEnabled())

    def test_import_render_size(self):
        asset=import_file(ASSETS/"geofront-muestra.png")
        self.assertEqual(pixmap(asset,48).size().width(),48)

    def test_real_confirm_dialog_cancel(self):
        from gfs.gui import DetailDialog
        original=__import__("gfs.gui",fromlist=["run_dialog"]).run_dialog
        def close_dialog(dialog):
            self.assertIsInstance(dialog,DetailDialog)
            from gfs.gui import C
            C.QTimer.singleShot(0,dialog.reject)
            return original(dialog)
        with patch("gfs.gui.run_dialog",side_effect=close_dialog):
            self.win.apply_button.click()
        self.assertIn("cancelada",self.win.status.text())
        self.assertFalse((self.root/".directory").exists())
