"""Regresiones de Kubuntu: permisos reales en ext4, identidades NSS simuladas.

No se cambian /etc, grupos, usuarios o permisos del HOME real. Las ACL se
crean exclusivamente en hogares temporales del laboratorio.
"""
from __future__ import annotations

import contextlib
import errno
import grp
import os
from pathlib import Path
import pwd
import stat
import struct
import unittest
from unittest.mock import patch

import installer
from gfs import xdg_permissions as perm
from gfs.backend import GFSError
from gfs.beta import BetaBackend
from gfs.profile import Profile
from gfs.ui_controller import Studio
from gfs.ux_messages import friendly_error
from gfs.xdg import APP, base, directory
from test_ux_04 import CleanHome, HAVE_QT

def user(name, uid, gid):
    return pwd.struct_passwd((name, "x", uid, gid, "", f"/home/{name}", "/bin/bash"))

def group(name, gid, members=()):
    return grp.struct_group((name, "x", gid, list(members)))

class AccountFixture:
    """Cuentas, grupo primario y consulta directa equivalentes a una máquina limpia."""
    def __init__(self, uid=1000, gid=1000, *, systemd=True):
        self.uid=uid;self.gid=gid
        self.users=[user("root",0,0),user("geofront",uid,gid),user("servicio",123,124)]
        self.groups=[group("root",0),group("geofront",gid),group("servicio",124)]
        self.nss="passwd: files systemd\ngroup: files systemd\n" if systemd else "passwd: files\ngroup: files\n"
        self.extra_memberships={}
        self.nss_users=None;self.nss_groups=None
        self.userdb=()
        self.snapshots_override={}
        self.pwuid_override=None
        self.grgid_override=None

    def trusted(self,name):
        if name in self.snapshots_override:
            return self.snapshots_override[name]()
        if name=="passwd":
            content="\n".join(f"{p.pw_name}:x:{p.pw_uid}:{p.pw_gid}::{p.pw_dir}:{p.pw_shell}" for p in self.users)+"\n"
        elif name=="group":
            content="\n".join(f"{g.gr_name}:x:{g.gr_gid}:{','.join(g.gr_mem)}" for g in self.groups)+"\n"
        else:
            content=self.nss
        return content, (name, "stable")

    def get_users(self):
        return list(self.users if self.nss_users is None else self.nss_users)
    def get_groups(self):
        return list(self.groups if self.nss_groups is None else self.nss_groups)
    def group_list(self,name,gid):
        return [gid, *[g.gr_gid for g in self.get_groups() if name in g.gr_mem],*self.extra_memberships.get(name,[])]
    def pwuid(self,uid):
        return self.pwuid_override or next(p for p in self.get_users() if p.pw_uid==uid)
    def grgid(self,gid):
        return self.grgid_override or next(g for g in self.get_groups() if g.gr_gid==gid)
    @contextlib.contextmanager
    def patch(self, *, credentials=True):
        with contextlib.ExitStack() as stack:
            for name, effect in (
                ("_trusted_file",self.trusted),
                ("_systemd_snapshot",lambda:self.userdb),
                ("_check_active_credentials",lambda uid,gid:None),
            ):
                stack.enter_context(patch.object(perm,name,side_effect=effect))
            for obj,name,effect in (
                (perm.pwd,"getpwall",self.get_users),
                (perm.pwd,"getpwuid",self.pwuid),
                (perm.pwd,"getpwnam",lambda n:next(p for p in self.get_users() if p.pw_name==n)),
                (perm.grp,"getgrall",self.get_groups),
                (perm.grp,"getgrgid",self.grgid),
                (perm.grp,"getgrnam",lambda n:next(g for g in self.get_groups() if g.gr_name==n)),
                (perm.os,"getgrouplist",self.group_list),
            ):
                stack.enter_context(patch.object(obj,name,side_effect=effect))
            if credentials:
                stack.enter_context(patch.object(perm.os,"geteuid",return_value=self.uid))
                stack.enter_context(patch.object(perm.os,"getresuid",return_value=(self.uid,)*3))
                stack.enter_context(patch.object(perm.os,"getresgid",return_value=(self.gid,)*3))
            yield self


