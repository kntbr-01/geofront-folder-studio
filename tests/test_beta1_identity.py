"""Regresiones del reinicio: dispositivo 57 -> 58, sin cambiar objeto real."""
import copy
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

from test_beta import BetaHome, ASSET
from gfs import backend as b
from gfs.beta import BetaBackend, _backup_data, _rename
from gfs.identity import stable
from gfs.migration import migrate
from gfs.profile import encode

def strip_stable(value):
    if isinstance(value, dict):
        return {k:strip_stable(v) for k,v in value.items() if k not in ("stable_id","folder_stable","root_stable")}
    if isinstance(value,list):
        return [strip_stable(v) for v in value]
    return value

class DeviceReboot(BetaHome):
    def setUp(self):
        super().setUp()
        self.device=57
        rootino=self.home.stat().st_ino
        def ephemeral(st):
            return [self.device,257 if st.st_ino==rootino else st.st_ino]
        p=patch("gfs.backend._identity",side_effect=ephemeral)
        p.start();self.addCleanup(p.stop)
        self.c=self.home/"GFS Beta C";self.c.mkdir()

    def legacy(self,engine=None):
        """Fixture con forma y bytes de v1: sin identificadores añadidos.
        Los respaldos se generan con el serializador original de Beta.
        """
        engine=engine or self.engine
        state=engine.state if isinstance(engine,BetaBackend) else engine.root/b.STATE
        filename=state/b.JOURNAL
        d=strip_stable(json.loads(filename.read_text()))
        d["schema"]=1
        raw=encode(d)
        filename.write_bytes(raw)
        if isinstance(engine,BetaBackend):
            for op in d["operations"]:
                (state/("backup-"+op["id"]+".json")).write_bytes(_backup_data(op))
        return raw, {x.name:x.read_bytes() for x in state.glob("backup-*.json")}

    def three(self):
        (self.b/".directory").write_bytes(b"[Desktop Entry]\nIcon=folder-blue\nComment=Prueba GEOFRONT\n")
        original=(self.b/".directory").read_bytes()
        for folder in (self.a,self.b,self.c):
            self.apply(folder)
        return original

    def test_exact_57_58_with_new_journal_restore_three(self):
        original=self.three()
        self.assertEqual(self.journal()["root_id"],[57,257])
        self.device=58
        fresh=BetaBackend()
        with fresh._root() as fd:
            self.assertEqual(b._identity(os.fstat(fd)),[58,257])
        self.assertEqual(len(fresh.history()),3)
        self.assertTrue(all(x["location"]=="En ruta" for x in fresh.history()))
        for folder in (self.a,self.b,self.c):
            self.assertEqual(self.restore(folder,fresh)["status"],"Restaurado")
        self.assertFalse((self.a/".directory").exists())
        self.assertEqual((self.b/".directory").read_bytes(),original)
        self.assertFalse((self.c/".directory").exists())
        self.assertEqual(len(fresh.history()),6)
        self.assertEqual(len(list(fresh.state.glob("backup-*.json"))),6)

    def test_legacy_migration_exact_57_58_and_three_originals(self):
        original=self.three()
        raw,backups=self.legacy()
        dots={x:(x/".directory").read_bytes() for x in (self.a,self.b,self.c)}
        self.device=58
        fresh=BetaBackend()
        with self.assertRaisesRegex(b.GFSError,"revisión explícita"):
            fresh.inspect(self.a)
        report=migrate(fresh)
        self.assertEqual(report["old_root"],[57,257])
        self.assertEqual(report["current_root"],[58,257])
        self.assertEqual(len(report["folders"]),3)
        self.assertTrue(all(x["activo"] for x in report["folders"]))
        self.assertEqual((fresh.state/b.JOURNAL).read_bytes(),raw)
        with self.assertRaises(b.Conflict):
            migrate(fresh,"incorrecto")
        confirmation=migrate(fresh, report["token"])
        self.assertIn("Migrado",confirmation["status"])
        self.assertEqual((fresh.state/confirmation["archive"]).read_bytes(),raw)
        self.assertEqual(self.journal()["root_id"],[57,257])
        self.assertEqual(self.journal()["operations"],json.loads(raw)["operations"])
        for x,data in dots.items():
            self.assertEqual((x/".directory").read_bytes(),data)
        self.assertEqual({name:(fresh.state/name).read_bytes() for name in backups},backups)
        # Nuevo arranque simulado después de migrar, sin volver a migrar.
        self.device=59
        fresh=BetaBackend()
        for x in dots:
            self.restore(x,fresh)
        self.assertEqual((self.b/".directory").read_bytes(),original)
        self.assertFalse((self.a/".directory").exists())
        self.assertFalse((self.c/".directory").exists())
        self.assertEqual(len(fresh.history()),6)
        self.assertEqual({name:(fresh.state/name).read_bytes() for name in backups},backups)

    def test_legacy_changed_dot_blocks_migration(self):
        self.three();raw,backups=self.legacy()
        with (self.a/".directory").open("ab") as f:f.write(b"Comment=ajeno\n")
        self.device=58
        with self.assertRaises(b.Conflict):
            migrate(BetaBackend())
        self.assertEqual((self.engine.state/b.JOURNAL).read_bytes(),raw)
        self.assertEqual({name:(self.engine.state/name).read_bytes() for name in backups},backups)

    def test_legacy_moved_replaced_or_renamed_blocks_migration(self):
        self.three();raw,_=self.legacy()
        self.a.rename(self.home/"Renombrada")
        self.a.mkdir()
        (self.a/".directory").write_bytes((self.home/"Renombrada"/".directory").read_bytes())
        self.device=58
        with self.assertRaises(b.Conflict):
            migrate(BetaBackend())
        self.assertEqual((self.engine.state/b.JOURNAL).read_bytes(),raw)

    def test_legacy_tampered_backup_blocks_migration(self):
        self.three();raw,backups=self.legacy()
        file=self.engine.state/next(iter(backups))
        file.write_bytes(b"{}")
        self.device=58
        with self.assertRaisesRegex(b.GFSError,"Respaldo Beta alterado"):
            migrate(BetaBackend())
        self.assertEqual((self.engine.state/b.JOURNAL).read_bytes(),raw)

    def test_confirm_rechecks_evidence(self):
        self.three();raw,_=self.legacy();self.device=58
        plan=migrate(BetaBackend())
        self.c.chmod(0o750)
        with self.assertRaises(b.Conflict):
            migrate(BetaBackend(),plan["token"])
        self.assertEqual((self.engine.state/b.JOURNAL).read_bytes(),raw)

    def test_move_rename_and_replacement_after_reboot(self):
        self.three();self.device=58
        moved=self.home/"Renombrada";self.a.rename(moved)
        self.a.mkdir()
        fresh=BetaBackend()
        for path in (moved,self.a):
            with self.assertRaises(b.Conflict):
                fresh.inspect(path)
        # move to another parent, no automatic follow
        moved2=self.nested/"Movida";self.b.rename(moved2)
        with self.assertRaises(b.Conflict):
            fresh.inspect(moved2)
        self.assertEqual([x["location"] for x in fresh.history()][:2],["Ausente, movida o no verificable"]*2)

    def test_revision_is_transient_even_for_same_object(self):
        plan=self.engine.inspect(self.a,ASSET)
        self.device=58
        with self.assertRaises(b.Conflict):
            self.engine.apply(self.a,ASSET,expected_revision=plan["revision"],expected_icon=plan["proposed"])
        self.assertFalse((self.a/".directory").exists())

    def test_pending_exchange_recovery_across_device_change(self):
        (self.a/".directory").write_bytes(b"[Desktop Entry]\nIcon=folder-blue\n")
        def interrupted(fd,src,dst,flags):
            _rename(fd,src,dst,flags)
            raise OSError("reinicio tras intercambio")
        with patch("gfs.beta._rename",side_effect=interrupted):
            with self.assertRaises(b.Pending):
                self.apply(self.a)
        self.device=58
        fresh=BetaBackend()
        self.assertEqual(fresh.recover()[0]["status"],"Applied")
        self.assertEqual(self.restore(self.a,fresh)["status"],"Restaurado")
        self.assertEqual((self.a/".directory").read_bytes(),b"[Desktop Entry]\nIcon=folder-blue\n")

    def test_interrupted_legacy_is_not_guessed(self):
        (self.a/".directory").write_bytes(b"[Desktop Entry]\nIcon=folder-blue\n")
        with patch("gfs.beta._rename",side_effect=OSError("interrupción")):
            with self.assertRaises(b.Pending):
                self.apply(self.a)
        raw,_=self.legacy();self.device=58
        with self.assertRaisesRegex(b.Conflict,"pendiente"):
            migrate(BetaBackend())
        self.assertEqual((self.engine.state/b.JOURNAL).read_bytes(),raw)

    def test_lab_migration_and_reboot(self):
        lab=b.LabBackend(self.lab)
        folder=self.lab/"pruebas";folder.mkdir()
        initial=b"[Desktop Entry]\nIcon=folder-blue\nComment=Lab\n"
        (folder/".directory").write_bytes(initial)
        lab.apply(folder,"folder-red")
        raw,_=self.legacy(lab)
        self.device=58
        with self.assertRaises(b.GFSError):
            lab.history()
        review=migrate(lab)
        migrate(lab,review["token"])
        self.assertEqual((self.lab/b.STATE/review["archive"]).read_bytes(),raw)
        self.assertEqual(lab.restore(folder)["status"],"Restaurado")
        self.assertEqual((folder/".directory").read_bytes(),initial)
        self.device=59
        lab.apply(folder,"folder-green")
        folder.rename(self.lab/"Renombrada")
        with self.assertRaises(b.Conflict):
            lab.apply(self.lab/"Renombrada","folder-red")

    def test_btrfs_uuid_subvolume_and_generation_differ(self):
        # Ejercita el proveedor Btrfs real con ioctl simulado; no depende de
        # disponer de un disco Btrfs o privilegios para montarlo.
        import struct
        fsid=bytes.fromhex("1234567890abcdef1234567890abcdef")
        state={"fsid":fsid,"tree":256,"generation":1}
        def ioctl(fd,request,buf,mutate):
            from gfs.identity import FS_INFO,INO_LOOKUP
            if request==FS_INFO:
                buf[16:32]=state["fsid"]
            elif request==INO_LOOKUP:
                self.assertEqual(struct.unpack_from("=QQ",buf),(0,256))
                struct.pack_into("=Q",buf,0,state["tree"])
            else:
                self.fail("ioctl desconocido")
            return 0
        fd=os.open(self.a,b.DIR_FLAGS)
        try:
            with patch("gfs.identity.filesystem",return_value="btrfs"),patch("gfs.identity.fcntl.ioctl",side_effect=ioctl),patch("gfs.identity.handle",side_effect=lambda fd:[1,format(state["generation"],"08x")]):
                first=stable(fd)
                self.device=58
                self.assertEqual(stable(fd),first)
                state["tree"]=257
                self.assertNotEqual(stable(fd),first)
                state["tree"]=256;state["fsid"]=bytes.fromhex("2234567890abcdef1234567890abcdef")
                self.assertNotEqual(stable(fd),first)
                state["fsid"]=fsid;state["generation"]=2
                self.assertNotEqual(stable(fd),first)
        finally:
            os.close(fd)

    def test_migrated_history_blocks_moved_destination(self):
        self.three();self.legacy();self.device=58
        plan=migrate(BetaBackend());migrate(BetaBackend(),plan["token"])
        moved=self.home/"Otra ubicación";self.a.rename(moved)
        self.a.mkdir()
        for path in (self.a,moved):
            with self.assertRaises(b.Conflict):
                BetaBackend().inspect(path)

    def test_migrated_archive_is_required_and_immutable(self):
        self.three();raw,_=self.legacy();self.device=58
        plan=migrate(BetaBackend());migrate(BetaBackend(),plan["token"])
        archive=self.engine.state/plan["archive"]
        archive.write_bytes(raw+b" ")
        with self.assertRaisesRegex(b.GFSError,"Copia histórica alterada"):
            BetaBackend().inspect(self.a)

    def test_pending_link_recovery_after_device_change(self):
        real_unlink=os.unlink
        def stop_after_link(name,*args,**kwargs):
            if b.TEMP_RX.fullmatch(str(name)) and (self.a/".directory").exists():
                raise OSError("reinicio tras link")
            return real_unlink(name,*args,**kwargs)
        with patch("gfs.beta.os.unlink",side_effect=stop_after_link):
            with self.assertRaises(b.Pending):
                self.apply(self.a)
        self.device=58
        fresh=BetaBackend()
        self.assertEqual(fresh.recover()[0]["status"],"Applied")
        self.restore(self.a,fresh)
        self.assertFalse((self.a/".directory").exists())

    def test_root_stable_identity_change_blocks_even_same_raw_device(self):
        self.three()
        real_stable=b._stable
        root=self.home.stat().st_ino
        def replaced(fd):
            val=real_stable(fd)
            if os.fstat(fd).st_ino==root:
                val={**val,"fsid":"other-volume"}
            return val
        with patch("gfs.backend._stable",side_effect=replaced):
            with self.assertRaisesRegex(b.GFSError,"identidad persistente"):
                BetaBackend().inspect(self.a)
