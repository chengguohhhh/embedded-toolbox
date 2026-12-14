"""命令行入口：python -m ett <子命令>"""

from __future__ import annotations

import argparse
import math
import sys
from typing import List, Optional

from . import crc as crc_mod
from . import fft as fft_mod
from . import frame as frame_mod
from . import hexdump as hd_mod
from . import qformat as q_mod


# ---------------------------------------------------------------- 输入处理
def harden_stdout() -> None:
    """让标准输出不会因为编码问题崩掉。

    Windows 控制台默认编码可能是 cp1252（英文系统）或 cp936（中文系统），
    往 cp1252 里写中文会抛 UnicodeEncodeError —— 工具还没开始干活就先崩了。
    这里把错误策略改成 replace：编不出来的字符显示成问号，但程序照常跑完。

    想要正常看到中文，设 ``PYTHONUTF8=1``，或者先 ``chcp 65001`` 切到 UTF-8。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass  # 被重定向成非 TextIOWrapper 之类，管不了就不管


def _load_bytes(data: Optional[str], text: Optional[str], path: Optional[str]) -> bytes:
    """从 --data / --text / --file 三种来源里拿一段字节。"""
    given = [x for x in (data, text, path) if x]
    if len(given) != 1:
        raise SystemExit("请从 --data / --text / --file 里给且只给一个输入")
    if path:
        with open(path, "rb") as fh:
            return fh.read()
    if text:
        return text.encode("utf-8")
    return hd_mod.from_hex(data or "")


def _read_samples(path: str, column: int) -> List[float]:
    """从 CSV / 文本里读一列浮点。column=-1 取最后一列。"""
    samples: List[float] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p for p in line.replace("\t", ",").replace(";", ",").split(",") if p.strip()]
            if not parts:
                continue
            try:
                samples.append(float(parts[column]))
            except (ValueError, IndexError):
                continue  # 表头之类直接跳过
    return samples


# ---------------------------------------------------------------- crc
def _cmd_crc(args) -> int:
    if args.list:
        print(f"{'spec':<20}{'width':>5}{'poly':>12}{'init':>12}{'refin':>7}{'refout':>7}{'xorout':>12}{'check':>12}")
        print("-" * 87)
        for spec in crc_mod.CRC_CATALOG.values():
            print(
                f"{spec.name:<20}{spec.width:>5}  0x{spec.poly:08X}  0x{spec.init:08X}"
                f"{str(spec.refin):>7}{str(spec.refout):>7}  0x{spec.xorout:08X}  0x{spec.check:08X}"
            )
        print()
        print("check 列是对 ASCII 字符串 '123456789' 的计算结果，可用来核对参数是否抄对。")
        return 0

    payload = _load_bytes(args.data, args.text, args.file)
    if args.all:
        for spec in crc_mod.CRC_CATALOG.values():
            value = crc_mod.crc(payload, spec)
            print(f"{spec.name:<20}{value:#0{(spec.width // 4) + 2}x}")
        return 0

    spec = crc_mod.get_spec(args.spec)
    value = crc_mod.crc(payload, spec)
    digits = spec.width // 4
    print(f"输入      {len(payload)} 字节: {hd_mod.to_hex(payload)}")
    print(f"规格      {spec.name}  (poly={spec.poly:#x}, init={spec.init:#x})")
    print(f"CRC       {value:#0{digits + 2}x}   ({value})")
    if spec.width % 8 == 0:
        nbytes = spec.width // 8
        print(f"小端附帧尾  {hd_mod.to_hex(value.to_bytes(nbytes, 'little'))}")
        print(f"大端附帧尾  {hd_mod.to_hex(value.to_bytes(nbytes, 'big'))}")
    return 0


# ---------------------------------------------------------------- frame
def _cmd_frame(args) -> int:
    cfg = frame_mod.FrameConfig(
        sof=hd_mod.from_hex(args.sof),
        len_bytes=args.len_bytes,
        crc_spec=crc_mod.get_spec(args.crc_spec),
        crc_byteorder=args.crc_byteorder,
    )

    if args.action == "encode":
        payload = _load_bytes(args.data, args.text, args.file)
        raw = frame_mod.encode(payload, cfg)
        print(hd_mod.dump(raw))
        print()
        print(f"整帧 {len(raw)} 字节: {hd_mod.to_hex(raw)}")
        if args.c_array:
            print()
            print(hd_mod.to_c_array(raw, args.name))
        return 0

    if args.action == "decode":
        raw = _load_bytes(args.data, args.text, args.file)
        try:
            payload = frame_mod.decode(raw, cfg)
        except frame_mod.FrameError as exc:
            print(f"解码失败: {exc}", file=sys.stderr)
            return 1
        print(f"payload {len(payload)} 字节: {hd_mod.to_hex(payload)}")
        try:
            print(f"按 ASCII 看: {payload.decode('utf-8')!r}")
        except UnicodeDecodeError:
            pass
        return 0

    # stream
    raw = _load_bytes(args.data, args.text, args.file)
    parser = frame_mod.StreamParser(cfg=cfg)
    step = args.chunk if args.chunk > 0 else len(raw) or 1
    count = 0
    for start in range(0, len(raw), step):
        for payload in parser.feed(raw[start : start + step]):
            count += 1
            print(f"[{count:03d}] {len(payload):>3} B  {hd_mod.to_hex(payload)}")
    if parser.pending:
        print(f"残留未成帧: {hd_mod.to_hex(parser.pending)}", file=sys.stderr)
    print(parser.stats)
    return 0 if count else 1


# ---------------------------------------------------------------- fft
def _cmd_fft(args) -> int:
    if args.demo:
        # --demo 不带 --fs 时给个默认采样率，否则下面除法会撞 None
        fs = args.fs if args.fs else 1000.0
        n = fft_mod.next_pow2(args.n)
        amp_main = args.amp
        samples = [
            amp_main * math.sin(2 * math.pi * args.freq * i / fs)
            + args.noise * (0.5 - ((i * 1103515245 + 12345) % 1000) / 1000.0)
            for i in range(n)
        ]
        source = f"合成信号：{args.freq} Hz，幅值 {amp_main}，采样率 {fs} Hz，{n} 点"
    else:
        if not args.file:
            raise SystemExit("要么给 --file，要么加 --demo 跑合成信号")
        if not args.fs:
            raise SystemExit("读文件时必须给 --fs（采样率）")
        samples = _read_samples(args.file, args.column)
        if len(samples) < 4:
            raise SystemExit(f"从 {args.file} 只读到 {len(samples)} 个样本，不够分析")
        fs = args.fs
        source = f"{args.file}：{len(samples)} 个样本，采样率 {fs} Hz，第 {args.column} 列"

    freqs, amps = fft_mod.amplitude_spectrum(samples, fs, window=args.window)
    peak_f, peak_a = fft_mod.dominant_frequency(samples, fs, window=args.window)
    zc = fft_mod.zero_crossing_frequency(samples, fs)

    print(source)
    print(f"分辨率    {fs / (2 * (len(freqs) - 1)):.4f} Hz/bin")
    print(f"主频      {peak_f:.3f} Hz  (幅值 {peak_a:.4f})")
    print(f"过零估频  {zc:.3f} Hz")
    print()
    peaks = fft_mod.find_peaks(freqs, amps, n=args.peaks, min_rel=args.min_rel)
    if peaks:
        print(f"{'排名':<5}{'频率(Hz)':>12}{'幅值':>12}")
        for rank, (f, a) in enumerate(peaks, 1):
            print(f"{rank:<5}{f:>12.3f}{a:>12.5f}")

    if args.plot:
        print()
        top = max(amps) or 1.0
        step = max(1, len(freqs) // args.plot)
        for k in range(0, len(freqs), step):
            bar = "#" * int(round(amps[k] / top * 50))
            print(f"{freqs[k]:>9.2f} | {bar}")
    return 0


# ---------------------------------------------------------------- q
def _parse_qfmt(text: str) -> q_mod.QFormat:
    t = text.strip().upper()
    signed = True
    if t.startswith("UQ"):
        signed = False
        t = t[2:]
    elif t.startswith("Q"):
        t = t[1:]
    if "." not in t:
        raise SystemExit(f"格式要写成 Q1.15 这样，收到 {text!r}")
    m, n = t.split(".", 1)
    return q_mod.QFormat(int(m), int(n), signed)


def _cmd_q(args) -> int:
    fmt = _parse_qfmt(args.fmt)
    print(f"格式      {fmt}  总位宽 {fmt.bits}  分辨率 {fmt.resolution:.3e}")
    print(f"可表示    [{fmt.min_float:.9f}, {fmt.max_float:.9f}]  整数范围 [{fmt.min_int}, {fmt.max_int}]")

    if args.c_defines:
        print()
        print(fmt.to_c_defines(args.name))

    if args.value is not None:
        raw = fmt.from_float(args.value)
        print()
        print(f"浮点      {args.value}")
        print(f"定点整数  {raw}")
        print(f"十六进制  {fmt.to_hex(raw)}")
        print(f"二进制    {fmt.to_bin(raw)}")
        print(f"回读      {fmt.to_float(raw):.9f}   量化误差 {fmt.error(args.value):+.3e}")

    if args.raw is not None:
        print()
        print(f"定点整数  {args.raw}")
        print(f"十六进制  {fmt.to_hex(args.raw)}")
        print(f"二进制    {fmt.to_bin(args.raw)}")
        print(f"回读      {fmt.to_float(args.raw):.9f}")

    if args.mul is not None:
        a, b = args.mul
        ra, rb = fmt.from_float(a), fmt.from_float(b)
        prod = fmt.mul(ra, rb)
        exact = a * b
        print()
        print(f"定点乘    {a} * {b}")
        print(f"  原始乘积 {ra} * {rb} = {ra * rb}  (未移位)")
        print(f"  定点结果 {prod}  ->  {fmt.to_float(prod):.9f}")
        print(f"  精确值   {exact:.9f}   误差 {fmt.to_float(prod) - exact:+.3e}")
    return 0


# ---------------------------------------------------------------- hexdump
def _cmd_hexdump(args) -> int:
    raw = _load_bytes(args.data, args.text, args.file)
    print(f"共 {len(raw)} 字节")
    print()
    print(hd_mod.dump(raw, width=args.width, offset=args.offset, group=args.group))
    if args.c_array:
        print()
        print(hd_mod.to_c_array(raw, args.name))
    return 0


# ---------------------------------------------------------------- 装配
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ett",
        description="embedded-toolbox：CRC / 串口帧 / 频谱 / 定点数 / hexdump",
        epilog="例：python -m ett crc --data '01 03 00 00 00 0A' --spec crc16-modbus",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # crc
    p = sub.add_parser("crc", help="计算 CRC")
    p.add_argument("--spec", default="crc16-modbus", help="规格名，默认 crc16-modbus")
    p.add_argument("--data", help="十六进制字符串，如 '01 03 00 00'")
    p.add_argument("--text", help="直接给 ASCII 文本")
    p.add_argument("--file", help="从文件读")
    p.add_argument("--all", action="store_true", help="把所有规格都算一遍")
    p.add_argument("--list", action="store_true", help="列出支持的规格和校验值")
    p.set_defaults(func=_cmd_crc)

    # frame
    p = sub.add_parser("frame", help="串口帧打包 / 拆包")
    p.add_argument("--sof", default="AA 55", help="帧头十六进制，默认 'AA 55'")
    p.add_argument("--len-bytes", type=int, default=1, choices=(1, 2, 4))
    p.add_argument("--crc-spec", default="crc16-modbus")
    p.add_argument("--crc-byteorder", default="little", choices=("little", "big"))
    fsub = p.add_subparsers(dest="action", required=True)

    e = fsub.add_parser("encode", help="payload -> 完整帧")
    e.add_argument("--data", help="payload 十六进制")
    e.add_argument("--text", help="payload ASCII 文本")
    e.add_argument("--file")
    e.add_argument("--c-array", action="store_true", help="顺带输出 C 数组")
    e.add_argument("--name", default="frame_data")

    d = fsub.add_parser("decode", help="完整帧 -> payload")
    d.add_argument("--data")
    d.add_argument("--text")
    d.add_argument("--file")

    s = fsub.add_parser("stream", help="按流式解析，容忍半包和噪声")
    s.add_argument("--data")
    s.add_argument("--text")
    s.add_argument("--file")
    s.add_argument("--chunk", type=int, default=0, help="每次喂多少字节，模拟串口分片读；0 表示一次喂完")
    p.set_defaults(func=_cmd_frame)

    # fft
    p = sub.add_parser("fft", help="频谱分析")
    p.add_argument("--file", help="CSV / 文本，一列或两列数值")
    p.add_argument("--column", type=int, default=-1, help="取第几列，默认 -1 即最后一列")
    p.add_argument("--fs", type=float, help="采样率 Hz")
    p.add_argument("--window", default="hann", choices=tuple(fft_mod.WINDOWS))
    p.add_argument("--peaks", type=int, default=5, help="输出前几个峰")
    p.add_argument("--min-rel", type=float, default=0.05, help="低于峰值这个比例的忽略")
    p.add_argument("--plot", type=int, default=0, metavar="N", help="顺便画个 N 行的字符频谱")
    p.add_argument("--demo", action="store_true", help="用合成正弦跑一遍，不需要数据文件")
    p.add_argument("--freq", type=float, default=50.0, help="demo 信号频率")
    p.add_argument("--amp", type=float, default=1.0, help="demo 信号幅值")
    p.add_argument("--noise", type=float, default=0.02, help="demo 叠加噪声幅度")
    p.add_argument("--n", type=int, default=1024, help="demo 样本点数")
    p.set_defaults(func=_cmd_fft)

    # q
    p = sub.add_parser("q", help="定点数 Q 格式")
    p.add_argument("--fmt", default="Q1.15", help="如 Q1.15 / Q1.31 / UQ1.15")
    p.add_argument("--value", type=float, help="浮点值，转成定点")
    p.add_argument("--raw", type=int, help="定点整数，转回浮点")
    p.add_argument("--mul", type=float, nargs=2, metavar=("A", "B"), help="模拟一次定点乘法")
    p.add_argument("--c-defines", action="store_true", help="输出 C 宏")
    p.add_argument("--name", default="Q", help="C 宏前缀")
    p.set_defaults(func=_cmd_q)

    # hexdump
    p = sub.add_parser("hexdump", help="十六进制查看 / 生成 C 数组")
    p.add_argument("--data")
    p.add_argument("--text")
    p.add_argument("--file")
    p.add_argument("--width", type=int, default=16)
    p.add_argument("--offset", type=int, default=0, help="起始地址")
    p.add_argument("--group", type=int, default=1, help="每几字节一组")
    p.add_argument("--c-array", action="store_true")
    p.add_argument("--name", default="frame_data")
    p.set_defaults(func=_cmd_hexdump)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    harden_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (KeyError, ValueError, frame_mod.FrameError) as exc:
        print(f"出错了: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
