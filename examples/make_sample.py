"""生成一份合成振动信号 CSV，用来试 `ett fft --file`。

真实数据当然更有说服力，但原始采样往往不能公开。这里按「旋转机械振动」的典型形态
造一段：50 Hz 基频 + 二三次谐波 + 一个 380 Hz 的结构共振 + 宽带噪声。
形态接近实测，可以拿来验证找峰和幅值读数对不对。

用法::

    python examples/make_sample.py
    python examples/make_sample.py --n 4000 --fs 4000 --out /tmp/big.csv
"""

from __future__ import annotations

import argparse
import math
import random
from pathlib import Path

# 各分量：(频率 Hz, 幅值)
COMPONENTS = (
    (50.0, 1.00),   # 基频，转频
    (100.0, 0.30),  # 二次谐波
    (150.0, 0.12),  # 三次谐波
    (380.0, 0.06),  # 结构共振
)
NOISE_SIGMA = 0.02


def synth(n: int = 2000, fs: float = 2000.0, seed: int = 20261214) -> list[tuple[float, float]]:
    """返回 [(时间 s, 采样值), ...]。固定 seed，每次生成结果一致。"""
    rng = random.Random(seed)
    rows: list[tuple[float, float]] = []
    for i in range(n):
        t = i / fs
        value = sum(amp * math.sin(2 * math.pi * freq * t) for freq, amp in COMPONENTS)
        value += rng.gauss(0.0, NOISE_SIGMA)
        rows.append((t, value))
    return rows


def write_csv(rows: list[tuple[float, float]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("time_s,amplitude\n")
        for t, v in rows:
            fh.write(f"{t:.6f},{v:.6f}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="生成合成振动信号 CSV")
    parser.add_argument("--n", type=int, default=2000, help="采样点数，默认 2000")
    parser.add_argument("--fs", type=float, default=2000.0, help="采样率 Hz，默认 2000")
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).parent / "data" / "vibration_50hz.csv",
        help="输出路径",
    )
    args = parser.parse_args()

    rows = synth(args.n, args.fs, args.seed)
    write_csv(rows, args.out)
    print(f"已生成 {len(rows)} 点，采样率 {args.fs} Hz -> {args.out}")
    print("分量：" + "，".join(f"{f:g} Hz @ {a:g}" for f, a in COMPONENTS))
    print(f"叠加噪声 σ={NOISE_SIGMA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
