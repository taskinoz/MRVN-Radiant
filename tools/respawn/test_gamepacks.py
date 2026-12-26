"""The editor's entity definitions: valid XML, and no class defined twice for a game."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ElementTree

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
            self.assertTrue(seen, pack)

    def test_tf1_packs_agree(self):
        # TF1 and TFO read the same maps; only info_intermission (needed by R1Delta) is described differently.
        def classes(pack):
            return {e.get('name'): ElementTree.tostring(e).strip()
                    for path in (PACKS / f'{pack}.game' / pack).glob('*.ent')
                    for e in ElementTree.parse(path).getroot() if e.tag in ('point', 'group')}
        r1, tfo = classes('Titanfall1'), classes('TitanfallOnline')
        self.assertEqual(set(r1), set(tfo))
        self.assertEqual([name for name in r1 if r1[name] != tfo[name]], ['info_intermission'])

    def test_game_files(self):
        for path in (PACKS / 'games').glob('*.game'):
            with self.subTest(game=path.name):
                game = ElementTree.parse(path).getroot()
                self.assertTrue((PACKS / path.name / game.get('basegame') / 'entities.ent').is_file())
                ElementTree.parse(PACKS / path.name / 'default_build_menu.xml')


if __name__ == '__main__':
    unittest.main()
