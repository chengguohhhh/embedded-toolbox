"""帧编解码与流式拆包测试。

重点在 StreamParser：真实串口数据是碎着来的，还会带噪声。
"""

import random
import unittest

from ett.frame import FrameConfig, FrameError, StreamParser, decode, encode


class FrameRoundTripTest(unittest.TestCase):
    def test_roundtrip_various_lengths(self):
        for length in (0, 1, 5, 64, 255):
            payload = bytes(range(length)) if length <= 255 else b"\x00" * length
            with self.subTest(length=length):
                self.assertEqual(decode(encode(payload)), payload)

    def test_frame_layout(self):
        raw = encode(b"\x01\x02\x03")
        self.assertEqual(raw[:2], b"\xaa\x55")
        self.assertEqual(raw[2], 3)
        self.assertEqual(raw[3:6], b"\x01\x02\x03")
        self.assertEqual(len(raw), 2 + 1 + 3 + 2)

    def test_payload_too_long_raises(self):
        with self.assertRaises(FrameError):
            encode(b"\x00" * 256)

    def test_crc_corruption_detected(self):
        raw = bytearray(encode(b"hello"))
        raw[-1] ^= 0xFF
        with self.assertRaises(FrameError):
            decode(bytes(raw))

    def test_payload_corruption_detected(self):
        raw = bytearray(encode(b"hello"))
        raw[3] ^= 0x01
        with self.assertRaises(FrameError):
            decode(bytes(raw))

    def test_truncated_frame_rejected(self):
        raw = encode(b"hello world")
        with self.assertRaises(FrameError):
            decode(raw[:-1])

    def test_trailing_junk_rejected(self):
        raw = encode(b"hi") + b"\x00"
        with self.assertRaises(FrameError):
            decode(raw)

    def test_bad_sof_rejected(self):
        with self.assertRaises(FrameError):
            decode(b"\xaa\x56\x01\x00\x00\x00")

    def test_custom_config_2byte_length(self):
        cfg = FrameConfig(sof=b"\x7e", len_bytes=2, crc_spec="crc16-ccitt-false", crc_byteorder="big")
        payload = bytes(range(200))
        self.assertEqual(decode(encode(payload, cfg), cfg), payload)


class StreamParserTest(unittest.TestCase):
    def setUp(self):
        self.payloads = [b"\x01", b"abc", bytes(range(20)), b""]

    def _frames(self):
        return b"".join(encode(p) for p in self.payloads)

    def test_all_at_once(self):
        parser = StreamParser()
        self.assertEqual(parser.feed(self._frames()), self.payloads)
        self.assertEqual(parser.stats.frames_ok, 4)
        self.assertEqual(parser.stats.crc_errors, 0)
        self.assertEqual(parser.pending, b"")

    def test_byte_by_byte(self):
        parser = StreamParser()
        got = []
        for byte in self._frames():
            got.extend(parser.feed(bytes([byte])))
        self.assertEqual(got, self.payloads)
        self.assertEqual(parser.stats.discarded_bytes, 0)

    def test_random_chunking_matches_whole(self):
        stream = self._frames()
        rng = random.Random(7)
        for trial in range(10):
            parser = StreamParser()
            got = []
            pos = 0
            while pos < len(stream):
                step = rng.randrange(1, 9)
                got.extend(parser.feed(stream[pos : pos + step]))
                pos += step
            with self.subTest(trial=trial):
                self.assertEqual(got, self.payloads)

    def test_leading_garbage_discarded(self):
        parser = StreamParser()
        got = parser.feed(b"\x00\x11\x22" + self._frames())
        self.assertEqual(got, self.payloads)
        self.assertEqual(parser.stats.discarded_bytes, 3)

    def test_crc_error_then_resync(self):
        stream = encode(b"\x10\x11") + encode(b"\x20\x21") + encode(b"\x30\x31")
        broken = bytearray(stream)
        # 破坏中间那帧的 CRC
        second_end = len(encode(b"\x10\x11")) * 2
        broken[second_end - 1] ^= 0xFF
        parser = StreamParser()
        got = parser.feed(bytes(broken))
        self.assertEqual(got, [b"\x10\x11", b"\x30\x31"])
        self.assertEqual(parser.stats.crc_errors, 1)

    def test_partial_frame_waits_in_buffer(self):
        raw = encode(b"payload")
        parser = StreamParser()
        self.assertEqual(parser.feed(raw[:-2]), [])
        self.assertEqual(parser.pending, raw[:-2])
        self.assertEqual(parser.feed(raw[-2:]), [b"payload"])
        self.assertEqual(parser.pending, b"")

    def test_lone_sof_byte_not_discarded(self):
        parser = StreamParser()
        parser.feed(b"\xaa")
        self.assertEqual(parser.pending, b"\xaa")
        parser.feed(b"\x55" + encode(b"x")[2:])
        self.assertEqual(parser.stats.frames_ok, 1)

    def test_reset_clears_state(self):
        parser = StreamParser()
        parser.feed(b"\xff" * 5 + encode(b"a"))
        parser.reset()
        self.assertEqual(parser.pending, b"")
        self.assertEqual(parser.stats.frames_ok, 0)
        self.assertEqual(parser.stats.discarded_bytes, 0)


if __name__ == "__main__":
    unittest.main()