class IdentityTests(unittest.TestCase):
    def assert_rejected(self,fixture,pattern=None):
        with fixture.patch():
            if pattern:
                with self.assertRaisesRegex(perm.IdentityUncertain,pattern):
                    perm.prove_private_primary_group(fixture.gid)
            else:
                with self.assertRaises(perm.IdentityUncertain):
                    perm.prove_private_primary_group(fixture.gid)

    def test_kubuntu_files_systemd_empty_members(self):
        with AccountFixture().patch():
            perm.prove_private_primary_group(1000)

    def test_files_only_owner_explicitly_member(self):
        f=AccountFixture(systemd=False);f.groups[1]=group("geofront",1000,["geofront"])
        with f.patch():
            perm.prove_private_primary_group(1000)

    def test_distinct_primary_uid_gid_allowed_when_exclusive(self):
        f=AccountFixture(1200,1300)
        with f.patch():
            perm.prove_private_primary_group(1300)

    def test_group_not_primary_denied_even_if_owner_member(self):
        f=AccountFixture()
        with f.patch(),patch.object(perm.os,"getresgid",return_value=(999,999,999)):
            with self.assertRaises(perm.IdentityUncertain):perm.prove_private_primary_group(1000)

    def test_changed_effective_credentials_denied(self):
        with AccountFixture().patch(),patch.object(perm.os,"getresuid",return_value=(1000,1000,0)):
            with self.assertRaises(perm.IdentityUncertain):perm.prove_private_primary_group(1000)

    def test_other_primary_member_denied_even_if_gr_mem_empty(self):
        f=AccountFixture();f.users.append(user("otra",1001,1000))
        self.assert_rejected(f,"grupo primario")

    def test_other_explicit_supplementary_member_denied(self):
        f=AccountFixture();f.groups[1]=group("geofront",1000,["otra"])
        self.assert_rejected(f,"miembros adicionales")

    def test_other_supplementary_nss_initgroups_denied(self):
        f=AccountFixture();f.extra_memberships["servicio"]=[1000]
        self.assert_rejected(f,"suplementario")

    def test_gid_alias_denied(self):
        f=AccountFixture();f.groups.append(group("alias",1000))
        self.assert_rejected(f,"exactamente un grupo")

    def test_duplicate_uid_denied(self):
        f=AccountFixture();f.users.append(user("alias",1000,2000))
        self.assert_rejected(f,"UID es ambiguo")

    def test_duplicate_account_name_denied(self):
        f=AccountFixture();f.users.append(user("geofront",1001,2000))
        self.assert_rejected(f,"duplicado")

    def test_explicit_group_password_denied(self):
        f=AccountFixture()
        f.snapshots_override["group"]=lambda:("root:x:0:\ngeofront:hashed-password:1000:\nservicio:x:124:\n",("stable",))
        self.assert_rejected(f,"contraseña explícita")

    def test_uid_lookup_disagreement_denied(self):
        f=AccountFixture();f.pwuid_override=user("otro",1000,1000)
        self.assert_rejected(f,"consulta directa")

    def test_gid_lookup_disagreement_denied(self):
        f=AccountFixture();f.grgid_override=group("geofront",1000,["otro"])
        self.assert_rejected(f,"consulta directa")

    def test_nss_primary_member_outside_local_files_denied(self):
        f=AccountFixture();f.nss_users=f.users+[user("otro",1001,1000)]
        self.assert_rejected(f,"grupo primario")

    def test_incomplete_passwd_enumeration_denied(self):
        f=AccountFixture();f.nss_users=f.users[:2]
        self.assert_rejected(f,"incompleta")

    def test_missing_group_enumeration_denied(self):
        f=AccountFixture();f.nss_groups=[f.groups[0],f.groups[2]]
        self.assert_rejected(f,"incompleta")

    def test_remote_and_non_enumerable_nss_denied(self):
        for line in ("passwd: files sss\ngroup: files sss", "passwd: compat\ngroup: files",
                     "passwd: files\ngroup: files ldap","passwd: files\ngroup: files\ninitgroups: winbind"):
            with self.subTest(line=line):
                f=AccountFixture();f.nss=line;self.assert_rejected(f,"NSS")

    def test_custom_nss_action_denied(self):
        f=AccountFixture();f.nss="passwd: files [SUCCESS=return] systemd\ngroup: files systemd"
        self.assert_rejected(f,"regla")

    def test_missing_nss_rule_denied(self):
        f=AccountFixture();f.nss="passwd: files"
        self.assert_rejected(f,"Faltan reglas")

    def test_nss_exception_denied(self):
        with AccountFixture().patch(),patch.object(perm.pwd,"getpwall",side_effect=OSError(errno.EIO,"NSS error")):
            with self.assertRaises(perm.IdentityUncertain):perm.prove_private_primary_group(1000)

    def test_local_files_changed_during_verification_denied(self):
        f=AccountFixture()
        calls=iter([("root:x:0:\ngeofront:x:1000:\nservicio:x:124:\n",("old",)),
                    ("root:x:0:\ngeofront:x:1000:otra\nservicio:x:124:\n",("new",))])
        f.snapshots_override["group"]=lambda:next(calls)
        self.assert_rejected(f,"cambiaron")

    def test_dynamic_range_denied(self):
        self.assert_rejected(AccountFixture(62000,62000),"rango local")

    def test_unavailable_local_account_db_denied(self):
        with AccountFixture().patch(),patch.object(perm,"_trusted_file",side_effect=PermissionError()):
            with self.assertRaises(perm.IdentityUncertain):perm.prove_private_primary_group(1000)

    def test_foreign_active_creds_denied_even_after_membership_removed(self):
        with AccountFixture().patch(),patch.object(perm,"_check_active_credentials",side_effect=perm.IdentityUncertain("otro usuario conserva GID activo")):
            with self.assertRaisesRegex(perm.IdentityUncertain,"GID activo"):
                perm.prove_private_primary_group(1000)

    def test_process_credential_parser_foreign_supplementary(self):
        raw=b"Uid:\t1001 1001 1001 1001\nGid:\t1001 1001 1001 1001\nGroups:\t1001 1000\n"
        self.assertTrue(perm._foreign_group_credentials(raw,1000,1000))

    def test_process_credential_parser_foreign_filesystem_gid(self):
        raw=b"Uid:\t1001 1001 1001 1001\nGid:\t1001 1001 1001 1000\nGroups:\t1001\n"
        self.assertTrue(perm._foreign_group_credentials(raw,1000,1000))

    def test_process_credential_parser_owner_root_and_unrelated(self):
        for uid,gid,groups in ((1000,1000,"1000"),(0,1000,"1000"),(1001,1001,"1001")):
            with self.subTest(uid=uid):
                raw=f"Uid: {uid} {uid} {uid} {uid}\nGid: {gid} {gid} {gid} {gid}\nGroups: {groups}\n".encode()
                self.assertFalse(perm._foreign_group_credentials(raw,1000,1000))

    def test_process_credential_parser_incomplete_denied(self):
        with self.assertRaises(perm.IdentityUncertain):
            perm._foreign_group_credentials(b"Uid: 1001 1001 1001 1001\n",1000,1000)

    def test_proc_hidepid_rejected(self):
        from io import StringIO
        row="42 1 0:42 / /proc rw,nosuid - proc proc rw,hidepid=2\n"
        with patch.object(perm,"_mount_id",return_value=42),patch("builtins.open",return_value=StringIO(row)):
            with self.assertRaisesRegex(perm.IdentityUncertain,"hidepid"):
                perm._proc_visibility(0)

    def test_systemd_unknown_provider_denied(self):
        rows=(("io.thirdparty.Unknown",0,stat.S_IFSOCK|0o666,1,1),)
        with patch.object(perm,"_root_directory_entries",side_effect=lambda path:rows if path=="/run/systemd/userdb" else ()):
            with self.assertRaisesRegex(perm.IdentityUncertain,"Proveedor UserDB"):
                perm._systemd_snapshot()

    def test_systemd_known_local_services_allowed(self):
        rows=tuple((name,0,stat.S_IFSOCK|0o666,i,1) for i,name in enumerate(sorted(perm.USERDB_SERVICES)))
        with patch.object(perm,"_root_directory_entries",side_effect=lambda path:rows if path=="/run/systemd/userdb" else ()):
            self.assertTrue(perm._systemd_snapshot())

    def test_systemd_dropin_identity_denied(self):
        rows=(("alguien.user",0,stat.S_IFREG|0o644,1,1),)
        with patch.object(perm,"_root_directory_entries",side_effect=lambda path:rows if path=="/etc/userdb" else ()):
            with self.assertRaisesRegex(perm.IdentityUncertain,"registros adicionales"):perm._systemd_snapshot()

    def test_systemd_filtered_environment_denied(self):
        with patch.dict(os.environ,{"SYSTEMD_NSS_BYPASS_USERDB":"1"}):
            with self.assertRaisesRegex(perm.IdentityUncertain,"variables"):perm._systemd_snapshot()


