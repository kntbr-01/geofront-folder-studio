"""UX e instalación gráfica sobre el motor estable de 0.3."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gfs.backend import GFSError
from gfs.profile import Profile
from gfs.designs import Design
from gfs.icons import design_asset
from gfs.ui_controller import Studio
from gfs.ux_messages import friendly_error,count_text
from test_beta import BetaHome
from test_alpha import IsolatedHome,HAVE_QT
import installer

class CleanHome(unittest.TestCase):
    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        temp=tempfile.TemporaryDirectory(prefix=".gfs-clean-",dir=Path(__file__).absolute().parent.parent)
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)/"cuenta nueva"
        self.home.mkdir(mode=0o700)
        env={"HOME":str(self.home),"XDG_DATA_HOME":str(self.home/".local/share"),
             "XDG_STATE_HOME":str(self.home/".local/state"),"XDG_CONFIG_HOME":str(self.home/".config"),
             "DBUS_SESSION_BUS_ADDRESS":""}
        self.env=patch.dict(os.environ,env);self.env.start();self.addCleanup(self.env.stop)
        self.root=self.home/"GFS-PRUEBA"
        self.source=self.home/"paquete"
        self.source.mkdir()
        entries=[]
        for name in ("iniciar.sh","bootstrap.py","diagnostico.sh","comprobar_xdg.py","gfs/xdg_permissions.py","gfs/xdg.py","GUIA_INSTALACION.html","gfs_gui.py","assets/geofront-app.svg","installer.py","desinstalar.sh","setup_gui.py","gfs/setup_gui.py","gfs/ux_messages.py","gfs/i18n.py","gfs/translations.py","INSTALLATION_GUIDE.html"):
            p=self.source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text("demo "+name)
            entries.append(hashlib.sha256(p.read_bytes()).hexdigest()+"  ./"+name)
        (self.source/"MANIFEST.sha256").write_text("\n".join(entries)+"\n")

class CleanInstallTests(CleanHome):
    def test_status_read_only(self):
        self.assertFalse(installer.status()["installed"])
        self.assertEqual(list(self.home.iterdir()),[self.source])

    def test_prepare_lab_needs_confirmation(self):
        with self.assertRaises(GFSError):
            installer.prepare_lab()
        self.assertFalse(self.root.exists())

    def test_clean_install_creates_empty_lab_and_can_edit(self):
        installer.install(self.source)
        self.assertTrue(installer.status()["installed"])
        self.assertEqual(list(self.root.iterdir()),[])
        self.assertEqual(self.root.stat().st_mode&0o777,0o700)
        s=Studio(self.root,Profile())
        self.assertEqual(s.history(),[])
        self.assertEqual(s.execute(s.plan("apply",["."]),confirmed=True)[0]["status"],"Aplicado")
        self.assertEqual(s.execute(s.plan("restore",["."]),confirmed=True)[0]["status"],"Restaurado")
        installer.uninstall()
        self.assertTrue(self.root.is_dir())
        self.assertEqual(len(Studio(self.root,Profile()).history()),2)
        installer.install(self.source)
        self.assertEqual(len(Studio(self.root,Profile()).history()),2)

    def test_symlink_lab_refused(self):
        other=self.home/"Otra";other.mkdir()
        self.root.symlink_to(other,target_is_directory=True)
        with self.assertRaises((GFSError,OSError)):
            installer.install(self.source)
        self.assertTrue(self.root.is_symlink())
        self.assertEqual(list(other.iterdir()),[])
        self.assertFalse(installer.paths()[1].exists())

    def test_missing_lab_with_existing_copies_not_recreated(self):
        path=Profile().state/"labs"
        path.mkdir(mode=0o700,parents=True)
        Profile().state.chmod(0o700)
        (path/"evidencia").write_text("no borrar")
        with self.assertRaises(GFSError):
            installer.prepare_lab(confirmed=True)
        self.assertFalse(self.root.exists())
        self.assertEqual((path/"evidencia").read_text(),"no borrar")

    def test_existing_lab_content_never_replaced(self):
        self.root.mkdir()
        note=self.root/"ficticio.txt";note.write_text("contenido")
        before=(self.root.stat().st_ino,note.stat().st_ino,note.read_bytes())
        installer.install(self.source)
        self.assertEqual((self.root.stat().st_ino,note.stat().st_ino,note.read_bytes()),before)
        installer.uninstall()
        self.assertEqual(note.read_text(),"contenido")

    def test_versioned_context_and_graphical_desktop_action(self):
        installer.install(self.source)
        program=installer.paths()[1]
        menu=installer.service_path().read_text()
        self.assertIn("Name[es]=Personalizar con GEOFRONT · 1.0.0",menu)
        self.assertIn('--dolphin %U',menu)
        launch=installer.paths()[2].read_text()
        self.assertIn("Actions=Gestionar;",launch)
        self.assertIn(f'Exec="{program}/iniciar.sh" --gestionar',launch)

    def test_foreign_menu_refused_in_status(self):
        installer.install(self.source)
        installer.service_path().write_text("Entrada modificada")
        with self.assertRaises(GFSError): installer.status()
        self.assertEqual(installer.service_path().read_text(),"Entrada modificada")

class MessageTests(unittest.TestCase):
    def test_error_guidance_preserves_raw_detail(self):
        tip,raw=friendly_error(GFSError("La carpeta cambió desde su selección."))
        self.assertIn("historial",tip)
        self.assertEqual(raw,"La carpeta cambió desde su selección.")
        self.assertIn("sin enlaces",friendly_error(GFSError("No se admiten enlaces"))[0])
        self.assertIn("sudo",friendly_error(PermissionError("No hay permiso"))[0])
        self.assertIn("SVG, PNG o ICO",friendly_error(GFSError("SVG inválido"))[0])
        self.assertEqual(count_text(1),"1 carpeta seleccionada")
        self.assertEqual(count_text(3),"3 carpetas seleccionadas")

if HAVE_QT:
    from gfs.gui import MainWindow,FolderDialog,LibraryDialog,DetailDialog,W,C,STYLE,USER,CHECKED,UNCHECKED,YES,NO
    from gfs.setup_gui import SetupWindow

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class SetupGuiTests(CleanHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)

    def window(self):
        w=SetupWindow(self.source);self.addCleanup(w.close);w.show();self.app.processEvents()
        return w

    def test_cancel_install_no_writes(self):
        w=self.window()
        self.assertEqual(list(self.home.iterdir()),[self.source])
        with patch.object(W.QMessageBox,"question",return_value=NO):
            w.install_btn.click()
        self.assertEqual(list(self.home.iterdir()),[self.source])
        self.assertIn("cancelada",w.message.text())

    def test_install_menu_toggle_and_uninstall_buttons(self):
        w=self.window()
        with patch.object(W.QMessageBox,"question",return_value=YES):
            w.install_btn.click()
            self.assertTrue(w.state["installed"])
            self.assertTrue(w.state["dolphin"])
            self.assertTrue(self.root.is_dir())
            w.menu_btn.click()
            self.assertFalse(w.state["dolphin"])
            w.menu_btn.click()
            self.assertTrue(w.state["dolphin"])
            s=Studio(self.root,Profile())
            key=s.save_named_current("Mi carpeta")
            s.profile.set_favorite(key,True)
            s.execute(s.plan("apply",["."]),confirmed=True)
            w.remove_btn.click()
            self.assertFalse(w.state["installed"])
            self.assertTrue(self.root.is_dir())
            self.assertEqual(Profile().library_entries(favorites_only=True)[0][0],key)
            w.install_btn.click()
            self.assertTrue(w.state["installed"])
            self.assertEqual(len(Studio(self.root,Profile()).history()),1)

    def test_cancel_uninstall_preserves_accesses(self):
        installer.install(self.source)
        w=self.window()
        with patch.object(W.QMessageBox,"question",return_value=NO):
            w.remove_btn.click()
        self.assertTrue(installer.status()["installed"])
        self.assertTrue(installer.service_path().exists())

    def test_error_shown_and_no_overwrite(self):
        installer.install(self.source)
        installer.service_path().write_text("menú ajeno")
        w=self.window()
        self.assertFalse(w.remove_btn.isEnabled())
        self.assertTrue(w.detail_btn.isEnabled())
        self.assertIn("modificada",w.last_detail)
        self.assertEqual(installer.service_path().read_text(),"menú ajeno")

    def test_open_program_uses_exact_installed_launcher(self):
        installer.install(self.source)
        w=self.window()
        with patch("gfs.setup_gui.subprocess.Popen") as popen:
            w.open_btn.click()
        self.assertEqual(popen.call_args.args[0],[str(installer.paths()[1]/"iniciar.sh")])

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class EditorUXTests(BetaHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)

    def window(self,contextual=False):
        w=MainWindow(Studio(self.lab,self.profile),contextual=contextual)
        self.addCleanup(w.close)
        w.show();self.app.processEvents()
        return w

    def test_clear_and_mark_all_no_writes(self):
        a=self.lab/"A";a.mkdir()
        w=self.window();w.append_targets(["A"])
        w.targets.item(0).setCheckState(UNCHECKED)
        self.assertEqual(w.active_targets(),["A"])
        w.all_button.click()
        self.assertEqual(w.active_targets(),[".","A"])
        w.clear_button.click()
        self.assertEqual(w.active_targets(),[])
        self.assertFalse(w.apply_button.isEnabled())
        self.assertFalse(w.restore_button.isEnabled())
        self.assertFalse((a/".directory").exists())
        self.assertEqual(w.studio.history(),[])

    def test_selector_no_modifier_multiple_and_empty_disabled(self):
        (self.lab/"A").mkdir();(self.lab/"B").mkdir()
        w=self.window();dlg=FolderDialog(w.studio,w)
        self.assertFalse(dlg.add_button.isEnabled())
        parent=dlg.tree.topLevelItem(0)
        parent.child(0).setSelected(True);parent.child(1).setSelected(True)
        self.assertTrue(dlg.add_button.isEnabled())
        self.assertEqual(set(dlg.selected()),{"A","B"})
        dlg.tree.clearSelection()
        self.assertFalse(dlg.add_button.isEnabled())

    def test_library_search_preview_is_only_preview(self):
        w=self.window()
        w.studio.change_design(Design("tecnica","ambar","foto"));first=w.studio.save_named_current("Fotos de prueba")
        w.studio.profile.set_favorite(first,True)
        w.studio.change_design(Design("archivo","azul","documentos"));w.studio.save_named_current("Documentos")
        dlg=LibraryDialog(self.profile,w)
        dlg.search.setText("fotos de prueba")
        self.assertEqual(dlg.listing.count(),2)  # alias y entrada histórica diferenciados
        dlg.filter.setChecked(True)
        self.assertEqual(dlg.listing.count(),1)
        self.assertFalse(dlg.thumb.pixmap().isNull())
        self.assertEqual(dlg.resource_name.text(),"Fotos de prueba")
        dlg.use.click()
        self.assertEqual(dlg.chosen_key,first)
        self.assertEqual(w.studio.history(),[])
        self.assertFalse((self.lab/".directory").exists())

    def test_confirmation_displays_exact_path_and_cancel_safe(self):
        w=self.window()
        plan=w.studio.plan("apply",["."])
        def verify(dialog):
            self.assertIsInstance(dialog,DetailDialog)
            texts=[x.toPlainText() for x in dialog.findChildren(W.QPlainTextEdit)]
            self.assertTrue(any(str(self.lab) in t for t in texts))
            self.assertTrue(any("SHA-256" in t for t in texts))
            return 0
        with patch("gfs.gui.run_dialog",side_effect=verify):
            self.assertFalse(w.confirm(plan))
        self.assertFalse((self.lab/".directory").exists())

    def test_small_view_retains_action_buttons(self):
        w=self.window()
        w.resize(820,600);self.app.processEvents()
        self.assertTrue(w.apply_button.isVisible())
        self.assertTrue(w.restore_button.isVisible())
        self.assertTrue(any(s.verticalScrollBar().maximum()>0 or s.horizontalScrollBar().maximum()>0 for s in w.findChildren(W.QScrollArea)))

    def test_context_cancel_keeps_empty_without_default(self):
        w=self.window(contextual=True)
        with patch.object(W.QMessageBox,"question",return_value=NO):
            self.assertFalse(w.load_dolphin([self.a.as_uri()]))
        self.assertEqual(w.active_targets(),[])
        self.assertFalse(w.apply_button.isEnabled())
