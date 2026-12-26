"""Escenario de Kubuntu: permisos reales, cuentas verificadas mediante fixture.
No se alteran cuentas, ACL ni permisos fuera de hogares temporales.
"""
import errno
import os
from pathlib import Path
import stat
import hashlib
import unittest
from unittest.mock import patch

import installer
from gfs import xdg_permissions as perm
from gfs.backend import GFSError, LabBackend
from gfs.beta import BetaBackend
from gfs.context_menu import verify_local
from gfs.profile import Profile
from gfs.ui_controller import Studio
from gfs.xdg import APP, base
from test_xdg_051 import KubuntuHome, user, create_test_acl

def mode(path):
    return stat.S_IMODE(path.stat().st_mode)

def fingerprints(paths):
    return {p:(p.stat().st_ino,mode(p),p.stat().st_uid,p.stat().st_gid,
               p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths}

class Kubuntu052(KubuntuHome):
    def setUp(self):
        super().setUp()
        desktop=self.home/"Escritorio"
        desktop.mkdir(mode=0o755)
        self.source.rename(desktop/"GEOFRONT 1.0.0")
        self.source=desktop/"GEOFRONT 1.0.0"
        self.source.chmod(0o775)
        for path in self.source.rglob("*"):
            path.chmod(0o775 if path.is_dir() or path.suffix==".sh" else 0o664)
        self.package_modes={p:mode(p) for p in [desktop,self.source,*self.source.rglob("*")]}

    def folder(self,parent,name):
        p=parent/name;p.mkdir()
        self.assertEqual(mode(p),0o775)
        return p

    def assert_package_unchanged(self):
        self.assertEqual({p:mode(p) for p in self.package_modes},self.package_modes)

    def test_complete_install_first_use_dolphin_restore_reinstall(self):
        with self.fixture.patch(credentials=False):
            self.assertFalse(installer.status()["installed"])
            self.assertTrue(installer.manifest(self.source)[1])
            installer.install(self.source)
            self.assertTrue(installer.status()["installed"])
            p=installer.paths()[1]
            for obj in [p,*p.rglob("*")]:
                self.assertEqual(mode(obj)&0o077,0,obj)
            s=Studio(self.root,Profile())
            self.assertEqual(s.all_history()[0],[])
            key=s.save_named_current("Kubuntu · Ámbar");s.profile.set_favorite(key,True)
            lab=self.folder(self.root,"Laboratorio ñ")
            beta=self.folder(self.home,"Álbum de ensayo")
            nested=self.folder(beta,"Documentos")
            second=self.folder(self.home,"Prueba con espacios")
            docs=[lab/"ficticio.txt",beta/"prueba.txt",nested/"imagen.png",second/".oculto"]
            for i,f in enumerate(docs):
                f.write_bytes(bytes([65+i])*30)
                self.assertEqual(mode(f),0o664)
            original=beta/".directory"
            raw=b"[Desktop Entry]\nIcon=folder-blue\nComment=original\n"
            original.write_bytes(raw)
            self.assertEqual(mode(original),0o664)
            os.setxattr(original,"user.gfs-test",b"conservar")
            before=fingerprints(docs)
            for targets in ([lab],[beta,second]):
                entries=s.prepare_dolphin([x.as_uri() for x in targets],confirmed=True)
                self.assertEqual(len(entries),len(targets))
                self.assertEqual(original.read_bytes(),raw)
                result=s.execute(s.plan("apply",[str(x) for x in targets]),confirmed=True)
                self.assertEqual([x["status"] for x in result],["Aplicado"]*len(targets))
                self.assertFalse((nested/".directory").exists())
                s=Studio(self.root,Profile())
                s.prepare_dolphin([str(x) for x in targets],confirmed=True)
                result=s.execute(s.plan("restore",[str(x) for x in targets]),confirmed=True)
                self.assertEqual([x["status"] for x in result],["Restaurado"]*len(targets))
            self.assertEqual(original.read_bytes(),raw)
            self.assertEqual(mode(original),0o664)
            self.assertEqual(os.getxattr(original,"user.gfs-test"),b"conservar")
            self.assertFalse((lab/".directory").exists())
            self.assertFalse((second/".directory").exists())
            self.assertEqual(fingerprints(docs),before)
            self.assertEqual([mode(x) for x in (lab,beta,nested,second)],[0o775]*4)
            self.assertEqual(len(s.all_history()[0]),6)
            installer.menu_uninstall();self.assertFalse(installer.status()["dolphin"])
            installer.menu_install();self.assertTrue(installer.status()["dolphin"])
            installer.uninstall();self.assertFalse(installer.status()["installed"])
            installer.install(self.source);self.assertTrue(installer.status()["installed"])
            self.assertEqual(len(Studio(self.root,Profile()).all_history()[0]),6)
            self.assertEqual(Profile().library_entries(favorites_only=True)[0][0],key)
            for kind in ("data","state","config"):
                self.assertEqual(mode(base(kind)/APP),0o700)
        self.assert_original_modes()
        self.assert_package_unchanged()

    def source_rejected(self,path,expected):
        before=mode(path)
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(GFSError,expected):installer.manifest(self.source)
        self.assertEqual(mode(path),before)
        self.assertFalse(installer.paths()[1].exists())

    def test_shared_group_package_root(self):
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        self.source_rejected(self.source,"grupo con escritura sea privado")

    def test_shared_group_package_ancestor(self):
        self.source.parent.chmod(0o775)
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        self.source_rejected(self.source.parent,"Escritorio")

    def test_shared_group_intermediate_package_directory(self):
        self.source.chmod(0o755)
        (self.source/"MANIFEST.sha256").chmod(0o644)
        # Allow all files and other dirs except the one under test.
        for p in self.source.rglob("*"):
            if p!=self.source/"gfs":p.chmod(0o755 if p.is_dir() else 0o644)
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        self.source_rejected(self.source/"gfs","gfs.*grupo con escritura")

    def test_shared_group_file_only(self):
        for p in [self.source,*self.source.rglob("*")]:
            p.chmod(0o755 if p.is_dir() else 0o644)
        file=self.source/"iniciar.sh";file.chmod(0o775)
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        self.source_rejected(file,"iniciar.sh.*grupo con escritura")

    def test_shared_group_manifest_only(self):
        self.source.chmod(0o755)
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        self.source_rejected(self.source/"MANIFEST.sha256","MANIFEST.sha256.*grupo con escritura")

    def test_world_writable_package_file(self):
        p=self.source/"iniciar.sh";p.chmod(0o777)
        self.source_rejected(p,r"o\+w")

    def test_world_writable_package_ancestor(self):
        p=self.source.parent;p.chmod(0o777)
        self.source_rejected(p,r"o\+w")

    def test_acl_package_intermediate(self):
        p=self.source/"gfs";create_test_acl(p,"system.posix_acl_default")
        self.source_rejected(p,"ACL")

    def test_acl_package_file(self):
        p=self.source/"iniciar.sh";create_test_acl(p,"system.posix_acl_access")
        self.source_rejected(p,"ACL")

    def test_ambiguous_group_package(self):
        self.fixture.nss="passwd: files ldap\ngroup: files ldap\n"
        self.source_rejected(self.source,"grupo con escritura")

    def test_manifest_still_checked_if_group_is_private(self):
        p=self.source/"iniciar.sh";p.write_text("alterado")
        self.source_rejected(p,"Paquete alterado")

    def test_program_private_directory_not_relaxed(self):
        with self.fixture.patch(credentials=False):
            installer.install(self.source)
            p=installer.paths()[1]/"gfs";p.chmod(0o775)
            with self.assertRaisesRegex(GFSError,"datos internos"):installer.status()
            with self.assertRaises(GFSError):installer.uninstall()
            self.assertEqual(mode(p),0o775)

    def test_program_private_file_not_relaxed(self):
        with self.fixture.patch(credentials=False):
            installer.install(self.source)
            p=installer.paths()[1]/"iniciar.sh";p.chmod(0o775)
            with self.assertRaisesRegex(GFSError,"datos internos"):installer.status()
            with self.assertRaises(GFSError):installer.uninstall()
            self.assertEqual(mode(p),0o775)

    def test_home_group_private_allowed_for_beta(self):
        self.home.chmod(0o775)
        p=self.folder(self.home,"Beta")
        with self.fixture.patch(credentials=False):
            self.assertTrue(BetaBackend().can_select(str(p)))
            self.assertEqual(verify_local(p),[p.stat().st_dev,p.stat().st_ino])

    def test_shared_ordinary_target_all_three_routes(self):
        self.root.mkdir(mode=0o700)
        lab=self.folder(self.root,"Lab");beta=self.folder(self.home,"Beta")
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(GFSError,"grupo con escritura"):LabBackend(self.root).inspect(str(lab))
            self.assertFalse(BetaBackend().can_select(str(beta)))
            for p in (lab,beta):
                with self.assertRaisesRegex(GFSError,"grupo con escritura"):verify_local(p)
                self.assertFalse((p/".directory").exists())

    def test_target_acl_and_world_write_remain_denied(self):
        self.root.mkdir(mode=0o700)
        lab=self.folder(self.root,"Lab");beta=self.folder(self.home,"Beta")
        create_test_acl(lab,"system.posix_acl_default");beta.chmod(0o777)
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(GFSError,"ACL"):LabBackend(self.root).inspect(str(lab))
            self.assertFalse(BetaBackend().can_select(str(beta)))
            with self.assertRaisesRegex(GFSError,"ACL"):verify_local(lab)
            with self.assertRaisesRegex(GFSError,r"o\+w"):verify_local(beta)

    def test_existing_metadata_shared_group_refused_without_rewriting(self):
        self.root.mkdir(mode=0o700)
        dot=self.root/".directory";dot.write_text("[Desktop Entry]\nComment=original\n")
        before=fingerprints([dot])
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(GFSError,"grupo con escritura"):LabBackend(self.root).apply(None,"folder-blue")
        self.assertEqual(fingerprints([dot]),before)

    def test_existing_metadata_acl_refused_without_rewriting(self):
        self.root.mkdir(mode=0o700)
        dot=self.root/".directory";dot.write_text("[Desktop Entry]\nComment=original\n")
        create_test_acl(dot,"system.posix_acl_access")
        before=fingerprints([dot])
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(GFSError,"ACL"):LabBackend(self.root).apply(None,"folder-blue")
        self.assertEqual(fingerprints([dot]),before)

    def test_group_revoked_after_plan_blocks_batch(self):
        with self.fixture.patch(credentials=False):
            installer.install(self.source)
            p=self.folder(self.home,"Primera");q=self.folder(self.home,"Segunda")
            s=Studio(self.root,Profile());s.switch_mode("beta",confirmed=True)
            plan=s.plan("apply",[str(p),str(q)])
            self.fixture.users.append(user("otra",1310,self.fixture.gid))
            result=s.execute(plan,confirmed=True)
            self.assertEqual([x["status"] for x in result],["Omitido","Omitido"])
            self.assertFalse((p/".directory").exists());self.assertFalse((q/".directory").exists())

    def test_package_outside_home_refused(self):
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(GFSError,"fuera de HOME"):
                installer.manifest(self.home.parent)

    def test_group_revoked_during_manifest_rechecked(self):
        # Even if the only group-writable file comes first, its proof is
        # not treated as durable at the end of the manifest pass.
        for p in [self.source,*self.source.rglob("*")]:
            p.chmod(0o755 if p.is_dir() else 0o644)
        (self.source/"MANIFEST.sha256").chmod(0o664)
        regular=installer.regular
        def read(path,*args,**kwargs):
            result=regular(path,*args,**kwargs)
            if Path(path).name=="MANIFEST.sha256":
                self.fixture.users.append(user("otra",1310,self.fixture.gid))
            return result
        with self.fixture.patch(credentials=False),patch.object(installer,"regular",side_effect=read):
            with self.assertRaisesRegex(GFSError,"Ya no se demuestra"):
                installer.manifest(self.source)
        self.assertFalse(installer.paths()[1].exists())

    def test_internal_parent_private_even_for_private_group(self):
        with self.fixture.patch(credentials=False):
            installer.install(self.source)
            program=installer.paths()[1]
            program.parent.chmod(0o775)
            with self.assertRaisesRegex(GFSError,"datos internos"):
                installer.regular(program/"MANIFEST.sha256",source=program,private=True)
            with self.assertRaises(GFSError):installer.uninstall()

    def test_private_journal_directory_with_default_acl(self):
        from gfs.backend import STATE
        with self.fixture.patch(credentials=False):
            installer.install(self.source)
            engine=LabBackend(self.root)
            engine.apply(None,"folder-blue")
            state=self.root/STATE
            create_test_acl(state,"system.posix_acl_default")
            self.assertEqual(mode(state),0o700)
            raw=(self.root/".directory").read_bytes()
            with self.assertRaisesRegex(GFSError,"ACL"):engine.restore(None)
            self.assertEqual((self.root/".directory").read_bytes(),raw)

    def test_historical_metadata_group_no_longer_valid_preserved(self):
        # A previous original can have become unsafe while the current
        # metadata is private. Do not prepare a temporary from that backup.
        from gfs.backend import _stage
        self.root.mkdir(mode=0o700)
        fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
        try:
            self.fixture.users.append(user("otra",1310,self.fixture.gid))
            old={"uid":os.geteuid(),"gid":os.getegid(),"mode":0o664,"xattrs":{}}
            name=".gfs-"+"a"*32+".tmp"
            with self.fixture.patch(credentials=False):
                with self.assertRaisesRegex(GFSError,"grupo del respaldo"):
                    _stage(fd,name,b"original",old,restore_times=True)
            self.assertFalse((self.root/name).exists())
        finally:
            os.close(fd)
