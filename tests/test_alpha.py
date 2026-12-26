from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from gfs.backend import GFSError, LabBackend
from gfs.designs import Design
from gfs.icons import design_asset, import_file
from gfs.profile import Profile
from gfs.ui_controller import Studio
from gfs.dolphin import refresh
from gfs.xdg import APP
import installer

# Legacy presentation assertions are Spanish; new i18n tests exercise both languages.
# This changes only the test process and its subprocesses, not the user locale.
os.environ["LC_ALL"]="es_ES.UTF-8"
os.environ["LANGUAGE"]="es"

ASSETS=Path(__file__).absolute().parent.parent/"assets"

class IsolatedHome(unittest.TestCase):
    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        temp=tempfile.TemporaryDirectory(dir=ASSETS.parent,prefix=".gfs-alpha-")
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)/"home con espacio"
        self.home.mkdir(mode=0o700)
        env={"HOME":str(self.home),"XDG_DATA_HOME":str(self.home/"data"),
             "XDG_STATE_HOME":str(self.home/"state"),"XDG_CONFIG_HOME":str(self.home/"config"),
             "DBUS_SESSION_BUS_ADDRESS":""}
        self.env=patch.dict(os.environ,env)
        self.env.start(); self.addCleanup(self.env.stop)
        self.root=self.home/"GFS-PRUEBA"; self.root.mkdir()
        (self.root/"A, ñ'").mkdir()
        self.profile=Profile()

class ProfileTests(IsolatedHome):
    def test_persist_design_and_original(self):
        s=Studio(self.root,self.profile)
        original=b"[Desktop Entry]\nIcon=folder-blue\nComment=Prueba GEOFRONT\n"
        dot=self.root/".directory";dot.write_bytes(original)
        design=Design("tecnica","ambar","gfs")
        s.change_design(design)
        self.assertTrue(s.remember_current())
        self.assertEqual(dot.read_bytes(),original)
        results=s.execute(s.plan("apply",["."]),confirmed=True)
        self.assertEqual(results[0]["status"],"Aplicado")
        s.save_preferences()
        s2=Studio(self.root,Profile())
        self.assertEqual(s2.design,design)
        self.assertEqual(s2.history()[0]["phase"],"Applied")
        self.assertEqual(s2.profile.load(s2.profile.entries()[0][0])[2],design)
        self.assertEqual(s2.execute(s2.plan("restore",["."]),confirmed=True)[0]["status"],"Restaurado")
        self.assertEqual(dot.read_bytes(),original)
        self.assertEqual(len(list(self.profile.state.rglob("journal-*.json"))),2)

    def test_import_survives_source(self):
        file=self.home/"input.ico";file.write_bytes((ASSETS/"geofront-muestra.ico").read_bytes())
        studio=Studio(self.root,self.profile);studio.load_icon(str(file)); studio.remember_current()
        self.assertEqual(list(self.root.iterdir()),[self.root/"A, ñ'"])
        key=self.profile.entries()[0][0]; file.unlink()
        fresh=Studio(self.root,Profile());fresh.choose_saved(key)
        self.assertEqual(fresh.asset.extension,"png")
        self.assertEqual(fresh.execute(fresh.plan("apply",["."]),confirmed=True)[0]["status"],"Aplicado")

    def test_sync_legacy_does_not_change_journal_or_dot(self):
        engine=LabBackend(self.root)
        engine.apply(".",design_asset(Design()))
        journal=self.root/".gfs-lab-state"/"journal.json"
        dot=self.root/".directory"
        before=journal.read_bytes(),dot.read_bytes()
        studio=Studio(self.root,self.profile)
        self.assertEqual((journal.read_bytes(),dot.read_bytes()),before)
        self.assertEqual(len(studio.history()),1)
        self.assertEqual(len(self.profile.entries()),1)
        self.assertEqual(len(list(self.profile.state.rglob("journal-*.json"))),1)
        studio.sync_profile()
        self.assertEqual(len(list(self.profile.state.rglob("journal-*.json"))),1)

    def test_profile_symlink_refused(self):
        external=self.home/"other";external.mkdir()
        self.profile.data.parent.mkdir()
        self.profile.data.symlink_to(external,target_is_directory=True)
        with self.assertRaises((GFSError,OSError)):
            self.profile.remember(design_asset(Design()),"test")
        self.assertEqual(list(external.iterdir()),[])

    def test_tampered_asset_refused(self):
        asset=design_asset(Design());self.profile.remember(asset,"test")
        p=self.profile.data/"icons"/asset.filename
        p.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.profile.load(self.profile.entries()[0][0])

    def test_data_failure_never_falsifies_apply(self):
        studio=Studio(self.root,self.profile)
        with patch.object(self.profile,"remember",side_effect=OSError("disco lleno")), patch.object(self.profile,"sync",side_effect=OSError("disco lleno")):
            results=studio.execute(studio.plan("apply",["."]),confirmed=True)
        self.assertEqual(results[0]["status"],"Aplicado")
        self.assertTrue((self.root/".directory").exists())
        self.assertEqual(len(studio.take_warnings()),2)

    def test_corrupt_config_not_overwritten(self):
        self.profile.save_settings(Design(),True)
        path=self.profile.config/"settings.json"
        path.write_text("invalid")
        with self.assertRaises(GFSError):
            self.profile.save_settings(Design(),False)
        self.assertEqual(path.read_text(),"invalid")

    def test_settings_and_refresh_preference(self):
        self.profile.save_settings(Design("archivo","menta","libro"),False)
        s=Studio(self.root,Profile())
        self.assertFalse(s.auto_refresh)
        self.assertEqual(s.design.shape,"archivo")

    def test_xdg_outside_home_refused(self):
        with patch.dict(os.environ,{"XDG_DATA_HOME":"/usr/share"}):
            with self.assertRaises(GFSError):
                Profile()

    def test_apply_cancel_does_not_create_history(self):
        s=Studio(self.root,self.profile)
        self.assertEqual(s.execute(s.plan("apply",["."])),[])
        self.assertFalse(self.profile.state.exists())
        self.assertFalse((self.root/".directory").exists())

