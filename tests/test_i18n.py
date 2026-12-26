"""Translation regressions; no KDE/session or real user files are modified."""
import os
import unittest
from unittest.mock import patch
from pathlib import Path
from string import Formatter

from gfs import i18n
from gfs.backend import GFSError
from gfs.designs import Design
from gfs.ui_controller import Studio
from gfs.ux_messages import count_text,friendly_error
from test_alpha import IsolatedHome
from test_beta import BetaHome
from test_ux_04 import HAVE_QT, CleanHome
import installer

class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language,i18n.preference())

    def test_spanish_variants(self):
        for loc in ("es","es_ES.UTF-8","es_MX","es-AR","es_ES@euro"):
            with self.subTest(loc=loc):
                self.assertEqual(i18n.system_language({"LANG":loc}),"es")
    def test_other_languages_and_missing(self):
        for loc in ("en_US.UTF-8","fr_FR","pt_BR","C","POSIX",""):
            self.assertEqual(i18n.system_language({"LANG":loc}),"en")
        self.assertEqual(i18n.system_language({}),"en")
    def test_locale_precedence(self):
        self.assertEqual(i18n.system_language({"LANG":"en_US","LC_MESSAGES":"es_ES"}),"es")
        self.assertEqual(i18n.system_language({"LANG":"es_ES","LC_ALL":"en_US"}),"en")
        self.assertEqual(i18n.system_language({"LANG":"en_US","LANGUAGE":"es_ES:es:en"}),"es")
        self.assertEqual(i18n.system_language({"LC_ALL":"C","LANGUAGE":"es"}),"en")
    def test_manual_override(self):
        with patch.dict(os.environ,{"LC_ALL":"es_ES","LANGUAGE":"es"}):
            i18n.set_language("en")
            self.assertEqual(count_text(3),"3 folders selected")
            i18n.set_language("auto")
            self.assertEqual(count_text(3),"3 carpetas seleccionadas")
    def test_mode_names(self):
        i18n.set_language("es")
        self.assertEqual(i18n.scope_label("lab"),"Modo de prueba")
        self.assertEqual(i18n.scope_label("Beta"),"Modo normal")
        i18n.set_language("en")
        self.assertEqual(i18n.scope_label("lab"),"Test mode")
        self.assertEqual(i18n.scope_label("beta"),"Normal mode")
    def test_catalog_format_fields(self):
        for source,target in i18n.EN.items():
            fields=lambda s:sorted(x[1] for x in Formatter().parse(s) if x[1] is not None)
            self.assertEqual(fields(source),fields(target),source)
    def test_technical_error_keeps_literal_path(self):
        i18n.set_language("en")
        p="/home/test/Fotos de prueba/Beta"
        msg=f"Dolphin: ruta oculta o reservada: {p}"
        self.assertEqual(i18n.detail(msg),f"Dolphin: hidden or reserved path: {p}")
        self.assertEqual(i18n.detail("Directorio XDG inseguro: /home/test/.local. Tiene escritura para otros usuarios (o+w). No se han cambiado sus permisos. Consulta la guía de permisos 1.0.0; revisa la ruta y sus ACL antes de autorizar cualquier solución manual."),
                         "Unsafe Directory XDG: /home/test/.local. Writable by other users (o+w). Its permissions have not been changed. Consult the 1.0.0 permissions guide; review the path and its ACLs before authorizing any manual solution.")
    def test_error_guidance_and_raw_protocol(self):
        i18n.set_language("en")
        raw="La carpeta cambió desde su selección."
        tip,original=friendly_error(GFSError(raw))
        self.assertIn("history",tip)
        self.assertEqual(original,raw)
        self.assertEqual(i18n.detail(raw),"The folder changed since selection.")
    def test_native_entries_localized_and_stable(self):
        program=Path("/home/test/folder studio")
        for value in ("en","es"):
            i18n.set_language(value)
            menu=installer.service_text(program)
            self.assertIn(b"Name=Customize with GEOFRONT",menu)
            self.assertIn(b"Name[es]=Personalizar con GEOFRONT",menu)
            self.assertTrue(menu.endswith(b" --dolphin %U\n"))

