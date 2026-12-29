"""
The radio, the GPS receiver and the SDR.

Normally these tests use simulated devices: Hamlib's own simulated
radio, a serial port that sends GPS sentences, and the real rtl_*
programs with a fake dongle. `tests/run.sh hardware` runs the same
tests on real devices. Those marked "simulated" are then left out.

Nothing here may transmit.
"""

import inspect
import os
import pty
import re
import shutil
import socket
import subprocess
import threading
import time

import numpy as np
import pytest

from conftest import ROOT, TESTS, wait_until
from devices.gps import GPSDDevice, UARTGPSDevice
from devices.radio import HamlibRadio
from devices.sdr import RTLSDRDevice
from devices.grid_square import latlon_to_grid

REAL = os.environ.get('REAL_DEVICES', '').split()
simulated = pytest.mark.simulated


def setting(name, default):
    return os.environ.get(name) or default


# Radio ------------------------------------------------------------

@pytest.fixture(scope='module')
def _simulated_radio():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        ['rigctld', '-m', '1', '-T', '127.0.0.1', '-t', str(port)])

    def ready():
        with socket.socket() as s:
            return s.connect_ex(('127.0.0.1', port)) == 0

    assert wait_until(ready)
    yield f'127.0.0.1:{port}'
    server.terminate()
    server.wait()


@pytest.fixture
def radio(request):
    if 'radio' in REAL:
        radio = HamlibRadio(
            setting('RADIO_MODEL', '1036'),
            setting('RADIO_PORT', '/dev/ttyUSB1'),
            setting('RADIO_BAUD_RATE', '38400'))
    else:
        # Hamlib model 2 is a radio on another rigctld
        radio = HamlibRadio(
            2, request.getfixturevalue('_simulated_radio'))
    assert radio.connect(), 'the radio does not answer'
    assert not radio.use_mock
    return radio


def test_radio_reports_its_settings(radio):
    info = radio.get_info()
    assert 0.03 <= info['frequency'] <= 1300
    assert info['mode'].isupper()
    assert 0 <= info['power'] <= 1


def test_radio_tunes(radio):
    """Moves 1 kHz up and back."""
    before = radio.get_frequency()
    try:
        assert radio.set_frequency(before + 0.001)
        assert radio.get_frequency() == pytest.approx(
            before + 0.001, abs=0.0001)
    finally:
        radio.set_frequency(before)
    assert radio.get_frequency() == pytest.approx(before, abs=1e-5)


@simulated
@pytest.mark.parametrize('mhz', [1.8375, 7.0386, 14.074, 145.5])
def test_radio_frequency_is_exact(radio, mhz):
    assert radio.set_frequency(mhz)
    assert radio.get_frequency() == mhz


@simulated
def test_radio_mode_and_power(radio):
    for mode in ('CW', 'USB'):
        assert radio.set_mode(mode)
        assert radio.get_mode() == mode
    assert radio.set_power(0.25)
    assert radio.get_power() == pytest.approx(0.25, abs=0.01)


@simulated
def test_radio_default_is_the_ft891():
    model = inspect.signature(HamlibRadio).parameters['model'].default
    capabilities = subprocess.run(
        ['rigctl', '-m', str(model), '--dump-caps'],
        capture_output=True, text=True).stdout
    assert re.search(r'^Model name:\s+FT-891$', capabilities, re.M)

    settings = [
        ('config.py', r"'RADIO_MODEL', '(\d+)'"),
        ('.env.example', r'^RADIO_MODEL=(\d+)'),
        ('docker-compose.yaml', r'RADIO_MODEL:-(\d+)'),
        ('docker-compose.yaml', r'RIGCTLD_MODEL=(\d+)')]
    for name, pattern in settings:
        found = re.search(pattern, (ROOT / name).read_text(), re.M)
        assert found and found[1] == str(model), name


@simulated
def test_radio_not_connected():
    radio = HamlibRadio(1036, '/dev/nosuchport')
    assert not radio.connect()
    assert not radio.set_frequency(7.03)
    assert radio.get_frequency() is None


def test_radio_on_the_dashboard(client, radio, monkeypatch):
    monkeypatch.setitem(
        client.application.extensions, 'radio_device', radio)
    status = client.get('/dashboard/api/devices').get_json()['radio']
    assert status['connected']
    assert status['info']['frequency'] == \
        f'{radio.get_frequency():.3f} MHz'


# GPS --------------------------------------------------------------

