"""定点数测试。重点盯三件事：舍入方向、饱和边界、乘法的精度损失。"""

import unittest

from ett.qformat import Q7, Q15, Q31, QFormat, saturate


class ConversionTest(unittest.TestCase):
    def test_basic_roundtrip(self):
        self.assertEqual(Q15.from_float(0.75), 24576)
        self.assertAlmostEqual(Q15.to_float(24576), 0.75, places=12)
        self.assertEqual(Q15.from_float(-0.5), -16384)
        self.assertEqual(Q15.from_float(0.0), 0)

    def test_scale_and_resolution(self):
        self.assertEqual(Q15.scale, 32768)
        self.assertEqual(Q15.bits, 16)
        self.assertAlmostEqual(Q15.resolution, 1 / 32768)
        self.assertEqual(Q31.scale, 1 << 31)
        self.assertEqual(Q31.bits, 32)

    def test_range(self):
        self.assertEqual(Q15.min_int, -32768)
        self.assertEqual(Q15.max_int, 32767)
        self.assertAlmostEqual(Q15.max_float, 32767 / 32768)
        self.assertEqual(Q15.min_float, -1.0)

    def test_saturation_at_boundaries(self):
        self.assertEqual(Q15.from_float(1.0), 32767)
        self.assertEqual(Q15.from_float(99.0), 32767)
        self.assertEqual(Q15.from_float(-1.0), -32768)
        self.assertEqual(Q15.from_float(-99.0), -32768)

    def test_no_saturation_raises(self):
        with self.assertRaises(OverflowError):
            Q15.from_float(1.5, saturate_on_overflow=False)

    def test_round_half_away_from_zero(self):
        # Q1.0 的 scale 是 2，0.25*2=0.5 应当进位成 1，而不是银行家舍入成 0
        fmt = QFormat(1, 1)
        self.assertEqual(fmt.from_float(0.25), 1)
        self.assertEqual(fmt.from_float(-0.25), -1)

    def test_quantization_error_bounded(self):
        for value in (0.1, 0.3333, -0.7777, 0.999):
            err = Q15.error(value)
            with self.subTest(value=value):
                self.assertLessEqual(abs(err), Q15.resolution / 2 + 1e-12)

    def test_quantize_series(self):
        out = Q15.quantize_series([0.5, -0.25, 0.0])
        self.assertEqual(out, [0.5, -0.25, 0.0])

    def test_unsigned_format(self):
        fmt = QFormat(1, 15, signed=False)
        self.assertEqual(fmt.min_int, 0)
        self.assertEqual(fmt.max_int, 65535)
        self.assertEqual(fmt.from_float(-1.0), 0)
        self.assertIn("UQ", str(fmt))

    def test_invalid_format(self):
        with self.assertRaises(ValueError):
            QFormat(0, 15)
        with self.assertRaises(ValueError):
            QFormat(1, -1)


class ArithmeticTest(unittest.TestCase):
    def test_mul_roundtrip(self):
        a = Q15.from_float(0.75)
        b = Q15.from_float(-0.5)
        self.assertEqual(Q15.mul(a, b), -12288)
        self.assertAlmostEqual(Q15.to_float(Q15.mul(a, b)), -0.375, places=12)

    def test_mul_matches_float_closely(self):
        pairs = [(0.3, 0.7), (-0.9, 0.2), (0.999, 0.999), (-0.5, -0.5)]
        for x, y in pairs:
            got = Q15.to_float(Q15.mul(Q15.from_float(x), Q15.from_float(y)))
            with self.subTest(x=x, y=y):
                self.assertAlmostEqual(got, x * y, delta=1e-4)

    def test_mul_without_rounding_truncates(self):
        a = Q15.from_float(0.1)
        b = Q15.from_float(0.1)
        rounded = Q15.mul(a, b, round_result=True)
        truncated = Q15.mul(a, b, round_result=False)
        self.assertLessEqual(abs(truncated - rounded), 1)

    def test_div(self):
        # 0.5 / 0.25 = 2，超出 Q1.15 的表示范围，应当饱和
        self.assertEqual(Q15.div(Q15.from_float(0.5), Q15.from_float(0.25)), Q15.max_int)
        got = Q15.to_float(Q15.div(Q15.from_float(0.5), Q15.from_float(0.8)))
        self.assertAlmostEqual(got, 0.625, places=3)

    def test_div_by_zero(self):
        with self.assertRaises(ZeroDivisionError):
            Q15.div(100, 0)

    def test_div_saturates(self):
        self.assertEqual(Q15.div(Q15.max_int, 1), Q15.max_int)

    def test_add_sub_saturate(self):
        self.assertEqual(Q15.add(Q15.max_int, 1000), Q15.max_int)
        self.assertEqual(Q15.sub(Q15.min_int, 1000), Q15.min_int)
        self.assertEqual(Q15.add(100, 200), 300)

    def test_saturate_helper(self):
        self.assertEqual(saturate(5, 0, 3), 3)
        self.assertEqual(saturate(-5, 0, 3), 0)
        self.assertEqual(saturate(2, 0, 3), 2)


class OutputTest(unittest.TestCase):
    def test_hex_is_twos_complement(self):
        self.assertEqual(Q15.to_hex(-1), "0xFFFF")
        self.assertEqual(Q15.to_hex(-32768), "0x8000")
        self.assertEqual(Q15.to_hex(32767), "0x7FFF")
        self.assertEqual(Q31.to_hex(-1), "0xFFFFFFFF")
        self.assertEqual(Q7.to_hex(-1), "0xFF")

    def test_bin(self):
        self.assertEqual(Q15.to_bin(-1, group=0), "1" * 16)
        self.assertEqual(Q7.to_bin(-1), "1111 1111")

    def test_c_defines(self):
        text = Q15.to_c_defines("Q15")
        self.assertIn("#define Q15_ONE        32768L", text)
        self.assertIn("#define Q15_N          15", text)
        self.assertIn("lroundf", text)

    def test_str(self):
        self.assertEqual(str(Q15), "Q1.15")
        self.assertEqual(str(QFormat(2, 14)), "Q2.14")


if __name__ == "__main__":
    unittest.main()
