"""Regresiones de empaquetado y compatibilidad pública 1.0.0."""
from pathlib import Path
import unittest
from gfs import __version__
from gfs.designs import Design, PALETTE, color_value
from gfs.icons import design_asset
from gfs.profile import Profile
from test_alpha import IsolatedHome
import installer

class ReleaseTests(IsolatedHome):
    def test_versioned_install_and_context(self):
        self.assertEqual(__version__,"1.0.0")
        self.assertEqual(installer.VERSION,__version__)
        root,program,desktop=installer.paths()
        self.assertEqual(program,root/"program"/__version__)
        self.assertEqual(desktop.name,"io.geofront.FolderStudio.v100.desktop")
        self.assertEqual(installer.service_path().name,"io.geofront.FolderStudio.v100.servicemenu.desktop")
        self.assertIn(b"Personalizar con GEOFRONT",installer.service_text(program))
        self.assertIn(b"1.0.0",installer.service_text(program))
        self.assertTrue(installer.service_text(program).endswith(b" --dolphin %U\n"))

    def test_052_installation_recognized_without_changing_it(self):
        root,_,_=installer.paths()
        old=root/"program"/"0.5.2"
        old.mkdir(parents=True,mode=0o700)
        # Standard private hierarchy expected by installer.
        root.chmod(0o700);old.parent.chmod(0o700)
        (old/"evidence").write_text("ficticio")
        self.assertTrue(installer.status()["previous"])
        self.assertEqual((old/"evidence").read_text(),"ficticio")

    def test_old_color_key_same_render_not_public_palette(self):
        # Old serialized value only; not a graphic or a preset name.
        old="nerv"
        self.assertNotIn(old,PALETTE)
        self.assertEqual(color_value(old),color_value("carmesi"))
        self.assertEqual(design_asset(Design("clasica",old,"gfs")),
                         design_asset(Design("clasica","carmesi","gfs")))

    def test_old_color_profile_and_named_favorite_remain_readable(self):
        design=Design("tecnica","nerv","gfs")
        asset=design_asset(design)
        profile=Profile()
        profile.save_settings(design,True)
        key=profile.save_named(asset,"Ejemplo ficticio",design)
        profile.set_favorite(key,True)
        reread=Profile()
        self.assertEqual(reread.settings(),(design,True))
        self.assertEqual(reread.load_library(key)[0],asset)
        self.assertEqual(reread.library_entries(favorites_only=True)[0][0],key)
