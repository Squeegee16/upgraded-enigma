"""SatDump commands and running a pipeline."""

import pytest

from conftest import wait_until
from plugins.implementations.satdump.satdump_manager import (
    SatDumpManager)

APT = 'NOAA-19 APT'
LRPT = 'METEOR-M2 LRPT'


@pytest.fixture
def manager(tmp_path, sdr):
    manager = SatDumpManager(
        str(tmp_path / 'satdump'), str(sdr.folder / 'satdump'))
    yield manager
    manager.stop_all_pipelines()
    manager.stop_ui()


def option(command, name):
    return command[command.index(name) + 1]


def test_live_command(manager):
    command = manager.pipeline_manager.build_command(
        LRPT, '/out', config={'sdr_source': 'rtlsdr', 'sdr_gain': 30})
    assert command[1:4] == ['live', 'meteor_m2_lrpt', '/out']
    assert option(command, '--source') == 'rtlsdr'
    assert int(option(command, '--frequency')) > 137e6
    assert option(command, '--finish_processing') == 'true'


def test_apt_skips_the_step_that_crashes_satdump(manager):
    command = manager.pipeline_manager.build_command(
        APT, '/out', config={})
    assert '--finish_processing' not in command


def test_start_and_stop(manager, sdr, free_radio):
    started, message = manager.start_pipeline(APT)
    assert started, message
    assert free_radio.get_owner('sdr') == 'SatDump'
    assert [p['name'] for p in manager.get_active_pipelines()] == [APT]

    assert manager.stop_pipeline(APT)[0]
    assert wait_until(lambda: not manager.get_active_pipelines())
    assert wait_until(lambda: free_radio.get_owner('sdr') is None)
    assert sdr.log[-1] == 'satdump close'


def test_second_pipeline_is_refused(manager):
    assert manager.start_pipeline(APT)[0]
    started, message = manager.start_pipeline(LRPT)
    assert not started and 'already using the SDR' in message


def test_other_sdr_types_do_not_need_the_rtlsdr(manager, free_radio):
    assert manager.start_pipeline(APT, sdr_override='airspy')[0]
    assert free_radio.get_owner('sdr') is None


def test_missing_sdr_is_reported(manager, sdr, free_radio):
    sdr.unplug()
    started, message = manager.start_pipeline(APT)
    assert not started and 'SDR not found' in message
    assert wait_until(lambda: free_radio.get_owner('sdr') is None)


def test_output_must_stay_in_its_folder(manager):
    started, message = manager.start_pipeline(
        APT, output_subdir='../../elsewhere')
    assert not started and 'inside' in message
