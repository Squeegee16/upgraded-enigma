"""Morse decoding and the SDR receiver."""

import ctypes
import queue
import time
import types

import numpy as np
import pytest

import plugins.implementations.morse.sdr_receiver as morse
import signals
from conftest import wait_until
from plugins.implementations.morse.morse_engine import MorseEngine

TEXT = 'CQ DE VE3ABC K 73'


class FakeRtlSdr:
    """Behaves like pyrtlsdr with an R820T dongle, such as a V3."""

    tuner = 5
    product = b'RTL2838UHIDIR'
    signal = None           # (frequency in MHz, bytes)
    last = None

    def __init__(self, device_index=0):
        self.direct = 0
        self.is_open = True
        self.position = 0
        self.gain = None
        self._freq = 80000000
        FakeRtlSdr.last = self

    @classmethod
    def module(cls):
        def strings(index, maker, product, serial):
            ctypes.memmove(product, cls.product, len(cls.product))
            return 0
        return types.SimpleNamespace(
            RtlSdr=cls, librtlsdr=types.SimpleNamespace(
                rtlsdr_get_device_usb_strings=strings))

    def get_tuner_type(self):
        return self.tuner

    @property
    def center_freq(self):
        return self._freq

    @center_freq.setter
    def center_freq(self, freq):
        in_range = 24e6 <= freq <= 1766e6 or self.tuner != 5
        if not self.direct and not in_range:
            self.close()    # As the real library does
            raise OSError(f'Could not set center_freq to {freq}')
        self._freq = freq
        self.position = 0

    def set_direct_sampling(self, mode):
        self.direct = {'i': 1, 'q': 2}.get(mode, mode)
        self.center_freq = self._freq

    def read_bytes(self, count):
        assert self.is_open, 'read from a closed device'
        # Three times as fast as a real one
        time.sleep(count / 2 / 250000 / 3)
        if self.signal and self._freq == \
                self.signal[0] * 1e6 + morse.SDR_OFFSET_HZ:
            data = self.signal[1][self.position:self.position + count]
            self.position += count
            if len(data) == count:
                return data.tobytes()
        return np.random.randint(
            120, 136, count, dtype=np.uint8).tobytes()

    def close(self):
        self.is_open = False


def decode(samples, rate, shift_hz, set_wpm=20, block=32768):
    """Run samples through the decoder and return the text."""
    engine = MorseEngine(wpm=set_wpm)
    receiver = morse.SDRMorseReceiver(engine, {})
    blocks = queue.Queue()
    for i in range(0, len(samples) - block + 1, block):
        blocks.put(samples[i:i + block])
    blocks.put(None)
    receiver._decode_loop(blocks, rate, lambda: shift_hz)
    assert receiver.get_status()['error'] is None
    return engine.get_decoded_text(1000).strip()


def decode_iq(samples, **options):
    return decode(samples, 250000, -morse.SDR_OFFSET_HZ, **options)


@pytest.mark.parametrize('wpm', [10, 13, 20, 28, 40])
def test_speeds(wpm):
    assert decode_iq(signals.morse_iq(TEXT, wpm=wpm)) == TEXT


@pytest.mark.parametrize('signal', [
    pytest.param(dict(snr_db=6), id='weak'),
    pytest.param(dict(offset_hz=450), id='450 Hz high'),
    pytest.param(dict(offset_hz=-450), id='450 Hz low'),
    pytest.param(dict(jitter=0.12), id='uneven sending'),
    pytest.param(dict(fade=0.8), id='fading'),
    pytest.param(dict(others=[('TEST TEST TEST', 25, 0.3, -300)]),
                 id='weaker station close by'),
    pytest.param(dict(others=[('TEST TEST TEST', 25, 2, 3000)]),
                 id='stronger station 3 kHz away'),
])
def test_difficult_signals(signal):
    assert decode_iq(signals.morse_iq(TEXT, **signal)) == TEXT


def test_noise_gives_no_text():
    noise = np.random.default_rng(2).normal(127.5, 20, 250000 * 2 * 20)
    assert decode_iq(np.clip(noise, 0, 255).astype(np.uint8)) == ''