def acl_payload(*, uid, write=True):
    # Linux POSIX ACL xattr v2: owner, named user, owning group, mask, others.
    U=0xffffffff
    entries=[(1,7,U),(2,7 if write else 4,uid),(4,5,U),(16,7 if write else 5,U),(32,5,U)]
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",*entry) for entry in entries)

def create_test_acl(path,name,*,write=True):
    # A user namespace may expose only the current UID. The kernel rejects
    # another unmapped UID with EINVAL; still test a real extended ACL with
    # the mapped UID in that case, plus explicit foreign ACL detection below.
    try:
        os.setxattr(path,name,acl_payload(uid=os.geteuid()+1,write=write))
    except OSError as exc:
        if exc.errno!=errno.EINVAL:
            raise
        os.setxattr(path,name,acl_payload(uid=os.geteuid(),write=write))


class KubuntuHome(CleanHome):
    def setUp(self):
        super().setUp()
        self.home.chmod(0o750)
        self.local=self.home/".local";self.data=base("data");self.config=base("config")
        for path in (self.local,self.data,self.config):
            path.mkdir(mode=0o775);path.chmod(0o775)
        self.fixture=AccountFixture(os.geteuid(),os.getegid())
        self.before={p:stat.S_IMODE(p.stat().st_mode) for p in (self.home,self.local,self.data,self.config)}
        self.original_umask=os.umask(0o002)
        self.addCleanup(os.umask,self.original_umask)
        # A retrieved package retains its verified archive modes. The XDG
        # fixture uses 0775, not the source package.

    def assert_original_modes(self):
        self.assertEqual({p:stat.S_IMODE(p.stat().st_mode) for p in self.before},self.before)

