"""Entrada contextual y colección de usuario sobre el motor 0.2 intacto."""
from __future__ import annotations
import hashlib
import json
import os
import shlex
import unittest
from pathlib import Path
from unittest.mock import patch
from gfs.backend import GFSError,Conflict
from gfs.context_menu import local_path,selection,verify_local
from gfs.designs import Design
from gfs.icons import design_asset
from gfs.profile import Profile,COLLECTION
from gfs.ui_controller import Studio
from test_beta import BetaHome,ASSET
from test_alpha import IsolatedHome,ASSETS,HAVE_QT
import installer

class DolphinTests(BetaHome):
    def studio(self):
        return Studio(self.lab,self.profile)

    def test_paths_raw_and_urls_exact_and_dedup(self):
        target=self.home/"Fotos ñ ' \" # + %20";target.mkdir()
        request=selection([target.as_uri(),str(target),self.b.as_uri()],self.lab)
        self.assertEqual(request.paths,(target,self.b))
        self.assertEqual(request.scope,"beta")
        self.assertEqual(local_path(target.as_uri()),target)
        self.assertEqual(local_path(str(target)),target)
        self.assertEqual(local_path("file:///a%2520"),Path("/a%20"))

    def test_reject_invalid_urls(self):
        for arg in ("smb://server/share","trash:/file","ftp://server/a",
                    "file://localhost/a","file://host/a","file:relative",
                    "file:///a%2f%2e%2e/b","file:///bad%xx","file:///a%00b",
                    "file:///a%ff","file:///a?b","file:///a#b","file:////a",
                    "relative","../a","/a/../b","", "/a\nb"):
            with self.subTest(arg=arg),self.assertRaises(GFSError):
                local_path(arg)

    def test_mixed_and_outside_and_hidden_rejected(self):
        for args in ([self.a.as_uri(),self.lab.as_uri()],["/usr"],[str(self.home)],
                     [str(self.home/".secret")],[str(self.profile.config)],
                     [str(self.profile.data.parent)],[],[str(self.a)]*33):
            with self.subTest(args=args),self.assertRaises(GFSError):
                selection(args,self.lab)

    def test_beta_requires_explicit_activation(self):
        studio=self.studio()
        with self.assertRaises(GFSError):
            studio.prepare_dolphin([self.a.as_uri()])
        self.assertEqual(studio.scope,"lab")
        self.assertFalse((self.a/".directory").exists())
        self.assertFalse((self.engine.state/"journal.json").exists())

    def test_no_write_until_confirmed_and_content_unchanged(self):
        studio=self.studio()
        for folder in (self.a,self.b):
            (folder/"datos.txt").write_bytes(b"ficticio")
            (folder/"sub").mkdir()
            (folder/"sub"/".oculto").write_bytes(b"oculto")
        files=[f for folder in (self.a,self.b) for f in (folder/"datos.txt",folder/"sub"/".oculto")]
        def snapshot():
            return [(hashlib.sha256(f.read_bytes()).hexdigest(),f.stat().st_ino,f.stat().st_mode,f.stat().st_mtime_ns) for f in files]
        original=snapshot()
        dot=self.a/".directory"
        metadata=b"[Desktop Entry]\nIcon=folder-blue\nComment=Prueba\n"
        dot.write_bytes(metadata);dot.chmod(0o640)
        entries=studio.prepare_dolphin([self.a.as_uri(),self.b.as_uri()],confirmed=True)
        self.assertEqual([e["folder"] for e in entries],[str(self.a),str(self.b)])
        rev={e["relative"]:e["revision"] for e in entries}
        plan=studio.plan("apply",list(rev),selected_revisions=rev)
        self.assertEqual(studio.execute(plan,confirmed=False),[])
        self.assertEqual(dot.read_bytes(),metadata);self.assertEqual(studio.history(),[])
        self.assertFalse((self.b/".directory").exists())
        self.assertEqual([r["status"] for r in studio.execute(plan,confirmed=True)],["Aplicado"]*2)
        self.assertEqual(snapshot(),original)
        (self.a/"nuevo.txt").write_text("normal")
        fresh=self.studio()
        entries=fresh.prepare_dolphin([self.a.as_uri(),self.b.as_uri()],confirmed=True)
        rev={e["relative"]:e["revision"] for e in entries}
        self.assertEqual([r["status"] for r in fresh.execute(fresh.plan("restore",list(rev),selected_revisions=rev),confirmed=True)],["Restaurado"]*2)
        self.assertEqual(snapshot(),original);self.assertEqual(dot.read_bytes(),metadata)
        self.assertEqual(dot.stat().st_mode&0o777,0o640)
        self.assertFalse((self.b/".directory").exists())
        self.assertEqual(len(fresh.history()),4)
        self.assertEqual((self.a/"nuevo.txt").read_text(),"normal")

    def test_whole_batch_invalid_no_partial_selection(self):
        studio=self.studio()
        link=self.home/"enlace";link.symlink_to(self.b,target_is_directory=True)
        child=self.b/"hijo";child.mkdir()
        regular=self.home/"archivo.txt";regular.write_text("demo")
        for bad in (link,link/"hijo",regular,self.home/"no existe"):
            with self.subTest(bad=bad),self.assertRaises((GFSError,OSError)):
                studio.prepare_dolphin([self.a.as_uri(),bad.as_uri()],confirmed=True)
            self.assertEqual(studio.scope,"lab")
        self.assertEqual(self.engine.history(),[])
        self.assertFalse((self.a/".directory").exists())

    def test_nonwritable_rejected(self):
        self.b.chmod(0o500)
        try:
            with self.assertRaises((GFSError,OSError)):
                self.studio().prepare_dolphin([self.a.as_uri(),self.b.as_uri()],confirmed=True)
        finally:
            self.b.chmod(0o700)

    def test_mount_check_rejects_all(self):
        with patch("gfs.context_menu.b._same_mount",side_effect=GFSError("otro montaje")):
            with self.assertRaises(GFSError):
                self.studio().prepare_dolphin([self.a.as_uri()],confirmed=True)

    def test_lab_only_explicit_target(self):
        child=self.lab/"prueba hija";child.mkdir()
        studio=self.studio()
        e=studio.prepare_dolphin([child.as_uri()])[0]
        self.assertEqual(studio.scope,"lab")
        self.assertEqual(e["relative"],child.name)
        plan=studio.plan("apply",[child.name],selected_revisions={child.name:e["revision"]})
        self.assertEqual(studio.execute(plan,confirmed=True)[0]["status"],"Aplicado")
        self.assertFalse((self.lab/".directory").exists())
        self.assertTrue((child/".directory").exists())

    def test_lab_replace_after_confirmation_omits_all(self):
        a=self.lab/"a";a.mkdir();b=self.lab/"b";b.mkdir()
        studio=self.studio()
        es=studio.prepare_dolphin([a.as_uri(),b.as_uri()])
        revisions={e["relative"]:e["revision"] for e in es}
        plan=studio.plan("apply",list(revisions),selected_revisions=revisions)
        b.rename(self.lab/"renamed");b.mkdir()
        self.assertEqual([r["status"] for r in studio.execute(plan,confirmed=True)],["Omitido"]*2)
        self.assertFalse((a/".directory").exists())
        self.assertEqual(studio.history(),[])

    def test_lab_conflict_rejected_during_selection(self):
        studio=self.studio()
        child=self.lab/"A";child.mkdir()
        studio.engine.apply(child,ASSET)
        (child/".directory").write_text("[Desktop Entry]\nIcon=other\n")
        with self.assertRaises(Conflict):
            studio.prepare_dolphin([child.as_uri()])

    def test_beta_external_metadata_after_selection_omits_all(self):
        studio=self.studio()
        es=studio.prepare_dolphin([self.a.as_uri(),self.b.as_uri()],confirmed=True)
        rev={e["relative"]:e["revision"] for e in es}
        plan=studio.plan("apply",list(rev),selected_revisions=rev)
        (self.b/".directory").write_text("[Desktop Entry]\nIcon=other\n")
        self.assertEqual([r["status"] for r in studio.execute(plan,confirmed=True)],["Omitido"]*2)
        self.assertFalse((self.a/".directory").exists())

    def test_beta_content_change_after_selection_allowed(self):
        studio=self.studio()
        es=studio.prepare_dolphin([self.a.as_uri()],confirmed=True)
        rev={e["relative"]:e["revision"] for e in es}
        (self.a/"nuevo").write_text("ficticio")
        plan=studio.plan("apply",list(rev),selected_revisions=rev)
        self.assertEqual(studio.execute(plan,confirmed=True)[0]["status"],"Aplicado")
        self.assertEqual((self.a/"nuevo").read_text(),"ficticio")

