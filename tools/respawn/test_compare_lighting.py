import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from compare_lighting import compare


class LightingComparisonTests(unittest.TestCase):
    def test_crop_and_linear_light_measurements(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (2, 2), 'black').save(root / 'a.png')
            image = Image.new('RGB', (2, 2), 'black')
            image.putpixel((1, 1), (255, 255, 255))
            image.save(root / 'b.png')
            capture = {'image': 'a.png', 'image_sha256': hashlib.sha256((root / 'a.png').read_bytes()).hexdigest(),
                       'map_sha256': 'a' * 64, 'engine_sha256': 'b' * 64,
                       'camera': {'origin': [0, 0, 0], 'angles': [0, 0, 0]},
                       'render': {'fov': 90, 'resolution': [2, 2], 'exposure': {'method': 'fixed', 'value': 1}},
                       'capture_method': 'engine'}
            candidate = copy.deepcopy(capture)
            candidate.update(image='b.png', image_sha256=hashlib.sha256((root / 'b.png').read_bytes()).hexdigest())
            manifest = {'reference': capture, 'candidate': candidate, 'roi': [1, 1, 1, 1],
                        'limits': {'mean_absolute_luminance': 0.5}}
            report, _ = compare(manifest, root)
            self.assertAlmostEqual(report['metrics']['mean_absolute_luminance'], 1)
            self.assertFalse(report['within_limits'])
            manifest['roi'] = [0, 0, 1, 1]
            report, _ = compare(manifest, root)
            self.assertEqual(report['metrics']['mean_absolute_luminance'], 0)
            self.assertTrue(report['within_limits'])
            Image.new('RGB', (2, 2), (128, 128, 128)).save(root / 'b.png')
            candidate['image_sha256'] = hashlib.sha256((root / 'b.png').read_bytes()).hexdigest()
            report, _ = compare(manifest, root)
            expected_linear = ((128 / 255 + 0.055) / 1.055) ** 2.4
            self.assertAlmostEqual(report['metrics']['mean_absolute_luminance'], expected_linear)
            no_limits = copy.deepcopy(manifest)
            del no_limits['limits']
            self.assertIsNone(compare(no_limits, root)[0]['within_limits'])
            for field, value in (('camera', {'origin': [1, 0, 0]}), ('render', {'exposure': 'auto'})):
                altered = copy.deepcopy(manifest)
                altered['candidate'][field] = value
                with self.assertRaises(ValueError):
                    compare(altered, root)
            for roi in ([0, 0, 3, 1], [-1, 0, 1, 1], [0, 0, 0, 1]):
                altered = copy.deepcopy(manifest)
                altered['roi'] = roi
                with self.assertRaises(ValueError):
                    compare(altered, root)
            for record in (manifest['reference'], manifest['candidate']):
                record['render']['fov'] = 0
            with self.assertRaises(ValueError):
                compare(manifest, root)
            for record in (manifest['reference'], manifest['candidate']):
                record['render']['fov'] = 90
            candidate['image_sha256'] = '0' * 64
            with self.assertRaises(ValueError):
                compare(manifest, root)


if __name__ == '__main__':
    unittest.main()
