"""通用串口帧的打包 / 拆包，带流式解析器。

默认帧格式（改起来只需要动 FrameConfig）::

    +--------+--------+-----------+----------+
    | SOF    | LEN    | PAYLOAD   | CRC16    |
    | AA 55  | 1 byte | LEN bytes | 2 bytes  |
    +--------+--------+-----------+----------+

CRC 默认按 CRC-16/MODBUS 算，覆盖范围是 LEN + PAYLOAD，小端附在帧尾。

调串口时真正麻烦的不是打包，是拆包：数据会半包、粘包、开头带一堆上电噪声。
`StreamParser` 处理的就是这些，并且把丢了多少字节、CRC 错了多少次记在统计里。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Union

from .crc import CRC16_MODBUS, CrcSpec, crc

__all__ = ["FrameConfig", "FrameError", "encode", "decode", "StreamParser", "ParseStats"]


class FrameError(ValueError):
    """帧格式不对 / CRC 不对 / 长度越界。"""


@dataclass(frozen=True)
class FrameConfig:
    sof: bytes = b"\xaa\x55"
    len_bytes: int = 1
    crc_spec: Union[CrcSpec, str] = CRC16_MODBUS
    crc_byteorder: str = "little"  # 帧尾 CRC 的字节序
    crc_over_len: bool = True  # True: CRC 覆盖 LEN+PAYLOAD；False: 只覆盖 PAYLOAD
    max_payload: Optional[int] = None  # 不填则按 len_bytes 取上限

    def __post_init__(self) -> None:
        if not self.sof:
            raise ValueError("sof 不能为空")
        if self.len_bytes not in (1, 2, 4):
            raise ValueError("len_bytes 只支持 1 / 2 / 4")
        if self.crc_byteorder not in ("little", "big"):
            raise ValueError("crc_byteorder 只能是 little 或 big")
        if self.max_payload is None:
            object.__setattr__(self, "max_payload", (1 << (8 * self.len_bytes)) - 1)

    @property
    def crc_bytes(self) -> int:
        spec = self.crc_spec if isinstance(self.crc_spec, CrcSpec) else None
        width = spec.width if spec else 16
        return width // 8

    def _crc_input(self, length_field: bytes, payload: bytes) -> bytes:
        return length_field + payload if self.crc_over_len else payload


def encode(payload: bytes, cfg: FrameConfig = FrameConfig()) -> bytes:
    """把一段 payload 打成完整帧。"""
    payload = bytes(payload)
    if len(payload) > cfg.max_payload:
        raise FrameError(f"payload {len(payload)} 字节超过上限 {cfg.max_payload}")
    length_field = len(payload).to_bytes(cfg.len_bytes, "big")
    tail = crc(cfg._crc_input(length_field, payload), cfg.crc_spec)
    return cfg.sof + length_field + payload + tail.to_bytes(cfg.crc_bytes, cfg.crc_byteorder)


def decode(frame: bytes, cfg: FrameConfig = FrameConfig()) -> bytes:
    """拆一个**完整**帧，返回 payload。不合格直接抛 FrameError。"""
    frame = bytes(frame)
    head = len(cfg.sof)
    if not frame.startswith(cfg.sof):
        raise FrameError(f"帧头不匹配，期望 {cfg.sof.hex(' ')}，实际 {frame[:head].hex(' ')}")
    if len(frame) < head + cfg.len_bytes + cfg.crc_bytes:
        raise FrameError("帧太短，连头部和 CRC 都不够")
    length_field = frame[head : head + cfg.len_bytes]
    plen = int.from_bytes(length_field, "big")
    if plen > cfg.max_payload:
        raise FrameError(f"长度字段 {plen} 超过上限 {cfg.max_payload}")
    body_start = head + cfg.len_bytes
    body_end = body_start + plen
    if len(frame) < body_end + cfg.crc_bytes:
        raise FrameError(f"帧被截断：声明 {plen} 字节 payload，实际只有 {len(frame) - body_start} 字节可用")
    payload = frame[body_start:body_end]
    expect = crc(cfg._crc_input(length_field, payload), cfg.crc_spec)
    got = int.from_bytes(frame[body_end : body_end + cfg.crc_bytes], cfg.crc_byteorder)
    if expect != got:
        raise FrameError(f"CRC 校验失败：计算 {expect:#06x}，帧内 {got:#06x}")
    if len(frame) != body_end + cfg.crc_bytes:
        raise FrameError(f"帧尾多了 {len(frame) - body_end - cfg.crc_bytes} 字节")
    return payload


@dataclass
class ParseStats:
    frames_ok: int = 0
    crc_errors: int = 0
    length_errors: int = 0
    discarded_bytes: int = 0
    bytes_fed: int = 0

    def reset(self) -> None:
        for name in ("frames_ok", "crc_errors", "length_errors", "discarded_bytes", "bytes_fed"):
            setattr(self, name, 0)

    def as_dict(self) -> dict:
        return {
            "frames_ok": self.frames_ok,
            "crc_errors": self.crc_errors,
            "length_errors": self.length_errors,
            "discarded_bytes": self.discarded_bytes,
            "bytes_fed": self.bytes_fed,
        }

    def __str__(self) -> str:
        return (
            f"喂入 {self.bytes_fed} B，成帧 {self.frames_ok} 个，"
            f"CRC 错 {self.crc_errors} 次，长度错 {self.length_errors} 次，"
            f"丢弃 {self.discarded_bytes} B"
        )


@dataclass
class StreamParser:
    """流式拆包器。数据怎么切碎喂进来都行。

    ::

        p = StreamParser()
        for chunk in serial_reads():
            for payload in p.feed(chunk):
                handle(payload)
        print(p.stats)
    """

    cfg: FrameConfig = field(default_factory=FrameConfig)
    stats: ParseStats = field(default_factory=ParseStats)
    _buf: bytearray = field(default_factory=bytearray, repr=False)

    def reset(self) -> None:
        self._buf.clear()
        self.stats.reset()

    @property
    def pending(self) -> bytes:
        """还卡在缓冲区里没凑成帧的字节。"""
        return bytes(self._buf)

    def feed(self, data: Union[bytes, bytearray, memoryview, Iterable[int]]) -> List[bytes]:
        cfg = self.cfg
        buf = self._buf
        buf += bytes(data)
        self.stats.bytes_fed += len(data)
        out: List[bytes] = []

        head = len(cfg.sof)
        hdr = head + cfg.len_bytes
        crc_bytes = cfg.crc_bytes

        while True:
            idx = buf.find(cfg.sof)
            if idx < 0:
                # 没有帧头。留 SOF 长度-1 个字节，防止帧头被切在两次读之间。
                keep = head - 1
                if len(buf) > keep:
                    self.stats.discarded_bytes += len(buf) - keep
                    del buf[: len(buf) - keep]
                break
            if idx > 0:
                self.stats.discarded_bytes += idx
                del buf[:idx]

            if len(buf) < hdr:
                break  # 等更多数据

            length_field = bytes(buf[head:hdr])
            plen = int.from_bytes(length_field, "big")
            if plen > cfg.max_payload:
                self.stats.length_errors += 1
                self.stats.discarded_bytes += 1
                del buf[:1]
                continue

            total = hdr + plen + crc_bytes
            if len(buf) < total:
                break  # 半包，等

            payload = bytes(buf[hdr : hdr + plen])
            expect = crc(cfg._crc_input(length_field, payload), cfg.crc_spec)
            got = int.from_bytes(buf[hdr + plen : total], cfg.crc_byteorder)
            if expect == got:
                out.append(payload)
                self.stats.frames_ok += 1
                del buf[:total]
            else:
                # 错帧只丢 1 字节重新找帧头，比整帧丢掉更容易重新同步。
                self.stats.crc_errors += 1
                self.stats.discarded_bytes += 1
                del buf[:1]

        return out
