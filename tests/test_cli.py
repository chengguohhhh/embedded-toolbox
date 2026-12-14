"""命令行入口测试。

这些用例都是起子进程跑 `python -m ett`，因为要验的正是进程级的输出行为——
尤其是编码。CI 第一次跑的时候在 Windows 上挂了，原因就是 cp1252 控制台
打不出中文全角冒号，argparse 抛 UnicodeEncodeError，工具还没干活就崩了。
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str, io_encoding: str = "utf-8") -> subprocess.CompletedProcess:
    """在仓库根目录跑 python -m ett。

    默认强制子进程用 UTF-8 输出，这样断言里能直接比中文；
    传 io_encoding="cp1252" 就是模拟英文 Windows 控制台。
    """
    env = os.environ.copy()
    # 先清掉外部可能设的，免得测不到真实行为
    for key in ("PYTHONIOENCODING", "PYTHONUTF8"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = io_encoding
    return subprocess.run(
        [sys.executable, "-m", "ett", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=60,
    )


class EncodingTest(unittest.TestCase):
    def test_help_survives_cp1252_console(self):
        """英文 Windows 控制台下 --help 不能崩。"""
        result = run("--help", io_encoding="cp1252")
        self.assertEqual(result.returncode, 0, msg=result.stderr[-800:])

    def test_crc_survives_cp1252_console(self):
        result = run("crc", "--data", "01 03", io_encoding="cp1252")
        self.assertEqual(result.returncode, 0, msg=result.stderr[-800:])

    def test_fft_demo_survives_cp1252_console(self):
        result = run("fft", "--demo", "--n", "128", io_encoding="cp1252")
        self.assertEqual(result.returncode, 0, msg=result.stderr[-800:])

    def test_help_contains_description(self):
        result = run("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("CRC", result.stdout)
        self.assertIn("hexdump", result.stdout)


class CrcCommandTest(unittest.TestCase):
    def test_modbus_vector(self):
        result = run("crc", "--data", "01 03 00 00 00 0A", "--spec", "crc16-modbus")
        self.assertEqual(result.returncode, 0)
        self.assertIn("0xcdc5", result.stdout.lower())

    def test_list_shows_catalog(self):
        result = run("crc", "--list")
        self.assertEqual(result.returncode, 0)
        self.assertIn("crc16-modbus", result.stdout)
        self.assertIn("0x00004B37", result.stdout)

    def test_all_specs(self):
        result = run("crc", "--data", "00", "--all")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(result.stdout.strip().splitlines()), 14)

    def test_unknown_spec_exits_nonzero(self):
        result = run("crc", "--data", "00", "--spec", "crc-9000")
        self.assertEqual(result.returncode, 2)
        self.assertIn("crc-9000", result.stderr)


class FrameCommandTest(unittest.TestCase):
    def test_encode_then_decode(self):
        encoded = run("frame", "encode", "--text", "hello")
        self.assertEqual(encoded.returncode, 0)
        self.assertIn("aa 55 05 68 65 6c 6c 6f d2 7a", encoded.stdout)

        decoded = run("frame", "decode", "--data", "aa 55 05 68 65 6c 6c 6f d2 7a")
        self.assertEqual(decoded.returncode, 0)
        self.assertIn("hello", decoded.stdout)

    def test_encode_c_array(self):
        result = run("frame", "encode", "--text", "hi", "--c-array")
        self.assertEqual(result.returncode, 0)
        self.assertIn("const unsigned char frame_data[", result.stdout)

    def test_corrupt_crc_exits_nonzero(self):
        result = run("frame", "decode", "--data", "aa 55 05 68 65 6c 6c 6f d2 7b")
        self.assertEqual(result.returncode, 1)
        self.assertIn("CRC", result.stderr)

    def test_stream_chunked(self):
        result = run("frame", "stream", "--data", "aa 55 05 68 65 6c 6c 6f d2 7a", "--chunk", "3")
        self.assertEqual(result.returncode, 0)
        self.assertIn("成帧 1 个", result.stdout)


class OtherCommandTest(unittest.TestCase):
    def test_fft_demo(self):
        result = run("fft", "--demo", "--freq", "50", "--fs", "1000", "--n", "1024")
        self.assertEqual(result.returncode, 0)
        self.assertIn("主频", result.stdout)

    def test_q_convert(self):
        result = run("q", "--fmt", "Q1.15", "--value", "0.75")
        self.assertEqual(result.returncode, 0)
        self.assertIn("24576", result.stdout)

    def test_hexdump(self):
        result = run("hexdump", "--text", "AT")
        self.assertEqual(result.returncode, 0)
        self.assertIn("41 54", result.stdout)

    def test_missing_input_exits_nonzero(self):
        result = run("crc")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