class PreferenceTests(IsolatedHome):
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_language,i18n.preference())
    def test_first_run_read_only(self):
        self.assertEqual(i18n.read_preference(),"auto")
        self.assertFalse(self.profile.config.exists())
    def test_preference_separate_from_settings(self):
        self.profile.save_settings(Design("tecnica","ambar","foto"),False)
        settings=(self.profile.config/"settings.json").read_bytes()
        for value in ("en","es","auto"):
            i18n.save_preference(value)
            i18n.set_language("auto");i18n.initialize()
            self.assertEqual(i18n.preference(),value)
            self.assertEqual((self.profile.config/"settings.json").read_bytes(),settings)
        self.assertEqual((self.profile.config/"language.json").stat().st_mode & 0o777,0o600)
    def test_invalid_preference_not_overwritten(self):
        i18n.save_preference("es")
        path=self.profile.config/"language.json"
        path.write_text('{"schema":1,"language":"xx"}')
        before=path.read_bytes()
        i18n.initialize()
        self.assertEqual(i18n.preference(),"auto")
        with self.assertRaises(GFSError):
            i18n.save_preference("en")
        self.assertEqual(path.read_bytes(),before)
    def test_symlink_preference_not_followed(self):
        i18n.save_preference("es")
        path=self.profile.config/"language.json"
        path.unlink();target=self.home/"untouched";target.write_text("unchanged")
        path.symlink_to(target)
        with self.assertRaises(GFSError):
            i18n.save_preference("en")
        self.assertEqual(target.read_text(),"unchanged")
    def test_group_writable_preference_not_accepted(self):
        i18n.save_preference("es")
        path=self.profile.config/"language.json";path.chmod(0o660)
        before=path.read_bytes()
        with self.assertRaises(GFSError):
            i18n.save_preference("en")
        self.assertEqual(path.read_bytes(),before)
    def test_apply_and_restore_across_languages(self):
        studio=Studio(self.root,self.profile)
        original=b"[Desktop Entry]\nIcon=folder-blue\nComment=fictitious\n"
        dot=self.root/".directory";dot.write_bytes(original)
        key=studio.save_named_current("Diseño · Beta")
        self.profile.set_favorite(key,True)
        i18n.save_preference("es")
        self.assertEqual(studio.execute(studio.plan("apply",["."]),confirmed=True)[0]["status"],"Aplicado")
        i18n.save_preference("en")
        restored=Studio(self.root,self.profile)
        self.assertEqual(restored.execute(restored.plan("restore",["."]),confirmed=True)[0]["status"],"Restaurado")
        self.assertEqual(dot.read_bytes(),original)
        self.assertEqual(self.profile.library_entries(favorites_only=True)[0][0],key)
        self.assertEqual(len(restored.history()),2)

if HAVE_QT:
    from gfs.gui import MainWindow,HistoryDialog,FolderDialog,LibraryDialog,W,C,STYLE,USER,CHECKED,UNCHECKED,NO,YES
    from gfs.qt_compat import configure_qt_language
    from gfs.setup_gui import SetupWindow

