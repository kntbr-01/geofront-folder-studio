from __future__ import annotations
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gfs import backend as b
from gfs.beta import BetaBackend,BetaJournal,_mount_type,_rename
from gfs.designs import Design
from gfs.icons import design_asset
from gfs.profile import Profile
from gfs.ui_controller import Studio
from gfs.backend import GFSError,Conflict,Pending
from gfs.desktop_entry import parse
from gfs.xdg import APP
import installer

PROJECT=Path(__file__).absolute().parent.parent
ASSET=design_asset(Design("tecnica","ambar","gfs"))

class BetaHome(unittest.TestCase):
    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        # Usar el FS del paquete (normalmente ext4/Btrfs); /tmp puede ser tmpfs.
        temp=tempfile.TemporaryDirectory(prefix=".gfs-beta-test-",dir=PROJECT)
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)/"home de prueba";self.home.mkdir(mode=0o700)
        self.env=patch.dict(os.environ,{"HOME":str(self.home),"XDG_DATA_HOME":str(self.home/"datos-xdg"),
            "XDG_STATE_HOME":str(self.home/"estado-xdg"),"XDG_CONFIG_HOME":str(self.home/"config-xdg"),
            "DBUS_SESSION_BUS_ADDRESS":""})
        self.env.start();self.addCleanup(self.env.stop)
        self.lab=self.home/"GFS-PRUEBA";self.lab.mkdir()
        self.a=self.home/"Álbum de fotos";self.a.mkdir()
        self.b=self.home/"Prueba ñ";self.b.mkdir()
        self.nested=self.home/"Navegación";self.nested.mkdir()
        (self.nested/"Vacía").mkdir()
        try:
            self.engine=BetaBackend()
        except GFSError as exc:
            self.skipTest(f"El FS de pruebas no cumple requisitos de producción: {exc}")
        self.profile=Profile()

    def apply(self,target,asset=ASSET,engine=None):
        e=engine or self.engine
        plan=e.inspect(target,asset)
        return e.apply(target,asset,expected_revision=plan["revision"],expected_icon=plan["proposed"])

    def restore(self,target,engine=None):
        e=engine or self.engine
        return e.restore(target,expected_revision=e.inspect(target)["revision"])

    def journal(self):
        return json.loads((self.engine.state/"journal.json").read_text())