def test_radio_audio():
    samples = signals.morse_audio(TEXT, tone_hz=730)
    assert decode(samples, 44100, 700, block=2205) == TEXT


def test_silence_adds_one_space():
    engine = MorseEngine(wpm=20)
    engine.process_tone_event(True, 0)
    engine.process_tone_event(False, 60)
    for silence in range(0, 5000, 50):
        engine.process_silence(silence)
    assert engine.get_decoded_text() == 'E '


def test_text_to_morse():
    assert MorseEngine().text_to_morse('SOS k') == '... --- ...  -.-'


@pytest.fixture
def make(monkeypatch):
    """Create receivers with a fake dongle and stop them after."""
    monkeypatch.setattr(morse, 'RTLSDR_AVAILABLE', True)
    monkeypatch.setattr(morse, '_rtlsdr_module', FakeRtlSdr.module())
    receivers = []

    def make(**config):
        receivers.append(morse.SDRMorseReceiver(
            MorseEngine(wpm=20), {'source': 'sdr', **config}))
        return receivers[-1]

    yield make
    for receiver in receivers:
        receiver.stop()


def start(receiver):
    assert receiver.start()[0]
    assert wait_until(lambda: receiver._sdr_device)
    return FakeRtlSdr.last


def test_receives_and_decodes(make, monkeypatch):
    text = 'CQ DE W1AW'
    monkeypatch.setattr(FakeRtlSdr, 'signal', (
        7.03, signals.morse_iq(text, wpm=25)))
    receiver = make(center_frequency_mhz=7.03)
    start(receiver)
    wait_until(lambda: receiver.engine.get_decoded_text()
               .strip() == text)
    assert receiver.engine.get_decoded_text().strip() == text
    assert receiver.get_status()['error'] is None


def test_direct_sampling_follows_the_frequency(make):
    receiver = make(center_frequency_mhz=7.03)
    sdr = start(receiver)
    assert sdr.direct == 2
    for mhz, direct in (
            (14.03, 2), (28.03, 0), (145.0, 0), (3.53, 2),
            (23.9999, 2), (24.0, 0)):
        done, message = receiver.set_frequency(mhz)
        assert done, message
        assert sdr.direct == direct, mhz
        assert sdr.center_freq == round(mhz * 1e6) \
            + morse.SDR_OFFSET_HZ
        assert receiver.get_status()['frequency'] == mhz


@pytest.mark.parametrize('tuner, product', [
    (6, b'Blog V4'), (1, b'E4000')])
def test_no_direct_sampling_on_other_dongles(
        make, monkeypatch, tuner, product):
    monkeypatch.setattr(FakeRtlSdr, 'tuner', tuner)
    monkeypatch.setattr(FakeRtlSdr, 'product', product)
    assert start(make(center_frequency_mhz=7.03)).direct == 0


def test_v4l_is_recognised_by_name(make, monkeypatch):
    monkeypatch.setattr(FakeRtlSdr, 'product', b'Blog V4L')
    assert not make()._supports_direct_sampling(FakeRtlSdr(), 0)


def test_failed_tuning_stops_and_frees_the_radio(make, free_radio):
    receiver = make(center_frequency_mhz=145.0)
    start(receiver)
    done, message = receiver.set_frequency(1900)
    assert not done and 'could not tune' in message
    assert wait_until(lambda: free_radio.get_owner('sdr') is None)
    assert not receiver.get_status()['running']


def test_page_sets_the_frequency_in_mhz(client):
    plugin = client.application.extensions['plugin_loader'] \
        .get_plugin('Morse')
    reply = client.post('/plugin/morse/api/receiver/frequency',
                        json={'frequency_mhz': 14.03}).get_json()
    assert reply['success'] and reply['frequency_hz'] == 14030000
    assert plugin.receiver._center_freq == 14030000
    page = client.get('/plugin/morse/settings').get_data(as_text=True)
    assert '14.030 MHz' in page
