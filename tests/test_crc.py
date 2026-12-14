"""CRC 测试。

两个层次：
1. 对每种规格验标准校验值（reveng catalogue 里的 check 值），确保参数没抄错；
2. 查表版和逐位版互相印证，确保建表逻辑没写错。
"""

import random
import unittest

from ett.crc import CRC_CATALOG, crc, crc_bitwise, get_spec

CHECK_INPUT = b"123456789"


class CrcCheckValueTest(unittest.TestCase):
    def test_catalog_matches_published_check_values(self):
        for spec in CRC_CATALOG.values():
            with self.subTest(spec=spec.name):
                self.assertEqual(
                    crc(CHECK_INPUT, spec),
                    spec.check,
                    msg=f"{spec.name} 查表实现算错了",
                )

    def test_bitwise_matches_published_check_values(self):
        for spec in CRC_CATALOG.values():
            with self.subTest(spec=spec.name):
                self.assertEqual(
                    crc_bitwise(CHECK_INPUT, spec),
                    spec.check,
                    msg=f"{spec.name} 逐位实现算错了",
                )


class CrcConsistencyTest(unittest.TestCase):
    def test_table_agrees_with_bitwise_on_random_data(self):
        rng = random.Random(20261214)
        for spec in CRC_CATALOG.values():
            for _ in range(6):
                length = rng.randrange(0, 80)
                data = bytes(rng.randrange(256) for _ in range(length))
                with self.subTest(spec=spec.name, length=length):
                    self.assertEqual(crc(data, spec), crc_bitwise(data, spec))

    def test_empty_input_agrees(self):
        for spec in CRC_CATALOG.values():
            with self.subTest(spec=spec.name):
                self.assertEqual(crc(b"", spec), crc_bitwise(b"", spec))

    def test_single_byte_variation_changes_result(self):
        base = crc(b"abcdef", "crc16-modbus")
        for i in range(6):
            mutated = bytearray(b"abcdef")
            mutated[i] ^= 0x01
            with self.subTest(pos=i):
                self.assertNotEqual(crc(bytes(mutated), "crc16-modbus"), base)

    def test_result_within_width(self):
        for spec in CRC_CATALOG.values():
            value = crc(CHECK_INPUT, spec)
            with self.subTest(spec=spec.name):
                self.assertGreaterEqual(value, 0)
                self.assertLessEqual(value, spec.mask)


class CrcApiTest(unittest.TestCase):
    def test_str_input_matches_bytes(self):
        self.assertEqual(crc("abc", "crc16-modbus"), crc(b"abc", "crc16-modbus"))

    def test_aliases_resolve(self):
        self.assertIs(get_spec("modbus"), get_spec("crc16-modbus"))
        self.assertIs(get_spec("CRC16_MODBUS"), get_spec("crc16-modbus"))
        self.assertIs(get_spec("dallas"), get_spec("crc8-maxim"))
        self.assertIs(get_spec("ethernet"), get_spec("crc32"))

    def test_unknown_spec_raises_keyerror(self):
        with self.assertRaises(KeyError):
            get_spec("crc-9000")

    def test_iterable_input(self):
        self.assertEqual(crc([0x61, 0x62, 0x63], "crc16-modbus"), crc(b"abc", "crc16-modbus"))


if __name__ == "__main__":
    unittest.main()
