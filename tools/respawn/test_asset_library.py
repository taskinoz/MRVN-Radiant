import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PIL import Image

import asset_library as al

VMT = '"{}"\n{{\n"$basetexture" "{}"\n"$surfaceprop" "concrete"\n{}\n}}\n'


class AssetLibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.assets = self.root / 'assets'

    def test_shader_flags(self):
        self.assertIn('$surfaceprop glass', al.shader_text('textures/a', '.jpg', 'glass'))
        self.assertNotIn('$surfaceprop', al.shader_text('textures/a', '.jpg', 'default'))
        self.assertIn('$compileflag trans\n', al.shader_text('textures/a', '.jpg', translucent=True))
        self.assertIn('$compileflag alphashadow', al.shader_text('textures/a', '.png', cut_out=True))

    def test_library_keeps_your_files_and_shared_ones(self):
        mine = self.assets / 'textures/world/mine.jpg'
        mine.parent.mkdir(parents=True)
        mine.write_bytes(b'mine')
        picture = Image.new('RGBA', (2048, 1024), (200, 10, 10, 0))
        with al.Library(self.assets, 'one') as library:
            library.material('world/mine', picture)
            library.material('world/both', picture, cut_out=True)
            library.material('world/first', picture)
            library.material('models/crate', picture, model=True)
            library.material('vgui/button', picture, model=True)
        with al.Library(self.assets, 'two') as library:
            library.material('world/both', picture, cut_out=True)
        self.assertEqual(mine.read_bytes(), b'mine')
        with Image.open(self.assets / 'textures/world/first.jpg') as image:
            self.assertEqual(image.size, (2048, 1024))  # the editor scales a texture by its image
        self.assertTrue((self.assets / 'models/crate.jpg').is_file())
        self.assertFalse((self.assets / 'vgui').exists())
        text = (self.assets / 'shaders/retail_one.shader').read_text()
        self.assertIn('textures/world/both.png', text)
        self.assertNotIn('world/mine', text)
        al.remove(self.assets, 'one')
        left = sorted(p.relative_to(self.assets).as_posix() for p in self.assets.rglob('*') if p.is_file())
        self.assertEqual(left, ['retail_two.json', 'shaders/retail_two.shader', 'textures/world/both.png', 'textures/world/mine.jpg'])

    def test_second_run_adds(self):
        for name in ('world/a', 'world/b'):
            with al.Library(self.assets, 'one') as library:
                library.material(name, Image.new('RGB', (4, 4)))
        text = (self.assets / 'shaders/retail_one.shader').read_text()
        self.assertIn('textures/world/a\n', text)
        self.assertIn('textures/world/b\n', text)
        self.assertEqual(al.remove(self.assets, 'one'), 3)

    def test_titanfall1(self):
        files = [
            ('materials/world/wall.vtf', b'w'), ('models/crates/box.mdl', b'm'), ('models/crates/box.phy', b'p'),
            ('models/weapons/gun.mdl', b'g'),
            ('materials/world/wall.vmt', VMT.format('LightmappedGeneric', 'World\\wall', '').encode()),
            ('materials/world/glass.vmt', VMT.format('LightmappedGeneric', 'world/wall', '"$translucent" "1"').encode()),
            ('materials/models/crates/box.vmt', VMT.format('VertexLitGeneric', 'world/wall', '').encode()),
            ('materials/models/signs/neon.vmt', VMT.format('UnlitGeneric', 'world/wall', '').encode()),
            ('materials/world/shaft.vmt', VMT.format('Basic', 'world/wall', '"$additive" "1"').encode()),
            ('materials/tools/clip.vmt', VMT.format('LightmappedGeneric', 'world/wall', '').encode()),
            ('materials/fx/smoke.vmt', VMT.format('SpriteCard', 'world/wall', '').encode())]
        with mock.patch.object(al, 'read_vtf', lambda data: Image.new('RGBA', (8, 8))), al.Library(self.assets, 'one') as library:
            al.materials_from_vpk(library, files, self.root)
            self.assertEqual(al.models_from_vpk(library, files), 1)
        self.assertEqual(set(library.shaders), {'textures/world/wall', 'textures/world/glass', 'world/shaft'})
        self.assertIn('trans', library.shaders['world/shaft'])  # an effect on models
        self.assertTrue((self.assets / 'models/signs/neon.jpg').is_file())
        self.assertIn('trans', library.shaders['textures/world/glass'])
        self.assertIn('$surfaceprop concrete', library.shaders['textures/world/wall'])
        self.assertEqual(sorted(p.name for p in (self.assets / 'models/crates').iterdir()), ['box.jpg', 'box.mdl', 'box.phy'])
        self.assertFalse((self.assets / 'models/weapons').exists())

    def test_rpak(self):
        def rsx(_, pak, folder, *options):
            root = folder / 'exported_files'
            for name, kind, flags in (('world\\wall', 'wldc', '0x0'), ('world/fence', 'wldc', '0x10'), ('models/crates/box', 'rgdp', '0x0')):
                path = name.replace('\\', '/')
                for part in ('material', 'texture'):
                    (root / part / path).parent.mkdir(parents=True, exist_ok=True)
                (root / 'material' / f'{path}_{kind}.json').write_text(json.dumps(dict(
                    name=name, width=64, height=32, glueFlags=flags, surfaceProp='metal', shaderType=kind)))
                Image.new('RGBA', (16, 8)).save(root / 'texture' / f'{path}_albedoTexture.png')
            return root
        with mock.patch.object(al, 'run_rsx', rsx), al.Library(self.assets, 'one') as library:
            paths = al.materials_from_rpak(library, None, None, self.root)
            library.paths |= paths
        with al.Library(self.assets, 'two') as other:
            self.assertEqual(other.paths, paths)  # a level finds the common paks' materials
        self.assertEqual(set(library.shaders), {'textures/world/wall', 'textures/world/fence'})
        with Image.open(self.assets / 'textures/world/fence.png') as image:
            self.assertEqual(image.size, (64, 32))
        self.assertTrue((self.assets / 'models/crates/box.jpg').is_file())
        guid = al.string_to_guid('material/models/crates/box_rgdp.rpak')
        self.assertEqual(al.name_materials(f'usemtl box@{guid:016x}\nusemtl other@0123456789abcdef\n', paths),
                         f'usemtl models/crates/box@{guid:016x}\nusemtl other@0123456789abcdef\n')


if __name__ == '__main__':
    unittest.main()
