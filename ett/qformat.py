"""定点数 Q 格式转换与运算，用来在 PC 上模拟 C 里那套定点数学。

C 端代码通常是 `(int32_t)(a * b >> 15)`，溢出和舍入全靠运气。这里把这些行为
显式写出来：乘法带四舍五入、结果按目标位宽饱和，跟目标机上的行为对齐，
方便先在 PC 上把定点的精度损失和溢出点摸清楚。

::

    from ett.qformat import Q15, Q31

    a = Q15.from_float(0.75)      # 24576
    b = Q15.from_float(-0.5)      # -16384
    Q15.to_float(Q15.mul(a, b))   # -0.375
    Q15.quantize(1.7)             # 1.0 附近的饱和值（Q15 最大 0.99997）
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Sequence

__all__ = ["QFormat", "Q7", "Q15", "Q31", "saturate"]


def _round_shift(value: int, shift: int) -> int:
    """算术右移，但做四舍五入（.5 远离零），跟 C 里补上半个 LSB 再移位的写法一致。"""
    if shift <= 0:
        return value << (-shift)
    half = 1 << (shift - 1)
    if value >= 0:
        return (value + half) >> shift
    return -((-value + half) >> shift)


def saturate(value: int, lo: int, hi: int) -> int:
    return lo if value < lo else hi if value > hi else value


@dataclass(frozen=True)
class QFormat:
    """Qm.n 格式：m 位整数（signed 时含符号位），n 位小数。"""

    m: int
    n: int
    signed: bool = True

    def __post_init__(self) -> None:
        if self.m < 1 or self.n < 0:
            raise ValueError("m 必须 >= 1，n 必须 >= 0")
        if self.signed and self.m < 1:
            raise ValueError("signed 至少要 1 位符号位")

    # ---- 基本属性 ----
    @property
    def bits(self) -> int:
        return self.m + self.n

    @property
    def scale(self) -> int:
        return 1 << self.n

    @property
    def resolution(self) -> float:
        return 1.0 / self.scale

    @property
    def min_int(self) -> int:
        return -(1 << (self.bits - 1)) if self.signed else 0

    @property
    def max_int(self) -> int:
        return (1 << (self.bits - 1)) - 1 if self.signed else (1 << self.bits) - 1

    @property
    def min_float(self) -> float:
        return self.min_int / self.scale

    @property
    def max_float(self) -> float:
        return self.max_int / self.scale

    def __str__(self) -> str:
        sign = "Q" if self.signed else "UQ"
        return f"{sign}{self.m}.{self.n}"

    # ---- 转换 ----
    def from_float(self, x: float, saturate_on_overflow: bool = True) -> int:
        """浮点 → 定点整数。溢出时默认饱和，不饱和就抛异常。

        舍入用四舍五入（.5 远离零），和 C 里 ``lroundf`` 的行为一致；
        注意 Python 内置 ``round()`` 是银行家舍入，两者在 .5 处结果不同。
        """
        scaled = x * self.scale
        raw = int(math.floor(scaled + 0.5)) if scaled >= 0 else int(math.ceil(scaled - 0.5))
        if raw < self.min_int or raw > self.max_int:
            if saturate_on_overflow:
                return saturate(raw, self.min_int, self.max_int)
            raise OverflowError(f"{x} 超出 {self} 范围 [{self.min_float}, {self.max_float}]")
        return raw

    def to_float(self, raw: int) -> float:
        """定点整数 → 浮点。"""
        return raw / self.scale

    def quantize(self, x: float) -> float:
        """走一遍量化，看精度损失了多少。"""
        return self.to_float(self.from_float(x))

    def quantize_series(self, xs: Sequence[float]) -> List[float]:
        return [self.quantize(v) for v in xs]

    def error(self, x: float) -> float:
        """量化误差 = 量化值 - 原值。"""
        return self.quantize(x) - x

    # ---- 定点运算（模拟 C 的行为）----
    def mul(self, a: int, b: int, round_result: bool = True) -> int:
        """定点乘：(a*b) >> n，可选四舍五入，结果按本格式饱和。"""
        prod = a * b
        out = _round_shift(prod, self.n) if round_result else prod >> self.n
        return saturate(out, self.min_int, self.max_int)

    def div(self, a: int, b: int) -> int:
        """定点除：(a << n) / b，向零截断，结果饱和。除零抛异常。"""
        if b == 0:
            raise ZeroDivisionError("定点除法除零")
        num = a << self.n
        q = abs(num) // abs(b)
        if (num < 0) != (b < 0):
            q = -q
        return saturate(q, self.min_int, self.max_int)

    def add(self, a: int, b: int) -> int:
        return saturate(a + b, self.min_int, self.max_int)

    def sub(self, a: int, b: int) -> int:
        return saturate(a - b, self.min_int, self.max_int)

    # ---- 输出 ----
    def to_hex(self, raw: int, prefix: bool = True) -> str:
        """按目标位宽输出十六进制，负数是补码。"""
        mask = (1 << self.bits) - 1
        digits = (self.bits + 3) // 4
        text = f"{raw & mask:0{digits}X}"
        return f"0x{text}" if prefix else text

    def to_bin(self, raw: int, group: int = 4) -> str:
        mask = (1 << self.bits) - 1
        bits = f"{raw & mask:0{self.bits}b}"
        if group > 0:
            bits = " ".join(bits[i : i + group] for i in range(0, len(bits), group))
        return bits

    def to_c_defines(self, name: str = "Q") -> str:
        """生成一段 C 宏，直接贴进头文件。"""
        return "\n".join(
            [
                f"#define {name}_M          {self.m}",
                f"#define {name}_N          {self.n}",
                f"#define {name}_BITS       {self.bits}",
                f"#define {name}_ONE        {self.scale}L",
                f"#define {name}_MIN        ({self.min_int}L)",
                f"#define {name}_MAX        ({self.max_int}L)",
                f"#define {name}_FROM_F(x)  ((int32_t)lroundf((x) * {self.scale}.0f))",
                f"#define {name}_TO_F(v)    ((float)(v) / {self.scale}.0f)",
            ]
        )


Q7 = QFormat(1, 7)
Q15 = QFormat(1, 15)
Q31 = QFormat(1, 31)
