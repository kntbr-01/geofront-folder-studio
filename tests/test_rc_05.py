"""Regresión de preparación, recuperación y seguridad de instalación 0.5.

No ejecuta APT, pkexec, cambios del sistema ni accede al HOME real.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch, Mock

import bootstrap
import installer
from gfs.backend import GFSError
from gfs.xdg import directory
from test_ux_04 import CleanHome, HAVE_QT

SELECTED={"python":"3.13","qt":"6.8","binding":"PySide6","platform":"wayland","interpreter":"/usr/bin/python3"}
MISSING=[("/usr/bin/python3", "PySide6", False, "module missing")]
UBUNTU={"ID":"ubuntu", "VERSION_ID":"26.04"}


class BootstrapTests(unittest.TestCase):
    def test_version_needs_no_qt(self):
        with patch.object(bootstrap,"probe") as probe:
            self.assertEqual(bootstrap.main(["--version"]),0)
            probe.assert_not_called()

    def test_root_rejected_before_probe(self):
        with patch.object(bootstrap.os,"geteuid",return_value=0), patch.object(bootstrap,"probe") as probe:
            self.assertEqual(bootstrap.main(["--version"]),1)
            probe.assert_not_called()

    def test_probes_other_binding_in_fresh_process(self):
        no=subprocess.CompletedProcess([],1,"GFS_MODULE_MISSING\n","ModuleNotFoundError")
        yes=subprocess.CompletedProcess([],0,"GFS_IMPORT_OK\n"+json.dumps({**SELECTED,"binding":"PyQt6"}),"")
        with patch.object(bootstrap,"candidates",return_value=["/usr/bin/python3"]), patch.object(bootstrap.subprocess,"run",side_effect=[no,yes]) as run:
            selected,failures=bootstrap.probe()
        self.assertEqual(selected["binding"],"PyQt6")
        self.assertEqual([x.args[0][-1] for x in run.call_args_list],["PySide6","PyQt6"])
        self.assertFalse(failures[0][2])

    def test_platform_failure_not_missing_packages(self):
        bad=subprocess.CompletedProcess([], -6,"GFS_IMPORT_OK\n","QPA failed")
        with patch.object(bootstrap,"candidates",return_value=["/usr/bin/python3"]),patch.object(bootstrap.subprocess,"run",return_value=bad):
            selected,failures=bootstrap.probe()
        self.assertIsNone(selected)
        self.assertTrue(all(f[2] for f in failures))

    def test_broken_import_not_missing_packages(self):
        bad=subprocess.CompletedProcess([],1,"","libQt6Core.so missing symbol")
        with patch.object(bootstrap,"candidates",return_value=["/usr/bin/python3"]),patch.object(bootstrap.subprocess,"run",return_value=bad):
            selected,failures=bootstrap.probe()
        self.assertIsNone(selected)
        self.assertTrue(all(f[2] for f in failures))

    def test_timeout_not_missing_packages(self):
        with patch.object(bootstrap,"candidates",return_value=["/usr/bin/python3"]),patch.object(bootstrap.subprocess,"run",side_effect=subprocess.TimeoutExpired("probe",10)):
            selected,failures=bootstrap.probe()
        self.assertIsNone(selected)
        self.assertTrue(all(f[2] for f in failures))

    def test_headless_uses_offscreen(self):
        yes=subprocess.CompletedProcess([],0,"GFS_IMPORT_OK\n"+json.dumps({**SELECTED,"platform":"offscreen"}),"")
        with patch.object(bootstrap,"graphical",return_value=False),patch.object(bootstrap,"candidates",return_value=["/usr/bin/python3"]),patch.object(bootstrap.subprocess,"run",return_value=yes) as run:
            selected,_=bootstrap.probe()
        self.assertEqual(selected["platform"],"offscreen")
        self.assertEqual(run.call_args.kwargs["env"]["QT_QPA_PLATFORM"],"offscreen")

    def test_context_arguments_are_not_reparsed(self):
        args=["--dolphin","file:///home/demo/Carpeta%20A","file:///home/demo/Prueba%20%C3%B1"]
        with patch.object(bootstrap,"probe",return_value=(SELECTED,[])),patch.object(bootstrap.os,"execve") as run:
            bootstrap.main(args)
        argv=run.call_args.args[1]
        self.assertEqual(argv[-3:],args)
        self.assertEqual(run.call_args.args[2]["GFS_QT_BINDING"],"PySide6")

    def test_install_action_uses_setup(self):
        with patch.object(bootstrap,"probe",return_value=(SELECTED,[])),patch.object(bootstrap.os,"execve") as run:
            bootstrap.main(["--gestionar","--accion","install"])
        self.assertTrue(run.call_args.args[1][-3].endswith("setup_gui.py"))
        self.assertEqual(run.call_args.args[1][-2:],["--accion","install"])

    def test_diagnostics_never_prepare(self):
        for args in (["--diagnostico"],["--diagnostico-gui"],["--comprobar-qt"]):
            with self.subTest(args=args),patch.object(bootstrap,"probe",return_value=(None,MISSING)),patch.object(bootstrap,"prepare") as prep,patch.object(bootstrap,"dialog"),patch("builtins.print"):
                self.assertEqual(bootstrap.main(args),1)
                prep.assert_not_called()

    def test_regular_launch_uninstall_and_context_never_prepare(self):
        for args in ([],["--dolphin","file:///home/demo/x"],["--gestionar","--accion","uninstall"],["--gestionar","--accion","menu-install"],["--gestionar","--accion","repair-access"]):
            with self.subTest(args=args),patch.object(bootstrap,"probe",return_value=(None,MISSING)),patch.object(bootstrap,"can_prepare",return_value=True),patch.object(bootstrap,"prepare") as prep,patch.object(bootstrap,"native_dialog",return_value="/usr/bin/kdialog"),patch.object(bootstrap,"dialog"),patch("builtins.print"):
                self.assertEqual(bootstrap.main(args),1)
                prep.assert_not_called()

    def test_eligible_only_kubuntu_graphical_and_missing(self):
        with patch.dict(os.environ,{"XDG_CURRENT_DESKTOP":"KDE"}),patch.object(bootstrap,"distro",return_value=UBUNTU),patch.object(bootstrap,"graphical",return_value=True),patch.object(bootstrap,"native_dialog",return_value="/usr/bin/kdialog"),patch.object(bootstrap.os,"access",return_value=True):
            self.assertTrue(bootstrap.can_prepare(MISSING))
            self.assertFalse(bootstrap.can_prepare([]))
            self.assertFalse(bootstrap.can_prepare([("python","Qt",True,"crash")]))
            with patch.object(bootstrap,"distro",return_value={"ID":"cachyos"}):
                self.assertFalse(bootstrap.can_prepare(MISSING))
            with patch.object(bootstrap,"graphical",return_value=False):
                self.assertFalse(bootstrap.can_prepare(MISSING))

    def test_consent_required_before_privileged_command(self):
        with patch.object(bootstrap,"dialog",return_value=False),patch.object(bootstrap.subprocess,"run") as run:
            self.assertFalse(bootstrap.prepare())
            run.assert_not_called()

    def test_fixed_package_only_command(self):
        with patch.object(bootstrap,"dialog",return_value=True),patch.object(bootstrap.subprocess,"run",return_value=Mock(returncode=0)) as run,patch.dict(os.environ,{"APT_CONFIG":"/tmp/evil","LD_PRELOAD":"evil","PYTHONPATH":"evil"}):
            self.assertTrue(bootstrap.prepare())
        args,kw=run.call_args
        self.assertEqual(args[0],["/usr/bin/pkexec","--disable-internal-agent","/usr/bin/apt-get","--yes","--no-remove","--no-install-recommends","install",*bootstrap.PACKAGES])
        self.assertEqual(kw["cwd"],"/")
        self.assertNotIn("shell",kw)
        self.assertNotIn("timeout",kw)
        for key in ("APT_CONFIG","LD_PRELOAD","PYTHONPATH"):
            self.assertNotIn(key,kw["env"])

    def test_package_failure_not_retried(self):
        with patch.object(bootstrap,"dialog",return_value=True) as dialog,patch.object(bootstrap.subprocess,"run",return_value=Mock(returncode=126)) as run:
            self.assertFalse(bootstrap.prepare())
        run.assert_called_once()
        self.assertEqual(dialog.call_args.args[0],"error")

    def test_preparation_success_reprobes(self):
        with patch.object(bootstrap,"probe",side_effect=[(None,MISSING),(SELECTED,[])]) as probe,patch.object(bootstrap,"can_prepare",return_value=True),patch.object(bootstrap,"prepare",return_value=True),patch.object(bootstrap.os,"execve") as run:
            bootstrap.main(["--gestionar","--accion","install"])
        self.assertEqual(probe.call_count,2);run.assert_called_once()

    def test_preparation_declined_never_launches(self):
        with patch.object(bootstrap,"probe",return_value=(None,MISSING)),patch.object(bootstrap,"can_prepare",return_value=True),patch.object(bootstrap,"prepare",return_value=False),patch.object(bootstrap.os,"execve") as run:
            self.assertEqual(bootstrap.main(["--gestionar","--accion","install"]),1)
        run.assert_not_called()

    def test_reprobe_failure_never_launches(self):
        with patch.object(bootstrap,"probe",return_value=(None,MISSING)) as probe,patch.object(bootstrap,"can_prepare",return_value=True),patch.object(bootstrap,"prepare",return_value=True),patch.object(bootstrap.os,"execve") as run,patch.object(bootstrap,"native_dialog",return_value="/usr/bin/kdialog"),patch.object(bootstrap,"dialog"),patch("builtins.print"):
            self.assertEqual(bootstrap.main(["--gestionar","--accion","install"]),1)
        self.assertEqual(probe.call_count,2);run.assert_not_called()


class InstallRecoveryTests(CleanHome):
    def test_missing_access_repair_preserves_data(self):
        installer.install(self.source)
        marker=self.home/"GFS-PRUEBA"/"prueba.txt";marker.write_text("intacto")
        root,program,desktop=installer.paths()
        before=(program/"MANIFEST.sha256").read_bytes()
        desktop.unlink();installer.service_path().unlink()
        s=installer.status();self.assertTrue(s["installed"]);self.assertFalse(s["launcher"]);self.assertFalse(s["dolphin"])
        installer.repair_access()
        s=installer.status();self.assertTrue(s["launcher"]);self.assertTrue(s["dolphin"])
        self.assertEqual(before,(program/"MANIFEST.sha256").read_bytes())
        self.assertEqual(marker.read_text(),"intacto")

    def test_foreign_service_prevents_partial_repair(self):
        installer.install(self.source)
        launcher=installer.paths()[2];launcher.unlink()
        service=installer.service_path();service.write_text("ajeno")
        with self.assertRaises(GFSError):installer.repair_access()
        self.assertFalse(launcher.exists());self.assertEqual(service.read_text(),"ajeno")

    def test_repair_exact_permission(self):
        installer.install(self.source)
        service=installer.service_path();before=service.read_bytes()
        service.chmod(0o600)
        self.assertFalse(installer.status()["dolphin"])
        installer.repair_access()
        self.assertEqual(service.read_bytes(),before)
        self.assertEqual(service.stat().st_mode&0o777,0o700)

    def test_lock_blocks_parallel_installer(self):
        with installer.operation_lock():
            with self.assertRaisesRegex(GFSError,"Otro gestor"):
                installer.install(self.source)
        installer.install(self.source)
        self.assertTrue(installer.status()["installed"])

    def test_linked_lock_refused(self):
        root=installer.paths()[0];root.mkdir(parents=True,mode=0o700)
        outside=self.home/"outside";outside.write_text("intacto")
        (root/".installer.lock").symlink_to(outside)
        with self.assertRaises(OSError):installer.install(self.source)
        self.assertEqual(outside.read_text(),"intacto");self.assertFalse(self.root.exists())

    def test_uninstall_absent_no_writes(self):
        installer.uninstall()
        self.assertEqual(list(self.home.iterdir()),[self.source])

    def test_access_publication_failure_repairable(self):
        real=installer.publish_entry
        def fail_service(fd,name,payload,mode):
            if name==installer.SERVICE:
                raise OSError("fallo simulado al escribir el menú")
            real(fd,name,payload,mode)
        with patch.object(installer,"publish_entry",side_effect=fail_service):
            with self.assertRaisesRegex(GFSError,"accesos incompleta"):
                installer.install(self.source)
        state=installer.status()
        self.assertTrue(state["installed"]);self.assertTrue(state["launcher"]);self.assertFalse(state["dolphin"])
        installer.repair_access()
        self.assertTrue(installer.status()["dolphin"])

    def test_before_publication_failure_no_program(self):
        with patch("gfs.beta._rename",side_effect=OSError("fallo de publicación")):
            with self.assertRaises(OSError):
                installer.install(self.source)
        self.assertFalse(installer.paths()[1].exists())
        self.assertFalse(installer.paths()[2].exists())
        self.assertFalse(installer.service_path().exists())
        self.assertEqual(list(self.root.iterdir()),[])

    def test_retirement_cleanup_failure_preserves_and_allows_reinstall(self):
        installer.install(self.source)
        root,program,_=installer.paths()
        with patch.object(installer.shutil,"rmtree",side_effect=OSError("interrumpido")):
            msg=installer.uninstall()
        self.assertIn("revisión",msg)
        self.assertFalse(program.exists());self.assertEqual(len(list(program.parent.glob(".retired-*"))),1)
        self.assertTrue(self.root.is_dir())
        installer.install(self.source);self.assertTrue(installer.status()["installed"])

    def test_previous_version_never_modified(self):
        root,program,_=installer.paths()
        old=program.parent/"0.4";old.mkdir(parents=True,mode=0o700)
        program.parent.chmod(0o700);root.chmod(0o700)
        note=old/"respaldo";note.write_text("0.4")
        installer.install(self.source);self.assertTrue(installer.status()["previous"])
        installer.uninstall()
        self.assertEqual(note.read_text(),"0.4")

    def test_manifest_reserved_and_traversal(self):
        manifest=self.source/"MANIFEST.sha256";old=manifest.read_text()
        for name in ("../outside","/tmp/outside","./MANIFEST.sha256",".geofront-installed.json","./../x","gfs//x"):
            with self.subTest(name=name):
                manifest.write_text(old+"a"*64+"  "+name+"\n")
                with self.assertRaises(GFSError):installer.manifest(self.source)
        manifest.write_text(old)

    def test_manifest_duplicate_normalized(self):
        f=self.source/"MANIFEST.sha256"
        f.write_text(f.read_text()+hashlib.sha256((self.source/"iniciar.sh").read_bytes()).hexdigest()+"  iniciar.sh\n")
        with self.assertRaises(GFSError):installer.manifest(self.source)

    def test_missing_bootstrap_rejected(self):
        f=self.source/"MANIFEST.sha256"
        f.write_text("\n".join(line for line in f.read_text().splitlines() if not line.endswith("./bootstrap.py"))+"\n")
        with self.assertRaisesRegex(GFSError,"incompleto"):installer.manifest(self.source)

    def test_hardlinked_file_refused(self):
        f=self.source/"iniciar.sh";other=self.source/"hard"
        os.link(f,other)
        with self.assertRaises(GFSError):installer.manifest(self.source)

    def test_symlinked_file_refused(self):
        f=self.source/"iniciar.sh";other=self.source/"other"
        f.rename(other);f.symlink_to(other)
        with self.assertRaises((GFSError,OSError)):installer.manifest(self.source)

    def test_oversized_manifest_refused(self):
        (self.source/"MANIFEST.sha256").write_bytes(b"x"*(installer.MAX_MANIFEST+1))
        with self.assertRaises(GFSError):installer.manifest(self.source)

    def test_changed_program_refuses_repair_and_uninstall(self):
        installer.install(self.source)
        p=installer.paths()[1]/"iniciar.sh"
        p.write_text("alterado")
        for action in (installer.repair_access,installer.uninstall):
            with self.assertRaises(GFSError):action()
        self.assertEqual(p.read_text(),"alterado")

    def test_unexpected_directory_refused(self):
        installer.install(self.source)
        (installer.paths()[1]/"ajeno").mkdir()
        with self.assertRaises(GFSError):installer.uninstall()

    def test_xdg_mount_rejected_before_creating_descendants(self):
        path=self.home/"mnt";path.mkdir()
        with patch("gfs.xdg._same_mount",side_effect=GFSError("montaje")):
            with self.assertRaises(GFSError):
                with directory(path/"no-crear",create=True):pass
        self.assertFalse((path/"no-crear").exists())


if HAVE_QT:
    from gfs.setup_gui import SetupWindow,W

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class RepairUiTests(CleanHome):
    def test_repair_button_and_confirmation(self):
        self.app=W.QApplication.instance() or W.QApplication([])
        installer.install(self.source);installer.paths()[2].unlink()
        w=SetupWindow(self.source);self.addCleanup(w.close);w.show();self.app.processEvents()
        self.assertTrue(w.repair_btn.isVisible())
        with patch.object(w,"confirm",return_value=False):
            self.assertFalse(w.perform("repair-access"))
        self.assertFalse(installer.paths()[2].exists())
        with patch.object(w,"confirm",return_value=True):
            self.assertTrue(w.perform("repair-access"))
        self.assertTrue(installer.status()["launcher"])
        self.assertFalse(w.repair_btn.isVisible())