@unittest.skipUnless(HAVE_QT,"Qt unavailable")
class LanguageGuiTests(BetaHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_language,i18n.preference())
        self.addCleanup(lambda:configure_qt_language(self.app))
        i18n.set_language("es")
    def window(self):
        w=MainWindow(Studio(self.lab,self.profile),contextual=True)
        self.addCleanup(w.close);w.show();self.app.processEvents()
        return w
    def test_live_switch_keeps_revisions_selection_and_design(self):
        w=self.window()
        with patch.object(W.QMessageBox,"question",return_value=YES):
            self.assertTrue(w.load_dolphin([self.a.as_uri(), self.b.as_uri()]))
        w.edit_design(shape="tecnica",symbol="foto")
        w.targets.item(0).setCheckState(UNCHECKED)
        before=[(w.targets.item(i).data(USER),w.targets.item(i).data(USER+1),w.targets.item(i).checkState()) for i in range(w.targets.count())]
        asset=w.studio.asset
        self.assertTrue(w.change_language("en"))
        self.app.processEvents()
        self.assertEqual(w.scope_label.text(),"NORMAL MODE")
        self.assertEqual(w.studio.scope,"beta")
        self.assertEqual([(w.targets.item(i).data(USER),w.targets.item(i).data(USER+1),w.targets.item(i).checkState()) for i in range(w.targets.count())],before)
        self.assertEqual(w.studio.asset,asset)
        self.assertEqual(w.apply_button.text(),"Apply icon…")
        self.assertFalse((self.a/".directory").exists())
        self.assertTrue(w.change_language("es"))
        self.assertEqual(w.scope_label.text(),"MODO NORMAL")
    def test_language_does_not_activate_normal_mode(self):
        w=self.window()
        self.assertTrue(w.change_language("en"))
        self.assertEqual(w.scope_label.text(),"TEST MODE")
        self.assertEqual(w.active_targets(),[])
        with patch.object(W.QMessageBox,"question",return_value=NO) as confirm:
            w.switch_mode()
        self.assertIn("Enable normal mode",confirm.call_args.args[1])
        self.assertIn("No icon will be changed",confirm.call_args.args[2])
        self.assertEqual(w.studio.scope,"lab")
    def test_history_status_and_path(self):
        w=self.window()
        w.studio.execute(w.studio.plan("apply",["."]),confirmed=True)
        i18n.set_language("en")
        h=HistoryDialog(w.studio,w);self.addCleanup(h.close)
        self.assertEqual(h.table.item(0,1).text(),"Test mode")
        self.assertEqual(h.table.item(0,4).text(),"Applied")
        self.assertEqual(h.table.item(0,3).text(),str(self.lab))
    def test_layout_and_catalog_in_both_languages(self):
        for value in ("es","en"):
            i18n.set_language(value)
            w=self.window()
            w.resize(1250,805);self.app.processEvents()
            for widget in (w.apply_button,w.restore_button,w.scope_button,w.add_button):
                self.assertTrue(widget.isVisible())
                self.assertGreaterEqual(widget.width(),widget.minimumSizeHint().width())
            for tile in list(w.shape_buttons.values())+list(w.symbol_buttons.values()):
                self.assertGreaterEqual(tile.width(),tile.fontMetrics().horizontalAdvance(tile.text())+4,tile.text())
            dlg=FolderDialog(w.studio,w);dlg.show();self.app.processEvents()
            self.assertTrue(dlg.add_button.isVisible());dlg.close()
    def test_qt_common_buttons(self):
        i18n.set_language("es");configure_qt_language(self.app)
        self.assertIn(C.QCoreApplication.translate("QPlatformTheme","Cancel"),("Cancelar","&Cancelar"))
        i18n.set_language("en");configure_qt_language(self.app)
        self.assertEqual(C.QCoreApplication.translate("QPlatformTheme","Cancel"),"Cancel")

@unittest.skipUnless(HAVE_QT,"Qt unavailable")
class LanguageSetupTests(CleanHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_language,i18n.preference())
    def test_setup_language_and_persistence_across_uninstall(self):
        i18n.save_preference("en")
        w=SetupWindow(self.source);self.addCleanup(w.close)
        self.assertIn("Install GEOFRONT",w.install_btn.text())
        with patch.object(W.QMessageBox,"question",return_value=YES):
            self.assertTrue(w.perform("install"),w.last_detail)
            self.assertIn("Installation complete",w.message.text())
            self.assertTrue(w.perform("uninstall"),w.last_detail)
            self.assertIn("uninstalled",w.message.text())
        self.assertEqual(i18n.read_preference(),"en")
        i18n.save_preference("es")
        w2=SetupWindow(self.source);self.addCleanup(w2.close)
        self.assertIn("Instalar GEOFRONT",w2.install_btn.text())
        with patch.object(W.QMessageBox,"question",return_value=YES):
            self.assertTrue(w2.perform("install"),w2.last_detail)
            self.assertTrue(w2.perform("uninstall"),w2.last_detail)
        self.assertEqual(i18n.read_preference(),"es")

class DiagnosticLanguageTests(IsolatedHome):
    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_language,i18n.preference())
    def test_read_only_xdg_diagnostics_in_both_languages(self):
        import comprobar_xdg, io, contextlib, sys
        for code,expected in (("en","XDG check (read-only)"),("es","comprobación XDG (solo lectura)")):
            i18n.save_preference(code)
            output=io.StringIO()
            with patch.object(sys,"argv",["comprobar_xdg.py"]), contextlib.redirect_stdout(output):
                self.assertEqual(comprobar_xdg.main(),0)
            self.assertIn(expected,output.getvalue())
            self.assertFalse(self.profile.data.exists())
    def test_bootstrap_report_uses_preference_without_qt(self):
        import bootstrap
        i18n.save_preference("en")
        i18n.initialize()
        self.assertIn("Diagnostics (no changes)",bootstrap.report(None,[]))
        i18n.save_preference("es")
        i18n.initialize()
        self.assertIn("Diagnóstico (sin modificaciones)",bootstrap.report(None,[]))
