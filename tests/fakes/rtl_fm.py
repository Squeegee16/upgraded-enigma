"""Fake rtl_fm: sends <frequency>.raw, then stays open."""

import shutil
import signal
import sys
import threading

from device import FOLDER, log, open_device

args = sys.argv[1:]
frequency = args[args.index('-f') + 1]
log('rtl_fm args ' + ' '.join(args))

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())

device = open_device('rtl_fm')
if not device:
    print('No supported devices found.', file=sys.stderr)
    sys.exit(1)

print(f'Tuned to {frequency} Hz.', file=sys.stderr)
print('Output at 48000 Hz.', file=sys.stderr, flush=True)

recording = FOLDER / f'{frequency}.raw'
if recording.exists():
    with open(recording, 'rb') as f:
        shutil.copyfileobj(f, sys.stdout.buffer)
    sys.stdout.buffer.flush()
stop.wait(60)
log('rtl_fm close')
