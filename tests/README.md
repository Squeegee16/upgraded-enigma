# Tests

Start the app once with Docker, then run:

| Command | What it tests | Time on a PC |
|---|---|---|
| `tests/run.sh` | The code, with simulated devices | 2 minutes |
| `tests/run.sh browser` | The app in a real browser | 2 minutes |
| `tests/run.sh offline` | The app's first start, without internet | 1 minute |
| `tests/run.sh install` | The plugins' installers, in the app's image | 3 minutes |
| `tests/run.sh install-debian` | The same, on a clean Debian set up as in `README.md` | 15 minutes or more |
| `tests/run.sh hardware` | Your own radio, GPS receiver and RTL-SDR | 1 minute |

A Raspberry Pi takes longer. If you have `make`, `make test` is the
same as `tests/run.sh`.

The tests run in containers of their own, on a copy of this folder.
They don't use your database, and only `hardware` uses your devices.
Except for `offline`, they need the internet. `browser` downloads an image of 3.4 GB the
first time.

Anything else on the command line goes to pytest. `IMAGE` selects an
image other than the one the app runs on:

```
tests/run.sh tests/test_morse.py
tests/run.sh -k fading
tests/run.sh install -k winlink
IMAGE=hamradio-app:latest tests/run.sh
```

## Testing your own devices

Stop the app, because it uses the same devices. Start it again
afterwards.

```
docker compose stop
tests/run.sh hardware
docker compose up -d
```

This tests the devices it finds. To test some of them, and fail if one
is missing, name them: `tests/run.sh hardware radio sdr`.

The ports, speeds and radio model come from `.env`: `RADIO_PORT`,
`RADIO_MODEL`, `RADIO_BAUD_RATE`, `GPS_SERIAL_PORT`, `GPS_BAUD_RATE`
and `SDR_DEVICE_INDEX`. Only those ports are opened.

- **Radio**: reads the frequency, mode and power, tunes 1 kHz up and
  goes back. It never transmits.
- **GPS**: checks that it sends readable data, then waits up to a
  minute for a position. Without a view of the sky that test is
  skipped.
- **RTL-SDR**: receives samples, then uses it with DMR, P25 and Morse.
  It doesn't need an antenna, so it can't tell you if yours works.

## Files

| File | What it checks |
|---|---|
| `test_code.py` | Names that are used but never defined, in every Python file |
| `test_web.py` | Every page opens and needs a login, logbook and export |
| `test_devices.py` | Radio, GPS and SDR, simulated or real |
| `test_radio_lock.py` | Only one plugin can use the SDR at a time |
| `test_dmr.py`, `test_p25.py` | The real DSD decodes generated calls; P25 survey mode |
| `test_morse.py` | Decoding at different speeds and in noise; tuning and direct sampling |
| `test_satdump.py` | SatDump commands, starting and stopping |
| `test_qsstv.py` | Pictures are resized for the SSTV mode |
| `test_core.py` | Grid squares, GPS sentences and the health check |
| `test_image.py` | The programs in the Docker image start on this machine |
| `browser/` | Pages without script errors or internet, dialogs, the logbook, receiving |
| `install/` | Each plugin's real installer |

`fakes/` has stand-ins for the RTL-SDR library, `rtl_fm` and
`satdump`. `signals.py` makes the signals.

## What is not tested

- Transmitting, and sound cards.
- Decoding signals from the air. The signals are generated.

When you fix a bug, add a test that fails without the fix.
