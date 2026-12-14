"""频谱分析：FFT、窗函数、幅值谱、找峰。

纯 Python 标准库实现，不依赖 numpy。样本量在几万点以内够用；
真要跑长录音还是上 numpy，这里的目标是「手上只有一台机器、临时看一眼频谱」。

幅值谱按窗函数的相干增益做过校正，所以一个幅值 1.0 的正弦，谱峰读出来就是 1.0，
不用自己再乘 2/N。
"""

from __future__ import annotations

import cmath
import math
from typing import List, Sequence, Tuple

__all__ = [
    "next_pow2",
    "fft",
    "WINDOWS",
    "window_values",
    "amplitude_spectrum",
    "find_peaks",
    "dominant_frequency",
    "zero_crossing_frequency",
]


def next_pow2(n: int) -> int:
    """不小于 n 的最小 2 的幂。"""
    if n <= 1:
        return 1
    return 1 << (n - 1).bit_length()


def fft(x: Sequence[complex]) -> List[complex]:
    """迭代版基 2 Cooley-Tukey FFT。长度必须是 2 的幂，不是的话先补零。"""
    n = len(x)
    if n == 0:
        return []
    if n & (n - 1):
        raise ValueError(f"FFT 长度必须是 2 的幂，收到 {n}，可先用 next_pow2() 补零")
    a = [complex(v) for v in x]

    # 位反转置换
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            a[i], a[j] = a[j], a[i]

    # 蝶形
    size = 2
    while size <= n:
        half = size >> 1
        w_step = cmath.exp(-2j * math.pi / size)
        for start in range(0, n, size):
            w = 1 + 0j
            for k in range(start, start + half):
                u = a[k]
                v = a[k + half] * w
                a[k] = u + v
                a[k + half] = u - v
                w *= w_step
        size <<= 1
    return a


def _hann(n: int) -> List[float]:
    return [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]


def _hamming(n: int) -> List[float]:
    return [0.54 - 0.46 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]


def _blackman(n: int) -> List[float]:
    return [
        0.42 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) + 0.08 * math.cos(4 * math.pi * i / (n - 1))
        for i in range(n)
    ]


def _flattop(n: int) -> List[float]:
    a0, a1, a2, a3, a4 = 0.21557895, 0.41663158, 0.277263158, 0.083578947, 0.006947368
    out = []
    for i in range(n):
        t = 2 * math.pi * i / (n - 1)
        out.append(a0 - a1 * math.cos(t) + a2 * math.cos(2 * t) - a3 * math.cos(3 * t) + a4 * math.cos(4 * t))
    return out


WINDOWS = {
    "rect": lambda n: [1.0] * n,
    "hann": _hann,
    "hamming": _hamming,
    "blackman": _blackman,
    "flattop": _flattop,
}


def window_values(name: str, n: int) -> List[float]:
    key = name.strip().lower()
    if key not in WINDOWS:
        raise KeyError(f"未知窗函数 {name!r}，可用: {', '.join(WINDOWS)}")
    if n == 1:
        return [1.0]
    return WINDOWS[key](n)


def amplitude_spectrum(
    samples: Sequence[float],
    fs: float,
    window: str = "hann",
    detrend: bool = True,
    pad_to_pow2: bool = True,
) -> Tuple[List[float], List[float]]:
    """单边幅值谱。

    :param samples: 时域样本（实数）
    :param fs: 采样率 Hz
    :param window: rect / hann / hamming / blackman / flattop
    :param detrend: 先减均值，去掉直流偏置对谱的污染
    :param pad_to_pow2: 长度不是 2 的幂时补零
    :return: (freqs, amps)，freqs 到 fs/2，amps 已按窗函数增益校正
    """
    n0 = len(samples)
    if n0 < 2:
        raise ValueError("样本太少了，至少 2 个点")
    data = [float(v) for v in samples]
    if detrend:
        mean = sum(data) / n0
        data = [v - mean for v in data]

    n = next_pow2(n0) if pad_to_pow2 else n0
    if n & (n - 1):
        raise ValueError(f"pad_to_pow2=False 时长度必须是 2 的幂，当前 {n}")

    w = window_values(window, n0)
    window_sum = sum(w)
    # 归一化要用真实样本上的窗和，不能用补零后的长度：
    # 补零只是在频域插值，不增加能量，|X[k]| 的量级由 sum(w) 决定。
    tapered = [data[i] * w[i] for i in range(n0)] + [0.0] * (n - n0)

    spec = fft(tapered)
    half = n // 2
    freqs = [k * fs / n for k in range(half + 1)]
    scale = 1.0 / window_sum
    amps = []
    for k in range(half + 1):
        mag = abs(spec[k]) * scale
        # 单边谱：除 DC 和奈奎斯特点外，能量要乘 2 补回负频率那一半
        amps.append(mag if k in (0, half) else mag * 2.0)
    return freqs, amps


def find_peaks(
    freqs: Sequence[float],
    amps: Sequence[float],
    n: int = 3,
    min_rel: float = 0.05,
    min_sep_bins: int = 2,
) -> List[Tuple[float, float]]:
    """找谱峰，按幅值从大到小返回 [(频率, 幅值), ...]。

    :param min_rel: 幅值低于最大值这个比例的忽略
    :param min_sep_bins: 两个峰至少隔几个 bin，防止同一个峰的裙边被当成多个峰
    """
    if len(freqs) != len(amps):
        raise ValueError("freqs 和 amps 长度不一致")
    if not amps:
        return []
    threshold = max(amps) * min_rel
    candidates = [
        i
        for i in range(1, len(amps) - 1)
        if amps[i] >= threshold and amps[i] >= amps[i - 1] and amps[i] >= amps[i + 1]
    ]
    candidates.sort(key=lambda i: amps[i], reverse=True)

    picked: List[int] = []
    for i in candidates:
        if all(abs(i - j) >= min_sep_bins for j in picked):
            picked.append(i)
        if len(picked) >= n:
            break
    return [(freqs[i], amps[i]) for i in picked]


def dominant_frequency(samples: Sequence[float], fs: float, window: str = "hann") -> Tuple[float, float]:
    """主频 + 幅值。做粗略频率估计时最常用的一个调用。"""
    freqs, amps = amplitude_spectrum(samples, fs, window=window)
    peaks = find_peaks(freqs, amps, n=1)
    if not peaks:
        return 0.0, 0.0
    return peaks[0]


def zero_crossing_frequency(samples: Sequence[float], fs: float) -> float:
    """过零法估频，只对接近纯正弦的信号靠谱。

    拿它和 FFT 结果对一下，能快速判断信号是不是单音。
    """
    if len(samples) < 2:
        return 0.0
    mean = sum(samples) / len(samples)
    crossings = 0
    prev = samples[0] - mean
    for v in samples[1:]:
        cur = v - mean
        if prev < 0 <= cur or prev > 0 >= cur:
            crossings += 1
        prev = cur
    duration = (len(samples) - 1) / fs
    if duration <= 0:
        return 0.0
    # 每周期过零两次
    return crossings / (2.0 * duration)
