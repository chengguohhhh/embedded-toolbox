# embedded-toolbox

[![tests](https://github.com/chengguohhhh/embedded-toolbox/actions/workflows/test.yml/badge.svg)](https://github.com/chengguohhhh/embedded-toolbox/actions/workflows/test.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![deps](https://img.shields.io/badge/dependencies-0-brightgreen)](pyproject.toml)

调串口、看频谱、算 CRC 的时候，手上经常没有现成的脚本。这个仓库把这类零碎活儿收在一起，
纯 Python 标准库实现，不用装 numpy，`git clone` 完就能跑。

## 里面有什么

| 模块 | 干什么 |
|---|---|
| `ett.crc` | 14 种常见 CRC 规格（含 Modbus / CCITT / XMODEM / Dallas / CRC32），附标准校验值 |
| `ett.frame` | 通用串口帧打包拆包，带流式解析器，能处理半包、粘包、上电噪声 |
| `ett.fft` | 基 2 FFT、五种窗函数、单边幅值谱、找峰、过零估频 |
| `ett.qformat` | 定点数 Q 格式换算，模拟 C 里的定点乘除（含舍入与饱和），能直接生成 C 宏 |
| `ett.hexdump` | 十六进制查看、反向解析 hexdump、生成 C 数组 |

## 怎么用

不安装也能用，在仓库根目录：

```bash
python -m ett crc --list
```

想装成命令，用可编辑安装：

```bash
pip install -e .
ett crc --list
```

## CRC

```bash
$ python -m ett crc --data "01 03 00 00 00 0A" --spec crc16-modbus
输入      6 字节: 01 03 00 00 00 0a
规格      crc16-modbus  (poly=0x8005, init=0xffff)
CRC       0xcdc5   (52677)
小端附帧尾  c5 cd
大端附帧尾  cd c5
```

`--list` 会打出所有规格和各自的 check 值（对 `123456789` 的计算结果），
拿来核对手抄的参数对不对很省事。`--all` 则对同一段数据把所有规格算一遍。

## 串口帧

默认帧格式是 `AA 55 | LEN | PAYLOAD | CRC16(MODBUS, 小端)`，CRC 覆盖 LEN+PAYLOAD。
帧头、长度字节数、CRC 规格、字节序都能用命令行参数改。

打包：

```bash
$ python -m ett frame encode --text "hello" --c-array
00000000  aa 55 05 68 65 6c 6c 6f d2 7a                    |.U.hello.z|

整帧 10 字节: aa 55 05 68 65 6c 6c 6f d2 7a

const unsigned char frame_data[10] = {
    0xAA, 0x55, 0x05, 0x68, 0x65, 0x6C, 0x6C, 0x6F, 0xD2, 0x7A
};
```

按流式解析，`--chunk` 模拟串口每次读到几个字节：

```bash
$ python -m ett frame stream --data "aa 55 05 68 65 6c 6c 6f d2 7a" --chunk 2
[001]   5 B  68 65 6c 6c 6f
喂入 10 B，成帧 1 个，CRC 错 0 次，长度错 0 次，丢弃 0 B
```

代码里用：

```python
from ett.frame import FrameConfig, StreamParser

parser = StreamParser(FrameConfig(sof=b"\xaa\x55"))
for chunk in serial_reads():          # 每次读多少字节都行
    for payload in parser.feed(chunk):
        handle(payload)
print(parser.stats)                   # 成帧数、CRC 错误数、丢弃字节数
```

错帧只丢 1 个字节再重新找帧头，而不是整帧丢掉——串口上丢一帧常常意味着
后面还跟着半帧残渣，整帧丢弃容易连带把好帧一起吃掉。

## 频谱

不需要数据文件，直接跑合成信号：

```bash
$ python -m ett fft --demo --freq 50 --fs 1000 --n 1024
合成信号：50.0 Hz，幅值 1.0，采样率 1000.0 Hz，1024 点
分辨率    0.9766 Hz/bin
主频      49.805 Hz  (幅值 0.9745)
过零估频  49.853 Hz

排名         频率(Hz)          幅值
1          49.805     0.97450
```

读 CSV（一列数值，或「时间,采样值」两列，默认取最后一列）：

```bash
python -m ett fft --file samples.csv --fs 1000 --window hann --peaks 3 --plot 20
```

幅值谱按窗函数的和做过归一化，所以幅值 1.0 的正弦，谱峰读出来就是 1.0，
不用自己再乘 `2/N`。补零到 2 的幂不影响幅值读数。

`--window` 可选 `rect` / `hann` / `hamming` / `blackman` / `flattop`。
看幅值精度用 `flattop`（主瓣宽但幅值最准），看频率分辨率用 `rect`，一般情况 `hann` 就行。

## 定点数

```bash
$ python -m ett q --fmt Q1.15 --value 0.7 --c-defines
格式      Q1.15  总位宽 16  分辨率 3.052e-05
可表示    [-1.000000000, 0.999969482]  整数范围 [-32768, 32767]

#define Q_M          1
#define Q_N          15
#define Q_BITS       16
#define Q_ONE        32768L
#define Q_MIN        (-32768L)
#define Q_MAX        (32767L)
#define Q_FROM_F(x)  ((int32_t)lroundf((x) * 32768.0f))
#define Q_TO_F(v)    ((float)(v) / 32768.0f)

浮点      0.7
定点整数  22938
十六进制  0x599A
二进制    0101 1001 1001 1010
回读      0.700012207   量化误差 +1.221e-05
```

模拟一次定点乘，看精度损失了多少：

```bash
$ python -m ett q --fmt Q1.15 --mul 0.6 -0.4
定点乘    0.6 * -0.4
  原始乘积 19661 * -13107 = -257696727  (未移位)
  定点结果 -7864  ->  -0.239990234
  精确值   -0.240000000   误差 +9.766e-06
```

`QFormat.mul()` 是四舍五入后右移，结果按目标位宽饱和；`from_float()` 用
「.5 远离零」的舍入，和 C 的 `lroundf` 一致（Python 内置 `round()` 是银行家舍入，
两者在 .5 处结果不同，容易埋坑）。

## hexdump

```bash
$ python -m ett hexdump --text "AT+CMD"
共 6 字节

00000000  41 54 2b 43 4d 44                                |AT+CMD|
```

`ett.hexdump.parse()` 能反过来把别人贴的 hexdump 还原成 `bytes`，
纯 hex 串（带不带 `0x`、逗号、冒号都行）也认。

## 示例

`examples/demo.py` 把五个模块串起来跑一遍，每段都核对结果，任何一项对不上就以非零码退出：

```bash
python examples/demo.py
```

里面有一份合成振动信号 `examples/data/vibration_50hz.csv`（2000 点 / 2 kHz，
50 Hz 基频 + 二三次谐波 + 380 Hz 共振 + 噪声），用来演示找峰和窗函数对幅值读数的影响。
`examples/README.md` 有窗函数选择的实测对比。换成自己的数据只要一列 CSV：

```bash
python -m ett fft --file your_data.csv --fs 2000 --peaks 5
```

## 跑测试

```bash
python -m unittest discover -s tests -t . -v
```

110 个用例。CRC 部分对每种规格验 reveng catalogue 的 check 值，并拿查表实现和
逐位实现互相对照；FFT 部分把正弦频率放在 bin 上，所以幅值可以拿精确值比；
`tests/test_cli.py` 起子进程跑命令行，其中几个用例故意把输出编码设成 cp1252，
模拟英文 Windows 控制台。

CI 在 Python 3.10–3.14 × Ubuntu/Windows 上跑这套测试，另外验证 `pip install -e .`
之后的 `ett` 命令能正常启动，并跑一遍命令行冒烟测试和 `examples/demo.py`。

## 已知限制

- **没上 numpy**。FFT 是纯 Python，几万点以内还行，长录音会明显变慢。
- CRC 只覆盖 8/16/32 位，`width < 8` 的情况（比如 CRC-5/USB）没做。
- 帧格式是「SOF + 长度 + 载荷 + CRC」这一种结构，带转义（如 HDLC 的 `0x7D` 转义）的协议不支持。
- 过零估频只对接近纯正弦的信号靠谱，是给快速核对用的，不能当测频仪。
- **Windows 控制台看中文**：英文版 Windows 的默认控制台编码是 cp1252，中文会显示成问号。
  程序不会崩（已经做了兜底），但要正常显示得先 `chcp 65001`，或者设 `PYTHONUTF8=1`。
- Python 3.9 及更早不支持，那几个版本已 EOL。

## License

MIT