class CollectionTests(IsolatedHome):
    def test_named_persist_aliases_and_favorite_old_catalog_unchanged(self):
        s=Studio(self.root,self.profile)
        s.change_design(Design("tecnica","ambar","gfs"))
        s.remember_current()
        old_id=self.profile.entries()[0][0]
        catalog=self.profile.data/"catalog"/old_id
        before=catalog.read_bytes()
        first=s.save_named_current("Mis fotos")
        second=s.save_named_current("Álbum de ensayo")
        self.assertNotEqual(first,second)
        self.profile.set_favorite(first,True); self.profile.set_favorite(old_id,True)
        fresh=Profile(); favs=dict(fresh.library_entries(favorites_only=True))
        self.assertEqual(set(favs),{first,old_id})
        self.assertEqual(favs[first]["name"],"Mis fotos")
        self.assertEqual(fresh.load_library(second)[2],s.design)
        self.assertEqual(catalog.read_bytes(),before)
        self.assertEqual(len(fresh.entries()),1)
        fresh.set_favorite(first,False)
        self.assertEqual([k for k,_ in fresh.library_entries(favorites_only=True)],[old_id])
        self.assertEqual(len(fresh.library_entries()),3)
        self.assertFalse((self.root/".directory").exists())

    def test_named_duplicate_and_invalid_names_no_overwrite(self):
        s=Studio(self.root,self.profile)
        s.save_named_current("Álbum")
        path=self.profile.config/COLLECTION;before=path.read_bytes()
        for name in (" áLBUM ",""," ","\n\x00","a"*81):
            with self.subTest(name=name),self.assertRaises(GFSError):
                s.save_named_current(name)
            self.assertEqual(path.read_bytes(),before)

    def test_import_survives_source_and_named_preview(self):
        s=Studio(self.root,self.profile)
        source=self.home/"icono.ico";source.write_bytes((ASSETS/"geofront-muestra.ico").read_bytes())
        s.load_icon(str(source))
        first=s.save_named_current("Importación")
        source.unlink()
        fresh=Studio(self.root,Profile())
        fresh.choose_saved(first)
        self.assertEqual(fresh.source,"Importación")
        self.assertEqual(fresh.asset,s.asset)
        self.assertEqual(fresh.history(),[])

    def test_corrupt_collection_refused_and_not_replaced(self):
        s=Studio(self.root,self.profile);s.save_named_current("Primero")
        path=self.profile.config/COLLECTION
        path.write_text("{bad")
        with self.assertRaises(GFSError): s.save_named_current("Segundo")
        self.assertEqual(path.read_text(),"{bad")
        with self.assertRaises(GFSError): self.profile.library_entries()

    def test_missing_catalog_reference_blocked(self):
        s=Studio(self.root,self.profile);k=s.save_named_current("Prueba")
        catalog=self.profile.data/"catalog"/self.profile.entries()[0][0]
        catalog.unlink()
        before=(self.profile.config/COLLECTION).read_bytes()
        with self.assertRaises(GFSError): self.profile.set_favorite(k,True)
        self.assertEqual((self.profile.config/COLLECTION).read_bytes(),before)

    def test_multiple_profile_instances_merge(self):
        one=Profile();two=Profile()
        first=one.save_named(ASSET,"Primero",Design("tecnica","ambar","gfs"))
        second=two.save_named(ASSET,"Segundo",Design("tecnica","ambar","gfs"))
        one.set_favorite(first,True);two.set_favorite(second,True)
        self.assertEqual({k for k,_ in Profile().library_entries(favorites_only=True)},{first,second})

    def test_concurrent_named_saves_do_not_lose_collection_entries(self):
        from concurrent.futures import ThreadPoolExecutor
        design=Design("tecnica","ambar","gfs")
        def save(i):
            p=Profile()
            key=p.save_named(ASSET,f"Diseño {i}",design)
            p.set_favorite(key,True)
            return key
        with ThreadPoolExecutor(max_workers=4) as pool:
            keys=set(pool.map(save,range(8)))
        self.assertEqual({k for k,_ in Profile().library_entries(favorites_only=True)},keys)

    def test_collection_symlink_not_followed(self):
        s=Studio(self.root,self.profile);s.save_named_current("Prueba")
        path=self.profile.config/COLLECTION;path.unlink()
        outside=self.home/"ajeno";outside.write_text("conservar")
        path.symlink_to(outside)
        with self.assertRaises(GFSError): s.save_named_current("Otro")
        self.assertEqual(outside.read_text(),"conservar")

