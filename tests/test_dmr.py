"""DMR reception."""

import shutil

import pytest

import signals
from conftest import wait_until
from plugins.implementations.dmr.dmr_engine import DMREngine

needs_dsd = pytest.mark.skipif(
    not shutil.which('dsd'), reason='dsd is not installed')


@pytest.fixture
def engine():
    engine = DMREngine({'center_frequency_mhz': 446.0})
    yield engine
    engine.stop_receive()


def test_decoder_options(engine):
    engine._decoder_path = 'dsd'
    command = engine._build_decoder_command()
    assert '-fr' in command
    assert '-q' not in command, '-q hides the frame details'


@needs_dsd
def test_decodes_a_call(engine, sdr):
    sdr.send(446.0, signals.dmr())
    calls = []
    engine.register_call_callback(
        lambda kind, frame: calls.append((kind, frame['timeslot'])))

    assert engine.start_receive()[0]
    wait_until(lambda: len(calls) >= 2)

    assert '-s 48000' in sdr.log[0]
    assert engine._stats['voice_frames'] >= 10
    assert engine._stats['calls_received'] == 1
    assert len(calls) == 2, 'expected one start and one end'
    assert {slot for _, slot in calls} == {1}
    assert engine.get_active_call() is None


@needs_dsd
def test_noise_is_not_a_call(engine, sdr):
    sdr.send(446.0, signals.noise())
    engine.start_receive()
    wait_until(lambda: engine._stats['voice_frames'], 3)
    assert engine._stats['calls_received'] == 0


def test_stop_frees_the_radio(engine, sdr, free_radio):
    engine.start_receive()
    assert free_radio.get_owner('sdr') == 'DMR'
    engine.stop_receive()
    assert free_radio.get_owner('sdr') is None
    assert engine._decoder_process is None
