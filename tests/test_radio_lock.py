"""Only one plugin can use the SDR at a time."""

import pytest

from conftest import wait_until
from devices.device_manager import DeviceManager


def test_second_plugin_is_refused():
    manager = DeviceManager()
    assert manager.claim('sdr', 'DMR')[0]
    allowed, message = manager.claim('sdr', 'Morse')
    assert not allowed and 'DMR' in message
    assert not manager.release('sdr', 'Morse')[0]
    assert manager.release('sdr', 'DMR')[0]
    assert manager.claim('sdr', 'Morse')[0]


def test_forced_release_stops_the_owner_first():
    manager = DeviceManager()
    stopped = []

    def stop():
        assert manager.get_owner('sdr') == 'DMR'
        stopped.append(True)
        manager.release('sdr', 'DMR')

    manager.claim('sdr', 'DMR', stop)
    assert manager.release('sdr', None)[0]
    assert stopped and manager.get_owner('sdr') is None


def test_forced_release_fails_if_the_owner_does_not_stop():
    manager = DeviceManager()
    manager.claim('sdr', 'DMR', lambda: None)
    assert not manager.release('sdr', None)[0]
    assert manager.get_owner('sdr') == 'DMR'


@pytest.fixture
def receivers(client, sdr, monkeypatch):
    """Start and stop functions for each plugin, through its page."""
    import plugins.implementations.morse.sdr_receiver as morse
    from test_morse import FakeRtlSdr
    monkeypatch.setattr(morse, 'RTLSDR_AVAILABLE', True)
    monkeypatch.setattr(morse, '_rtlsdr_module', FakeRtlSdr.module())

    manager = client.application.extensions['plugin_loader'] \
        .get_plugin('SatDump').manager
    monkeypatch.setattr(manager, 'binary_path', str(
        sdr.folder / 'satdump'))
    monkeypatch.setattr(
        manager.pipeline_manager, 'satdump_binary',
        str(sdr.folder / 'satdump'))
    pipeline = next(iter(manager.pipeline_manager.get_all_pipelines()))

    def post(path, **data):
        reply = client.post(path, json=data).get_json()
        return reply['success'], reply.get('error') or \
            reply.get('message')

    receivers = {
        'DMR': (
            lambda: post('/plugin/dmr/api/start_rx'),
            lambda: post('/plugin/dmr/api/stop_rx')),
        'P25Survey': (
            lambda: post('/plugin/p25survey/api/start_rx'),
            lambda: post('/plugin/p25survey/api/stop_rx')),
        'Morse': (
            lambda: post('/plugin/morse/api/receiver/start'),
            lambda: post('/plugin/morse/api/receiver/stop')),
        'SatDump': (
            lambda: manager.start_pipeline(pipeline),
            lambda: manager.stop_all_pipelines()),
    }
    yield receivers
    for _, stop in receivers.values():
        stop()


@pytest.mark.parametrize(
    'owner', ['DMR', 'P25Survey', 'Morse', 'SatDump'])
def test_running_plugin_keeps_the_others_out(
        owner, receivers, free_radio, sdr):
    start, stop = receivers[owner]
    started, message = start()
    assert started, message
    assert free_radio.get_owner('sdr') == owner

    for name, (start_other, _) in receivers.items():
        if name != owner:
            started, message = start_other()
            assert not started, f'{name} started as well'
            assert owner in message

    stop()
    assert wait_until(lambda: free_radio.get_owner('sdr') is None)
    assert not [line for line in sdr.log if 'BUSY' in line]


def test_dashboard_release_button(client, receivers, free_radio):
    receivers['DMR'][0]()
    reply = client.post(
        '/dashboard/api/release_device', json={'device': 'sdr'})
    assert reply.status_code == 200 and reply.get_json()['success']
    status = client.get('/plugin/dmr/api/status').get_json()
    assert not status['running']
    assert receivers['P25Survey'][0]()[0]


def test_switching_to_a_busy_sdr_reports_it(client, receivers):
    receivers['P25Survey'][0]()
    try:
        client.post(
            '/plugin/dmr/api/set_source', json={'source': 'radio'})
        client.post('/plugin/dmr/api/start_rx')
        reply = client.post(
            '/plugin/dmr/api/set_source', json={'source': 'sdr'})
        assert not reply.get_json()['success']
        assert 'P25Survey' in reply.get_json()['error']
    finally:
        receivers['DMR'][1]()
        client.post(
            '/plugin/dmr/api/set_source', json={'source': 'sdr'})
