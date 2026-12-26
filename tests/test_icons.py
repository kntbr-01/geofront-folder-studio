from __future__ import annotations

import base64
import errno
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zlib

from gfs.backend import LabBackend, GFSError, Conflict, STATE
from gfs.desktop_entry import parse
from gfs.designs import Design, SHAPES, SYMBOLS, PALETTE
from gfs.icons import IconAsset, design_asset, import_file, normalize, gallery_html, preview_html, ICONS, PREVIEWS
from gfs.raster import IconError, PNG_MAGIC, _chunk, rgba_png, normalize_png, normalize_ico
from gfs.svg import normalize_svg

PACKAGE=Path(__file__).absolute().parent.parent
SVG=b'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect x="1" y="1" width="30" height="30" fill="#80602c"/></svg>'

def png_ico(frames):
    index=6+len(frames)*16
    directory=bytearray(struct.pack("<HHH",0,1,len(frames)))
    body=bytearray()
    for w,h,depth,payload in frames:
        directory.extend(struct.pack("<BBBBHHII",w%256,h%256,0,0,1,depth,len(payload),index+len(body)))
        body.extend(payload)
    return bytes(directory+body)

def dib_ico(w,h,depth,pixels,mask):
    header=struct.pack("<IiiHHIIiiII",40,w,h*2,1,depth,0,len(pixels),0,0,0,0)
    return png_ico([(w,h,depth,header+pixels+mask)])

def raw_png(w,h,depth,typ,raw,*chunks,interlace=0):
    return PNG_MAGIC+_chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,depth,typ,0,0,interlace))+b"".join(chunks)+_chunk(b"IDAT",zlib.compress(raw))+_chunk(b"IEND",b"")

class DesignTests(unittest.TestCase):
    def test_all_shapes_symbols_palette(self):
        for shape in SHAPES:
            for symbol in SYMBOLS:
                with self.subTest(shape=shape,symbol=symbol):
                    a=design_asset(Design(shape,"#347B9E",symbol))
                    self.assertEqual((a.width,a.height,a.extension),(128,128,"svg"))
                    self.assertEqual(a,normalize(a.data,"svg"))
        for color in PALETTE:
            design_asset(Design("clasica",color,"gfs"))
    def test_shapes_unique(self):
        assets=[design_asset(Design(s,"ambar","gfs")).data for s in SHAPES]
        # Distinguish real geometry rather than title only.
        paths=[ET.fromstring(a).findall("{http://www.w3.org/2000/svg}path")[0].get("d") for a in assets]
        self.assertEqual(len(set(paths)),len(SHAPES))
    def test_custom_color_and_symbol(self):
        a=design_asset(Design("tecnica","#123456","codigo","#FEDCBA"))
        self.assertIn(b"#FEDCBA",a.data)
        self.assertIn(b"stroke-linecap",a.data)
        self.assertNotEqual(a.digest,design_asset(Design("tecnica","ambar","codigo")).digest)
    def test_invalid_design(self):
        for d in (Design("x"),Design(color='red"/><script>'),Design(symbol="x"),Design(symbol_color="url(external)"),Design(color="#123")):
            with self.subTest(d=d),self.assertRaises(IconError): design_asset(d)
    def test_gallery_and_preview_exact_resource(self):
        asset=design_asset(Design("tecnica","ambar","gfs"))
        p=preview_html(asset,"<prueba>")
        self.assertIn(base64.b64encode(asset.data),p)
        self.assertEqual(p.count(base64.b64encode(asset.data)),1)
        self.assertIn(b"&lt;prueba&gt;",p)
        self.assertIn(b"Content-Security-Policy",p)
        self.assertIn(b"16 px",p)
        g=gallery_html()
        for code in SHAPES: self.assertIn(code.encode(),g)
        self.assertNotIn(b"<script",g)