class XdgLayoutTests(KubuntuHome):
    def test_kubuntu_positive_install_profile_beta_uninstall(self):
        with self.fixture.patch(credentials=False):
            self.assertFalse(installer.status()["installed"])
            installer.install(self.source)
            self.assertTrue(installer.status()["installed"])
            profile=Profile();studio=Studio(self.root,profile)
            favorite=studio.save_named_current("Kubuntu")
            profile.set_favorite(favorite,True)
            studio.save_preferences()
            folder=self.home/"Beta de prueba";folder.mkdir(mode=0o700)
            (folder/"ficticio.txt").write_text("intacto")
            studio.switch_mode("beta",confirmed=True)
            self.assertEqual(studio.execute(studio.plan("apply",[str(folder)]),confirmed=True)[0]["status"],"Aplicado")
            self.assertEqual(studio.execute(studio.plan("restore",[str(folder)]),confirmed=True)[0]["status"],"Restaurado")
            self.assertEqual((folder/"ficticio.txt").read_text(),"intacto")
            installer.uninstall()
            installer.install(self.source)
            self.assertEqual(len(Studio(self.root,Profile()).all_history()[0]),2)
            self.assertEqual(Profile().library_entries(favorites_only=True)[0][0],favorite)
            self.assertTrue(installer.paths()[1].exists())
            for kind in ("data","state","config"):
                self.assertEqual(stat.S_IMODE((base(kind)/APP).stat().st_mode)&0o077,0)
        self.assert_original_modes()

    def test_shared_group_install_refused_before_any_program_write(self):
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        with self.fixture.patch(credentials=False):
            with self.assertRaises(perm.XDGPermissionError):installer.install(self.source)
        self.assertFalse((self.data/APP).exists())
        self.assertFalse(self.root.exists())
        self.assert_original_modes()

    def test_world_writable_never_uses_group_exception(self):
        self.local.chmod(0o777)
        with patch.object(perm,"prove_private_primary_group") as prove:
            with self.assertRaisesRegex(perm.XDGPermissionError,r"o\+w"):
                with directory(self.data/"nueva",create=True):pass
            prove.assert_not_called()
        self.assertFalse((self.data/"nueva").exists())
        self.assertEqual(stat.S_IMODE(self.local.stat().st_mode),0o777)

    def test_ordinary_content_change_does_not_invalidate_permissions(self):
        # Creating a child updates ctime without changing security attributes.
        original=perm._acl_check
        created=False
        def content_change(fd,path):
            nonlocal created
            original(fd,path)
            if path==self.local and not created:
                created=True
                os.mkdir("contenido-legitimo",0o700,dir_fd=fd)
        with self.fixture.patch(credentials=False),patch.object(perm,"_acl_check",side_effect=content_change):
            with directory(self.data):pass
        self.assertTrue((self.local/"contenido-legitimo").is_dir())
        self.assert_original_modes()

    def test_permission_change_during_check_is_denied(self):
        original=perm._acl_check
        def mutate(fd,path):
            original(fd,path)
            if path==self.local:os.fchmod(fd,0o777)
        with self.fixture.patch(credentials=False),patch.object(perm,"_acl_check",side_effect=mutate):
            with self.assertRaisesRegex(perm.XDGPermissionError,"permisos o la identidad"):
                with directory(self.data/"nueva",create=True):pass
        self.assertFalse((self.data/"nueva").exists())

    def test_config_app_private_preflight(self):
        app=self.config/APP;app.mkdir(mode=0o775);app.chmod(0o775)
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(perm.XDGPermissionError,"datos internos"):
                installer.install(self.source)
        self.assertFalse((self.data/APP).exists())
        self.assertEqual(stat.S_IMODE(app.stat().st_mode),0o775)

    def test_private_app_directory_775_refused_even_for_private_group(self):
        app=self.data/APP;app.mkdir(mode=0o775);app.chmod(0o775)
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(perm.XDGPermissionError,"datos internos"):
                with directory(app/"no-crear",create=True,private_from=app):pass
        self.assertFalse((app/"no-crear").exists())
        self.assertEqual(stat.S_IMODE(app.stat().st_mode),0o775)

    def test_acl_access_named_user_refused_real_xattr(self):
        create_test_acl(self.local,"system.posix_acl_access")
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(perm.XDGPermissionError,"ACL"):
                with directory(self.data/"nueva",create=True):pass
        self.assertFalse((self.data/"nueva").exists())
        self.assertTrue(os.getxattr(self.local,"system.posix_acl_access"))

    def test_acl_default_refused_even_if_mode_750(self):
        create_test_acl(self.home,"system.posix_acl_default")
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(perm.XDGPermissionError,"ACL"):
                with directory(self.data/"nueva",create=True):pass
        self.assertFalse((self.data/"nueva").exists())
        self.assertTrue(os.getxattr(self.home,"system.posix_acl_default"))

    def test_even_read_only_extended_acl_is_conservatively_refused(self):
        create_test_acl(self.local,"system.posix_acl_access",write=False)
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(perm.XDGPermissionError,"ACL"):
                with directory(self.data):pass

    def test_named_foreign_acl_in_xattr_listing_refused(self):
        with patch.object(perm.os,"listxattr",return_value=["system.posix_acl_access"]):
            with self.assertRaisesRegex(perm.XDGPermissionError,"ACL"):
                with directory(self.data):pass

    def test_acl_read_failure_keeps_block(self):
        with patch.object(perm.os,"getxattr",side_effect=OSError(errno.ENOTSUP,"no disponible")):
            with self.assertRaisesRegex(perm.XDGPermissionError,"ausencia de ACL"):
                with directory(self.data):pass

    def test_shared_config_preflight_no_data_program_created(self):
        self.fixture.extra_memberships["servicio"]=[self.fixture.gid]
        # Data dirs are 0755, only config is 0775: preflight must detect it.
        self.local.chmod(0o755);self.data.chmod(0o755)
        with self.fixture.patch(credentials=False):
            with self.assertRaisesRegex(perm.XDGPermissionError,r"\.config"):
                installer.install(self.source)
        self.assertFalse((self.data/APP).exists())

    def test_symlink_xdg_still_rejected(self):
        fake=self.home/"link";fake.symlink_to(self.data,target_is_directory=True)
        with self.fixture.patch(credentials=False):
            with self.assertRaises(OSError):
                with directory(fake/"nueva",create=True):pass
        self.assertFalse((self.data/"nueva").exists())

    def test_beta_private_xdg_uses_identical_policy(self):
        with self.fixture.patch(credentials=False):
            engine=BetaBackend()
            with engine._root() as home:
                with engine._xdg(home,engine.data,create=True):pass
            self.assertEqual(stat.S_IMODE(engine.data.stat().st_mode),0o700)
            engine.data.chmod(0o775)
            with engine._root() as home:
                with self.assertRaisesRegex(perm.XDGPermissionError,"datos internos"):
                    with engine._xdg(home,engine.data/"no-crear",create=True):pass
        self.assertFalse((engine.data/"no-crear").exists())

    def test_beta_destination_775_shared_group_rejected(self):
        # The exception excludes shared groups even on ordinary targets.
        self.fixture.users.append(user("otra",1310,self.fixture.gid))
        folder=self.home/"Destinos";folder.mkdir(mode=0o775);folder.chmod(0o775)
        with self.fixture.patch(credentials=False):
            engine=BetaBackend()
            with engine._root() as home:
                with self.assertRaisesRegex(GFSError,"grupo con escritura sea privado"):
                    with engine._target(home,engine.relative(folder)):pass

    def test_no_persistent_group_authorization(self):
        with self.fixture.patch(credentials=False):
            with directory(self.data):pass
            self.fixture.users.append(user("otra",1310,self.fixture.gid))
            with self.assertRaises(perm.XDGPermissionError):
                with directory(self.data):pass

    def test_friendly_error_reports_xdg_specific_solution(self):
        with patch.object(perm,"prove_private_primary_group",side_effect=perm.IdentityUncertain("grupo compartido")):
            with self.assertRaises(perm.XDGPermissionError) as error:
                with directory(self.data):pass
        tip,raw=friendly_error(error.exception)
        self.assertIn("XDG",tip)
        self.assertIn("No se cambiarán permisos",tip)
        self.assertIn(str(self.local),raw)
        self.assertIn("grupo compartido",raw)


if HAVE_QT:
    from gfs.setup_gui import SetupWindow,W

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class KubuntuGuiTests(KubuntuHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])

    def test_graphical_setup_kubuntu_layout(self):
        app=self.app
        with self.fixture.patch(credentials=False):
            window=SetupWindow(self.source);self.addCleanup(window.close);window.show();app.processEvents()
            self.assertEqual(window.state["installed"],False)
            with patch.object(window,"confirm",return_value=True):
                self.assertTrue(window.perform("install"),window.last_detail)
            self.assertTrue(window.state["installed"])
            self.assert_original_modes()