class BetaEngineTests(BetaHome):
    def test_apply_and_restore_absence(self):
        result=self.apply(self.a)
        self.assertEqual(result["status"],"Aplicado")
        icon=parse((self.a/".directory").read_bytes()).icon
        self.assertTrue(Path(icon).is_relative_to(self.engine.data/"icons"))
        self.assertTrue(Path(icon).exists())
        self.assertFalse((self.a/".gfs-lab-state").exists())
        self.assertEqual(self.restore(self.a)["status"],"Restaurado")
        self.assertEqual(list(self.a.iterdir()),[])
        self.assertTrue(Path(icon).is_file())
        self.assertEqual([x["phase"] for x in self.engine.history()],["Applied","Restored"])

    def test_original_bytes_mode_xattrs_times_and_restart(self):
        dot=self.a/".directory"
        original=b"\xef\xbb\xbf# comentario\r\n[Desktop Entry]\r\nIcon=folder-blue\r\nComment=Prueba GEOFRONT\r\n[Dolphin]\r\nViewMode=1\r\n"
        dot.write_bytes(original);dot.chmod(0o640)
        os.setxattr(dot,"user.geofront-test",b"data")
        os.utime(dot,ns=(1_700_000_000_123456789,1_700_000_001_123456789))
        before=dot.stat()
        self.apply(self.a)
        self.apply(self.a,design_asset(Design("redondeada","azul","foto")))
        latest=BetaBackend()
        self.assertEqual(latest.inspect(self.a)["original_icon"],"folder-blue")
        self.restore(self.a,latest)
        after=dot.stat()
        self.assertEqual(after.st_mtime_ns,before.st_mtime_ns)
        self.assertEqual(after.st_atime_ns,before.st_atime_ns)
        self.assertEqual(stat.S_IMODE(after.st_mode),0o640)
        self.assertEqual((after.st_uid,after.st_gid),(before.st_uid,before.st_gid))
        self.assertEqual(os.getxattr(dot,"user.geofront-test"),b"data")
        self.assertEqual(dot.read_bytes(),original)
        j=self.journal()
        self.assertEqual(len(j["operations"]),3)
        self.assertEqual(len(list(self.engine.state.glob("backup-*.json"))),3)
        backup=json.loads((self.engine.state/("backup-"+j["operations"][0]["id"]+".json")).read_text())
        self.assertEqual(b._unb64(backup["original"]["data"]),original)
        self.assertEqual(backup["folder_before"]["identity"],j["operations"][0]["folder_id"])

    def test_existing_custom_icon_path_and_folder_xattr(self):
        old_icon=self.home/"Mi ícono anterior.svg"
        old_icon.write_bytes((PROJECT/"assets/geofront-lab.svg").read_bytes())
        dot=self.a/".directory"
        original=("[Desktop Entry]\nIcon="+str(old_icon)+"\nComment=Ícono personal\n").encode()
        dot.write_bytes(original);os.setxattr(self.a,"user.gfs-test",b"conservar")
        icon_bytes=old_icon.read_bytes()
        self.apply(self.a)
        self.restore(self.a,BetaBackend())
        self.assertEqual(dot.read_bytes(),original)
        self.assertEqual(old_icon.read_bytes(),icon_bytes)
        self.assertEqual(os.getxattr(self.a,"user.gfs-test"),b"conservar")

    def test_reject_default_root_and_system(self):
        for target in (None,".",self.home,self.home.parent,"/usr","/tmp","../anything"):
            with self.subTest(target=target),self.assertRaises(GFSError):
                self.engine.inspect(target)

    def test_reject_hidden_lab_xdg(self):
        hidden=self.home/".oculta";hidden.mkdir()
        xdg=self.home/"datos-xdg";xdg.mkdir()
        for p in (hidden,self.lab,xdg):
            with self.assertRaises(GFSError):self.engine.inspect(p)

    def test_accept_populated_and_no_recursive(self):
        child=self.a/"child";child.mkdir()
        (self.a/"archivo.txt").write_text("no tocar")
        self.assertTrue(self.engine.can_select(self.a.name))
        self.assertEqual(self.apply(self.a)["status"],"Aplicado")
        self.assertFalse((child/".directory").exists())
        self.assertEqual(self.restore(self.a)["status"],"Restaurado")
        self.assertFalse((child/".directory").exists())
        self.assertEqual((self.a/"archivo.txt").read_text(),"no tocar")

    def test_reject_symlink_and_hardlink_dot(self):
        link=self.home/"Enlace";link.symlink_to(self.a,target_is_directory=True)
        with self.assertRaises(OSError):self.engine.inspect(link)
        target=self.home/"original";target.write_text("[Desktop Entry]\nIcon=folder\n")
        dot=self.a/".directory";dot.symlink_to(target)
        with self.assertRaises(GFSError):self.engine.inspect(self.a)
        dot.unlink();os.link(target,dot)
        with self.assertRaises(GFSError):self.engine.inspect(self.a)

    def test_reject_permissions(self):
        self.a.chmod(0o500)
        try:
            with self.assertRaises(GFSError):self.engine.inspect(self.a)
        finally:self.a.chmod(0o700)
        dot=self.a/".directory";dot.write_text("[Desktop Entry]\nIcon=folder\n");dot.chmod(0o400)
        with self.assertRaises(GFSError):self.engine.inspect(self.a)

    def test_reject_network_and_submount(self):
        with patch("gfs.beta._mount_type",return_value="nfs"):
            with self.assertRaises(GFSError):BetaBackend()
        with patch("gfs.beta.b._same_mount",side_effect=GFSError("Submontaje")):
            with self.assertRaises(GFSError):self.engine.inspect(self.a)

    def test_reject_external_modification(self):
        self.apply(self.a)
        dot=self.a/".directory";dot.write_text("[Desktop Entry]\nIcon=folder-red\nComment=externo\n")
        with self.assertRaises(Conflict):self.engine.inspect(self.a)
        self.assertIn("externo",dot.read_text())

    def test_detect_moved_folder_old_and_new_paths(self):
        self.apply(self.a)
        moved=self.home/"Movida";self.a.rename(moved)
        self.a.mkdir()
        with self.assertRaises(Conflict):self.engine.inspect(self.a)
        with self.assertRaises(Conflict):self.engine.inspect(moved)
        self.assertIn("movida",self.engine.history()[0]["location"])
        self.assertFalse((self.a/".directory").exists())

    def test_confirm_revision_required_and_stale(self):
        with self.assertRaises(GFSError):self.engine.apply(self.a,ASSET)
        with self.assertRaises(GFSError):self.engine.restore(self.a)
        plan=self.engine.inspect(self.a,ASSET)
        (self.a/".directory").write_text("[Desktop Entry]\nComment=modificado\n")
        with self.assertRaises(Conflict):
            self.engine.apply(self.a,ASSET,expected_revision=plan["revision"],expected_icon=plan["proposed"])
        self.assertNotIn("Icon=",(self.a/".directory").read_text())

    def test_replaced_before_confirm(self):
        plan=self.engine.inspect(self.a,ASSET)
        self.a.rename(self.home/"Otra")
        self.a.mkdir()
        with self.assertRaises(Conflict):
            self.engine.apply(self.a,ASSET,expected_revision=plan["revision"],expected_icon=plan["proposed"])
        self.assertEqual(list(self.a.iterdir()),[])

    def test_folder_attributes_change_conflict(self):
        self.apply(self.a)
        self.a.chmod(0o750)
        with self.assertRaises(Conflict):self.engine.inspect(self.a)

    def test_asset_store_independent(self):
        self.apply(self.a)
        asset=Path(parse((self.a/".directory").read_bytes()).icon)
        moved=self.home/"Trasladada";self.a.rename(moved)
        self.assertTrue(asset.exists())
        self.assertTrue(self.engine.state.exists())

    def test_missing_journal_fails_closed(self):
        self.apply(self.a)
        (self.engine.state/"journal.json").unlink()
        with self.assertRaises(GFSError):self.engine.inspect(self.b)
        self.assertEqual(list(self.b.iterdir()),[])

    def test_tampered_backup_fails_closed(self):
        self.apply(self.a)
        next(self.engine.state.glob("backup-*.json")).write_text("{}")
        with self.assertRaises(GFSError):self.engine.inspect(self.b)

    def test_backup_failure_precedes_target_staging(self):
        with patch.object(BetaJournal,"backup",side_effect=OSError("disco lleno")):
            with self.assertRaises(Pending):self.apply(self.a)
        self.assertEqual(list(self.a.iterdir()),[])
        self.assertEqual(self.engine.history()[0]["phase"],"Pending")
        self.assertEqual(self.engine.recover()[0]["status"],"Aborted")
        self.assertEqual(self.apply(self.a)["status"],"Aplicado")

    def test_pending_before_commit_reconcile_aborted(self):
        dot=self.a/".directory";dot.write_text("[Desktop Entry]\nIcon=folder-blue\n")
        original=dot.read_bytes()
        with patch("gfs.beta._rename",side_effect=OSError("interrupción antes de intercambio")):
            with self.assertRaises(Pending):self.apply(self.a)
        self.assertEqual(dot.read_bytes(),original)
        with self.assertRaises(Pending):self.engine.inspect(self.a)
        self.assertEqual(self.engine.recover()[0]["status"],"Aborted")
        self.assertEqual(list(self.a.iterdir()),[dot])
        self.assertEqual(dot.read_bytes(),original)

    def test_pending_after_exchange_reconcile_applied(self):
        dot=self.a/".directory";dot.write_text("[Desktop Entry]\nIcon=folder-blue\nComment=original\n")
        original=dot.read_bytes()
        def interrupted(fd,src,dst,flags):
            _rename(fd,src,dst,flags)
            raise OSError("interrumpido después del intercambio")
        with patch("gfs.beta._rename",side_effect=interrupted):
            with self.assertRaises(Pending):self.apply(self.a)
        self.assertEqual(len(list(self.a.iterdir())),2)
        fresh=BetaBackend()
        self.assertEqual(fresh.recover()[0]["status"],"Applied")
        self.assertEqual(len(list(self.a.iterdir())),1)
        self.restore(self.a,fresh)
        self.assertEqual(dot.read_bytes(),original)

    def test_pending_after_removal_reconcile_restored(self):
        self.apply(self.a)
        def interrupted(fd,src,dst,flags):
            _rename(fd,src,dst,flags)
            raise OSError("interrupción tras traslado")
        with patch("gfs.beta._rename",side_effect=interrupted):
            with self.assertRaises(Pending):self.restore(self.a)
        self.assertFalse((self.a/".directory").exists())
        self.assertEqual(self.engine.recover()[0]["status"],"Restored")
        self.assertEqual(list(self.a.iterdir()),[])

    def test_unknown_staging_preserved(self):
        stage=b._stage
        def interrupted(*args,**kwargs):
            stage(*args,**kwargs)
            raise OSError("corte durante el staging")
        with patch("gfs.beta.b._stage",side_effect=interrupted):
            with self.assertRaises(Pending):self.apply(self.a)
        self.assertEqual(self.engine.recover()[0]["status"],"Conflict")
        self.assertFalse((self.a/".directory").exists())
        self.assertEqual(len(list(self.a.iterdir())),1)

    def test_concurrent_displaced_content_preserved(self):
        dot=self.a/".directory";dot.write_text("[Desktop Entry]\nIcon=folder\n")
        external=b"[Desktop Entry]\nIcon=folder-red\nComment=externo\n"
        def race(fd,src,dst,flags):
            dot.write_bytes(external)
            _rename(fd,src,dst,flags)
        with patch("gfs.beta._rename",side_effect=race):
            with self.assertRaises(Pending):self.apply(self.a)
        temps=list(self.a.glob(".gfs-*.tmp"))
        self.assertEqual(len(temps),1)
        self.assertEqual(temps[0].read_bytes(),external)
        self.assertEqual(self.engine.recover()[0]["status"],"Conflict")
        self.assertEqual(temps[0].read_bytes(),external)

    def test_renamed_pending_recovery_does_not_follow(self):
        with patch("gfs.beta.b._stage",side_effect=OSError("interrupción")):
            with self.assertRaises(Pending):self.apply(self.a)
        moved=self.home/"Movida";self.a.rename(moved)
        self.assertEqual(self.engine.recover()[0]["status"],"Conflict")
        self.assertEqual(list(moved.iterdir()),[])

    def test_xdg_state_changed_cannot_adopt_existing_beta_icon(self):
        self.apply(self.a)
        with patch.dict(os.environ,{"XDG_STATE_HOME":str(self.home/"otro-estado")}):
            fresh=BetaBackend()
            with self.assertRaises(Conflict):fresh.inspect(self.a)
        self.restore(self.a)

    def test_noop_checks_persistent_asset(self):
        self.apply(self.a)
        icon=Path(parse((self.a/".directory").read_bytes()).icon)
        icon.write_bytes(b"corrupt")
        with self.assertRaises((GFSError,OSError,ValueError)):
            self.apply(self.a)
        self.assertIn(str(icon),(self.a/".directory").read_text())

    def test_external_journal_edit_between_intent_and_stage(self):
        original_backup=BetaJournal.backup
        path=self.engine.state/"journal.json"
        def mutate(j,op):
            original_backup(j,op)
            path.write_text("{}")
        with patch.object(BetaJournal,"backup",mutate):
            with self.assertRaises(Pending):self.apply(self.a)
        # No se debe cambiar .directory si el journal ha desaparecido o cambiado.
        self.assertEqual(list(self.a.iterdir()),[])
        self.assertEqual(path.read_text(),"{}")

    def test_state_symlink_rejected(self):
        root=self.engine.state.parent;root.mkdir(mode=0o700,parents=True)
        # mkdir(parents=True) creates 0755 ancestors; make app root private.
        root.chmod(0o700)
        elsewhere=self.home/"Otro";elsewhere.mkdir()
        self.engine.state.symlink_to(elsewhere,target_is_directory=True)
        with self.assertRaises(OSError):self.apply(self.a)
        self.assertEqual(list(elsewhere.iterdir()),[])

