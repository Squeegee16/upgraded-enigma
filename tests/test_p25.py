"""P25 reception and survey mode."""

import shutil

import pytest

import plugins.implementations.p25survey.p25_engine as p25
import signals
from conftest import wait_until

needs_dsd = pytest.mark.skipif(
    not shutil.which('dsd'), reason='dsd is not installed')


@pytest.fixture
def make():
    """Create engines and stop them after the test."""
    engines = []

    def make(**config):
        config = {'center_frequency_mhz': 851.0, **config}
        engines.append(p25.P25SurveyEngine(config))
        return engines[-1]

    yield make
    for engine in engines:
        engine.stop_receive()


def ended(engine):
    return any(
        frame['duid_name'] == 'TDU' for frame in engine.get_frames())


def test_decoder_options(make):
    engine = make()
    engine._decoder_path = 'dsd'
    command = engine._build_dsd_command()
    assert '-f1' in command, 'P25 Phase 1. -fp would be ProVoice'
    assert '-q' not in command, '-q hides the frame details'


@pytest.mark.parametrize('line, name, nac, talkgroup, unit', [
    ('nac:  293 src:  1234567 tg:  1201  LDU1  e:==', 'LDU1',
     '0x293', 1201, 1234567),
    ('nac:  293 src:        0 tg:     0  TSDU', 'TSBK',
     '0x293', 0, 0),
    ('nac:  293 src:        0 tg:     0  TDULC', 'TDULC',
     '0x293', 0, 0),
    # The NAC of a guessed frame would create false systems
    ('nac:  293 src:        5 tg:     9  (LDU1) e:=', 'LDU1',
     '0x000', 9, 5),
    ('src:        5 tg:     9  LDU2  e:=', 'LDU2', '0x000', 9, 5),
])
def test_reads_dsd_output(make, line, name, nac, talkgroup, unit):
    engine = make()
    engine._parse_dsd_output(
        'Sync:  +P25p1     mod: C4FM inlvl: 77% ' + line)
    frame = engine.get_frames()[0]
    assert (frame['duid_name'], frame['nac'], frame['talkgroup'],
            frame['source_unit']) == (name, nac, talkgroup, unit)


def test_ignores_unknown_frames(make):
    engine = make()
    engine._parse_dsd_output(
        'Sync:  +P25p1     mod: C4FM inlvl: 77% nac:  FFF src:     '
        '   0 tg:     0  duid:EE *Unknown DUID*')
    assert not engine.get_frames() and not engine.get_systems()


@needs_dsd
@pytest.mark.parametrize('name, nac, talkgroup, unit, encrypted', [
    ('clear', '0x293', 1201, 1234567, False),
    ('encrypted', '0x5A1', 77, 7654321, True),
])
def test_decodes_a_call(
        make, sdr, name, nac, talkgroup, unit, encrypted):
    sdr.send(851.0, signals.p25(name))
    engine = make()
    assert engine.start_receive()[0]
    assert wait_until(lambda: ended(engine)), 'no end of call'

    assert '-s 48000' in sdr.log[0]
    assert engine._stats['voice_frames'] == 12
    assert engine._stats['units_heard'] == {unit}
    system, = engine.get_systems()
    assert system['nac'] == nac
    assert system['talkgroups'] == [talkgroup]
    assert system['is_encrypted'] == encrypted
    assert system['encryption_algos'] == (
        ['AES-256'] if encrypted else [])
    assert engine.get_active_call() is None


@needs_dsd
def test_noise_is_not_a_system(make, sdr):
    sdr.send(851.0, signals.noise())
    engine = make()
    engine.start_receive()
    wait_until(engine.get_systems, 3)
    assert not engine.get_systems()


@needs_dsd
def test_survey_retunes_the_radio(make, sdr, monkeypatch):
    monkeypatch.setattr(p25, 'SURVEY_VOICE_HOLD', 0.5)
    sdr.send(851.0, signals.p25('clear'))
    sdr.send(852.0, signals.p25('encrypted'))
    engine = make(
        center_frequency_mhz=860.0, scan_mode='survey',
        survey_frequencies=[851.0, 852.0, 853.0], dwell_time_ms=1500)
    engine.start_receive()
    assert wait_until(lambda: len(sdr.frequencies()) >= 4, 40)

    assert sdr.frequencies()[:4] == [851.0, 852.0, 853.0, 851.0]
    assert {s['nac']: s['control_channel']
            for s in engine.get_systems()} == {
        '0x293': 851.0, '0x5A1': 852.0}
    assert not [line for line in sdr.log if 'BUSY' in line]

    engine.stop_receive()
    assert engine.get_status()['frequency'] == 860.0


def test_survey_stops_without_a_radio(
        make, sdr, free_radio, monkeypatch):
    monkeypatch.setattr(p25, 'SURVEY_MAX_FAILURES', 2)
    sdr.unplug()
    engine = make(
        scan_mode='survey', survey_frequencies=[851.0, 852.0])
    engine._decoder_name = 'dsd'
    engine._decoder_path = shutil.which('cat')
    monkeypatch.setattr(
        engine, '_build_dsd_command', lambda: ['cat'])
    engine.start_receive()
    assert wait_until(lambda: not engine.get_status()['running'])
    assert any('No supported devices' in entry['message']
               for entry in engine.get_logs())
    assert wait_until(lambda: free_radio.get_owner('sdr') is None)


def test_unusable_survey_frequencies_are_dropped(make):
    engine = make(survey_frequencies=[
        851, '852.5', 'x', -3, float('nan'), None])
    assert engine._survey_freqs == [851.0, 852.5]
