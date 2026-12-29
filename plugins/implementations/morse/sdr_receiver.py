"""
SDR Morse Receiver
==================
Receives and decodes CW (morse code) from an RTL-SDR
or the configured radio (via audio interface).

RTL-SDR Dependency Handling:
    pyrtlsdr is an optional dependency. If it is not
    installed or the hardware is not present, the
    receiver automatically falls back to:
        1. Mock receive mode (demo/testing)
        2. Audio input mode (radio mode)

    To install pyrtlsdr:
        pip install pyrtlsdr
        # Also requires librtlsdr system library:
        # apt-get install librtlsdr-dev  (Debian/Ubuntu)
        # yum install rtl-sdr-devel      (Fedora/RHEL)

    Docker:
        Add to requirements.txt: pyrtlsdr
        Ensure /dev/bus/usb is passed through in
        docker-compose.yml with privileged: true

Architecture:
    RTL-SDR mode:
        RTL-SDR -> IQ samples -> CWDetector ->
        MorseEngine decode

    Radio mode:
        Radio audio output -> sound card ->
        sounddevice capture -> CWDetector ->
        MorseEngine decode

    Mock mode:
        Synthetic CW signal -> MorseEngine decode
        Used when no hardware is available.
"""

import ctypes
import queue
import threading
import time
import math
from datetime import datetime

from devices.device_manager import get_device_manager

# ---------------------------------------------------------------
# Check for optional dependencies at module load time.
# This prevents import errors from crashing the plugin.
# ---------------------------------------------------------------

# pyrtlsdr (RTL-SDR Python bindings)
# At the top of sdr_receiver.py

# pyrtlsdr (RTL-SDR Python bindings)
# Must catch both ImportError (package not installed) and
# OSError/ctypes.CDLLError (package installed but
# librtlsdr.so.0 shared library not found at runtime)
try:
    import rtlsdr as _rtlsdr_module
    # Verify it actually works by accessing an attribute
    # This triggers the native library load
    _ = _rtlsdr_module.RtlSdr
    RTLSDR_AVAILABLE = True
except ImportError:
    RTLSDR_AVAILABLE = False
    _rtlsdr_module = None
    print(
        "[Morse-SDR] pyrtlsdr not installed. "
        "Add pyrtlsdr to requirements.txt"
    )
except OSError as e:
    # Package installed but native library missing
    RTLSDR_AVAILABLE = False
    _rtlsdr_module = None
    print(
        f"[Morse-SDR] pyrtlsdr installed but "
        f"librtlsdr.so not found: {e}"
    )
    print(
        "[Morse-SDR] Fix: ensure librtlsdr0 is "
        "installed in the Docker runtime stage. "
        "In Dockerfile Stage 2: "
        "apt-get install -y librtlsdr0"
    )
except Exception as e:
    RTLSDR_AVAILABLE = False
    _rtlsdr_module = None
    print(
        f"[Morse-SDR] pyrtlsdr load error: {e}"
    )

# numpy (signal processing)
try:
    import numpy as np
    from plugins.implementations.morse.cw_detector import (
        CWDetector
    )
    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False
    np = None
    print(
        "[Morse][SDR] numpy not installed. "
        "Install: pip install numpy"
    )

# sounddevice (audio capture for radio mode)
try:
    import sounddevice as sd
    SOUNDDEVICE_AVAILABLE = True
except ImportError:
    SOUNDDEVICE_AVAILABLE = False
    sd = None


# R820T, R820T2 and R860 in the driver's list of tuners
TUNER_R820T = 5

# These tuners do not work below this frequency
HF_LIMIT_HZ = 24000000

# The SDR is tuned this far above the signal, because it adds a
# false carrier of its own in the middle of its range
SDR_OFFSET_HZ = 50000


