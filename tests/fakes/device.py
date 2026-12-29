"""Stands in for the USB dongle, which only one program can open."""

import fcntl
import os
from pathlib import Path

FOLDER = Path(os.environ.get('FAKE_SDR_DIR', '/nonexistent'))


def log(text):
    with open(FOLDER / 'log', 'a') as f:
        f.write(text + '\n')


def open_device(name):
    """Return the open device, or None if it is missing or busy."""
    if (FOLDER / 'unplugged').exists():
        log(f'{name} missing')
        return None
    handle = open(FOLDER / 'usb', 'w')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log(f'{name} BUSY')
        return None
    log(f'{name} open')
    return handle