class InstallerTests(IsolatedHome):
    def setUp(self):
        super().setUp()
        self.src=self.home/"package";self.src.mkdir()
        names=["iniciar.sh","bootstrap.py","diagnostico.sh","comprobar_xdg.py","gfs/xdg_permissions.py","gfs/xdg.py","GUIA_INSTALACION.html","gfs_gui.py","assets/geofront-app.svg","installer.py","desinstalar.sh","setup_gui.py","gfs/setup_gui.py","gfs/ux_messages.py","gfs/i18n.py","gfs/translations.py","INSTALLATION_GUIDE.html"]
        lines=[]
        for name in names:
            p=self.src/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_text("demo "+name)
            lines.append(hashlib.sha256(p.read_bytes()).hexdigest()+"  ./"+name)
        (self.src/"MANIFEST.sha256").write_text("\n".join(lines)+"\n")

    def test_install_uninstall_preserve_profile_and_lab(self):
        studio=Studio(self.root,self.profile)
        studio.execute(studio.plan("apply",["."]),confirmed=True)
        studio.save_preferences()
        installer.install(self.src)
        root,program,desktop=installer.paths()
        self.assertTrue(program.is_dir())
        self.assertIn(f'Exec="{program}/iniciar.sh"',desktop.read_text())
        self.assertIn("Terminal=false",desktop.read_text())
        self.assertTrue((program/"iniciar.sh").stat().st_mode&0o100)
        with self.assertRaises(GFSError): installer.install(self.src)
        installer.uninstall()
        self.assertFalse(program.exists());self.assertFalse(desktop.exists())
        self.assertTrue((self.root/".directory").exists())
        self.assertTrue(self.profile.config.exists());self.assertTrue(self.profile.state.exists())
        self.assertTrue(self.profile.data.exists())
        self.assertIn("no está instalada",installer.uninstall())
        installer.install(self.src)
        self.assertEqual(len(Studio(self.root,Profile()).history()),1)

    def test_foreign_launcher_no_overwrite(self):
        _,_,desktop=installer.paths()
        desktop.parent.mkdir(parents=True)
        desktop.write_text("user-owned")
        with self.assertRaises(GFSError): installer.install(self.src)
        self.assertEqual(desktop.read_text(),"user-owned")

    def test_changed_program_refuses_uninstall(self):
        installer.install(self.src)
        _,program,desktop=installer.paths()
        (program/"unrelated.txt").write_text("keep")
        with self.assertRaises(GFSError): installer.uninstall()
        self.assertTrue(desktop.exists())
        self.assertTrue((program/"unrelated.txt").exists())

    def test_bad_manifest_refused(self):
        (self.src/"gfs_gui.py").write_text("modified")
        with self.assertRaises(GFSError): installer.install(self.src)
        self.assertFalse(installer.paths()[1].exists())

    def test_linked_program_parent_refused(self):
        root,program,desktop=installer.paths()
        root.parent.mkdir()
        external=self.home/"elsewhere";external.mkdir()
        root.symlink_to(external,target_is_directory=True)
        with self.assertRaises((GFSError,OSError)): installer.install(self.src)
        self.assertEqual(list(external.iterdir()),[])