class SDRMorseReceiver:
    """
    Background SDR/audio receiver for CW decode.

    Manages the receive thread and coordinates between
    the SDR/audio source and the MorseEngine decoder.

    Source selection:
        'sdr'   - RTL-SDR hardware (requires pyrtlsdr)
        'radio' - Radio audio input (requires sounddevice)
        'mock'  - Simulated CW signal (always available)

    Automatic fallback chain:
        sdr -> (if RTL-SDR fails) -> mock
        radio -> (if sounddevice fails) -> mock
    """

    def __init__(self, morse_engine, config):
        """
        Initialise the SDR receiver.

        Args:
            morse_engine: MorseEngine instance for decode
            config: Configuration dictionary
        """
        self.engine = morse_engine
        self.config = config

        # State
        self._running = False
        self._thread = None
        self._source = config.get('source', 'sdr')

        # SDR settings
        self._center_freq = round(config.get(
            'center_frequency_mhz', 7.030
        ) * 1e6)  # Convert to Hz
        self._sample_rate = 250000
        self._sdr_device = None
        self._can_direct_sample = False
        self._retune = None  # Request for the receive thread

        # Audio settings (radio mode)
        self._audio_device = config.get(
            'audio_input_device', None
        )
        self._audio_sample_rate = 44100

        # Status
        self._status = {
            'running': False,
            'source': self._source,
            'frequency': config.get(
                'center_frequency_mhz', 7.030
            ),
            'signal_level': 0.0,
            'tone_detected': False,
            'error': None,
            'samples_processed': 0,
            'rtlsdr_available': RTLSDR_AVAILABLE,
            'numpy_available': NUMPY_AVAILABLE,
            'sounddevice_available': SOUNDDEVICE_AVAILABLE,
            'fallback_reason': None,
            'direct_sampling': False,
        }

        # Signal level history
        self._signal_history = []
        self._signal_lock = threading.Lock()

        # Log the dependency status on init
        self._log_dependency_status()

    def _log_dependency_status(self):
        """
        Log the status of optional dependencies.
        Provides clear guidance if anything is missing.
        """
        print(
            f"[Morse-SDR] Dependency status:\n"
            f"  pyrtlsdr:    "
            f"{'✓ Available' if RTLSDR_AVAILABLE else '✗ Not installed'}\n"
            f"  numpy:       "
            f"{'✓ Available' if NUMPY_AVAILABLE else '✗ Not installed'}\n"
            f"  sounddevice: "
            f"{'✓ Available' if SOUNDDEVICE_AVAILABLE else '✗ Not installed'}"
        )

        if not RTLSDR_AVAILABLE:
            print(
                "[Morse][SDR] To enable RTL-SDR receive:\n"
                "  1. Install library: "
                "apt-get install librtlsdr-dev\n"
                "  2. Install Python: pip install pyrtlsdr\n"
                "  3. In Docker: add pyrtlsdr to "
                "requirements.txt and rebuild\n"
                "  4. Ensure /dev/bus/usb is passed "
                "through in docker-compose.yml"
            )

    def set_frequency(self, freq_mhz):
        """
        Set the receive center frequency.

        Args:
            freq_mhz: Center frequency in MHz

        Returns:
            tuple: (success: bool, message: str)
        """
        freq_mhz = float(freq_mhz)
        self._center_freq = round(freq_mhz * 1e6)
        self._status['frequency'] = freq_mhz

        # The receive thread retunes between reads, because the
        # device must not be changed or closed during one
        if self._sdr_device is not None:
            request = {'done': threading.Event(), 'error': None}
            self._retune = request
            if not request['done'].wait(timeout=3) and \
                    self._running:
                return False, "The SDR did not respond"
            if request['error']:
                return False, request['error']

        return True, f"Frequency: {freq_mhz:.4f} MHz"

    def _supports_direct_sampling(self, sdr, device_index):
        """
        Check for a dongle that receives HF by direct sampling.

        An RTL-SDR Blog V3 has no USB name of its own that can be
        relied on. This is the rule its maker's driver uses: an
        R820T or R860 tuner, unless it is a V4L. The V4 has another
        tuner type, and its driver handles HF by itself.

        Args:
            sdr: Open RTL-SDR device
            device_index: Index of the device

        Returns:
            bool: True if direct sampling should be used on HF
        """
        try:
            if sdr.get_tuner_type() != TUNER_R820T:
                return False
        except Exception:
            return False

        try:
            names = [(ctypes.c_ubyte * 256)() for _ in range(3)]
            _rtlsdr_module.librtlsdr \
                .rtlsdr_get_device_usb_strings(
                    device_index, *names
                )
            product = bytes(names[1]).split(b'\0')[0]
            return product != b'Blog V4L'
        except Exception:
            return True

    def _tune(self, sdr):
        """
        Tune the SDR, using direct sampling on HF if supported.

        Args:
            sdr: Open RTL-SDR device
        """
        freq = self._center_freq
        direct = (
            self._can_direct_sample and freq < HF_LIMIT_HZ
        )

        if direct != self._status['direct_sampling']:
            if not direct:
                # The driver retunes the tuner to this frequency
                # when it is switched back on, and would fail if
                # it were still an HF one
                sdr.center_freq = freq + SDR_OFFSET_HZ
            sdr.set_direct_sampling('q' if direct else 0)
            self._status['direct_sampling'] = direct
            print(
                f"[Morse][SDR] Direct sampling: "
                f"{'on' if direct else 'off'}"
            )

        sdr.center_freq = freq + SDR_OFFSET_HZ

        # Direct sampling bypasses the tuner and its gain, and
        # the tuner forgets its gain when it is switched back on
        if not direct:
            sdr.gain = self.config.get('sdr_gain', 30)

        print(f"[Morse][SDR] Tuned to {freq / 1e6:.4f} MHz")

    def set_source(self, source):
        """
        Switch between SDR and radio audio input.

        If the requested source is unavailable (e.g.
        RTL-SDR not installed), falls back to mock mode.

        Args:
            source: 'sdr', 'radio', or 'mock'

        Returns:
            tuple: (success: bool, message: str)
        """
        if source not in ('sdr', 'radio', 'mock'):
            return False, "Invalid source"

        was_running = self._running
        if was_running:
            self.stop()

        self._source = source
        self._status['source'] = source
        self._status['fallback_reason'] = None

        if was_running:
            return self.start()
        return True, f"Source: {source}"

    def start(self):
        """
        Start the receive thread.

        Selects the best available receive method:
            - If source='sdr' and RTL-SDR available: SDR
            - If source='sdr' and no RTL-SDR: mock
            - If source='radio' and sounddevice available: audio
            - If source='radio' and no sounddevice: mock
            - If source='mock': mock always

        Returns:
            tuple: (success: bool, message: str)
        """
        if self._running:
            return False, "Already running"
        if self._thread and self._thread.is_alive():
            return False, "Still stopping, try again shortly"

        # Only one plugin can use the SDR at a time. The receive
        # thread releases it once the device is closed.
        if self._source == 'sdr' and \
                RTLSDR_AVAILABLE and NUMPY_AVAILABLE:
            claimed, reason = get_device_manager().claim(
                'sdr', 'Morse', self.stop
            )
            if not claimed:
                self._status['error'] = reason
                return False, reason

        self._running = True
        self._status['running'] = True
        self._status['error'] = None

        # Determine actual receive method
        if self._source == 'sdr':
            if RTLSDR_AVAILABLE and NUMPY_AVAILABLE:
                target = self._sdr_receive_loop
                method = 'RTL-SDR'
            else:
                # Fall back to mock
                reason = []
                if not RTLSDR_AVAILABLE:
                    reason.append('pyrtlsdr not installed')
                if not NUMPY_AVAILABLE:
                    reason.append('numpy not installed')
                fallback_msg = ', '.join(reason)

                print(
                    f"[Morse-SDR] SDR fallback to mock: "
                    f"{fallback_msg}"
                )
                self._status['fallback_reason'] = fallback_msg
                self._status['error'] = (
                    f"[MORSE][SDR] RTL-SDR unavailable ({fallback_msg}). "
                    f"Running in demo mode. "
                    f"Install: pip install pyrtlsdr numpy"
                )
                target = self._mock_receive_loop
                method = '[PLUGIN] Mock (RTL-SDR unavailable)'

        elif self._source == 'radio':
            if SOUNDDEVICE_AVAILABLE and NUMPY_AVAILABLE:
                target = self._audio_receive_loop
                method = 'Radio audio'
            else:
                print(
                    "[Morse][SDR] sounddevice not available,"
                    " falling back to mock"
                )
                self._status['fallback_reason'] = (
                    'sounddevice not installed'
                )
                target = self._mock_receive_loop
                method = 'Mock (sounddevice unavailable)'

        else:
            # Explicit mock mode
            target = self._mock_receive_loop
            method = 'Mock'

        print(f"[Morse-SDR] Starting receiver: {method}")

        self._thread = threading.Thread(
            target=target,
            daemon=True,
            name='morse-receiver'
        )
        self._thread.start()

        return True, f"[MORSE][PLUGIN] Receiver started ({method})"

    def stop(self):
        """Stop the receive thread."""
        self._running = False
        self._status['running'] = False
        self._status['tone_detected'] = False

        # The thread closes the SDR itself: closing it from here
        # during a read can crash the driver
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

        print("[Morse][SDR] Receiver stopped")

    def get_status(self):
        """
        Get current receiver status.

        Returns:
            dict: Status including fallback information
        """
        return dict(self._status)

    def get_signal_level(self):
        """
        Get current signal level (0.0 to 1.0).

        Returns:
            float: Signal level
        """
        return self._status.get('signal_level', 0.0)

    # ----------------------------------------------------------
    # RTL-SDR receive loop
    # ----------------------------------------------------------

    def _sdr_receive_loop(self):
        """
        RTL-SDR receive and CW decode loop.

        Reads IQ samples from RTL-SDR and queues them for the
        decode thread, which finds the Morse signal and sends
        tone events to the MorseEngine.

        Falls back to mock mode if RTL-SDR cannot be
        opened (e.g. device not plugged in, permission
        error, or device in use by another app).
        """
        blocks = None

        # Double-check that pyrtlsdr is available
        # (may have been imported but device may fail)
        if not RTLSDR_AVAILABLE:
            print(
                "[Morse][SDR] pyrtlsdr not available, "
                "using mock mode"
            )
            self._mock_receive_loop()
            return

        if not NUMPY_AVAILABLE:
            print(
                "[Morse][SDR] numpy not available, "
                "using mock mode"
            )
            self._mock_receive_loop()
            return

        try:
            # Try to open the RTL-SDR device
            device_index = self.config.get(
                'sdr_device_index', 0
            )

            print(
                f"[Morse][SDR] Opening RTL-SDR device "
                f"{device_index}..."
            )

            try:
                sdr = _rtlsdr_module.RtlSdr(
                    device_index=device_index
                )
            except Exception as e:
                error_msg = str(e)
                print(
                    f"[Morse][SDR] RTL-SDR open failed: "
                    f"{error_msg}"
                )

                # Provide helpful error messages
                if 'no supported' in error_msg.lower() or \
                        'device' in error_msg.lower():
                    self._status['error'] = (
                        "RTL-SDR device not found. "
                        "Check USB connection and "
                        "docker-compose.yml devices section."
                    )
                elif 'permission' in error_msg.lower():
                    self._status['error'] = (
                        "Permission denied for RTL-SDR. "
                        "Add user to plugdev group or "
                        "run with privileged: true in "
                        "docker-compose.yml"
                    )
                elif 'busy' in error_msg.lower() or \
                        'use' in error_msg.lower():
                    self._status['error'] = (
                        "RTL-SDR device is in use by "
                        "another application. "
                        "Close other SDR programs first."
                    )
                else:
                    self._status['error'] = (
                        f"RTL-SDR error: {error_msg[:100]}"
                    )

                print(
                    "[Morse][SDR] Falling back to mock mode"
                )
                self._mock_receive_loop()
                return

            # Configure SDR
            try:
                self._status['direct_sampling'] = False
                self._can_direct_sample = (
                    self._supports_direct_sampling(
                        sdr, device_index
                    )
                )
                sdr.sample_rate = self._sample_rate
                self._tune(sdr)
                self._retune = None
                self._sdr_device = sdr
                print(
                    f"[Morse][SDR] RTL-SDR configured: "
                    f"{self._center_freq/1e6:.4f} MHz, "
                    f"{self._sample_rate/1e3:.0f} kHz"
                )
            except Exception as e:
                print(
                    f"[Morse][SDR] SDR config error: {e}"
                )
                self._status['error'] = (
                    f"The SDR could not be set to "
                    f"{self._center_freq / 1e6:.4f} MHz: {e}. "
                    f"Running in demo mode"
                )
                try:
                    sdr.close()
                except Exception:
                    pass
                self._mock_receive_loop()
                return

            # --------------------------------------------------
            # Main receive loop
            # --------------------------------------------------
            block_size = 16384
            blocks = self._start_decoder(
                self._sample_rate, lambda: -SDR_OFFSET_HZ
            )

            print("[Morse][SDR] RTL-SDR receive loop started")

            while self._running:
                request, self._retune = self._retune, None
                if request:
                    try:
                        self._tune(sdr)
                    except Exception as e:
                        # The library closes the device when
                        # tuning fails, so this cannot go on
                        request['error'] = (
                            f"The SDR could not tune to "
                            f"{self._center_freq / 1e6:.4f} MHz, "
                            f"receiver stopped: {e}"
                        )
                        self._status['error'] = request['error']
                        self._status['running'] = False
                        self._running = False
                        break
                    finally:
                        request['done'].set()

                try:
                    # Only read here and decode in another thread.
                    # The SDR drops samples between reads, which
                    # would upset the timing.
                    data = np.frombuffer(
                        sdr.read_bytes(block_size * 2),
                        dtype=np.uint8
                    ).copy()
                    self._add_block(blocks, data)
                    self._status['samples_processed'] += (
                        block_size
                    )

                except Exception as e:
                    print(
                        f"[Morse][SDR] Receive error: {e}"
                    )
                    time.sleep(0.1)

        except Exception as e:
            print(
                f"[Morse][SDR] SDR loop fatal error: {e}"
            )
            self._status['error'] = str(e)

        finally:
            if blocks:
                blocks.put(None)

            # Always clean up the SDR device
            if self._sdr_device is not None:
                try:
                    self._sdr_device.close()
                except Exception:
                    pass
                self._sdr_device = None
            self._status['direct_sampling'] = False
            get_device_manager().release('sdr', 'Morse')

            print("[Morse][SDR] RTL-SDR loop ended")

    # ----------------------------------------------------------
    # Decoding
    # ----------------------------------------------------------

    def _start_decoder(self, sample_rate, get_shift):
        """
        Start a thread that decodes blocks of samples.

        Args:
            sample_rate: Samples per second
            get_shift: Function that returns where the signal is
                in the samples, in Hz

        Returns:
            queue.Queue: Takes blocks of samples, and None to end
        """
        blocks = queue.Queue(maxsize=100)
        threading.Thread(
            target=self._decode_loop,
            args=(blocks, sample_rate, get_shift),
            daemon=True,
            name='morse-decoder'
        ).start()
        return blocks

    def _add_block(self, blocks, data):
        """Queue a block, or drop it if decoding is far behind."""
        try:
            blocks.put_nowait(data)
        except queue.Full:
            self._status['error'] = (
                "Decoding is too slow, samples were lost"
            )

    def _decode_loop(self, blocks, sample_rate, get_shift):
        """
        Decode queued blocks until None arrives.

        Args:
            blocks: Queue of sample blocks
            sample_rate: Samples per second
            get_shift: Function that returns the signal's place
        """
        detector = settings = None
        up_since = 0.0

        while True:
            data = blocks.get()
            if data is None:
                break

            try:
                # A changed setting or frequency needs a new
                # detector
                current = (
                    get_shift(), self.engine.wpm,
                    self.config.get(
                        'tone_detection_threshold', 0.01
                    )
                )
                if (current, self._center_freq) != settings:
                    settings = (current, self._center_freq)
                    detector = CWDetector(sample_rate, *current)
                    self.engine.process_tone_event(False, up_since)
                    up_since = 0.0

                if data.dtype == np.uint8:
                    # SDR bytes: I and Q in turn
                    data = (data[0::2] - 127.5) + \
                        1j * (data[1::2] - 127.5)

                events, now = detector.process(
                    data, min_ms=self.engine.rx_dot_ms * 0.35
                )
                for down, at in events:
                    if down:
                        self.engine.process_silence(at - up_since)
                    else:
                        up_since = at
                    self.engine.process_tone_event(down, at)
                if not detector.key_down:
                    self.engine.process_silence(now - up_since)

                self._status['tone_detected'] = detector.key_down
                self._status['signal_level'] = max(
                    0.0, min(1.0, detector.snr_db / 40)
                )
            except Exception as e:
                self._status['error'] = f"Decode error: {e}"
                print(f"[Morse][SDR] Decode error: {e}")
                detector = settings = None

        self._status['tone_detected'] = False
        self._status['signal_level'] = 0.0

    # ----------------------------------------------------------
    # Audio receive loop (radio mode)
    # ----------------------------------------------------------

    def _audio_receive_loop(self):
        """
        Audio capture receive loop for radio mode.

        Captures audio from the configured sound card
        input device and detects the CW tone.

        Falls back to mock mode if sounddevice fails.
        """
        if not SOUNDDEVICE_AVAILABLE:
            print(
                "[Morse][SDR] sounddevice not available, "
                "using mock mode"
            )
            self._mock_receive_loop()
            return

        rate = self._audio_sample_rate
        block_samples = int(rate * 0.05)
        audio_device = (
            self.config.get('radio_audio_device')
            or self._audio_device
        )

        print(
            f"[Morse][SDR] Starting audio capture "
            f"(device: {audio_device or 'default'})"
        )

        blocks = self._start_decoder(
            rate, lambda: self.engine.tone_hz
        )

        def audio_callback(indata, frames, ts, status):
            """Sounddevice callback — called per block."""
            if self._running:
                self._add_block(blocks, indata[:, 0].copy())
                self._status['samples_processed'] += frames

        try:
            with sd.InputStream(
                samplerate=rate,
                channels=1,
                blocksize=block_samples,
                device=audio_device,
                callback=audio_callback
            ):
                print(
                    "[Morse-SDR] Audio stream opened"
                )
                while self._running:
                    time.sleep(0.1)

        except Exception as e:
            error_msg = str(e)
            print(
                f"[Morse][SDR] Audio error: {error_msg}"
            )
            self._status['error'] = (
                f"Audio input error: {error_msg[:100]}"
            )
            print(
                "[Morse][SDR] Falling back to mock mode"
            )
            blocks.put(None)
            self._mock_receive_loop()

        finally:
            blocks.put(None)

    # ----------------------------------------------------------
    # Mock receive loop (always available)
    # ----------------------------------------------------------

    def _mock_receive_loop(self):
        """
        Mock receive loop for testing without hardware.

        Generates a synthetic CW signal spelling out
        a test message repeatedly. This ensures the
        plugin remains functional even when:
            - RTL-SDR hardware is not connected
            - pyrtlsdr is not installed
            - sounddevice is not available

        The message cycles through common ham radio
        CW exchanges at the configured WPM.
        """
        import random

        # The SDR is not in use here, so others can have it
        get_device_manager().release('sdr', 'Morse')

        messages = [
            "DE W1AW K",
            "CQ CQ CQ DE VE3ABC K",
            "RST 599 73",
            "QTH OTTAWA ON",
        ]

        print(
            "[Morse][SDR] Mock CW receive started "
            "(no real hardware)"
        )

        msg_index = 0

        while self._running:
            message = messages[
                msg_index % len(messages)
            ]
            msg_index += 1

            # Get timing from morse engine
            timing = self.engine.text_to_timing(message)

            for event in timing:
                if not self._running:
                    return

                event_type = event.get('type', '')
                duration_s = event.get(
                    'duration_ms', 60
                ) / 1000.0

                # Simulate tone on/off
                tone_on = (event_type == 'tone_on')

                if event_type in ('tone_on', 'tone_off'):
                    ts = time.time() * 1000
                    self.engine.process_tone_event(
                        tone_on, ts
                    )

                    # Update status
                    self._status['tone_detected'] = tone_on
                    self._status['signal_level'] = (
                        random.uniform(0.6, 0.9)
                        if tone_on else
                        random.uniform(0.0, 0.05)
                    )

                    time.sleep(duration_s)

                    if not tone_on:
                        self.engine.process_silence(
                            event.get('duration_ms', 60)
                        )

                elif event_type == 'done':
                    # The message ends with a tone, so end that
                    self.engine.process_tone_event(
                        False, time.time() * 1000
                    )
                    self.engine.process_silence(
                        self.engine.word_space_ms
                    )
                    self._status['tone_detected'] = False
                    self._status['signal_level'] = 0.0
                    time.sleep(
                        random.uniform(2.0, 4.0)
                    )

            # Pause between messages
            if self._running:
                time.sleep(random.uniform(3.0, 6.0))

        print("[Morse][SDR] Mock receive loop ended")
