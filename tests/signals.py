"""Makes the radio signals that the tests decode."""

from pathlib import Path

import numpy as np

DATA = Path(__file__).parent / 'data'

MORSE = {
    'A': '.-', 'B': '-...', 'C': '-.-.', 'D': '-..', 'E': '.',
    'F': '..-.', 'G': '--.', 'H': '....', 'I': '..', 'J': '.---',
    'K': '-.-', 'L': '.-..', 'M': '--', 'N': '-.', 'O': '---',
    'P': '.--.', 'Q': '--.-', 'R': '.-.', 'S': '...', 'T': '-',
    'U': '..-', 'V': '...-', 'W': '.--', 'X': '-..-', 'Y': '-.--',
    'Z': '--..', '0': '-----', '1': '.----', '2': '..---',
    '3': '...--', '4': '....-', '5': '.....', '6': '-....',
    '7': '--...', '8': '---..', '9': '----.',
}


def morse_key(text, wpm, rate, rng, jitter=0.0):
    """
    Key a text by hand: 1 while the key is down, 0 while it is up.

    jitter is how much the length of each element varies.
    """
    dot = 1.2 / wpm

    def part(level, dots):
        dots = max(0.3, dots * (1 + jitter * rng.normal()))
        return np.full(int(dots * dot * rate), float(level))

    parts = [np.zeros(rate)]
    for word in text.split():
        for char in word:
            for element in MORSE[char]:
                parts += [part(1, 1 if element == '.' else 3),
                          part(0, 1)]
            parts.append(np.zeros(int(2 * dot * rate)))
        parts.append(np.zeros(int(4 * dot * rate)))
    parts.append(np.zeros(int(2.5 * rate)))

    # Transmitters switch in about 5 ms, not at once
    edge = np.hanning(int(0.005 * rate))
    return np.convolve(np.concatenate(parts), edge / edge.sum(), 'same')


def morse_iq(text, wpm=20, snr_db=20, offset_hz=0, jitter=0.0,
             fade=0.0, others=(), rate=250000, centre_hz=50000,
             seed=5):
    """
    Morse as RTL-SDR bytes, with the SDR tuned centre_hz above it.

    snr_db is measured in 500 Hz. others are further stations as
    (text, wpm, strength, offset_hz).
    """
    rng = np.random.default_rng(seed)
    key = morse_key(text, wpm, rate, rng, jitter)
    t = np.arange(len(key)) / rate
    fading = 1 - fade * (0.5 + 0.5 * np.sin(2 * np.pi * 0.2 * t))
    x = 0.2 * key * fading * np.exp(
        2j * np.pi * (offset_hz - centre_hz) * t)
    for other, other_wpm, strength, other_hz in others:
        k = morse_key(other, other_wpm, rate, rng)[:len(x)]
        x[:len(k)] += 0.2 * strength * k * np.exp(
            2j * np.pi * (other_hz - centre_hz) * t[:len(k)])

    noise = 0.2 / np.sqrt(2 * 10 ** (snr_db / 10) * 500 / rate)
    x += noise * (rng.normal(size=len(x))
                  + 1j * rng.normal(size=len(x)))
    x += 0.05       # The SDR's own false carrier
    x *= min(1, 0.9 / np.percentile(np.abs(x), 99.9))

    data = np.empty(2 * len(x))
    data[0::2], data[1::2] = x.real, x.imag
    return np.clip(np.round(data * 127.5 + 127.5), 0, 255) \
        .astype(np.uint8)


def morse_audio(text, wpm=20, snr_db=20, tone_hz=700, rate=44100):
    """Morse as it sounds from a radio, as float samples."""
    rng = np.random.default_rng(2)
    key = morse_key(text, wpm, rate, rng)
    t = np.arange(len(key)) / rate
    noise = 0.2 / np.sqrt(2 * 10 ** (snr_db / 10) * 500 / (rate / 2))
    return (0.2 * key * np.sin(2 * np.pi * tone_hz * t)
            + noise * rng.normal(size=len(key))).astype(np.float32)


def fsk4(dibits, noise=300):
    """Turn dibits into 48 kHz audio at 4800 symbols a second."""
    levels = {1: 3, 0: 1, 2: -1, 3: -3}
    x = np.zeros(len(dibits) * 10)
    x[::10] = [levels[int(d)] for d in dibits]
    t = np.arange(-80, 81) / 10
    # Raised cosine. 0.2 is the roll-off.
    with np.errstate(all='ignore'):
        h = np.sinc(t) * np.cos(np.pi * 0.2 * t) / (1 - (0.4 * t) ** 2)
    h[~np.isfinite(h)] = np.pi / 4 * np.sinc(2.5)
    x = np.convolve(x, h, 'same') * 3500
    x += np.random.default_rng(0).normal(0, noise, len(x))
    return np.clip(x, -32767, 32767).astype('<i2').tobytes()


def p25(name):
    """
    A P25 call: three trunking blocks, 12 voice frames and an end.

    'clear' is NAC 293, talkgroup 1201, unit 1234567.
    'encrypted' is NAC 5A1, talkgroup 77, unit 7654321, AES-256.
    """
    return fsk4((DATA / f'p25_{name}.txt').read_text()
                .replace('\n', ''))


def dmr():
    """A DMR call of 12 voice superframes on timeslot 1."""
    voice = [int(d) for d in '131111333113313313113313']
    data = [int(d) for d in '313333111331131131331131']
    rng = np.random.default_rng(1)
    out = []

    def rnd(count):
        return list(rng.integers(0, 4, count))

    def burst(slot, middle, before=(), after=()):
        cach = [0] * 12
        if slot:
            cach[2] = 2
        out.extend(cach + rnd(54 - len(before)) + list(before)
                   + middle + list(after) + rnd(54 - len(after)))

    for _ in range(12):
        for part in range(6):
            burst(0, voice if part == 0 else rnd(24))
            burst(1, data, [0, 1, 2, 1, 0], rnd(5))
    for _ in range(4):
        burst(0, data, [0, 1, 0, 2, 0], rnd(5))
        burst(1, rnd(24))
    return fsk4(out + rnd(300), noise=0)


def noise(seconds=5):
    """48 kHz audio with nothing in it."""
    x = np.random.default_rng(1).normal(0, 6000, int(48000 * seconds))
    return np.clip(x, -32767, 32767).astype('<i2').tobytes()