class MenuTests(IsolatedHome):
    def setUp(self):
        super().setUp()
        self.src=self.home/"package";self.src.mkdir()
        names=["iniciar.sh","bootstrap.py","diagnostico.sh","comprobar_xdg.py","gfs/xdg_permissions.py","gfs/xdg.py","GUIA_INSTALACION.html","gfs_gui.py","assets/geofront-app.svg","installer.py","desinstalar.sh","setup_gui.py","gfs/setup_gui.py","gfs/ux_messages.py","gfs/i18n.py","gfs/translations.py","INSTALLATION_GUIDE.html"]
        lines=[]
        for name in names:
            p=self.src/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_text("demo "+name)
            lines.append(hashlib.sha256(p.read_bytes()).hexdigest()+"  ./"+name)
        (self.src/"MANIFEST.sha256").write_text("\n".join(lines)+"\n")

    def test_menu_executable_argv_and_independent_remove(self):
        installer.install(self.src)
        path=installer.service_path()
        root,program,desktop=installer.paths()
        self.assertTrue(path.stat().st_mode&0o100)
        self.assertEqual(path.parent,self.profile.data.parent/"kio"/"servicemenus")
        content=path.read_text()
        self.assertIn("MimeType=inode/directory;",content)
        self.assertIn("X-KDE-Protocols=file",content)
        self.assertIn("X-KDE-MaxNumberOfUrls=32",content)
        self.assertIn("Name[es]=Personalizar con GEOFRONT",content)
        line=next(l[5:] for l in content.splitlines() if l.startswith("Exec="))
        self.assertEqual(shlex.split(line),[str(program/"iniciar.sh"),"--dolphin","%U"])
        self.assertIn("retirado",installer.menu_uninstall())
        self.assertFalse(path.exists());self.assertTrue(desktop.exists())
        self.assertTrue(program.exists())
        installer.menu_install();self.assertTrue(path.exists())
        self.assertIn("ya está",installer.menu_install())
        installer.uninstall();self.assertFalse(path.exists())

    def test_foreign_menu_collision(self):
        path=installer.service_path();path.parent.mkdir(parents=True)
        path.write_text("ajeno")
        with self.assertRaises(GFSError): installer.install(self.src)
        self.assertEqual(path.read_text(),"ajeno")
        self.assertFalse(installer.paths()[1].exists())

    def test_modified_service_refuses_uninstall_before_removing_launcher(self):
        installer.install(self.src)
        path=installer.service_path();path.write_text("modificado")
        with self.assertRaises(GFSError): installer.uninstall()
        with self.assertRaises(GFSError): installer.menu_uninstall()
        self.assertTrue(installer.paths()[2].exists())
        self.assertEqual(path.read_text(),"modificado")

    def test_old_version_and_favorites_survive_uninstall(self):
        old=self.profile.data/"program"/"0.2";old.mkdir(parents=True);self.profile.data.chmod(0o700);old.parent.chmod(0o700);old.chmod(0o700)
        (old/"old.txt").write_text("old")
        old_menu=installer.paths()[2].with_name("io.geofront.FolderStudio.v02.desktop")
        old_menu.parent.mkdir(parents=True)
        old_menu.write_text("old menu")
        key=Studio(self.root,self.profile).save_named_current("Persistente")
        self.profile.set_favorite(key,True)
        installer.install(self.src);installer.uninstall();installer.install(self.src)
        self.assertEqual((old/"old.txt").read_text(),"old")
        self.assertEqual(old_menu.read_text(),"old menu")
        self.assertEqual(Profile().library_entries(favorites_only=True)[0][0],key)

    def test_service_symlink_refused(self):
        path=installer.service_path();path.parent.mkdir(parents=True)
        other=self.home/"archivo";other.write_text("ajeno")
        path.symlink_to(other)
        with self.assertRaises(GFSError):installer.install(self.src)
        self.assertEqual(other.read_text(),"ajeno")

