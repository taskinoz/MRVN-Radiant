"""The editor's entity definitions: valid XML, and no class defined twice for a game."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ElementTree

PACKS = Path(__file__).resolve().parents[2] / 'install' / 'gamepacks'


class GamepackTests(unittest.TestCase):
    def test_entity_definitions(self):
        for pack in ('ApexLegends', 'Titanfall2', 'TitanfallOnline'):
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


if __name__ == '__main__':
    unittest.main()
