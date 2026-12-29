"""The programs in the Docker image. Most useful on a new machine."""

import shutil
import subprocess

import pytest

pytestmark = pytest.mark.image


def run(*command):
    return subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, errors='replace', timeout=60)


@pytest.mark.parametrize('command', [
    ['dsd', '-h'], ['rtl_fm', '-h'], ['rtl_test', '-h'],
    ['satdump'], ['rigctl', '--version'], ['stdbuf', '--version'],
    ['pat', 'version'], ['graywolf', 'version'], ['graywolf-modem', '--version'],
], ids=lambda command: command[0])
def test_program_starts(command):
    assert shutil.which(command[0]), f'{command[0]} is not installed'
    result = run(*command)
    output = result.stdout + result.stderr
    assert 'error while loading shared libraries' not in output
    assert result.returncode >= 0, f'crashed: {output[-500:]}'
    assert output.strip()


def test_python_can_use_the_sdr_library():
    import rtlsdr
    assert rtlsdr.librtlsdr.rtlsdr_get_device_count() >= 0
