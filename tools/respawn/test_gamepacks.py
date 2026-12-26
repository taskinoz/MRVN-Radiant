"""The editor's entity definitions: valid XML, and no class defined twice for a game."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ElementTree

import build_editor_models
import entity_keys

PACKS = Path(__file__).resolve().parents[2] / 'install' / 'gamepacks'


class GamepackTests(unittest.TestCase):
    def test_entity_definitions(self):
        for pack in ('ApexLegends', 'Titanfall1', 'Titanfall2', 'TitanfallOnline'):
            seen = set()
            for path in sorted((PACKS / f'{pack}.game' / pack).glob('*.ent')):
                root = ElementTree.parse(path).getroot()    # a missing </classes> fails here
                lists = {e.get('name') for e in root.iter('list')}
                for entity in root:
                    if entity.tag in ('point', 'group'):
                        with self.subTest(pack=pack, entity=entity.get('name')):
                            self.assertNotIn(entity.get('name'), seen)
                            seen.add(entity.get('name'))
                            for key in entity:
                                self.assertTrue(key.tag.islower() or key.tag in lists, key.tag)
                            # The editor stops at startup on these (radiant/eclass_xml.cpp).
                            bits = [int(f.get('bit')) for f in entity.iter('flag')]
                            self.assertEqual(sorted(set(bits)), sorted(bits), 'flag bit used twice')
                            self.assertTrue(all(0 <= bit < 32 for bit in bits))
                            for key in entity:
                                if key.tag != 'n':
                                    self.assertTrue(key.get('key') and key.get('name'), ElementTree.tostring(key))
            self.assertTrue(seen, pack)

    def test_world_keeps_its_brushes(self):
        # As a point class it made the editor open every map without its brushes (27 November to 26 December 2026).
        for path in PACKS.glob('*.game/*/*.ent'):
            for entity in ElementTree.parse(path).getroot():
                if entity.get('name') == 'worldspawn':
                    self.assertEqual(entity.tag, 'group', path)

    def test_tf1_packs_agree(self):
        # TF1 and TFO read the same maps; only info_intermission (needed by R1Delta) is described differently.
        def classes(pack):
            return {e.get('name'): ElementTree.tostring(e).strip()
                    for path in (PACKS / f'{pack}.game' / pack).glob('*.ent')
                    for e in ElementTree.parse(path).getroot() if e.tag in ('point', 'group')}
        r1, tfo = classes('Titanfall1'), classes('TitanfallOnline')
        self.assertEqual(set(r1), set(tfo))
        self.assertEqual([name for name in r1 if r1[name] != tfo[name]], ['info_intermission'])

    def test_retail_keys_are_described(self):
        for pack in ('ApexLegends', 'Titanfall1', 'Titanfall2', 'TitanfallOnline'):
            path = PACKS / f'{pack}.game' / pack / 'retail_entities.ent'
            text = path.read_text(encoding='utf-8')
            self.assertEqual(entity_keys.annotate(text), text, f'run entity_keys.py {path}')
            for entity in ElementTree.fromstring(text.encode()):
                bits = [e.get('bit') for e in entity.iter('flag')]
                self.assertEqual(len(bits), len(set(bits)))
                self.assertEqual(entity.tag == 'group', entity.get('box') is None)
                for key in entity:
                    with self.subTest(pack=pack, entity=entity.get('name'), key=key.get('key')):
                        self.assertFalse(key.text.startswith('Set on'))     # retail counts alone

    def test_marker_models(self):
        for pack, names in build_editor_models.USED.items():
            root = PACKS / f'{pack}.game' / pack
            for path in root.glob('*.ent'):
                for entity in ElementTree.parse(path).getroot():
                    if entity.get('model'):
                        with self.subTest(pack=pack, entity=entity.get('name')):
                            self.assertEqual((root / entity.get('model')).read_text(encoding='utf-8'),
                                             build_editor_models.obj(build_editor_models.MODELS[entity.get('model')]))

    def test_game_files(self):
        for path in (PACKS / 'games').glob('*.game'):
            with self.subTest(game=path.name):
                game = ElementTree.parse(path).getroot()
                self.assertTrue((PACKS / path.name / game.get('basegame') / 'entities.ent').is_file())
                ElementTree.parse(PACKS / path.name / 'default_build_menu.xml')


if __name__ == '__main__':
    unittest.main()
