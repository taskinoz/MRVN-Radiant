"""Season 3 material records on synthetic textures; RePak itself is not run."""
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import apex_materials as am
import stage_r5_map
from flowstate_materials import read_dds
from inspect_bsp import FormatError
from test_flowstate_materials import dds


def records(**entry):
    return {spec['name']: (path, spec, buffer) for path, _, spec, buffer in am.materials({'world/x/a': dict(albedo='a.dds', **entry)})}


class ApexMaterials(unittest.TestCase):
    def test_opaque_has_a_colour_pass_and_solid_depth(self):
        got = records()
        self.assertEqual(set(got), {'world/x/a', 'world/x/a_colpass'})
        path, spec, buffer = got['world/x/a']
        self.assertEqual(path, 'material/world/x/a_wldc.rpak')
        self.assertEqual(spec['$colpassMaterial'], 'material/world/x/a_colpass_wldc.rpak')
        self.assertEqual((spec['depthStencilFlags'], got['world/x/a_colpass'][1]['depthStencilFlags']), ('0x17', '0x5'))
        # The game's own depth material, by GUID: RePak looks for a named one in our files.
        self.assertEqual(spec['$depthPrepassMaterial'], '0xf734f96be92e0e71')
        self.assertEqual(len(buffer), 544)
        self.assertEqual(struct.unpack_from('<f', buffer, 528)[0], 10)

    def test_shader_set_follows_the_textures(self):
        self.assertEqual(records(ao='o.dds')['world/x/a'][1]['shaderSet'], hex(am.OPAQUE['wldc']['ao',]))
        sign = records(emissive='e.dds', ao='o.dds')['world/x/a'][1]  # no map shader reads both
        self.assertEqual(sign['shaderSet'], hex(am.OPAQUE['wldc']['emissive',]))
        glow = [struct.unpack_from('<f', records(**e)['world/x/a'][2], 372)[0] for e in ({}, dict(emissive='e.dds', emissive_intensity=3))]
        self.assertEqual(glow, [0, 3])
        self.assertEqual((sign['textureSlotCount'], sign['$textures']['4']), (5, 'emissive'))
        self.assertEqual(records(cavity='c.dds')['world/x/a'][1]['shaderSet'], hex(am.OPAQUE['wldc'][()]))
        self.assertEqual(records(model=True)['world/x/a'][0], 'material/world/x/a_rgdp.rpak')
        path, spec, _ = records(model='animated')['world/x/a']
        self.assertEqual((path, spec['shaderType'], spec['shaderSet']), ('material/world/x/a_sknp.rpak', 'sknp', hex(am.OPAQUE['sknp']['ao', 'cavity'])))
        self.assertEqual(spec['$depthShadowMaterial'], '0x2b93c99c67cc8b51')

    def test_masked_material_brings_its_own_depth(self):
        got = records(kind='masked', two_sided=True, alpha_test=.25)
        self.assertEqual(len(got), 6)
        spec = got['world/x/a'][1]
        self.assertEqual((spec['glueFlags'], spec['rasterizerFlags']), ('0x72000090', '0x2'))
        self.assertEqual(spec['$depthShadowMaterial'], 'material/depth/world/x/a_shadow_wldc.rpak')
        depth = got['depth/world/x/a_shadow']
        self.assertEqual((depth[1]['rasterizerFlags'], struct.unpack_from('<f', depth[2], 188)[0]), ('0x22', .25))

    def test_glass_is_blended_and_casts_no_shadow(self):
        got = records(kind='translucent')
        self.assertEqual(set(got), {'world/x/a'})
        self.assertEqual((got['world/x/a'][1]['blendStateMask'], got['world/x/a'][1]['$depthShadowMaterial']), ('0x5', '0x0'))

    def test_a_dome_can_stay_out_of_the_live_shadow(self):
        spec = records(kind='unlit', shadows=False)['world/x/a'][1]
        self.assertEqual([spec[f] == '0x0' for f in am.DEPTH_FIELDS], [True, False, True, True])

    def test_two_layers(self):
        got = records(albedo2='b.dds', mask='m.dds', mask_scale=4)
        path, spec, buffer = got['world/x/a']
        self.assertEqual((path, spec['shaderSet'], spec['textureSlotCount']), ('material/world/x/a_wldc.rpak', hex(am.BLENDED), 26))
        self.assertEqual({k: spec['$textures'][k] for k in ('0', '16', '22', '25')}, {'0': 'albedo', '16': 'mask', '22': 'albedo2', '25': 'spec2'})
        self.assertEqual((len(buffer), struct.unpack_from('<f', buffer, 140)[0]), (544, 4))
        self.assertEqual(got['world/x/a_colpass'][1]['shaderSet'], hex(am.BLENDED))

    def test_bad_entries(self):
        for entry in ({'mask': 'm.dds'}, {'albedo2': 'b.dds', 'ao': 'o.dds'}, {'albedo2': 'b.dds', 'kind': 'masked'}, {'albedo2': 'b.dds', 'model': True},
                      {'emissive': 'e.dds', 'kind': 'masked'}, {'kind': 'water'}, {'colour': 'x'}):
            with self.assertRaises(FormatError):
                records(**entry)

    def test_dds_says_srgb(self):
        data, width, height, sizes = am.dds(dds(), True)
        self.assertEqual((width, height, sizes), (8, 8, [32, 8, 8, 8]))
        self.assertEqual(struct.unpack_from('<I', data, 128)[0], 72)
        self.assertEqual(read_dds(data, False)[3], read_dds(dds(), True)[3])
        self.assertEqual(am.dds(am.WHITE, False)[1:], (8, 8, [32]))

    def test_own_paks_are_staged_after_the_shader_pak(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'a.bsp').write_bytes(b'x')
            pak = root / 'mp_mrvn_x_materials.rpak'
            pak.write_bytes(b'p')
            pak.with_suffix('.starpak').write_bytes(b's')
            with mock.patch.object(stage_r5_map, 'bsp_bounds', return_value=((0, 0, 0), (9, 9, 9))):
                manifest = stage_r5_map.build_package(root / 'a.bsp', root / 'out', 'mp_mrvn_x', own_paks=[pak])
                with self.assertRaises(ValueError):
                    stage_r5_map.build_package(root / 'a.bsp', root / 'out2', 'mp_mrvn_y', own_paks=[pak])
            self.assertIn('paks/Win64/mp_mrvn_x_materials.starpak', manifest['files'])
            settings = (root / 'out/platform/scripts/levels/settings/mp_mrvn_x.kv').read_text()
            self.assertLess(settings.index(stage_r5_map.BASE_PAK), settings.index('mp_mrvn_x_materials'))


if __name__ == '__main__':
    unittest.main()
