"""十六进制查看、反向解析，以及生成 C 数组。

调串口抓包或者从逻辑分析仪里捞到一段数据，最常干的三件事：
看清楚它长什么样、把别人贴的 hexdump 还原成二进制、把一段固定报文塞进固件。
"""

from __future__ import annotations

import re
from typing import Iterable, Union

__all__ = ["dump", "parse", "to_c_array", "from_hex", "to_hex", "BYTES_PER_LINE"]

BYTES_PER_LINE = 16
_OFFSET_RE = re.compile(r"^\s*[0-9a-fA-F]{4,16}\s{2,}")
_HEX_PAIR_RE = re.compile(r"\b[0-9a-fA-F]{2}\b")
_HEX_STRIP_RE = re.compile(r"(?:0[xX])|[\s,;:_\-]|\|")


def _printable(byte: int) -> str:
    return chr(byte) if 0x20 <= byte < 0x7F else "."


def dump(
    data: Union[bytes, bytearray, memoryview, Iterable[int]],
    width: int = BYTES_PER_LINE,
    offset: int = 0,
    group: int = 1,
    show_ascii: bool = True,
) -> str:
    """经典 hexdump 格式。

    :param width: 每行多少字节
    :param offset: 起始地址，想让偏移对得上内存地址就填
    :param group: 每几字节加一个空格，4 看着清楚一点
    """
    if width < 1:
        raise ValueError("width 至少 1")
    if group < 1:
        raise ValueError("group 至少 1")
    raw = bytes(data)
    # 整行 hex 区的宽度，用来给最后一行补空格对齐 ascii 列
    groups_per_line = (width + group - 1) // group
    full_hex_width = width * 2 + (groups_per_line - 1)
    lines = []
    for start in range(0, len(raw), width):
        chunk = raw[start : start + width]
        groups = [chunk[i : i + group].hex() for i in range(0, len(chunk), group)]
        hex_part = " ".join(groups).ljust(full_hex_width)
        if show_ascii:
            ascii_part = "".join(_printable(b) for b in chunk)
            lines.append(f"{offset + start:08X}  {hex_part}  |{ascii_part}|")
        else:
            lines.append(f"{offset + start:08X}  {hex_part}")
    return "\n".join(lines)


def from_hex(text: str) -> bytes:
    """把一串十六进制文本转成 bytes，0x 前缀、空格、逗号、换行都能容忍。"""
    cleaned = _HEX_STRIP_RE.sub("", text)
    if len(cleaned) % 2:
        raise ValueError(f"十六进制字符数为奇数（{len(cleaned)}），少了一位")
    return bytes.fromhex(cleaned)


def to_hex(data: Union[bytes, bytearray, Iterable[int]], sep: str = " ", upper: bool = False) -> str:
    """bytes 转十六进制字符串。sep 传空串就是连写（bytes.hex('') 会报错，所以这里分开处理）。"""
    raw = bytes(data)
    text = raw.hex(sep) if sep else raw.hex()
    return text.upper() if upper else text


def parse(text: str) -> bytes:
    """反向解析：hexdump 输出、纯 hex 字符串都能吃。

    判断依据是行首有没有 4~16 位十六进制偏移量跟着两个空格；
    有就按 hexdump 处理，没有就当成普通 hex 串。
    """
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return b""
    looks_like_dump = any(_OFFSET_RE.match(ln) for ln in lines)
    if not looks_like_dump:
        return from_hex(text)

    out = bytearray()
    for line in lines:
        body = line.split("|", 1)[0]
        body = _OFFSET_RE.sub("", body)
        for token in _HEX_PAIR_RE.findall(body):
            out.append(int(token, 16))
    return bytes(out)


def to_c_array(
    data: Union[bytes, bytearray, Iterable[int]],
    name: str = "frame_data",
    per_line: int = 12,
    const: bool = True,
) -> str:
    """生成 C 数组定义，直接贴进固件。"""
    raw = bytes(data)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"{name!r} 不是合法的 C 标识符")
    prefix = "const " if const else ""
    lines = [f"{prefix}unsigned char {name}[{len(raw)}] = {{"]
    for start in range(0, len(raw), per_line):
        chunk = raw[start : start + per_line]
        body = ", ".join(f"0x{b:02X}" for b in chunk)
        comma = "," if start + per_line < len(raw) else ""
        lines.append(f"    {body}{comma}")
    lines.append("};")
    return "\n".join(lines)
