"""0.2: no leer, modificar ni recorrer contenidos en operaciones de icono."""
import hashlib
import json
import os
import stat
from pathlib import Path
from unittest.mock import patch

from test_beta import BetaHome, ASSET
from gfs import backend as b
from gfs.beta import BetaBackend,BetaJournal,_rename
from gfs.desktop_entry import parse
from gfs.ui_controller import Studio
from validar_contenido import create_bank,verify_bank,capture_tree,NAMES

def tree(path):
    fd=os.open(path,b.DIR_FLAGS|os.O_NOATIME)
    try:return capture_tree(fd)
    finally:os.close(fd)

class ContentTests(BetaHome):
    def populate(self,folder):
        nested=folder/"Subcarpeta";nested.mkdir()
        (folder/"informe ñ.txt").write_text("Documento ficticio\n")
        (folder/".oculto").write_bytes(b"oculto\x00\n")
        (folder/"image.png").write_bytes((Path(__file__).parent.parent/"assets/geofront-muestra.png").read_bytes())
        (nested/".directory").write_bytes(b"[Desktop Entry]\nIcon=folder-green\nComment=Subdir\n")
        (nested/"p.txt").write_bytes(b"contenido subcarpeta")
        (folder/"image.png").chmod(0o444)
        (folder/".oculto").chmod(0o640)
        os.setxattr(folder/"informe ñ.txt","user.test",b"conservar")
        os.setxattr(folder,"user.test",b"carpeta")
        os.utime(folder/"informe ñ.txt",ns=(1700000000000000000,1700000000123456789))
        # Captura inicial completa (solo archivos ficticios).
        return tree(folder)

    def test_hash_metadata_hidden_nested_and_original_dot(self):
        before=self.populate(self.a)
        dot=self.a/b.DOT
        original=b"\xef\xbb\xbf# comentario\r\n[Desktop Entry]\r\nIcon=folder-blue\r\nComment=original\r\n[Dolphin]\r\nViewMode=1\r\n"
        dot.write_bytes(original);dot.chmod(0o640)
        os.setxattr(dot,"user.test",b"original")
        os.utime(dot,ns=(1700000000000000000,1700000000123456789))
        attr=dot.stat()
        # Crear .directory modifica los tiempos del destino pero no sus otros attrs.
        before=tree(self.a)
        self.apply(self.a)
        self.assertEqual(tree(self.a),before)
        self.assertNotEqual(parse(dot.read_bytes()).icon,"folder-blue")
        self.restore(self.a,BetaBackend())
        after=dot.stat()
        self.assertEqual(after.st_mode,attr.st_mode)
        self.assertEqual((after.st_uid,after.st_gid,after.st_mtime_ns,after.st_atime_ns),(attr.st_uid,attr.st_gid,attr.st_mtime_ns,attr.st_atime_ns))
        self.assertEqual(os.getxattr(dot,"user.test"),b"original")
        self.assertEqual(dot.read_bytes(),original)
        self.assertEqual(tree(self.a),before)

    def test_local_bank_multiple_apply_restore_and_manifest_unchanged(self):
        bank=create_bank()
        manifest=bank/"manifest-contenido.json";raw=manifest.read_bytes()
        s=Studio(self.lab,self.profile);s.switch_mode("beta",confirmed=True)
        targets=[str(bank/name) for name in NAMES]
        self.assertEqual([x["status"] for x in s.execute(s.plan("apply",targets),confirmed=True)],["Aplicado"]*3)
        count,errors,warnings=verify_bank(bank,"aplicado")
        self.assertEqual(count,15);self.assertEqual(errors,[]);self.assertEqual(warnings,[])
        fresh=Studio(self.lab,self.profile);fresh.switch_mode("beta",confirmed=True)
        self.assertEqual([x["status"] for x in fresh.execute(fresh.plan("restore",targets),confirmed=True)],["Restaurado"]*3)
        count,errors,warnings=verify_bank(bank,"restaurado")
        self.assertEqual(count,15);self.assertEqual(errors,[]);self.assertEqual(warnings,[])
        self.assertEqual(manifest.read_bytes(),raw)
        self.assertEqual(len(fresh.history()),6)

    def test_normal_entries_change_after_selection_and_confirmation(self):
        self.populate(self.a)
        studio=Studio(self.lab,self.profile);studio.switch_mode("beta",confirmed=True)
        selected=studio.engine.inspect(self.a)
        extra=self.a/"nuevo.txt";extra.write_bytes(b"nuevo")
        (self.a/".oculto").rename(self.a/".oculto-renombrado")
        plan=studio.plan("apply",[str(self.a)],selected_revisions={selected["relative"]:selected["revision"]})
        self.assertNotIn("error",plan.entries[0])
        (self.a/"image.png").unlink() # modificación deliberada por usuario de pruebas
        after_change=tree(self.a)
        self.assertEqual(studio.execute(plan,confirmed=True)[0]["status"],"Aplicado")
        self.assertEqual(tree(self.a),after_change)
        restore=studio.plan("restore",[str(self.a)])
        extra.write_bytes(b"nuevo editado")
        (self.a/"otro.txt").write_text("otro")
        (self.a/"Subcarpeta"/"p.txt").rename(self.a/"Subcarpeta"/"renombrado.txt")
        after_change=tree(self.a)
        self.assertEqual(studio.execute(restore,confirmed=True)[0]["status"],"Restaurado")
        self.assertEqual(tree(self.a),after_change)
        self.assertFalse((self.a/b.DOT).exists())

    def test_content_changes_during_staging(self):
        self.populate(self.a)
        stage=b._stage
        addition=self.a/"archivo creado durante staging.txt"
        def stage_plus(fd,*args,**kwargs):
            result=stage(fd,*args,**kwargs)
            addition.write_bytes(b"creado externamente durante staging")
            return result
        with patch("gfs.beta.b._stage",side_effect=stage_plus):
            self.assertEqual(self.apply(self.a)["status"],"Aplicado")
        expected=tree(self.a)
        self.assertEqual(self.restore(self.a)["status"],"Restaurado")
        self.assertEqual(tree(self.a),expected)

    def test_content_added_during_exchange(self):
        self.populate(self.a)
        dot=self.a/b.DOT;original=b"[Desktop Entry]\nIcon=folder-blue\n";dot.write_bytes(original)
        extra=self.a/"creado durante exchange"
        def race(fd,src,dst,flags):
            extra.write_bytes(b"contenido ajeno")
            _rename(fd,src,dst,flags)
        with patch("gfs.beta._rename",side_effect=race):
            self.assertEqual(self.apply(self.a)["status"],"Aplicado")
        expected=tree(self.a)
        self.restore(self.a)
        self.assertEqual(dot.read_bytes(),original)
        self.assertEqual(tree(self.a),expected)

    def test_content_changes_between_ready_and_recovery(self):
        self.populate(self.a)
        dot=self.a/b.DOT;original=b"[Desktop Entry]\nIcon=folder-blue\n";dot.write_bytes(original)
        def interrupted(fd,src,dst,flags):
            _rename(fd,src,dst,flags)
            raise OSError("reinicio tras intercambio")
        with patch("gfs.beta._rename",side_effect=interrupted):
            with self.assertRaises(b.Pending):self.apply(self.a)
        (self.a/"añadido después de interrupción").write_text("no tocar")
        (self.a/"informe ñ.txt").rename(self.a/"informe renombrado.txt")
        # No se debe incorporar el temporal a la comparación de contenido.
        backup_temp=next(self.a.glob(".gfs-*.tmp"))
        expected={k:v for k,v in tree(self.a).items() if k!=backup_temp.name}
        fresh=BetaBackend()
        self.assertEqual(fresh.recover()[0]["status"],"Applied")
        self.assertFalse(backup_temp.exists())
        self.assertEqual(tree(self.a),expected)
        self.restore(self.a,fresh)
        self.assertEqual(dot.read_bytes(),original)
        self.assertEqual(tree(self.a),expected)

    def test_recover_intent_after_file_added(self):
        self.populate(self.a)
        with patch.object(BetaJournal,"backup",side_effect=OSError("interrupción antes de stage")):
            with self.assertRaises(b.Pending):self.apply(self.a)
        (self.a/"añadido").write_bytes(b"conservar")
        expected=tree(self.a)
        self.assertEqual(BetaBackend().recover()[0]["status"],"Aborted")
        self.assertEqual(tree(self.a),expected)
        self.assertFalse((self.a/b.DOT).exists())

    def test_pending_restoration_after_file_added(self):
        self.populate(self.a)
        self.apply(self.a)
        def interrupted(fd,src,dst,flags):
            _rename(fd,src,dst,flags)
            raise OSError("reinicio tras traslado")
        with patch("gfs.beta._rename",side_effect=interrupted):
            with self.assertRaises(b.Pending):self.restore(self.a)
        (self.a/"nuevo").write_bytes("datos añadidos".encode())
        temp=next(self.a.glob(".gfs-*.tmp"))
        expected={k:v for k,v in tree(self.a).items() if k!=temp.name}
        self.assertEqual(BetaBackend().recover()[0]["status"],"Restored")
        self.assertEqual(tree(self.a),expected)
        self.assertFalse((self.a/b.DOT).exists())

    def test_external_dot_change_still_blocks_even_after_content_change(self):
        self.populate(self.a);self.apply(self.a)
        (self.a/"nuevo").write_bytes("contenido válido".encode())
        dot=self.a/b.DOT
        dot.write_bytes(b"[Desktop Entry]\nIcon=folder-red\nComment=ajeno\n")
        expected=tree(self.a);external=dot.read_bytes()
        with self.assertRaises(b.Conflict):self.engine.inspect(self.a)
        self.assertEqual(dot.read_bytes(),external)
        self.assertEqual(tree(self.a),expected)

    def test_same_bytes_dot_replacement_still_blocks(self):
        self.populate(self.a);self.apply(self.a)
        dot=self.a/b.DOT;old=dot.read_bytes()
        dot.rename(self.a/"icono desplazado.txt")
        dot.write_bytes(old)
        expected=tree(self.a)
        with self.assertRaises(b.Conflict):self.engine.inspect(self.a)
        self.assertEqual(tree(self.a),expected)
        self.assertEqual(dot.read_bytes(),old)

    def test_folder_xattr_change_still_blocks(self):
        self.populate(self.a);self.apply(self.a)
        (self.a/"nuevo").write_bytes(b"contenido")
        os.setxattr(self.a,"user.test",b"cambiado")
        with self.assertRaises(b.Conflict):self.engine.inspect(self.a)

    def test_content_symlinks_hardlinks_fifo_untraversed(self):
        self.populate(self.a)
        outside=self.home/"No seleccionar";outside.mkdir()
        outside_file=outside/"protegido.txt";outside_file.write_bytes(b"fuera")
        (self.a/"enlace externo").symlink_to(outside,target_is_directory=True)
        (self.a/"enlace roto").symlink_to("/no-existe-geofront")
        os.link(outside_file,self.a/"enlace duro")
        os.mkfifo(self.a/"pipe")
        expected=tree(self.a);external=tree(outside)
        self.apply(self.a);self.restore(self.a)
        self.assertEqual(tree(self.a),expected)
        self.assertEqual(tree(outside),external)
        self.assertFalse((outside/b.DOT).exists())
        with self.assertRaises(OSError):self.engine.inspect(self.a/"enlace externo")

    def test_application_does_not_open_any_content_entry(self):
        self.populate(self.a)
        real_open=os.open;real_scan=os.scandir
        targetino=self.a.stat().st_ino;subino=(self.a/"Subcarpeta").stat().st_ino
        def guarded_open(name,*args,**kwargs):
            fd=kwargs.get("dir_fd")
            if fd is not None and os.fstat(fd).st_ino in (targetino,subino):
                self.assertIn(os.fstat(fd).st_ino,(targetino,))
                self.assertTrue(str(name)==b.DOT or b.TEMP_RX.fullmatch(str(name)),str(name))
            return real_open(name,*args,**kwargs)
        def guarded_scan(fd):
            if isinstance(fd,int):
                self.assertNotEqual(os.fstat(fd).st_ino,subino)
            return real_scan(fd)
        with patch("os.open",side_effect=guarded_open),patch("os.scandir",side_effect=guarded_scan):
            self.apply(self.a);self.restore(self.a)

    def test_orphan_reserved_temp_never_deleted(self):
        self.populate(self.a)
        temp=self.a/(".gfs-"+"a"*32+".tmp");temp.write_bytes(b"archivo ajeno")
        expected=tree(self.a)
        with self.assertRaises(b.Conflict):self.engine.inspect(self.a)
        self.assertEqual(tree(self.a),expected)
        self.assertFalse((self.a/b.DOT).exists())

    def test_foreign_staging_replacement_preserved_on_error(self):
        self.populate(self.a)
        fd=os.open(self.a,b.DIR_FLAGS)
        try:
            name=".gfs-"+"b"*32+".tmp";foreign=self.a/"mi archivo.txt";foreign.write_bytes(b"no borrar")
            def swapped(f,data):
                os.replace(foreign,self.a/name)
                raise OSError("entrada desplazada durante staging")
            with patch("gfs.backend._write_all",side_effect=swapped):
                with self.assertRaises(OSError):b._stage(fd,name,b"icono",None,restore_times=False)
            self.assertEqual((self.a/name).read_bytes(),b"no borrar")
            self.assertFalse((self.a/b.DOT).exists())
        finally:os.close(fd)

    def test_device_57_58_with_populated_destinations(self):
        self.populate(self.a);self.populate(self.b)
        device=57
        def transient(st):return [device,st.st_ino]
        with patch("gfs.backend._identity",side_effect=transient):
            self.apply(self.a);self.apply(self.b)
            device=58
            (self.a/"creado tras reiniciar").write_bytes(b"nuevo")
            first=tree(self.a);second=tree(self.b)
            fresh=BetaBackend()
            self.restore(self.a,fresh);self.restore(self.b,fresh)
            self.assertEqual(tree(self.a),first);self.assertEqual(tree(self.b),second)

    def test_explicit_parent_child_selection_not_recursive(self):
        parent=self.a;self.populate(parent);child=parent/"Subcarpeta"
        other=child/"Nieto";other.mkdir();(other/"otro.txt").write_text("nieto")
        s=Studio(self.lab,self.profile);s.switch_mode("beta",confirmed=True)
        self.assertEqual([x["status"] for x in s.execute(s.plan("apply",[str(parent),str(child)]),confirmed=True)],["Aplicado"]*2)
        self.assertTrue((parent/b.DOT).exists());self.assertNotEqual(parse((child/b.DOT).read_bytes()).icon,"folder-green")
        self.assertFalse((other/b.DOT).exists())
        self.assertEqual([x["status"] for x in s.execute(s.plan("restore",[str(parent),str(child)]),confirmed=True)],["Restaurado"]*2)
        self.assertEqual(parse((child/b.DOT).read_bytes()).icon,"folder-green")
        self.assertFalse((other/b.DOT).exists())

    def test_lab_contents_unchanged(self):
        child=self.lab/"Documentos";child.mkdir()
        expected=self.populate(child)
        lab=b.LabBackend(self.lab)
        self.assertEqual(lab.apply(child,"folder-red")["status"],"Aplicado")
        self.assertEqual(tree(child),expected)
        self.assertEqual(lab.restore(child)["status"],"Restaurado")
        self.assertEqual(tree(child),expected)

    def test_new_dot_mountpoint_blocks(self):
        self.populate(self.a)
        dot=self.a/b.DOT;original=b"[Desktop Entry]\nIcon=folder-blue\n";dot.write_bytes(original)
        same=b._same_mount
        def protected(x,y):
            if stat.S_ISREG(os.fstat(y).st_mode):raise b.GFSError("Montaje de archivo no permitido")
            return same(x,y)
        with patch("gfs.backend._same_mount",side_effect=protected):
            with self.assertRaises(b.GFSError):self.engine.inspect(self.a)
        self.assertEqual(dot.read_bytes(),original)

    def test_bank_detects_actual_content_edit(self):
        bank=create_bank()
        (bank/NAMES[0]/"Documento ficticio.txt").write_text("alterado")
        _,errors,_=verify_bank(bank,"restaurado")
        self.assertTrue(any("Documento ficticio.txt" in msg for msg in errors))

    def test_move_or_replace_populated_folder_still_blocks(self):
        self.populate(self.a);self.apply(self.a)
        moved=self.home/"Movida con contenido"
        self.a.rename(moved)
        self.a.mkdir()
        (self.a/"archivo nuevo").write_bytes(b"distinto")
        moved_contents=tree(moved);replacement=tree(self.a)
        for target in (moved,self.a):
            with self.assertRaises(b.Conflict):self.engine.inspect(target)
        self.assertEqual(tree(moved),moved_contents)
        self.assertEqual(tree(self.a),replacement)
        self.assertFalse((self.a/b.DOT).exists())

    def test_external_dot_permissions_or_xattrs_still_block(self):
        self.populate(self.a)
        self.apply(self.a)
        dot=self.a/b.DOT;dot.chmod(0o640)
        with self.assertRaises(b.Conflict):self.engine.inspect(self.a)
        # Una segunda carpeta comprueba xattrs, independientemente de chmod.
        self.populate(self.b);self.apply(self.b)
        os.setxattr(self.b/b.DOT,"user.externo",b"modificado")
        with self.assertRaises(b.Conflict):self.engine.inspect(self.b)

    def test_unknown_recovery_temp_with_content_fails_closed(self):
        self.populate(self.a);dot=self.a/b.DOT
        dot.write_bytes(b"[Desktop Entry]\nIcon=folder-blue\n")
        with patch("gfs.beta._rename",side_effect=OSError("interrupción antes de intercambio")):
            with self.assertRaises(b.Pending):self.apply(self.a)
        temp=next(self.a.glob(".gfs-*.tmp"))
        temp.unlink();temp.write_bytes(b"archivo ajeno bajo el nombre temporal")
        expected=tree(self.a);old=dot.read_bytes()
        self.assertEqual(BetaBackend().recover()[0]["status"],"Conflict")
        self.assertEqual(tree(self.a),expected);self.assertEqual(dot.read_bytes(),old)
