"""Fake satdump: opens the SDR like the real one, saves nothing."""

import signal
import sys
import threading

from device import log, open_device

args = sys.argv[1:]
log('satdump args ' + ' '.join(args))
sources = [b for a, b in zip(args, args[1:]) if a == '--source']
uses_sdr = not args or sources[-1:] == ['rtlsdr']

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())

if uses_sdr:
    device = open_device('satdump')
    if not device:
        print('[time] (C) Could not find a handler', flush=True)
        sys.exit(1)

print('[time] (I) Module fake_demod', flush=True)
stop.wait(60)
if uses_sdr:
    log('satdump close')
