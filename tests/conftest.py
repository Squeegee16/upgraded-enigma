"""
Shared test setup.

No test uses real hardware or the internet. Fake programs in
tests/fakes stand in for rtl_fm and satdump.
"""

import importlib
import inspect
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

TESTS = Path(__file__).parent
ROOT = TESTS.parent
sys.path[:0] = [str(ROOT), str(TESTS)]

# Before anything imports config.py
_data = tempfile.mkdtemp(prefix='hamradio-test-')
os.environ.update(
    DATABASE_URL=f'sqlite:///{_data}/test.db',
    SECRET_KEY='only-for-tests-' + 'x' * 40,
    USE_MOCK_DEVICES='true',
    USE_SSL='false',
)

PLUGINS = {
    'dmr': 'DMR', 'fldigi': 'FLdigi', 'graywolf': 'GrayWolf',
    'morse': 'Morse', 'p25survey': 'P25Survey', 'qsstv': 'QSSTV',
    'satdump': 'SatDump', 'winlink': 'Winlink', 'wsjtx': 'WSJTX',
}


def wait_until(check, timeout=15):
    """Wait for check() to be true. Returns its last value."""
    deadline = time.monotonic() + timeout
    while not (result := check()) and time.monotonic() < deadline:
        time.sleep(0.02)
    return result


@pytest.fixture(autouse=True)
def free_radio():
    """Fail a test that leaves the radio claimed, then free it."""
    from devices.device_manager import get_device_manager
    manager = get_device_manager()
    yield manager
    wait_until(lambda: manager.get_owner('sdr') is None, 3)
    owner = manager.get_owner('sdr')
    if owner:
        manager.release('sdr', None)
    assert owner is None, f'{owner} still had the SDR after the test'


class FakeSDR:
    """The fake dongle and what was done with it."""

    def __init__(self, folder):
        self.folder = folder

    def send(self, frequency_mhz, samples):
        """Set what is received on a frequency."""
        name = f'{round(frequency_mhz * 1e6)}.raw'
        (self.folder / name).write_bytes(samples)

    def unplug(self):
        (self.folder / 'unplugged').touch()

    def plug_in(self):
        (self.folder / 'unplugged').unlink()

    @property
    def log(self):
        path = self.folder / 'log'
        return path.read_text().splitlines() if path.exists() else []

    def frequencies(self):
        """Frequencies rtl_fm was started on, in MHz."""
        return [int(line.split('-f ')[1].split()[0]) / 1e6
                for line in self.log if line.startswith('rtl_fm args')]


@pytest.fixture
def sdr(tmp_path, monkeypatch):
    """Put the fake rtl_fm and satdump first on the PATH."""
    folder = tmp_path / 'sdr'
    folder.mkdir()
    for name in ('rtl_fm', 'satdump', 'satdump-ui'):
        script = TESTS / 'fakes' / f'{name.split("-")[0]}.py'
        program = folder / name
        program.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        program.chmod(0o755)
    monkeypatch.setenv('PATH', f'{folder}:{os.environ["PATH"]}')
    monkeypatch.setenv('FAKE_SDR_DIR', str(folder))
    yield FakeSDR(folder)


@pytest.fixture(scope='session')
def app():
    """The whole app with every plugin, without installing any."""
    with pytest.MonkeyPatch.context() as patch:
        for folder in PLUGINS:
            module = importlib.import_module(
                f'plugins.implementations.{folder}.installer')
            for name, item in inspect.getmembers(
                    module, inspect.isclass):
                if name.endswith('Installer') and 'run' in vars(item):
                    patch.setattr(item, 'run', lambda self: True)

        from app import create_app
        app = create_app()
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        yield app
        app.extensions['plugin_loader'].shutdown_all()


@pytest.fixture
def visitor(app):
    """A browser that is not logged in."""
    return app.test_client()


@pytest.fixture(scope='session')
def _account(app):
    details = {'callsign': 'W1TEST', 'password': 'Test123!x'}
    app.test_client().post('/auth/register', data={
        **details, 'password2': details['password'], 'email': ''})
    return details


@pytest.fixture
def client(visitor, _account):
    """A browser that is logged in as W1TEST."""
    reply = visitor.post('/auth/login', data=_account)
    assert reply.status_code == 302, 'could not log in'
    return visitor
