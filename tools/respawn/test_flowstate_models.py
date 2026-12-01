"""R5Flowstate server pak tests on a synthetic pak."""
import struct
import unittest

import flowstate_models as fm
from inspect_bsp import FormatError


def model(name, version=54):
    data = bytearray(struct.pack('<4siii64si', b'IDST', version, 0, 84, b'x', 0) + name + b'\0')
    struct.pack_into('<i', data, 80, len(data))
    return bytes(data)


def pak(body, flags=0):
    head = bytearray(128)
    struct.pack_into('<4sHH', head, 0, b'RPak', 8, flags)
    struct.pack_into('<Q', head, 48, 128 + len(body))
    return bytes(head) + body


class FlowstateModelTests(unittest.TestCase):
    def test_models_are_found_and_rigs_and_unsafe_names_left_out(self):
        crate = model(b'mdl/props/crate')
        body = b'pad' + crate + model(b'animrig/a.rrig') + model(b'mdl/../../x.rmdl') + model(b'mdl/old.rmdl', 53) + b'IDST'
        self.assertEqual(list(fm.models(fm.unpack_rpak(pak(body)))), [('mdl/props/crate.rmdl', crate)])

    def test_other_files_and_compressions_are_errors(self):
        with self.assertRaises(FormatError):
            fm.unpack_rpak(b'nope')
        with self.assertRaises(FormatError):
            fm.unpack_rpak(pak(b'abc')[:-1])

    def test_zstd(self):
        try:
            import zstandard
        except ImportError:
            self.skipTest('zstandard is not installed')
        plain = pak(b'abc' * 50, 0x8000)
        packed = plain[:128] + zstandard.ZstdCompressor().compress(plain[128:])
        self.assertEqual(fm.unpack_rpak(packed), plain)


if __name__ == '__main__':
    unittest.main()
