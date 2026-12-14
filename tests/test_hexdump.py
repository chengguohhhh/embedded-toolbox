"""hexdump / 解析 / C 数组生成测试。"""

import unittest

from ett.hexdump import dump, from_hex, parse, to_c_array, to_hex


class DumpTest(unittest.TestCase):
    def test_basic_layout(self):
        text = dump(b"Hello, World!")
        lines = text.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("00000000  "))
        self.assertIn("|Hello, World!|", lines[0])

    def test_multiple_lines_with_offset(self):
        text = dump(bytes(range(40)))
        lines = text.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("00000000"))
        self.assertTrue(lines[1].startswith("00000010"))
        self.assertTrue(lines[2].startswith("00000020"))

    def test_custom_offset(self):
        text = dump(b"abc", offset=0x20000000)
        self.assertTrue(text.startswith("20000000"))

    def test_group(self):
        text = dump(bytes(range(8)), group=4)
        self.assertIn("00010203 04050607", text)

    def test_non_printable_becomes_dot(self):
        text = dump(b"\x00\x01A\xff")
        self.assertIn("|..A.|", text)

    def test_no_ascii_column(self):
        text = dump(b"abc", show_ascii=False)
        self.assertNotIn("|", text)

    def test_empty_input(self):
        self.assertEqual(dump(b""), "")

    def test_alignment(self):
        # 行尾短了也要对齐 ascii 列
        lines = dump(b"abc").splitlines()
        self.assertEqual(len(lines), 1)
        pipe_pos = lines[0].index("|")
        full_pipe_pos = dump(bytes(range(16))).splitlines()[0].index("|")
        self.assertEqual(pipe_pos, full_pipe_pos)


class ParseTest(unittest.TestCase):
    def test_roundtrip_dump(self):
        data = bytes(range(256))
        self.assertEqual(parse(dump(data)), data)

    def test_roundtrip_short(self):
        data = b"\xde\xad\xbe\xef"
        self.assertEqual(parse(dump(data)), data)

    def test_parse_plain_hex(self):
        self.assertEqual(parse("de ad be ef"), b"\xde\xad\xbe\xef")
        self.assertEqual(parse("DEADBEEF"), b"\xde\xad\xbe\xef")
        self.assertEqual(parse("de:ad:be:ef"), b"\xde\xad\xbe\xef")
        self.assertEqual(parse("0xde, 0xad, 0xbe, 0xef"), b"\xde\xad\xbe\xef")

    def test_parse_empty(self):
        self.assertEqual(parse(""), b"")
        self.assertEqual(parse("   \n\n"), b"")

    def test_parse_with_trailing_junk_bytes(self):
        data = b"\x01\x02\x03"
        self.assertEqual(parse(dump(data)), data)


class FromHexTest(unittest.TestCase):
    def test_various_separators(self):
        expected = b"\x01\x02\x03\x04"
        for text in ("01 02 03 04", "01020304", "01,02,03,04", "01-02-03-04", "0x01 0x02 0x03 0x04"):
            with self.subTest(text=text):
                self.assertEqual(from_hex(text), expected)

    def test_odd_length_raises(self):
        with self.assertRaises(ValueError):
            from_hex("012")

    def test_to_hex(self):
        self.assertEqual(to_hex(b"\xde\xad"), "de ad")
        self.assertEqual(to_hex(b"\xde\xad", upper=True), "DE AD")
        self.assertEqual(to_hex(b"\xde\xad", sep=""), "dead")


class CArrayTest(unittest.TestCase):
    def test_format(self):
        text = to_c_array(b"\x01\x02\x03", "cmd")
        self.assertIn("const unsigned char cmd[3] = {", text)
        self.assertIn("0x01, 0x02, 0x03", text)
        self.assertTrue(text.endswith("};"))

    def test_line_wrapping(self):
        text = to_c_array(bytes(range(30)), "big", per_line=12)
        body = [ln for ln in text.splitlines() if ln.startswith("    ")]
        self.assertEqual(len(body), 3)
        self.assertTrue(body[0].rstrip().endswith(","))
        self.assertFalse(body[-1].rstrip().endswith(","))

    def test_non_const(self):
        self.assertIn("unsigned char x[1]", to_c_array(b"\x00", "x", const=False))

    def test_invalid_name(self):
        with self.assertRaises(ValueError):
            to_c_array(b"\x00", "1bad")
        with self.assertRaises(ValueError):
            to_c_array(b"\x00", "has space")


if __name__ == "__main__":
    unittest.main()
