"""CRC 计算，覆盖嵌入式常见的十来种规格。

实现思路和 C 里那套一样：按 spec 现建 256 项查表，再按字节推进。
建表逻辑同时提供了逐位版本 `crc_bitwise()`，测试里拿它跟查表版互相对照，
两边结果一致才说明表没建错。

用法::

    from ett.crc import crc, CRC16_MODBUS
    crc(b"123456789", CRC16_MODBUS)      # -> 0x4B37
    crc(b"123456789", "crc16-modbus")    # 名字查表也行
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Union

__all__ = [
    "CrcSpec",
    "crc",
    "crc_bitwise",
    "CRC_CATALOG",
    "get_spec",
    "CRC8",
    "CRC8_MAXIM",
    "CRC8_SAE_J1850",
    "CRC8_AUTOSAR",
    "CRC16_ARC",
    "CRC16_MODBUS",
    "CRC16_CCITT_FALSE",
    "CRC16_XMODEM",
    "CRC16_X25",
    "CRC16_USB",
    "CRC16_DNP",
    "CRC32_ISO_HDLC",
    "CRC32_CKSUM",
    "CRC32_MPEG2",
]


@dataclass(frozen=True)
class CrcSpec:
    """一条 CRC 参数集（对应 reveng 目录里的 width/poly/init/refin/refout/xorout）。"""

    name: str
    width: int
    poly: int
    init: int
    refin: bool = False
    refout: bool = False
    xorout: int = 0
    check: int = 0  # 对 b"123456789" 的标准校验值

    @property
    def mask(self) -> int:
        return (1 << self.width) - 1

    @property
    def topbit(self) -> int:
        return 1 << (self.width - 1)


# 常用规格。check 值取自 reveng 的 CRC catalogue，测试会逐个验。
CRC8 = CrcSpec("crc8", 8, 0x07, 0x00, False, False, 0x00, 0xF4)
CRC8_MAXIM = CrcSpec("crc8-maxim", 8, 0x31, 0x00, True, True, 0x00, 0xA1)
CRC8_SAE_J1850 = CrcSpec("crc8-sae-j1850", 8, 0x1D, 0xFF, False, False, 0xFF, 0x4B)
CRC8_AUTOSAR = CrcSpec("crc8-autosar", 8, 0x2F, 0xFF, False, False, 0xFF, 0xDF)

CRC16_ARC = CrcSpec("crc16-arc", 16, 0x8005, 0x0000, True, True, 0x0000, 0xBB3D)
CRC16_MODBUS = CrcSpec("crc16-modbus", 16, 0x8005, 0xFFFF, True, True, 0x0000, 0x4B37)
CRC16_CCITT_FALSE = CrcSpec("crc16-ccitt-false", 16, 0x1021, 0xFFFF, False, False, 0x0000, 0x29B1)
CRC16_XMODEM = CrcSpec("crc16-xmodem", 16, 0x1021, 0x0000, False, False, 0x0000, 0x31C3)
CRC16_X25 = CrcSpec("crc16-x25", 16, 0x1021, 0xFFFF, True, True, 0xFFFF, 0x906E)
CRC16_USB = CrcSpec("crc16-usb", 16, 0x8005, 0xFFFF, True, True, 0xFFFF, 0xB4C8)
CRC16_DNP = CrcSpec("crc16-dnp", 16, 0x3D65, 0x0000, True, True, 0xFFFF, 0xEA82)

CRC32_ISO_HDLC = CrcSpec("crc32", 32, 0x04C11DB7, 0xFFFFFFFF, True, True, 0xFFFFFFFF, 0xCBF43926)
CRC32_CKSUM = CrcSpec("crc32-cksum", 32, 0x04C11DB7, 0x00000000, False, False, 0xFFFFFFFF, 0x765E7680)
CRC32_MPEG2 = CrcSpec("crc32-mpeg2", 32, 0x04C11DB7, 0xFFFFFFFF, False, False, 0x00000000, 0x0376E6E7)

CRC_CATALOG: dict[str, CrcSpec] = {
    s.name: s
    for s in (
        CRC8,
        CRC8_MAXIM,
        CRC8_SAE_J1850,
        CRC8_AUTOSAR,
        CRC16_ARC,
        CRC16_MODBUS,
        CRC16_CCITT_FALSE,
        CRC16_XMODEM,
        CRC16_X25,
        CRC16_USB,
        CRC16_DNP,
        CRC32_ISO_HDLC,
        CRC32_CKSUM,
        CRC32_MPEG2,
    )
}

# 一些常见别名，省得每次去查名字。
_ALIASES = {
    "crc8/dallas": "crc8-maxim",
    "dallas": "crc8-maxim",
    "ds18b20": "crc8-maxim",
    "crc16/ibm": "crc16-arc",
    "ibm": "crc16-arc",
    "modbus": "crc16-modbus",
    "crc16/ccitt": "crc16-ccitt-false",
    "ccitt": "crc16-ccitt-false",
    "crc16/ibm-sdlc": "crc16-x25",
    "crc32/iso-hdlc": "crc32",
    "ethernet": "crc32",
    "zlib": "crc32",
}


def _reflect(value: int, width: int) -> int:
    out = 0
    for i in range(width):
        if value & (1 << i):
            out |= 1 << (width - 1 - i)
    return out


@lru_cache(maxsize=None)
def _table(spec: CrcSpec) -> tuple[int, ...]:
    """按 spec 建 256 项表（MSB-first 形式，refin 时靠逐字节反射配合）。"""
    mask, topbit, poly = spec.mask, spec.topbit, spec.poly
    out = []
    for i in range(256):
        reg = i << (spec.width - 8)
        for _ in range(8):
            reg = ((reg << 1) ^ poly) & mask if reg & topbit else (reg << 1) & mask
        out.append(reg)
    return tuple(out)


def _as_bytes(data: Union[bytes, bytearray, memoryview, Iterable[int], str]) -> bytes:
    if isinstance(data, str):
        return data.encode("utf-8")
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    return bytes(data)


def crc(data: Union[bytes, str, Iterable[int]], spec: Union[CrcSpec, str] = CRC16_MODBUS) -> int:
    """算 CRC，返回整数。

    spec 可以是 CrcSpec 对象，也可以是名字字符串（大小写、下划线不敏感）。
    """
    if isinstance(spec, str):
        spec = get_spec(spec)
    payload = _as_bytes(data)
    if spec.width < 8:
        # 本模块只覆盖 8/16/32 位；更窄的宽度逐位算也不难，但没需求就先不做。
        raise ValueError(f"width {spec.width} < 8 暂不支持，请用 crc_bitwise")

    table = _table(spec)
    mask = spec.mask
    shift = spec.width - 8
    reg = spec.init
    for byte in payload:
        if spec.refin:
            byte = _reflect(byte, 8)
        reg = ((reg << 8) & mask) ^ table[((reg >> shift) ^ byte) & 0xFF]
    if spec.refout:
        reg = _reflect(reg, spec.width)
    return reg ^ spec.xorout


def crc_bitwise(data: Union[bytes, str, Iterable[int]], spec: Union[CrcSpec, str]) -> int:
    """逐位实现，慢但直白。用来交叉验证查表版。"""
    if isinstance(spec, str):
        spec = get_spec(spec)
    payload = _as_bytes(data)
    mask, topbit, poly = spec.mask, spec.topbit, spec.poly
    reg = spec.init
    for byte in payload:
        if spec.refin:
            byte = _reflect(byte, 8)
        reg ^= (byte << (spec.width - 8)) & mask
        for _ in range(8):
            reg = ((reg << 1) ^ poly) & mask if reg & topbit else (reg << 1) & mask
    if spec.refout:
        reg = _reflect(reg, spec.width)
    return reg ^ spec.xorout


def get_spec(name: str) -> CrcSpec:
    """按名字取 spec，别名也认。"""
    key = name.strip().lower().replace("_", "-")
    if key in CRC_CATALOG:
        return CRC_CATALOG[key]
    if key in _ALIASES:
        return CRC_CATALOG[_ALIASES[key]]
    raise KeyError(f"未知 CRC 规格: {name!r}，可用: {', '.join(CRC_CATALOG)}")