def sentence(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return f'${body}*{checksum:02X}\r\n'.encode()


FIX = [
    'GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,',
    'GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230326,,,A',
    'GPGSA,A,3,04,05,,09,12,,,24,,,,,2.5,1.3,2.1']
NO_FIX = [
    'GPGGA,123519,,,,,0,00,99.99,,,,,,',
    'GPRMC,123519,V,,,,,,,230326,,,N',
    'GPGSA,A,1,,,,,,,,,,,,,99.99,99.99,99.99']


@pytest.fixture
def gps_port():
    """Create serial ports with a simulated GPS receiver."""
    stop = threading.Event()
    threads, handles = [], []

    def make(sentences):
        ours, theirs = pty.openpty()
        handles.extend([ours, theirs])
        os.set_blocking(ours, False)

        def send():
            while not stop.wait(0.05):
                for body in sentences:
                    try:
                        os.write(ours, sentence(body))
                    except BlockingIOError:
                        pass

        threads.append(threading.Thread(target=send))
        threads[-1].start()
        return os.ttyname(theirs)

    yield make
    stop.set()
    for thread in threads:
        thread.join()
    for handle in handles:
        os.close(handle)


@pytest.fixture
def connect_gps():
    devices = []

    def connect(port, baud=9600):
        devices.append(UARTGPSDevice(port, baud))
        assert devices[-1].connect(), f'cannot open {port}'
        return devices[-1]

    yield connect
    for device in devices:
        device.disconnect()


@pytest.fixture
def gps(request, connect_gps):
    if 'gps' in REAL:
        return connect_gps(
            setting('GPS_SERIAL_PORT', '/dev/ttyAMA0'),
            int(setting('GPS_BAUD_RATE', '9600')))
    return connect_gps(request.getfixturevalue('gps_port')(FIX))


def test_gps_sends_sentences(gps):
    received = wait_until(
        lambda: gps.get_stats()['sentences_received'] >= 20, 30)
    stats = gps.get_stats()
    assert received, f'too little from the GPS: {stats}'
    # A wrong baud rate gives garbage
    assert stats['sentences_parsed'] >= 5
    assert stats['parse_errors'] <= \
        0.1 * stats['sentences_received'], 'is the baud rate right?'


def test_gps_position(gps):
    def fix():
        position = gps.get_position()
        return position if position and position['has_fix'] else None

    position = wait_until(fix, 60 if 'gps' in REAL else 10)
    if not position and 'gps' in REAL:
        pytest.skip('the GPS works but has no position yet. '
                    'Its antenna needs a view of the sky')
    assert -90 <= position['latitude'] <= 90
    assert -180 <= position['longitude'] <= 180
    assert (position['latitude'], position['longitude']) != (0, 0)
    assert position['grid'].lower() == latlon_to_grid(
        position['latitude'], position['longitude']).lower()


def test_gps_on_the_dashboard(client, gps, monkeypatch):
    monkeypatch.setitem(
        client.application.extensions, 'gps_device', gps)
    assert wait_until(gps.get_position, 30)
    status = client.get('/dashboard/api/devices').get_json()['gps']
    assert status['connected']
    for page in ('/dashboard/', '/dashboard/api/gps_detail',
                 '/dashboard/api/gps_raw'):
        assert client.get(page).status_code == 200, page


@simulated
def test_gps_values(gps):
    assert wait_until(
        lambda: (gps.get_position() or {}).get('has_fix'))
    position = gps.get_position()
    assert position['latitude'] == pytest.approx(48.1173, abs=1e-4)
    assert position['longitude'] == pytest.approx(11.5167, abs=1e-4)


@simulated
def test_gps_without_a_position(
        client, gps_port, connect_gps, monkeypatch):
    """As after switching it on, or indoors."""
    gps = connect_gps(gps_port(NO_FIX))
    monkeypatch.setitem(
        client.application.extensions, 'gps_device', gps)
    assert wait_until(gps.get_position)
    assert not gps.get_position()['has_fix']
    for page in ('/dashboard/', '/dashboard/api/location',
                 '/dashboard/api/devices',
                 '/dashboard/api/gps_detail'):
        reply = client.get(page)
        assert reply.status_code == 200, page
        assert 'error' not in (reply.get_json(silent=True) or {})


@simulated
def test_gps_through_gpsd(gps_port, tmp_path):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    daemon = subprocess.Popen(
        ['/usr/sbin/gpsd', '-N', '-n', '-S', str(port),
         gps_port(FIX)])
    gps = GPSDDevice(port=port)
    try:
        assert wait_until(gps.connect)
        position = wait_until(gps.get_position)
        assert position and position['has_fix']
        assert position['latitude'] == pytest.approx(48.1173, abs=1e-4)
        assert position['grid'].lower() == 'jn58sc'
    finally:
        gps.disconnect()
        daemon.terminate()
        daemon.wait()


@simulated
def test_gps_not_connected():
    assert not UARTGPSDevice('/dev/nosuchport', 9600).connect()


# SDR --------------------------------------------------------------

@pytest.fixture(scope='session')
def _fake_library(tmp_path_factory):
    folder = tmp_path_factory.mktemp('librtlsdr')
    subprocess.run(
        ['gcc', '-shared', '-fPIC', '-O2', '-o',
         folder / 'librtlsdr.so.0',
         TESTS / 'fakes' / 'librtlsdr.c', '-lm'], check=True)
    return folder


@pytest.fixture
def dongle(request, tmp_path, monkeypatch):
    """The dongle that the rtl_* programs will find."""
    if 'sdr' in REAL:
        return None
    if not shutil.which('gcc') or not shutil.which('rtl_sdr'):
        pytest.skip('needs gcc and rtl_sdr')
    monkeypatch.setenv('LD_LIBRARY_PATH', str(
        request.getfixturevalue('_fake_library')))
    monkeypatch.setenv('FAKE_SDR_DIR', str(tmp_path))
    return tmp_path


@pytest.fixture
def receiver(dongle):
    receiver = RTLSDRDevice(
        int(setting('SDR_DEVICE_INDEX', '0')),
        int(setting('SDR_SAMPLE_RATE', '2048000')))
    assert receiver.connect(), (
        'cannot open the SDR. Another program, or the '
        'dvb_usb_rtl28xxu driver, may be using it')
    assert not receiver.use_mock
    return receiver


def test_sdr_receives(receiver):
    assert receiver.set_frequency(100.0)
    samples = receiver.read_samples(262144)
    assert samples is not None and len(samples) == 262144
    assert np.abs(samples).max() <= 1.5
    assert np.std(samples) > 0.001, 'nothing but zeros'


def test_sdr_spectrum(receiver):
    receiver.set_frequency(100.0)
    spectrum = receiver.get_spectrum(65536)
    frequencies = spectrum['frequencies']
    assert len(frequencies) == len(spectrum['power']) == 65536
    assert frequencies[0] == pytest.approx(
        100.0 - receiver.sample_rate / 2e6)


@simulated
def test_sdr_spectrum_shows_the_right_frequency(receiver):
    receiver.set_frequency(99.8)
    spectrum = receiver.get_spectrum(65536)
    peak = spectrum['frequencies'][int(np.argmax(spectrum['power']))]
    assert peak == pytest.approx(100.1, abs=0.001)


@simulated
def test_sdr_not_connected(dongle):
    (dongle / 'unplugged').touch()
    assert not RTLSDRDevice().connect()


@simulated
def test_sdr_number_is_used(dongle):
    assert not RTLSDRDevice(device_index=1).connect()


def running_for(seconds, status):
    """Check that a receiver keeps running."""
    time.sleep(seconds)
    return status()


def test_sdr_with_dmr(dongle):
    from plugins.implementations.dmr.dmr_engine import DMREngine
    engine = DMREngine({'center_frequency_mhz': 446.0})
    try:
        started, message = engine.start_receive()
        assert started, message
        assert running_for(3, lambda: engine.get_status()['running'])
        assert engine._rtlsdr_process.poll() is None, 'rtl_fm stopped'
    finally:
        engine.stop_receive()


def test_sdr_with_p25_survey(dongle):
    from plugins.implementations.p25survey.p25_engine import (
        P25SurveyEngine)
    tuned = []
    engine = P25SurveyEngine({
        'center_frequency_mhz': 851.0, 'scan_mode': 'survey',
        'survey_frequencies': [851.0, 852.0], 'dwell_time_ms': 1000})
    try:
        started, message = engine.start_receive()
        assert started, message

        def both():
            tuned.append(engine.get_status()['frequency'])
            return {851.0, 852.0} <= set(tuned)

        assert wait_until(both, 20), 'did not change frequency'
        assert engine.get_status()['running']
    finally:
        engine.stop_receive()


@pytest.mark.skipif(
    'sdr' not in REAL, reason='test_morse.py tests this without an SDR')
def test_sdr_with_morse():
    from plugins.implementations.morse.morse_engine import MorseEngine
    from plugins.implementations.morse.sdr_receiver import (
        SDRMorseReceiver)
    receiver = SDRMorseReceiver(MorseEngine(wpm=20), {
        'source': 'sdr', 'center_frequency_mhz': 145.0})
    try:
        started, message = receiver.start()
        assert started, message
        assert wait_until(lambda: receiver._sdr_device), \
            receiver.get_status()['error']
        for mhz in (433.0, 145.0):
            done, message = receiver.set_frequency(mhz)
            assert done, message
        if receiver._supports_direct_sampling(receiver._sdr_device, 0):
            done, message = receiver.set_frequency(7.03)
            assert done, message
        status = running_for(3, receiver.get_status)
        assert status['running'] and not status['error']
    finally:
        receiver.stop()