if HAVE_QT:
    from gfs.gui import MainWindow,LibraryDialog,W,USER,YES,NO,STYLE

@unittest.skipUnless(HAVE_QT,"Qt no instalado")
class ContextGuiTests(BetaHome):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)

    def window(self):
        w=MainWindow(Studio(self.lab,self.profile),contextual=True)
        self.addCleanup(w.close)
        return w

    def test_cancel_and_invalid_never_fallback_to_lab(self):
        w=self.window()
        self.assertEqual(w.active_targets(),[])
        self.assertFalse(w.apply_button.isEnabled())
        with patch.object(W.QMessageBox,"question",return_value=NO):
            self.assertFalse(w.load_dolphin([self.a.as_uri()]))
        self.assertEqual(w.active_targets(),[])
        with patch.object(w,"alert") as alert:
            self.assertFalse(w.load_dolphin([self.lab.as_uri(),self.a.as_uri()]))
            alert.assert_called_once()
        self.assertFalse(w.restore_button.isEnabled())
        self.assertFalse((self.lab/".directory").exists())
        self.assertEqual(w.studio.history(),[])

    def test_beta_multiselection_cancel_then_confirm(self):
        w=self.window()
        with patch.object(W.QMessageBox,"question",return_value=YES):
            self.assertTrue(w.load_dolphin([self.a.as_uri(),self.b.as_uri()]))
        self.assertEqual(w.active_targets(),[self.a.name,self.b.name])
        self.assertEqual(w.studio.history(),[])
        with patch.object(w,"confirm",return_value=False):
            w.apply_button.click()
        self.assertEqual(w.studio.history(),[])
        with patch.object(w,"confirm",return_value=True),patch("gfs.gui.run_dialog",return_value=1):
            w.apply_button.click()
        self.assertEqual(len(w.studio.history()),2)
        self.assertEqual(w.active_targets(),[])
        self.assertFalse(w.apply_button.isEnabled())

    def test_lab_context_only_child(self):
        sub=self.lab/"hija";sub.mkdir()
        w=self.window()
        self.assertTrue(w.load_dolphin([sub.as_uri()]))
        self.assertEqual(w.active_targets(),[sub.name])
        self.assertTrue(w.apply_button.isEnabled())

    def test_named_save_button_cancel_and_ok(self):
        w=self.window()
        with patch.object(W.QInputDialog,"getText",return_value=("Cancelado",False)):
            w.save_current()
        self.assertEqual(self.profile.library_entries(),[])
        with patch.object(W.QInputDialog,"getText",return_value=("Mi diseño",True)):
            w.save_current()
        entries=self.profile.library_entries()
        self.assertEqual([v["name"] for _,v in entries if v["named"]],["Mi diseño"])
        self.assertEqual(w.studio.history(),[])

    def test_library_filter_toggle_and_preview_only(self):
        w=self.window()
        k=w.studio.save_named_current("Personal")
        dlg=LibraryDialog(self.profile,w)
        dlg.listing.setCurrentRow(next(i for i in range(dlg.listing.count()) if dlg.listing.item(i).data(USER)==k))
        dlg.favorite.click()
        dlg.filter.setChecked(True)
        self.assertEqual(dlg.listing.count(),1)
        dlg.use.click()
        self.assertEqual(dlg.chosen_key,k)
        w.studio.choose_saved(k);w.refresh_design()
        self.assertIn("Personal",w.mode.text())
        self.assertFalse((self.lab/".directory").exists())
        self.assertEqual(w.studio.history(),[])
        dlg2=LibraryDialog(self.profile,w);dlg2.filter.setChecked(True);dlg2.favorite.click()
        self.assertEqual(dlg2.listing.count(),0)
        self.assertEqual(len(self.profile.library_entries()),2)
