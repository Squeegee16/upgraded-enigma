"""
Runs each plugin's real installer, with the internet.

In the app's image most programs are already there, and the installer
has to find them. On a clean Debian it has to install them.
"""

import importlib
import inspect
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import PLUGINS, ROOT

# What each plugin needs to be useful
PROGRAMS = {
    'dmr': 'dsd', 'fldigi': 'fldigi', 'graywolf': 'graywolf',
    'p25survey': 'dsd', 'qsstv': 'qsstv', 'satdump': 'satdump',
    'winlink': 'pat', 'wsjtx': 'wsjtx',
}
# DSD is built in the Dockerfile. No installer adds it.
ONLY_IN_IMAGE = {'dmr', 'p25survey'}


@pytest.mark.parametrize('plugin', PLUGINS)
def test_installer(plugin, monkeypatch):
    monkeypatch.setenv(
        'PATH', f'{Path.home()}/.local/bin:{os.environ["PATH"]}')
    folder = ROOT / 'plugins' / 'implementations' / plugin
    (folder / '.installed').unlink(missing_ok=True)

    module = importlib.import_module(
        f'plugins.implementations.{plugin}.installer')
    installer, = [
        item for name, item in inspect.getmembers(
            module, inspect.isclass)
        if name.endswith('Installer') and 'run' in vars(item)]
    assert installer().run(), 'the installer failed'
    # A second start of the app must not install it again
    assert installer().is_installed()

    program = PROGRAMS.get(plugin)
    if not program:
        return
    path = shutil.which(program)
    if not path and plugin in ONLY_IN_IMAGE:
        pytest.skip(f'{program} is only in the Docker image')
    assert path, f'{program} is not on the PATH'
    libraries = subprocess.run(
        ['ldd', path], capture_output=True, text=True).stdout
    assert 'not found' not in libraries, libraries