class SVGTests(unittest.TestCase):
    def test_static_svg_normalized(self):
        normalized,w,h=normalize_svg(SVG)
        self.assertEqual((w,h),(32,32))
        self.assertEqual(normalized,normalize_svg(normalized)[0])
    def test_bundled_icon(self):
        a=import_file(PACKAGE/"assets/geofront-lab.svg")
        self.assertEqual(a.extension,"svg")
    def test_gradient_and_local_reference(self):
        data=b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><defs><linearGradient id="a"><stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#fff"/></linearGradient></defs><path d="M1 1L23 1V23H1Z" fill="url(#a)"/></svg>'
        self.assertIn(b"url(#a)",normalize_svg(data)[0])
    def test_scaled_dimensions(self):
        _,w,h=normalize_svg(b'<svg xmlns="http://www.w3.org/2000/svg" width="2048" height="1024"><rect width="10" height="10"/></svg>')
        self.assertEqual((w,h),(1024,512))
    def test_reject_unsafe_svg_vectors(self):
        payloads=[
          b'<script>alert(1)</script>',b'<image href="https://example.com/a.png"/>',
          b'<foreignObject/>',b'<rect width="1" height="1" onload="x"/>',
          b'<use href="#some"/>',b'<rect width="1" height="1" style="fill:url(http://evil)"/>',
          b'<path d="M1 1L2 2" fill="url(https://example.com/a)"/>',
          b'<path d="M1 1L2 2" fill="url(#unresolved)"/>',
          b'<path id="one" d="M1 1L2 2"/><path id="one" d="M1 1L2 2"/>',
          b'<g transform="scale(1000)"><rect width="1" height="1"/></g>',
          b'<rect width="9999999" height="1"/>',b'<animate/>',
          b'<filter id="x"/>',b'<style>rect{fill:red}</style>',b'<rect fill="var(--x)"/>',
          b'<g>'*17+b'<rect width="1" height="1"/>'+b'</g>'*17,
          b'<g transform="scale(1)">'*4+b'<rect width="1" height="1"/>'+b"</g>"*4,
          b'<rect width="1" height="1"/>'*513,
          b'<path d="M1 1L1e200 2"/>',b'<text>hello</text>',
        ]
        for body in payloads:
            with self.subTest(body=body[:80]),self.assertRaises(IconError):
                normalize_svg(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'+body+b'</svg>')
    def test_dtd_and_processing_instructions(self):
        for pre in (b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>',b'<?xml-stylesheet href="http://evil"?>',b'<!--comment-->'):
            with self.assertRaises(IconError): normalize_svg(pre+SVG)
    def test_bounds_and_wrong_namespace(self):
        for data in (b"<svg viewBox='0 0 24 24'/>", b"x"*262145,
                     b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 99999 1"/>',
                     b'<svg xmlns="http://www.w3.org/2000/svg"/>'):
            with self.assertRaises(IconError): normalize_svg(data)

class RasterTests(unittest.TestCase):
    def test_rgba_roundtrip(self):
        png=rgba_png(2,2,b"\xff\x00\x00\xff"*4)
        norm,w,h=normalize_png(png)
        self.assertEqual((w,h),(2,2))
        self.assertEqual(norm,png)
    def test_removes_text_metadata(self):
        png=rgba_png(1,1,b"\x00\x11\x22\xff")
        marked=png[:-12]+_chunk(b"tEXt",b"Comment\0private")+png[-12:]
        self.assertEqual(normalize_png(marked)[0],png)
    def test_palette_transparency(self):
        p=raw_png(2,1,1,3,b"\x00\x40",_chunk(b"PLTE",b"\x00\x00\x00\xff\xff\xff"),_chunk(b"tRNS",b"\0\xff"))
        normalized,w,h=normalize_png(p)
        self.assertEqual((w,h),(2,1))
        self.assertIn(_chunk(b"PLTE",b"\x00\x00\x00\xff\xff\xff"),normalized)
        self.assertIn(_chunk(b"tRNS",b"\0\xff"),normalized)
        self.assertEqual(normalize_png(normalized)[0],normalized)
    def test_invalid_palette_index(self):
        p=raw_png(1,1,2,3,b"\x00\xc0",_chunk(b"PLTE",b"\x00\x00\x00"))
        with self.assertRaises(IconError): normalize_png(p)
    def test_reject_corrupt_png(self):
        p=rgba_png(1,1,b"\x00\x11\x22\xff")
        bad=bytearray(p);bad[30]^=1
        for data in (bytes(bad),p[:-1],p+b"x",b"not png",p[:-12]+_chunk(b"acTL",b"\0"*8)+p[-12:],
                     p[:-12]+_chunk(b"ABCD",b"x")+p[-12:],raw_png(1025,1,8,6,b""),
                     raw_png(1,1,8,6,b"\0"+b"X"*1000000),raw_png(1,1,8,6,b"\5"+b"X"*4),
                     raw_png(1,1,16,6,b""),raw_png(1,1,8,6,b"\0"+b"X"*4,interlace=1)):
            with self.subTest(data=data[:20]),self.assertRaises(IconError): normalize_png(data)
    def test_png_ico_biggest_frame(self):
        a=rgba_png(16,16,b"\x00\x00\x00\xff"*256)
        b=rgba_png(32,32,b"\xff\x00\x00\xff"*1024)
        png,w,h=normalize_ico(png_ico([(16,16,32,a),(32,32,32,b)]))
        self.assertEqual((png,w,h),(b,32,32))
    def test_dib_32_alpha_mask(self):
        # two pixels, BGRX/A red and blue, legacy zero alpha plus AND bit for second.
        ico=dib_ico(2,1,32,bytes([0,0,255,0,255,0,0,0]),bytes([0x40,0,0,0]))
        png,w,h=normalize_ico(ico)
        self.assertEqual((w,h),(2,1))
        self.assertEqual(png,rgba_png(2,1,bytes([255,0,0,255,0,0,255,0])))
    def test_dib_24(self):
        ico=dib_ico(1,1,24,bytes([12,34,56,0]),bytes(4))
        self.assertEqual(normalize_ico(ico)[0],rgba_png(1,1,bytes([56,34,12,255])))
    def test_reject_bad_ico(self):
        p=rgba_png(1,1,b"\0"*4)
        valid=png_ico([(1,1,32,p)])
        invalid=bytearray(valid);struct.pack_into("<I",invalid,18,0)
        for data in (b"",bytes(invalid),valid[:-1],png_ico([(2,2,32,p)]),png_ico([(1,1,4,b"x")])):
            with self.assertRaises(IconError): normalize_ico(data)

class StoreTests(unittest.TestCase):
    def setUp(self):
        # Modos de la regresión histórica deterministas; solo este proceso de pruebas.
        self.addCleanup(os.umask,os.umask(0o022))
        self.temp=tempfile.TemporaryDirectory(prefix="gfs-icons-",dir=Path(__file__).absolute().parent.parent)
        self.addCleanup(self.temp.cleanup)
        env=patch.dict(os.environ, {"HOME":self.temp.name});env.start();self.addCleanup(env.stop)
        self.root=Path(self.temp.name)/"GFS-PRUEBA";self.root.mkdir()
        self.engine=LabBackend(self.root)
        self.dot=self.root/".directory"
        self.src=Path(self.temp.name)/"fuente ñ.svg";self.src.write_bytes(SVG)
    def test_dry_runs_are_pure(self):
        self.engine.inspect(None,str(self.src))
        self.engine.store_icon(str(self.src))
        self.engine.preview(str(self.src))
        self.assertEqual(list(self.root.iterdir()),[])
    def test_import_persists_after_source_removal_and_restore(self):
        original=b"[Desktop Entry]\nComment=Prueba GEOFRONT\n"
        self.dot.write_bytes(original)
        self.engine.apply(None,str(self.src))
        target=Path(parse(self.dot.read_bytes()).icon)
        self.assertEqual(target.parent,self.root/STATE/ICONS)
        self.assertEqual(target.read_bytes(),normalize_svg(SVG)[0])
        self.assertEqual(target.stem,hashlib.sha256(target.read_bytes()).hexdigest())
        self.src.unlink()
        self.assertTrue(target.exists())
        self.engine.restore(None)
        self.assertEqual(self.dot.read_bytes(),original)
        self.assertTrue(target.exists())
    def test_generate_reuse_across_folders(self):
        a,b=self.root/"A",self.root/"B";a.mkdir();b.mkdir()
        asset=design_asset(Design("tecnica","ambar","gfs"))
        self.engine.apply("A",asset)
        self.engine.apply("B",asset)
        data1=(a/".directory").read_bytes();data2=(b/".directory").read_bytes()
        self.assertEqual(data1,data2)
        self.assertEqual(len(list((self.root/STATE/ICONS).iterdir())),1)
        self.engine.restore("A");self.assertFalse((a/".directory").exists())
        self.assertTrue(Path(parse(data2).icon).exists())
        self.engine.restore("B");self.assertFalse((b/".directory").exists())
    def test_successive_designs_restore_original_custom(self):
        original=b"[Desktop Entry]\nIcon=folder-blue\nComment=Metadato\n"
        self.dot.write_bytes(original)
        self.engine.apply(None,design_asset(Design("recortada","violeta","foto")))
        self.engine.apply(None,str(self.src))
        self.engine.restore(None)
        self.assertEqual(self.dot.read_bytes(),original)
    def test_ico_normalized_to_png(self):
        src=Path(self.temp.name)/"source.ico"
        src.write_bytes(png_ico([(1,1,32,rgba_png(1,1,b"\xff\0\0\xff"))]))
        self.engine.apply(None,str(src))
        stored=Path(parse(self.dot.read_bytes()).icon)
        self.assertEqual(stored.suffix,".png")
        self.assertTrue(stored.read_bytes().startswith(PNG_MAGIC))
    def test_preview_only_writes_html(self):
        result=self.engine.preview(design_asset(Design("vertical","menta","libro")),confirm=True)
        path=Path(result["path"])
        self.assertEqual(path.parent,self.root/STATE/PREVIEWS)
        self.assertTrue(path.is_file())
        self.assertFalse(self.dot.exists())
        self.assertFalse((self.root/STATE/ICONS).exists())
        self.assertEqual(self.engine.history(),[])
    def test_external_change_blocks_new_design_and_restore(self):
        self.engine.apply(None,str(self.src))
        external=b"[Desktop Entry]\nIcon=external\nComment=Externo\n"
        self.dot.write_bytes(external)
        with self.assertRaises(Conflict): self.engine.apply(None,design_asset(Design()))
        with self.assertRaises(Conflict): self.engine.restore(None)
        self.assertEqual(self.dot.read_bytes(),external)
    def test_forged_asset_rejected(self):
        with self.assertRaises(IconError): self.engine.apply(None,IconAsset(b"<script/>","svg",24,24))
        self.assertFalse(self.dot.exists())
    def test_invalid_source_before_any_write(self):
        self.src.write_bytes(b"not svg")
        with self.assertRaises(IconError):self.engine.apply(None,str(self.src))
        self.assertEqual(list(self.root.iterdir()),[])
    def test_source_symlink_and_fifo(self):
        link=Path(self.temp.name)/"alias.svg";link.symlink_to(self.src)
        fifo=Path(self.temp.name)/"fifo.svg";os.mkfifo(fifo)
        for path in (link,fifo):
            with self.assertRaises((IconError,OSError)):self.engine.apply(None,str(path))
        self.assertEqual(list(self.root.iterdir()),[])
    def test_hash_collision_or_tampered_file_refused(self):
        item=self.engine.store_icon(str(self.src),confirm=True)
        stored=Path(item["path"])
        stored.write_bytes(b"tampered")
        with self.assertRaises(IconError):self.engine.apply(None,str(self.src))
        self.assertFalse(self.dot.exists())
        self.assertEqual(stored.read_bytes(),b"tampered")
    def test_storage_symlink_refused(self):
        # Make journal through an ordinary theme apply/restore.
        self.engine.apply(None,"folder-red");self.engine.restore(None)
        outside=Path(self.temp.name)/"outside";outside.mkdir()
        (self.root/STATE/ICONS).symlink_to(outside,target_is_directory=True)
        with self.assertRaises(OSError):self.engine.apply(None,str(self.src))
        self.assertEqual(list(outside.iterdir()),[])
        self.assertFalse(self.dot.exists())
    def test_target_outside_lab_refused_with_valid_asset(self):
        with self.assertRaises(GFSError):self.engine.apply(self.root.parent,str(self.src))
        self.assertEqual(list(self.root.iterdir()),[])
    def test_expected_icon_revision_changed(self):
        plan=self.engine.inspect(None,str(self.src))
        self.src.write_bytes(SVG.replace(b"#80602c",b"#123456"))
        with self.assertRaises(Conflict):self.engine.apply(None,str(self.src),expected_icon=plan["proposed"])
        self.assertFalse(self.dot.exists())
    def test_icon_store_disk_failure_never_changes_directory(self):
        external=b"[Desktop Entry]\nComment=Prueba\n"
        self.dot.write_bytes(external)
        with patch("gfs.backend._write_all",side_effect=OSError(errno.ENOSPC,"simulado")):
            with self.assertRaises(OSError): self.engine.apply(None,str(self.src))
        self.assertEqual(self.dot.read_bytes(),external)
        self.assertEqual(list((self.root/STATE/ICONS).iterdir()),[])
    def test_same_device_submount_refused(self):
        target=self.root/"A";target.mkdir()
        def mount_id(fd):
            return 2 if os.fstat(fd).st_ino==target.stat().st_ino else 1
        with patch("gfs.backend._mount_id",side_effect=mount_id):
            with self.assertRaises(GFSError):self.engine.apply("A",str(self.src))
        self.assertFalse((target/".directory").exists())
        self.assertFalse((self.root/STATE).exists())
    def test_store_submount_refused(self):
        self.engine.apply(None,"folder-red");self.engine.restore(None)
        icons=self.root/STATE/ICONS;icons.mkdir(mode=0o700)
        def mount_id(fd):
            return 2 if os.fstat(fd).st_ino==icons.stat().st_ino else 1
        with patch("gfs.backend._mount_id",side_effect=mount_id):
            with self.assertRaises(GFSError):self.engine.apply(None,str(self.src))
        self.assertFalse(self.dot.exists())
        self.assertEqual(list(icons.iterdir()),[])
    def test_state_submount_refused(self):
        state=self.root/STATE;state.mkdir(mode=0o700)
        def mount_id(fd):
            return 2 if os.fstat(fd).st_ino==state.stat().st_ino else 1
        with patch("gfs.backend._mount_id",side_effect=mount_id):
            with self.assertRaises(GFSError):self.engine.apply(None,str(self.src))
        self.assertFalse(self.dot.exists())
        self.assertEqual(list(state.iterdir()),[])
    def test_cli_catalog_generate_apply_preview_restore(self):
        cmd=[sys.executable,str(PACKAGE/"gfs.py"),"--lab-root",str(self.root),"--json"]
        def run(*args):
            p=subprocess.run(cmd+list(args),capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)
            return json.loads(p.stdout)
        self.assertIn("tecnica",run("catalog")["formas"])
        self.assertFalse(list(self.root.iterdir()))
        plan=run("apply-design","--shape","tecnica","--symbol","gfs")
        self.assertTrue(plan[0]["would_change"]);self.assertFalse(list(self.root.iterdir()))
        g=run("generate","--shape","tecnica","--symbol","gfs","--yes")
        self.assertTrue(Path(g["path"]).is_file())
        self.assertFalse(self.dot.exists())
        p=run("preview","--file",g["path"],"--yes")
        self.assertTrue(Path(p["path"]).is_file())
        self.assertEqual(run("apply-design","--shape","tecnica","--symbol","gfs","--yes")[0]["status"],"Aplicado")
        self.assertEqual(parse(self.dot.read_bytes()).icon,g["path"])
        self.assertEqual(run("restore","--yes")[0]["status"],"Restaurado")

if __name__=="__main__":
    unittest.main()
