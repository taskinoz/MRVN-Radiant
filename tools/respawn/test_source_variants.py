"""Cross-target material and scene conversions. GPL-2.0-or-later."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from PIL import Image
from build_minecraft_ports import write_dds_bc1
from build_source_variants import runtime_image, read_runtime_image, normalize_scene_normals
from build_tf1_quake_textures import write_vtf
from source_engine import read_vtf


class VariantTests(unittest.TestCase):
    def test_runtime_albedo_ignores_black_editor_placeholder(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);material=root/'assets/material/world/test_wld.json'
            material.parent.mkdir(parents=True)
            material.write_text(json.dumps({'$textures':{'0':'texture/world/test.rpak'}}))
            dds=root/'assets/texture/world/test.dds';dds.parent.mkdir(parents=True)
            image=Image.new('RGBA',(4,4),(255,0,0,255))
            write_dds_bc1(dds,[(4,4,image.tobytes())])
            self.assertEqual(runtime_image(root,'world/test'),dds)
            self.assertEqual(read_runtime_image(dds).getpixel((0,0)),(255,0,0,255))

    def test_vtf_bgra_payload_roundtrips_rgba(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.vtf';rgba=bytes([17,81,129,200])*16
            write_vtf(path,4,4,[(4,4,rgba)])
            image=read_vtf(path.read_bytes())
            self.assertEqual(image.getpixel((0,0)),(17,81,129,200))

    def test_scene_normal_is_normalized_without_moving_vertices(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.rsm'
            vertex=struct.pack('<8f4B2f',1,2,3,0,0,2,.25,.5,255,255,255,255,.1,.2)
            path.write_bytes(struct.pack('<4sII',b'RSM1',1,1)+b'm'+struct.pack('<2I',1,3)+vertex+struct.pack('<3I',0,0,0))
            normalize_scene_normals(path)
            self.assertEqual(struct.unpack_from('<6f',path.read_bytes(),21),(1,2,3,0,0,1))


if __name__=='__main__':unittest.main()
