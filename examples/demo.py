"""五个模块的端到端演示。

在仓库根目录跑::

    python examples/demo.py

这个脚本同时充当集成测试：每段演示都会核对结果，任何一项对不上就以非零码退出。
CI 里会跑它。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ett.crc import crc, get_spec  # noqa: E402
from ett.cli import harden_stdout  # noqa: E402
from ett.fft import amplitude_spectrum, find_peaks  # noqa: E402
from ett.frame import FrameConfig, StreamParser, decode, encode  # noqa: E402
from ett.hexdump import dump, from_hex, parse, to_c_array, to_hex  # noqa: E402
from ett.qformat import Q15  # noqa: E402

DATA = ROOT / "examples" / "data" / "vibration_50hz.csv"
failures: list[str] = []


def title(index: int, text: str) -> None:
    print()
    print("=" * 68)
    print(f"[{index}] {text}")
    print("=" * 68)


def check(label: str, ok: bool, detail: str = "") -> None:
    mark = "OK  " if ok else "FAIL"
    print(f"    [{mark}] {label}{('  ' + detail) if detail else ''}")
    if not ok:
        failures.append(label)


# ---------------------------------------------------------------- 1. CRC
def demo_crc() -> None:
    title(1, "CRC —— 一段 Modbus 请求")
    request = from_hex("01 03 00 00 00 0A")
    value = crc(request, "crc16-modbus")
    tail = value.to_bytes(2, "little")

    print(f"    输入        {to_hex(request)}")
    print(f"    规格        crc16-modbus")
    print(f"    计算结果    {value:#06x}")
    print(f"    帧尾(小端)  {to_hex(tail)}")
    print()
    print("    Modbus 有个好用的性质：把 CRC 小端接到报文后面再算一遍，结果必为 0。")
    whole = crc(request + tail, "crc16-modbus")
    print(f"    整段重算    {whole:#06x}")
    check("CRC 尾部自校验为 0", whole == 0, f"得到 {whole:#06x}")

    # 改一个字节，CRC 必须变
    mutated = bytearray(request)
    mutated[4] = 0x01
    other = crc(bytes(mutated), "crc16-modbus")
    check("改一字节后 CRC 变化", other != value, f"{value:#06x} -> {other:#06x}")

    spec = get_spec("crc16-modbus")
    check("与标准 check 值一致", crc(b"123456789", spec) == spec.check, f"{spec.check:#06x}")


# ---------------------------------------------------------------- 2. 帧
def demo_frame() -> None:
    title(2, "串口帧 —— 打包、拆包、流式解析")
    payload = b"hello"
    raw = encode(payload)
    print(f"    payload     {payload!r}")
    print(f"    整帧        {to_hex(raw)}")
    print()
    for line in dump(raw).splitlines():
        print(f"    {line}")
    print()

    check("拆包回读一致", decode(raw) == payload, repr(decode(raw)))

    # 模拟串口按 3 字节分片读
    parser = StreamParser()
    got: list[bytes] = []
    print("    按 3 字节分片喂进去：")
    for start in range(0, len(raw), 3):
        chunk = raw[start : start + 3]
        out = parser.feed(chunk)
        got.extend(out)
        print(f"      <- {to_hex(chunk):<26} 出帧 {len(out)}")
    check("分片后仍能成帧", got == [payload], f"{len(got)} 帧")
    check("没有残留字节", parser.pending == b"", f"残留 {len(parser.pending)} B")

    # 前面加噪声、中间插一个坏帧
    broken = bytearray(raw)
    broken[-1] ^= 0xFF
    parser2 = StreamParser()
    got2 = parser2.feed(b"\x00\x11" + bytes(broken) + raw)
    check("噪声前缀 + 坏帧后能重新同步", got2 == [payload], f"{len(got2)} 帧，CRC 错 {parser2.stats.crc_errors} 次")
    check("坏帧被计入统计", parser2.stats.crc_errors == 1)

    # 自定义配置
    cfg = FrameConfig(sof=b"\x7e", len_bytes=2, crc_spec="crc16-ccitt-false", crc_byteorder="big")
    big = encode(bytes(range(200)), cfg)
    check("换一套帧配置照样能拆", decode(big, cfg) == bytes(range(200)), f"整帧 {len(big)} B")


# ---------------------------------------------------------------- 3. 频谱
def demo_fft() -> None:
    title(3, "频谱 —— 读一份合成振动信号")
    if not DATA.exists():
        check(f"示例数据存在", False, str(DATA))
        return

    samples = []
    with DATA.open(encoding="utf-8") as fh:
        next(fh)  # 跳过表头
        for line in fh:
            parts = line.strip().split(",")
            if len(parts) == 2:
                samples.append(float(parts[1]))

    fs = 2000.0
    print(f"    数据        {DATA.name}，{len(samples)} 点，fs = {fs:g} Hz")
    print(f"    真实分量    50 Hz @ 1.0，100 Hz @ 0.30，150 Hz @ 0.12，380 Hz @ 0.06")
    print()

    expected = [(50.0, 1.00), (100.0, 0.30), (150.0, 0.12), (380.0, 0.06)]
    for window in ("rect", "hann", "flattop"):
        freqs, amps = amplitude_spectrum(samples, fs, window=window)
        peaks = find_peaks(freqs, amps, n=4)
        print(f"    窗 {window:<8} 主频 {peaks[0][0]:7.2f} Hz  幅值 {peaks[0][1]:.5f}")
        if window == "flattop":
            # 信号不在 bin 中心上时，rect/hann 会因扇贝损失读小，flattop 几乎不受影响
            worst = max(abs(a - e[1]) for (_, a), e in zip(peaks, expected))
            check("flattop 幅值误差 < 1%", worst < 0.01, f"最大偏差 {worst:.2%}")
            check("四个分量都找到了", len(peaks) == 4, f"{len(peaks)} 个")


# ---------------------------------------------------------------- 4. 定点
def demo_qformat() -> None:
    title(4, "定点数 —— Q1.15 下的乘法和精度损失")
    a_f, b_f = 0.6, -0.4
    a, b = Q15.from_float(a_f), Q15.from_float(b_f)
    prod = Q15.mul(a, b)
    got = Q15.to_float(prod)

    print(f"    格式        {Q15}，分辨率 {Q15.resolution:.3e}")
    print(f"    输入        {a_f} * {b_f}")
    print(f"    转定点      {a} * {b}  (即 {Q15.to_hex(a)} * {Q15.to_hex(b)})")
    print(f"    原始乘积    {a * b}")
    print(f"    右移 15 位  {prod}  ->  {got:.9f}")
    print(f"    精确值      {a_f * b_f:.9f}")
    print(f"    误差        {got - a_f * b_f:+.3e}")
    check("定点乘法误差 < 1e-5", abs(got - a_f * b_f) < 1e-5)

    print()
    print("    饱和行为：Q1.15 能表示的最大值是 0.99997，1.0 进来会被夹住。")
    print(f"    from_float(1.0)  ->  {Q15.from_float(1.0)}  ({Q15.to_float(Q15.from_float(1.0)):.6f})")
    check("上溢饱和到 max_int", Q15.from_float(1.0) == Q15.max_int)
    check("下溢饱和到 min_int", Q15.from_float(-2.0) == Q15.min_int)

    print()
    print("    直接生成 C 宏：")
    for line in Q15.to_c_defines("Q15").splitlines()[:4]:
        print(f"      {line}")


# ---------------------------------------------------------------- 5. hexdump
def demo_hexdump() -> None:
    title(5, "hexdump —— 反向解析与生成 C 数组")
    text = dump(bytes(range(20)))
    print("    原始 dump：")
    for line in text.splitlines():
        print(f"      {line}")
    print()

    back = parse(text)
    check("dump -> parse 往返一致", back == bytes(range(20)), f"{len(back)} B")

    print()
    print("    生成 C 数组（可以直接贴进固件）：")
    for line in to_c_array(b"\xaa\x55\x05hello", "cmd_frame").splitlines():
        print(f"      {line}")


def main() -> int:
    harden_stdout()
    print("embedded-toolbox 端到端演示")
    print(f"Python {sys.version.split()[0]}，项目根目录 {ROOT}")

    demo_crc()
    demo_frame()
    demo_fft()
    demo_qformat()
    demo_hexdump()

    print()
    print("=" * 68)
    if failures:
        print(f"失败 {len(failures)} 项：")
        for name in failures:
            print(f"  - {name}")
        return 1
    print("全部检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
