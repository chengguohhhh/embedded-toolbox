"""FFT / 幅值谱 / 找峰测试。

测试信号都取整数个周期（频率正好落在 bin 上），这样幅值可以拿精确值去比，
否则光是 scalloping loss 就得留很宽的容差，测不出实现错误。
"""

import math
import unittest

from ett.fft import (
    WINDOWS,
    amplitude_spectrum,
    dominant_frequency,
    fft,
    find_peaks,
    next_pow2,
    window_values,
    zero_crossing_frequency,
)


def sine(n, freq, fs, amp=1.0, phase=0.0):
    return [amp * math.sin(2 * math.pi * freq * i / fs + phase) for i in range(n)]


class NextPow2Test(unittest.TestCase):
    def test_values(self):
        cases = {0: 1, 1: 1, 2: 2, 3: 4, 4: 4, 5: 8, 1023: 1024, 1024: 1024, 1025: 2048}
        for n, expected in cases.items():
            with self.subTest(n=n):
                self.assertEqual(next_pow2(n), expected)


class FftTest(unittest.TestCase):
    def test_impulse_gives_flat_spectrum(self):
        spec = fft([1.0] + [0.0] * 7)
        for value in spec:
            self.assertAlmostEqual(abs(value), 1.0, places=12)

    def test_dc_input_peaks_at_bin_zero(self):
        spec = fft([1.0] * 8)
        self.assertAlmostEqual(abs(spec[0]), 8.0, places=12)
        for k in range(1, 8):
            self.assertAlmostEqual(abs(spec[k]), 0.0, places=12)

    def test_single_sine_lands_on_expected_bin(self):
        n = 64
        spec = fft(sine(n, 8, n))
        # 8 Hz / 64 点 / fs=64 -> bin 8
        self.assertAlmostEqual(abs(spec[8]) / (n / 2), 1.0, places=9)

    def test_parseval(self):
        n = 64
        x = sine(n, 8, n, amp=0.7)
        spec = fft(x)
        time_energy = sum(v * v for v in x)
        freq_energy = sum(abs(c) ** 2 for c in spec) / n
        self.assertAlmostEqual(time_energy, freq_energy, places=9)

    def test_non_pow2_rejected(self):
        with self.assertRaises(ValueError):
            fft([0.0] * 6)

    def test_empty(self):
        self.assertEqual(fft([]), [])


class WindowTest(unittest.TestCase):
    def test_lengths(self):
        for name in WINDOWS:
            with self.subTest(window=name):
                self.assertEqual(len(window_values(name, 17)), 17)

    def test_rect_is_all_ones(self):
        self.assertEqual(window_values("rect", 5), [1.0] * 5)

    def test_hann_endpoints_are_zero(self):
        # 用奇数长度，中心点正好落在采样点上，峰值才是 1.0
        w = window_values("hann", 17)
        self.assertAlmostEqual(w[0], 0.0, places=12)
        self.assertAlmostEqual(w[-1], 0.0, places=12)
        self.assertAlmostEqual(w[8], 1.0, places=12)

    def test_hamming_endpoints(self):
        w = window_values("hamming", 16)
        self.assertAlmostEqual(w[0], 0.08, places=12)

    def test_symmetric(self):
        for name in ("hann", "hamming", "blackman"):
            w = window_values(name, 21)
            with self.subTest(window=name):
                for i in range(len(w)):
                    self.assertAlmostEqual(w[i], w[-1 - i], places=12)

    def test_unknown_window(self):
        with self.assertRaises(KeyError):
            window_values("triangle", 8)


class AmplitudeSpectrumTest(unittest.TestCase):
    def test_amplitude_recovered_exactly_on_bin(self):
        n, fs, freq = 1024, 1024, 64
        for window in WINDOWS:
            freqs, amps = amplitude_spectrum(sine(n, freq, fs, amp=1.0), fs, window=window)
            peak = max(range(len(amps)), key=lambda i: amps[i])
            with self.subTest(window=window):
                self.assertAlmostEqual(freqs[peak], freq, places=6)
                self.assertAlmostEqual(amps[peak], 1.0, places=6)

    def test_length_matches_half_spectrum(self):
        freqs, amps = amplitude_spectrum(sine(256, 16, 256), 256)
        self.assertEqual(len(freqs), len(amps))
        self.assertEqual(len(freqs), 129)
        self.assertAlmostEqual(freqs[-1], 128.0, places=9)

    def test_detrend_removes_dc(self):
        signal = [1.0 + v for v in sine(256, 16, 256)]
        _, amps_no_detrend = amplitude_spectrum(signal, 256, detrend=False)
        _, amps_detrend = amplitude_spectrum(signal, 256, detrend=True)
        self.assertGreater(amps_no_detrend[0], 0.9)
        self.assertLess(amps_detrend[0], 0.01)

    def test_padding_gives_finer_frequency_grid(self):
        n, fs, freq = 300, 300, 30
        freqs, amps = amplitude_spectrum(sine(n, freq, fs), fs, window="hann")
        # 300 点补零到 512，频点数是 257 而不是 151
        self.assertEqual(len(freqs), 257)
        peak = max(range(len(amps)), key=lambda i: amps[i])
        self.assertAlmostEqual(freqs[peak], freq, delta=fs / 512)
        self.assertGreater(amps[peak], 0.9)

    def test_too_few_samples(self):
        with self.assertRaises(ValueError):
            amplitude_spectrum([1.0], 100.0)


class PeakTest(unittest.TestCase):
    def test_two_tones(self):
        n, fs = 2048, 2048
        signal = [a + b for a, b in zip(sine(n, 100, fs, 1.0), sine(n, 300, fs, 0.5))]
        freqs, amps = amplitude_spectrum(signal, fs)
        peaks = find_peaks(freqs, amps, n=2)
        self.assertEqual(len(peaks), 2)
        self.assertAlmostEqual(peaks[0][0], 100.0, places=6)
        self.assertAlmostEqual(peaks[0][1], 1.0, places=6)
        self.assertAlmostEqual(peaks[1][0], 300.0, places=6)
        self.assertAlmostEqual(peaks[1][1], 0.5, places=6)

    def test_min_rel_filters_small_peaks(self):
        n, fs = 2048, 2048
        signal = [a + b for a, b in zip(sine(n, 100, fs, 1.0), sine(n, 300, fs, 0.01))]
        freqs, amps = amplitude_spectrum(signal, fs)
        self.assertEqual(len(find_peaks(freqs, amps, n=5, min_rel=0.05)), 1)

    def test_dominant_frequency(self):
        freq, amp = dominant_frequency(sine(1024, 128, 1024, amp=2.0), 1024)
        self.assertAlmostEqual(freq, 128.0, places=6)
        self.assertAlmostEqual(amp, 2.0, places=6)

    def test_empty_spectrum(self):
        self.assertEqual(find_peaks([], []), [])


class ZeroCrossingTest(unittest.TestCase):
    def test_pure_sine(self):
        fs, freq, n = 1000, 50, 1000
        # 加个相位，避免第一个采样点正好落在过零点上少算一次
        got = zero_crossing_frequency(sine(n, freq, fs, phase=0.3), fs)
        self.assertAlmostEqual(got, freq, delta=0.5)

    def test_dc_has_no_crossing(self):
        self.assertEqual(zero_crossing_frequency([1.0] * 100, 1000), 0.0)

    def test_short_input(self):
        self.assertEqual(zero_crossing_frequency([1.0], 1000), 0.0)


if __name__ == "__main__":
    unittest.main()
