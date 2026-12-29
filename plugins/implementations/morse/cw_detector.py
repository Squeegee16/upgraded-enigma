"""
CW Detector
===========
Finds a Morse signal in SDR samples or radio audio and reports
when its carrier is switched on and off.

Steps:
    1. Shift the wanted frequency to 0 Hz and reduce the sample
       rate to about 5 kHz
    2. Measure the power around it with short overlapping FFTs
    3. Follow the strongest carrier within SEARCH_HZ
    4. Compare it with the noise and with its own recent level

Decisions are made LOOKAHEAD_S late, so that the level and the
frequency are known before the first element is judged. All times
come from the number of samples, not from the clock.
"""

import numpy as np

# How far a signal may be from the wanted frequency
SEARCH_HZ = 500

# Seconds of signal after and before the moment being judged
LOOKAHEAD_S = 1.0
HISTORY_S = 1.5

# The level is taken from this long before and after, if possible
FADING_S = 0.4

# Time between measurements
STEP_S = 0.004


class CWDetector:
    """Turns samples into key down and key up events."""

    def __init__(self, sample_rate, shift_hz, wpm=20,
                 threshold=0.01):
        """
        Initialise the detector.

        Args:
            sample_rate: Input samples per second
            shift_hz: Where the signal is expected in the input
            wpm: Expected speed, which sets the filter width
            threshold: Sensitivity setting, lower is more
                sensitive. 0.01 needs a signal 12 dB over the noise
        """
        self._decimate = max(1, round(sample_rate / 5000))
        self._rate = sample_rate / self._decimate
        self._phase_step = -2j * np.pi * shift_hz / sample_rate
        self._position = 0

        # Low pass filter for the reduced rate
        length = self._decimate * 8 + 1
        n = np.arange(length) - length // 2
        taps = np.sinc(n / self._decimate * 0.6)
        taps *= np.blackman(length)
        self._taps = taps / taps.sum()
        self._raw = np.zeros(length - 1, dtype=np.complex128)

        # Half a dot long, so that dots and gaps stay separate
        window_s = min(0.050, max(0.016, 0.6 / wpm))
        size = round(self._rate * window_s)
        self._window = np.hanning(size + 2)[1:-1]
        self._step = max(1, round(self._rate * STEP_S))
        self._step_ms = 1000 * self._step / self._rate
        self._fft_size = 256
        freqs = np.fft.fftfreq(self._fft_size, 1 / self._rate)
        self._bins = np.flatnonzero(np.abs(freqs) <= SEARCH_HZ)
        self._base = np.zeros(0, dtype=np.complex128)

        self._ahead = round(LOOKAHEAD_S * 1000 / self._step_ms)
        self._history = round(HISTORY_S * 1000 / self._step_ms)
        self._power = np.zeros((0, len(self._bins)))
        self._judged = 0        # rows of _power already judged
        self._time_ms = 0.0     # time of the next row to judge

        self._min_ratio = 16 * (threshold / 0.01) ** 0.5
        self._bin = None

        # Key state. A change counts once it has lasted a while.
        self.key_down = False
        self._changed_at = None
        self.snr_db = 0.0

    def process(self, samples, min_ms):
        """
        Process a block of samples.

        Args:
            samples: Complex SDR samples or real audio
            min_ms: Shortest key down or key up to accept

        Returns:
            tuple: (events, time_ms), where events is a list of
                (key_down, time_ms) and time_ms is how far the
                signal has been judged
        """
        self._add_samples(np.asarray(samples))

        events = []
        # A few steps at a time, so the level can change
        chunk = 25
        while len(self._power) - self._judged - self._ahead >= chunk:
            self._judge(chunk, min_ms, events)

        excess = self._judged - self._history
        if excess > 0:
            self._power = self._power[excess:]
            self._judged -= excess

        return events, self._time_ms

    def _add_samples(self, samples):
        """Filter samples and add their power to the history."""
        n = np.arange(self._position, self._position + len(samples))
        self._position += len(samples)
        raw = np.concatenate((
            self._raw, samples * np.exp(self._phase_step * n)
        ))
        length = len(self._taps)
        count = (len(raw) - length) // self._decimate + 1
        if count > 0:
            blocks = np.lib.stride_tricks.sliding_window_view(
                raw, length
            )[::self._decimate]
            self._base = np.concatenate((
                self._base, blocks @ self._taps
            ))
            raw = raw[len(blocks) * self._decimate:]
        self._raw = raw

        size = len(self._window)
        if len(self._base) < size:
            return
        blocks = np.lib.stride_tricks.sliding_window_view(
            self._base, size
        )[::self._step]
        spectrum = np.fft.fft(
            blocks * self._window, self._fft_size, axis=1
        )[:, self._bins]
        self._power = np.concatenate((
            self._power, np.abs(spectrum) ** 2
        ))
        self._base = self._base[len(blocks) * self._step:]

    def _judge(self, count, min_ms, events):
        """Decide the key state for the next few measurements."""
        start = self._judged
        power = self._power[
            max(0, start - self._history):
            start + count + self._ahead
        ]

        # The median ignores the signal, which is only in a few
        # bins. Noise power has a mean of median / ln 2.
        noise = np.median(power) / np.log(2) + 1e-30
        strength = power.mean(axis=0)
        best = int(np.argmax(strength))
        if self._bin is None or \
                strength[best] > 2 * strength[self._bin]:
            self._bin = best

        needed = noise * self._min_ratio
        track = power[:, self._bin]
        loud = track[track > needed]

        # Fading changes the level quickly, so use the nearest
        # part of the signal if there is enough of it
        first = start - max(0, start - self._history)
        reach = round(self._ahead * FADING_S / LOOKAHEAD_S)
        near = track[max(0, first - reach):first + count + reach]
        near = near[near > needed]
        if len(near) >= reach / 5:
            loud = near

        now = np.sqrt(self._power[start:start + count, self._bin])

        if len(loud):
            level = np.sqrt(np.percentile(loud, 75))
            self.snr_db = float(20 * np.log10(
                level / np.sqrt(noise)
            ))
        else:
            level = 0.0
            self.snr_db = 0.0

        for amplitude in now:
            # Half the level marks the true edges of an element
            limit = level * (0.45 if self.key_down else 0.55)
            down = bool(
                len(loud)
                and amplitude > max(limit, np.sqrt(needed) * (
                    0.7 if self.key_down else 1.0
                ))
            )
            if down == self.key_down:
                self._changed_at = None
            else:
                if self._changed_at is None:
                    self._changed_at = self._time_ms
                if self._time_ms - self._changed_at >= min_ms:
                    self.key_down = down
                    events.append((down, self._changed_at))
                    self._changed_at = None
            self._time_ms += self._step_ms

        self._judged += count