class BetaControllerTests(BetaHome):
    def setUp(self):
        super().setUp()
        self.s=Studio(self.lab,self.profile)

    def test_optin_and_cancel(self):
        self.assertEqual(self.s.scope,"lab")
        with self.assertRaises(GFSError):self.s.switch_mode("beta")
        self.s.switch_mode("beta",confirmed=True)
        plan=self.s.plan("apply",[str(self.a)])
        self.assertEqual(self.s.execute(plan),[])
        self.assertFalse(self.engine.state.exists())
        self.s.switch_mode("lab")
        with self.assertRaises(GFSError):self.s.execute(plan,confirmed=True)

    def test_multi_and_restore_restarted(self):
        self.s.switch_mode("beta",confirmed=True)
        self.assertEqual([x["status"] for x in self.s.execute(self.s.plan("apply",[str(self.a),str(self.b)]),confirmed=True)],["Aplicado"]*2)
        fresh=Studio(self.lab,self.profile)
        self.assertEqual(fresh.scope,"lab")
        fresh.switch_mode("beta",confirmed=True)
        self.assertEqual([x["status"] for x in fresh.execute(fresh.plan("restore",[str(self.a),str(self.b)]),confirmed=True)],["Restaurado"]*2)
        self.assertEqual(len(fresh.all_history()[0]),4)
        self.assertFalse((self.lab/".directory").exists())

    def test_preflight_invalid_aborts_all(self):
        self.s.switch_mode("beta",confirmed=True)
        (self.b/".directory").mkdir()  # Metadatos de icono no ordinarios: sigue vetado
        rows=self.s.execute(self.s.plan("apply",[str(self.a),str(self.b)]),confirmed=True)
        self.assertEqual([x["status"] for x in rows],["Omitido"]*2)
        self.assertFalse((self.a/".directory").exists())

    def test_changes_after_plan_abort_whole_batch(self):
        self.s.switch_mode("beta",confirmed=True)
        plan=self.s.plan("apply",[str(self.a),str(self.b)])
        (self.b/".directory").write_text("[Desktop Entry]\nComment=externo\n")
        rows=self.s.execute(plan,confirmed=True)
        self.assertEqual([r["status"] for r in rows],["Omitido"]*2)
        self.assertFalse((self.a/".directory").exists())

    def test_late_error_stops_remaining(self):
        self.s.switch_mode("beta",confirmed=True)
        plan=self.s.plan("apply",[str(self.a),str(self.b)])
        with patch.object(self.s.engine,"apply",side_effect=GFSError("fallo")) as apply:
            rows=self.s.execute(plan,confirmed=True)
        self.assertEqual(apply.call_count,1)
        self.assertEqual([r["status"] for r in rows],["Error","Omitido"])

    def test_stale_selection(self):
        self.s.switch_mode("beta",confirmed=True)
        original=self.s.engine.inspect(self.a)
        self.a.rename(self.home/"Otra");self.a.mkdir()
        plan=self.s.plan("apply",[str(self.a)],selected_revisions={original["relative"]:original["revision"]})
        self.assertIn("error",plan.entries[0])

    def test_history_combines_but_separates(self):
        self.s.execute(self.s.plan("apply",["."]),confirmed=True)
        self.s.switch_mode("beta",confirmed=True)
        self.s.execute(self.s.plan("apply",[str(self.a)]),confirmed=True)
        rows,warnings=self.s.all_history()
        self.assertFalse(warnings)
        self.assertEqual({r["scope"] for r in rows},{"Beta","Laboratorio"})
        self.assertEqual(len(self.s.history()),1)

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from gfs.gui import MainWindow,FolderDialog,HistoryDialog,W,STYLE,CHECKED,YES
    HAVE_QT=True