class NotifyTests(IsolatedHome):
    def test_refresh_only_changed_and_encoded(self):
        engine=LabBackend(self.root)
        results=[{"folder":str(self.root/"A, ñ'"),"status":"Aplicado"},
                 {"folder":str(self.root),"status":"Error"}]
        with patch.dict(os.environ,{"DBUS_SESSION_BUS_ADDRESS":"unix:path=/tmp/mock"}), patch("gfs.dolphin.shutil.which",return_value="/bin/dbus-send"),patch("gfs.dolphin.subprocess.run") as run:
            self.assertIn("Aviso enviado",refresh(engine,results))
            cmd=run.call_args.args[0]
            self.assertEqual(cmd[-1],"array:string:"+(self.root/"A, ñ'").as_uri())
            self.assertIn("org.kde.KDirNotify.FilesChanged",cmd)
            self.assertNotIn("shell",run.call_args.kwargs)

    def test_no_external_or_failed_or_disabled_notice(self):
        engine=LabBackend(self.root)
        with patch("gfs.dolphin.subprocess.run") as run:
            self.assertIn("Sin cambios",refresh(engine,[{"folder":str(self.root),"status":"Error"}]))
            self.assertIn("F5",refresh(engine,[{"folder":str(self.root),"status":"Aplicado"}],enabled=False))
            self.assertIn("F5",refresh(engine,[{"folder":str(self.home),"status":"Aplicado"}]))
            run.assert_not_called()

    def test_missing_session_fallback(self):
        self.assertIn("F5",refresh(LabBackend(self.root),[{"folder":str(self.root),"status":"Restaurado"}]))

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from gfs.gui import MainWindow,W,C,STYLE,run_dialog,pixmap,APP_ICON,enum
    HAVE_QT=True
except ImportError:
    HAVE_QT=False

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class AlphaGuiTests(IsolatedHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)

    def test_real_file_dialog_import_and_persist(self):
        studio=Studio(self.root,self.profile)
        win=MainWindow(studio);self.addCleanup(win.close)
        win.show();self.app.processEvents()
        # Ejecutar el diálogo Qt real para los tres formatos, no sustituirlo
        # por una ruta simulada. Cada temporizador pertenece a este caso.
        for filename in ("geofront-lab.svg","geofront-muestra.png","geofront-muestra.ico"):
            source=str(ASSETS/filename)
            picker=C.QTimer();picker.setInterval(20)
            def select():
                dlg=next((x for x in self.app.topLevelWidgets() if isinstance(x,W.QFileDialog) and x.isVisible()),None)
                if dlg is not None:
                    edit=dlg.findChild(W.QLineEdit,"fileNameEdit")
                    box=dlg.findChild(W.QDialogButtonBox)
                    if edit and box:
                        edit.setText(source)
                        enum_type=getattr(W.QDialogButtonBox,"StandardButton",W.QDialogButtonBox)
                        opened=box.button(enum_type.Open)
                        if opened and opened.isEnabled() and dlg.selectedFiles()==[source]:
                            picker.stop()
                            opened.click()
            picker.timeout.connect(select)
            timeout=C.QTimer();timeout.setSingleShot(True)
            timeout.timeout.connect(lambda: [x.reject() for x in self.app.topLevelWidgets() if isinstance(x,W.QFileDialog) and x.isVisible()])
            picker.start();timeout.start(3000)
            try:
                win.choose_icon()
                self.assertEqual(studio.source,filename)
            finally:
                picker.stop();timeout.stop()
        # Las muestras PNG e ICO se deduplican por contenido.
        self.assertEqual(len(self.profile.entries()),2)
        self.assertFalse((self.root/".directory").exists())

    def test_app_icon_and_ui_apply_then_restore(self):
        studio=Studio(self.root,self.profile)
        win=MainWindow(studio);self.addCleanup(win.close)
        self.assertFalse(win.windowIcon().isNull())
        with patch.object(win,"confirm",return_value=True), patch("gfs.gui.run_dialog",return_value=1):
            win.apply_button.click()
            self.assertTrue((self.root/".directory").exists())
            win.restore_button.click()
            self.assertFalse((self.root/".directory").exists())
        self.assertEqual(len(studio.history()),2)
        self.assertIn("F5",win.status.text())