except ImportError:
    HAVE_QT=False

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class BetaGuiTests(BetaHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)

    def test_explicit_mode_tree_and_apply_restore(self):
        (self.a/"doc.txt").write_bytes(b"contenido GUI")
        child=self.b/"Subcarpeta";child.mkdir()
        (child/".directory").write_bytes(b"[Desktop Entry]\nIcon=folder-green\n")
        studio=Studio(self.lab,self.profile)
        w=MainWindow(studio);self.addCleanup(w.close)
        w.show();self.app.processEvents()
        self.assertEqual(w.active_targets(),["."])
        with patch.object(W.QMessageBox,"question",return_value=YES):
            w.scope_button.click()
        self.assertEqual(studio.scope,"beta")
        self.assertEqual(w.active_targets(),[])
        self.assertFalse(w.apply_button.isEnabled())
        dlg=FolderDialog(studio,w)
        top=dlg.tree.topLevelItem(0)
        allowed={top.child(i).text(0):top.child(i) for i in range(top.childCount())}
        self.assertNotIn("GFS-PRUEBA",allowed)
        allowed[self.a.name].setSelected(True);allowed[self.b.name].setSelected(True)
        w.append_targets(dlg.selected())
        self.assertEqual(set(w.active_targets()),{self.a.name,self.b.name})
        with patch.object(w,"confirm",return_value=True),patch("gfs.gui.run_dialog",return_value=1):
            w.apply_button.click()
            self.assertTrue((self.a/".directory").exists())
            self.assertEqual(w.active_targets(),[])
            w.append_targets([self.a.name,self.b.name])
            w.restore_button.click()
        self.assertFalse((self.a/".directory").exists())
        self.assertEqual((self.a/"doc.txt").read_bytes(),b"contenido GUI")
        self.assertEqual((child/".directory").read_bytes(),b"[Desktop Entry]\nIcon=folder-green\n")
        history=HistoryDialog(studio,w)
        self.assertEqual(history.table.rowCount(),4)
        w.scope_button.click()
        self.assertEqual(studio.scope,"lab")
        self.assertEqual(w.active_targets(),["."])
