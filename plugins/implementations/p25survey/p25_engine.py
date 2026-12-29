"""
P25 Survey Engine
==================
Core P25 signal detection, decoding, and survey engine.

Implements the survey methodology from:
    https://github.com/blantonl/p25-survey

Survey Process:
    1. Step through a list of frequencies
    2. At each frequency, sample the RF signal
    3. Detect P25 sync word (0x5575F5FF77FF)
    4. If P25 detected, decode NAC, RFSS, Site ID
    5. Attempt to identify trunking control channel
    6. Record all discovered systems and parameters
    7. Monitor active talkgroups and unit IDs

Receive Modes:
    Conventional:
        Lock to a single frequency and decode.
        Reports: NAC, encryption, talkgroup, unit ID

    Survey/Scan:
        Cycle through frequency list.
        Records all P25 systems found.
        Reports: frequency, NAC, system type, RSSI

    Trunked:
        Lock to control channel.
        Follow voice grants to voice channels.
        Reports: all group calls, unit registrations

Decoder Integration:
    Uses OP25 (https://github.com/boatbod/op25) as the
    primary backend. Falls back to DSD for Phase 1.
    Mock mode available for testing without hardware.
"""

import os
import json
import math
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from collections import deque

from devices.device_manager import get_device_manager

# At the top of p25survey/p25_engine.py
# Find the existing import from p25_constants and add COMMON_TALKGROUPS
from plugins.implementations.p25survey.p25_constants import (
    P25_DUID,
    TSBK_OPCODES,
    TRUNKING_TYPES,
    ENCRYPTION_ALGOS,
    NAC_SPECIAL,
    NAC_DEFAULT,
    P25_SYNC_WORD,
    SCAN_STATES,
    COMMON_TALKGROUPS,   # ← ADD THIS
)

class P25Frame:
    """
    Represents a decoded P25 frame/data unit.

    Contains all parameters decoded from a single
    P25 transmission including NAC, DUID, talkgroup,
    source unit ID, and optional trunking data.
    """

    def __init__(self):
        """Initialise empty P25 frame."""
        self.timestamp = datetime.utcnow().isoformat()
        self.frequency = 0.0         # MHz
        self.duid = None             # Data Unit ID
        self.duid_name = ''          # Human-readable DUID
        self.nac = 0                 # Network Access Code
        self.mfid = 0x00             # Manufacturer ID
        self.talkgroup = 0           # Talkgroup ID
        self.source_unit = 0         # Source radio unit ID
        self.rfss_id = 0             # RF Subsystem ID
        self.site_id = 0             # Site ID
        self.system_id = 0           # System ID
        self.is_encrypted = False    # Encryption flag
        self.encryption_algo = 0x00  # Algorithm ID
        self.key_id = 0              # Encryption key ID
        self.emergency = False       # Emergency flag
        self.is_voice = False        # Voice frame flag
        self.is_data = False         # Data frame flag
        self.is_tsbk = False         # Trunking block flag
        self.tsbk_opcode = None      # TSBK opcode
        self.channel = 0             # Voice channel number
        self.phase = 1               # P25 Phase (1 or 2)
        self.rssi = None             # Signal strength dBm
        self.ber = None              # Bit error rate %
        self.snr = None              # Signal-to-noise dB
        # TSBK-specific fields
        self.granted_tg = 0          # Granted talkgroup
        self.granted_channel = 0     # Granted channel
        self.adjacent_sites = []     # Adjacent site list

    def to_dict(self):
        """Serialise frame to dictionary."""
        nac_name = NAC_SPECIAL.get(self.nac, '')
        enc_name = ENCRYPTION_ALGOS.get(
            self.encryption_algo, 'Unknown'
        )
        tsbk_name = TSBK_OPCODES.get(
            self.tsbk_opcode, ''
        )

        return {
            'timestamp': self.timestamp,
            'frequency': self.frequency,
            'duid': self.duid,
            'duid_name': self.duid_name,
            'nac': f'0x{self.nac:03X}',
            'nac_int': self.nac,
            'nac_name': nac_name,
            'mfid': f'0x{self.mfid:02X}',
            'talkgroup': self.talkgroup,
            'talkgroup_hex': f'{self.talkgroup:04X}',
            'source_unit': self.source_unit,
            'rfss_id': self.rfss_id,
            'site_id': self.site_id,
            'system_id': self.system_id,
            'is_encrypted': self.is_encrypted,
            'encryption_algo': enc_name,
            'emergency': self.emergency,
            'is_voice': self.is_voice,
            'is_data': self.is_data,
            'is_tsbk': self.is_tsbk,
            'tsbk_opcode': tsbk_name,
            'channel': self.channel,
            'phase': self.phase,
            'rssi': self.rssi,
            'ber': self.ber,
            'snr': self.snr,
            'granted_tg': self.granted_tg,
            'granted_channel': self.granted_channel,
        }


class P25System:
    """
    Represents a discovered P25 system.

    Aggregates information about a P25 system
    discovered during the survey scan, including
    all decoded parameters over time.
    """

    def __init__(self, nac, frequency):
        """
        Initialise discovered P25 system.

        Args:
            nac: Network Access Code (0-4095)
            frequency: Control channel frequency (MHz)
        """
        self.nac = nac
        self.control_channel = frequency
        self.voice_channels = set()
        self.talkgroups = {}      # {tg_id: last_seen}
        self.unit_ids = {}        # {unit_id: last_seen}
        self.rfss_id = 0
        self.site_id = 0
        self.system_id = 0
        self.phase = 1
        self.mfid = 0x00
        self.trunking_type = 'P25_PHASE1'
        self.adjacent_sites = []
        self.first_seen = datetime.utcnow().isoformat()
        self.last_seen = self.first_seen
        self.frame_count = 0
        self.rssi_samples = []
        self.is_encrypted = False
        self.encryption_algos = set()

    @property
    def avg_rssi(self):
        """Average RSSI from all samples."""
        if not self.rssi_samples:
            return None
        return round(
            sum(self.rssi_samples) /
            len(self.rssi_samples), 1
        )

    def update(self, frame):
        """
        Update system data from a new decoded frame.

        Args:
            frame: P25Frame instance
        """
        self.last_seen = frame.timestamp
        self.frame_count += 1

        if frame.rssi is not None:
            self.rssi_samples.append(frame.rssi)
            # Keep last 100 RSSI samples
            if len(self.rssi_samples) > 100:
                self.rssi_samples.pop(0)

        if frame.talkgroup:
            self.talkgroups[frame.talkgroup] = (
                frame.timestamp
            )

        if frame.source_unit:
            self.unit_ids[frame.source_unit] = (
                frame.timestamp
            )

        if frame.rfss_id:
            self.rfss_id = frame.rfss_id
        if frame.site_id:
            self.site_id = frame.site_id
        if frame.system_id:
            self.system_id = frame.system_id
        if frame.phase:
            self.phase = frame.phase
        if frame.mfid:
            self.mfid = frame.mfid

        if frame.is_encrypted:
            self.is_encrypted = True
            if frame.encryption_algo:
                self.encryption_algos.add(
                    frame.encryption_algo
                )

        if frame.granted_channel:
            self.voice_channels.add(
                frame.granted_channel
            )

    def to_dict(self):
        """Serialise to dictionary for API response."""
        from plugins.implementations.p25survey\
            .p25_constants import (
            TRUNKING_TYPES, MFID, ENCRYPTION_ALGOS
        )

        tt = TRUNKING_TYPES.get(
            self.trunking_type, {}
        )
        mfid_name = MFID.get(self.mfid, 'Unknown')

        enc_names = [
            ENCRYPTION_ALGOS.get(a, f'0x{a:02X}')
            for a in self.encryption_algos
        ]

        return {
            'nac': f'0x{self.nac:03X}',
            'nac_int': self.nac,
            'nac_special': NAC_SPECIAL.get(self.nac, ''),
            'control_channel': self.control_channel,
            'voice_channels': sorted(
                list(self.voice_channels)
            ),
            'talkgroup_count': len(self.talkgroups),
            'talkgroups': sorted(self.talkgroups.keys()),
            'unit_count': len(self.unit_ids),
            'rfss_id': self.rfss_id,
            'site_id': self.site_id,
            'system_id': self.system_id,
            'phase': self.phase,
            'mfid': f'0x{self.mfid:02X}',
            'mfid_name': mfid_name,
            'trunking_type': self.trunking_type,
            'trunking_name': tt.get('name', ''),
            'trunking_color': tt.get('color', 'secondary'),
            'adjacent_sites': self.adjacent_sites,
            'first_seen': self.first_seen,
            'last_seen': self.last_seen,
            'frame_count': self.frame_count,
            'avg_rssi': self.avg_rssi,
            'is_encrypted': self.is_encrypted,
            'encryption_algos': enc_names,
        }


# Survey timing (seconds)
SURVEY_TUNE_TIMEOUT = 6.0    # longest wait for the SDR to tune
SURVEY_VOICE_HOLD = 2.0      # stay this long after the last voice
SURVEY_MAX_HOLD = 30.0       # longest stay on a busy channel
SURVEY_MAX_FAILURES = 5      # failed tunes in a row before stopping


class P25SurveyEngine:
    """
    P25 Survey and decode engine.

    Manages RTL-SDR/radio interface, OP25/DSD decoder
    process, survey scanning, and frame parsing.
    """

    def __init__(self, config):
        """Initialise P25 Survey engine."""
        self.config = config

        self._sdr_process = None
        self._decoder_process = None
        self._process_lock = threading.Lock()
        self._parser_thread = None

        # Set once the SDR reports that it is tuned
        self._sdr_ready = threading.Event()
        self._sdr_message = ''

        # Replaced at every start, so threads left over from an
        # earlier run cannot carry on in the next one
        self._stop_event = threading.Event()

        self._running = False
        self._scan_state = 'IDLE'
        self._source = config.get('source', 'sdr')

        # Current channel with all required keys
        # Default: Canada Wide TG302 on TS1
        self._channel = {
            'frequency': float(
                config.get('center_frequency_mhz', 851.0)
            ),
            'nac': 0,
            'phase': int(config.get('phase', 1)),
            'mode': config.get(
                'scan_mode', 'conventional'
            ),
            'talkgroup': int(
                config.get('talkgroup', 302)   # Canada Wide
            ),
            'timeslot': int(
                config.get('timeslot', 1)      # TS1
            ),
            'source': config.get('source', 'sdr'),
        }

        # The channel frequency changes during a survey. This is
        # the user's own setting, restored when it stops.
        self._center_frequency = self._channel['frequency']

        # Parse NAC from config string or int
        raw_nac = config.get('nac', '0')
        try:
            if isinstance(raw_nac, str):
                clean = (
                    raw_nac.strip()
                    .lstrip('0x')
                    .lstrip('0X')
                )
                self._channel['nac'] = (
                    int(clean, 16) if clean else 0
                )
            else:
                self._channel['nac'] = int(raw_nac or 0)
        except (ValueError, TypeError):
            self._channel['nac'] = 0

        # Frame history
        self._frames = deque(maxlen=300)
        self._frames_lock = threading.Lock()

        # Discovered systems
        self._systems = {}
        self._systems_lock = threading.Lock()

        # Active call
        self._active_call = None
        self._active_call_lock = threading.Lock()

        # Survey frequencies
        self._survey_freqs = self._clean_frequencies(
            config.get('survey_frequencies', [])
        )
        self._survey_index = 0
        self._survey_thread = None
        self._last_voice = 0.0

        # Log buffer
        self._logs = []
        self._log_lock = threading.Lock()
        self._max_logs = 500

        # Statistics
        self._stats = {
            'frames_decoded': 0,
            'voice_frames': 0,
            'tsbk_frames': 0,
            'data_frames': 0,
            'errors': 0,
            'systems_found': 0,
            'talkgroups_heard': set(),
            'units_heard': set(),
            'ber_avg': 0.0,
            'last_rssi': None,
            'active_since': None,
        }

        # Encryption algorithm of the current call. DSD prints
        # it on its own line, not with the voice frames.
        self._call_algorithm = None

        self._decoder_name = None
        self._decoder_path = None
        self._find_decoder()

    def _find_decoder(self):
        """Find available P25 decoder."""
        # Look for OP25 rx.py
        op25_paths = [
            '/usr/local/src/op25/op25/'
            'gr-op25-repeater/apps/rx.py',
            '/opt/op25/op25/gr-op25-repeater/apps/rx.py',
            os.path.expanduser(
                '~/op25/op25/gr-op25-repeater/apps/rx.py'
            ),
        ]
        for path in op25_paths:
            if os.path.exists(path):
                self._decoder_name = 'op25'
                self._decoder_path = path
                self._add_log(
                    f"[P25][ENGINE] OP25 decoder found: {path}"
                )
                return

        # Fallback to DSD
        dsd = shutil.which('dsd')
        if dsd:
            self._decoder_name = 'dsd'
            self._decoder_path = dsd
            self._add_log(
                f"[P25][ENGINE] DSD decoder found: {dsd}"
            )
            return

        self._add_log(
            "[P25][ENGINE] No P25 decoder found — demo mode. "
            "Install OP25: github.com/boatbod/op25",
            'warning'
        )

    def _add_log(self, message, level='info'):
        """Add entry to log buffer."""
        with self._log_lock:
            self._logs.append({
                'timestamp': datetime.utcnow().isoformat(),
                'level': level,
                'message': str(message)
            })
            if len(self._logs) > self._max_logs:
                self._logs = self._logs[-self._max_logs:]

    def get_logs(self, limit=100):
        """Get recent log entries."""
        with self._log_lock:
            return list(reversed(self._logs[-limit:]))

    # ----------------------------------------------------------
    # Receive / scan control
    # ----------------------------------------------------------

    def start_receive(self):
        """
        Start P25 receive/survey.

        Returns:
            tuple: (success: bool, message: str)
        """
        if self._running:
            return False, "Already running"

        self._running = True
        self._stop_event = threading.Event()
        self._call_algorithm = None
        self._scan_state = 'SCANNING'
        self._stats['active_since'] = (
            datetime.utcnow().isoformat()
        )

        mode = self._channel.get('mode', 'conventional')
        survey = False
        if mode == 'survey':
            if self._source != 'sdr':
                self._add_log(
                    "[P25][ENGINE] Survey needs the SDR: the "
                    "radio input cannot be retuned from here",
                    'warning'
                )
            elif not self._survey_freqs:
                self._add_log(
                    "[P25][ENGINE] No survey frequencies configured",
                    'warning'
                )
            else:
                survey = True
                self._survey_index = 0
                self._channel['frequency'] = self._survey_freqs[0]

        self._add_log(
            f"Starting P25 receive | "
            f"Mode: {mode} | "
            f"Source: {self._source} | "
            f"Freq: "
            f"{self._channel['frequency']:.4f} MHz"
        )

        if self._source == 'sdr':
            success, msg = self._start_sdr_pipeline()
        else:
            success, msg = self._start_radio_receive()

        if not success:
            self._stop_event.set()
            self._running = False
            self._scan_state = 'IDLE'
            self._channel['frequency'] = self._center_frequency
            return False, msg

        # Without a receive process this is demo mode, which has
        # nothing to retune
        if survey and self._decoder_process:
            self._start_survey_scanner()
            msg = (
                f"[P25][ENGINE] Surveying "
                f"{len(self._survey_freqs)} frequencies"
            )
        elif mode == 'survey' and not survey:
            msg += (
                " (not scanning: survey needs the SDR source "
                "and a frequency list)"
            )

        return success, msg

    def _build_dsd_command(self):
        """
        Build the DSD command line for P25 Phase 1.

        Input is raw 48 kHz 16-bit mono audio on stdin. Frame
        info is printed on stdout, so DSD must not be given -q,
        which hides it. DSD does not decode Phase 2.

        Returns:
            list: Command and arguments
        """
        cmd = [
            self._decoder_path,
            '-f1',          # P25 Phase 1 (-fp is ProVoice)
            '-pe',          # print encryption details
            '-i', '-',      # stdin
            '-o', '-',      # same as input: no output device
            '-n',           # no audio output
        ]

        # DSD never flushes stdout, so without line buffering
        # frames arrive in delayed blocks when piped
        stdbuf = shutil.which('stdbuf')
        if stdbuf:
            cmd = [stdbuf, '-oL'] + cmd

        return cmd

    def _start_sdr_pipeline(self):
        """
        Start RTL-SDR -> OP25/DSD decoder pipeline.

        Returns:
            tuple: (success: bool, message: str)
        """
        with self._process_lock:
            rtl_fm = shutil.which('rtl_fm')
            if not rtl_fm:
                self._add_log(
                    "rtl_fm not found — demo mode",
                    'warning'
                )
                self._start_mock_receive()
                return True, "Demo mode (no RTL-SDR)"

            if not self._decoder_name:
                self._add_log(
                    "No P25 decoder — demo mode",
                    'warning'
                )
                self._start_mock_receive()
                return True, "Demo mode (no decoder)"

            # Only one plugin can use the SDR at a time
            claimed, reason = get_device_manager().claim(
                'sdr', 'P25Survey', self.stop_receive
            )
            if not claimed:
                self._add_log(f"[P25][ENGINE] {reason}", 'warning')
                return False, reason

            try:
                self._open_sdr()
                self._add_log(
                    f"[P25][ENGINE] ✓ SDR pipeline started: "
                    f"{self._channel['frequency']:.4f} MHz"
                )
                return True, (
                    f"[P25][ENGINE] Receiving on "
                    f"{self._channel['frequency']:.4f} MHz"
                )

            except Exception as e:
                self._add_log(
                    f"[P25][ENGINE] SDR start error: {e}", 'error'
                )
                self._stop_pipeline()
                get_device_manager().release('sdr', 'P25Survey')
                self._start_mock_receive()
                return True, f"[P25][ENGINE] Error — demo mode"

    def _open_sdr(self):
        """
        Start the SDR and decoder on the current frequency.

        The caller must hold the process lock.
        """
        freq_hz = int(round(self._channel['frequency'] * 1e6))
        gain = self.config.get('sdr_gain', 40)
        device = self.config.get('sdr_device_index', 0)

        self._sdr_ready.clear()
        self._sdr_message = ''

        if self._decoder_name == 'op25':
            # OP25 handles RTL-SDR directly
            cmd = [
                'python3',
                self._decoder_path,
                '--args',
                f'rtl={device}',
                '--gains',
                f'lna:{gain}',
                '-f', str(freq_hz),
                '-q', '-v', '1',
                '-T', 'trunk.tsv',
                '-l',
                f'http:0.0.0.0:'
                f'{self.config.get("op25_port", 8080)}',
            ]

            self._decoder_process = (
                subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    cwd=os.path.dirname(
                        self._decoder_path
                    )
                )
            )

        else:
            # rtl_fm -> dsd pipeline
            # DSD expects 48 kHz 16-bit mono on stdin
            rtl_cmd = [
                'rtl_fm',
                '-f', str(freq_hz),
                '-M', 'fm',
                '-s', '48000',
                '-g', str(gain),
                '-d', str(device),
                '-'
            ]
            dsd_cmd = self._build_dsd_command()

            self._sdr_process = subprocess.Popen(
                rtl_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            self._watch_sdr(self._sdr_process)
            self._decoder_process = (
                subprocess.Popen(
                    dsd_cmd,
                    stdin=(
                        self._sdr_process.stdout
                    ),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1
                )
            )
            # Only the decoder should hold the read end, so that
            # rtl_fm notices if the decoder exits
            self._sdr_process.stdout.close()

        self._start_output_parser()

    def _watch_sdr(self, process):
        """
        Follow rtl_fm's messages to see when it is tuned.

        Args:
            process: Running rtl_fm process
        """
        def watch_loop():
            for raw in process.stderr:
                if process is not self._sdr_process:
                    continue
                line = raw.decode(errors='replace').strip()
                if line.startswith('Output at'):
                    self._sdr_ready.set()
                elif line:
                    self._sdr_message = line
            process.stderr.close()

        threading.Thread(
            target=watch_loop,
            daemon=True,
            name='p25-sdr-watch'
        ).start()

    def _stop_pipeline(self):
        """
        Stop the SDR and decoder and wait for both to finish.

        The caller must hold the process lock. The SDR goes first,
        while the decoder still reads from it, so that it can exit
        cleanly and release the device.
        """
        for proc in (self._sdr_process, self._decoder_process):
            if not proc:
                continue
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass

        # Output still queued belongs to the old frequency
        parser = self._parser_thread
        if parser and parser is not threading.current_thread():
            parser.join(timeout=2)

        self._parser_thread = None
        self._decoder_process = None
        self._sdr_process = None

    def _start_radio_receive(self):
        """
        Start receive via radio audio input.

        Returns:
            tuple: (success: bool, message: str)
        """
        self._add_log("[P25][ENGINE] Starting radio audio receive...")

        if not self._decoder_name:
            self._start_mock_receive()
            return True, "[P25][ENGINE] Radio receive — demo mode"

        try:
            audio_dev = self.config.get(
                'radio_audio_device', None
            )

            if audio_dev and shutil.which('arecord'):
                arecord_cmd = [
                    'arecord',
                    '-D', audio_dev,
                    '-r', '48000',
                    '-f', 'S16_LE',
                    '-c', '1',
                    '-t', 'raw',
                    '-'
                ]

                dsd_cmd = self._build_dsd_command()

                self._sdr_process = subprocess.Popen(
                    arecord_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL
                )
                self._decoder_process = subprocess.Popen(
                    dsd_cmd,
                    stdin=self._sdr_process.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1
                )

                self._start_output_parser()
                return True, "[P25][ENGINE] Radio audio receive started"

            else:
                self._start_mock_receive()
                return True, "[P25][ENGINE] Radio receive — demo mode"

        except Exception as e:
            self._add_log(
                f"[P25][ENGINE] Radio receive error: {e}", 'error'
            )
            self._start_mock_receive()
            return True, "[P25][ENGINE] Error — demo mode"

    def _start_mock_receive(self):
        """
        Start mock P25 receive for demo/testing.

        Generates synthetic P25 frames to demonstrate
        all plugin features without real hardware.
        """
        self._add_log(
            "[P25][ENGINE] Demo mode: generating synthetic P25 frames"
        )

        stop = self._stop_event

        def mock_loop():
            import random

            # Synthetic P25 systems
            mock_systems = [
                {
                    'nac': 0x293,
                    'freq': self._channel['frequency'],
                    'type': 'P25_PHASE1',
                    'rfss': 1, 'site': 1,
                    'system_id': 0x001,
                    'tgs': [1, 2, 100, 200, 9999],
                },
                {
                    'nac': 0x580,
                    'freq': (
                        self._channel['frequency'] + 0.5
                    ),
                    'type': 'P25_PHASE2',
                    'rfss': 2, 'site': 3,
                    'system_id': 0x002,
                    'tgs': [10, 20, 30, 500],
                },
            ]

            unit_counter = 3000000

            while not stop.is_set():
                time.sleep(random.uniform(1.5, 4.0))
                if stop.is_set():
                    break

                sys = random.choice(mock_systems)
                tg = random.choice(sys['tgs'])
                unit = random.randint(3000001, 3999999)

                # TSBK frame (channel grant)
                tsbk = P25Frame()
                tsbk.frequency = sys['freq']
                tsbk.nac = sys['nac']
                tsbk.duid = 0x7
                tsbk.duid_name = 'TSBK'
                tsbk.is_tsbk = True
                tsbk.tsbk_opcode = 0x00
                tsbk.talkgroup = tg
                tsbk.source_unit = unit
                tsbk.rfss_id = sys['rfss']
                tsbk.site_id = sys['site']
                tsbk.system_id = sys['system_id']
                tsbk.granted_tg = tg
                tsbk.granted_channel = random.randint(
                    1, 100
                )
                tsbk.rssi = round(
                    random.uniform(-105, -65), 1
                )
                tsbk.ber = round(
                    random.uniform(0, 3), 2
                )
                tsbk.phase = (
                    1 if sys['type'] == 'P25_PHASE1'
                    else 2
                )
                tsbk.is_encrypted = random.random() < 0.15
                if tsbk.is_encrypted:
                    tsbk.encryption_algo = random.choice(
                        [0x81, 0x84, 0xAA]
                    )

                self._process_frame(tsbk)

                # Voice frames
                voice_dur = random.uniform(2, 10)
                start = time.time()
                seq = 0

                while (
                    time.time() - start < voice_dur
                    and not stop.is_set()
                ):
                    vf = P25Frame()
                    vf.frequency = sys['freq']
                    vf.nac = sys['nac']
                    vf.duid = random.choice([0x5, 0xA])
                    vf.duid_name = (
                        'LDU1' if vf.duid == 0x5
                        else 'LDU2'
                    )
                    vf.is_voice = True
                    vf.talkgroup = tg
                    vf.source_unit = unit
                    vf.rssi = tsbk.rssi + random.uniform(
                        -5, 5
                    )
                    vf.ber = max(
                        0,
                        tsbk.ber + random.uniform(
                            -1, 1
                        )
                    )
                    vf.phase = tsbk.phase
                    vf.is_encrypted = tsbk.is_encrypted
                    vf.encryption_algo = (
                        tsbk.encryption_algo
                    )

                    self._process_frame(vf)
                    time.sleep(0.18)  # ~180ms per LDU

                # Terminator
                tdu = P25Frame()
                tdu.frequency = sys['freq']
                tdu.nac = sys['nac']
                tdu.duid = 0xF
                tdu.duid_name = 'TDULC'
                tdu.talkgroup = tg
                tdu.source_unit = unit
                self._process_frame(tdu)

        thread = threading.Thread(
            target=mock_loop,
            daemon=True,
            name='p25-mock'
        )
        thread.start()

    def _start_output_parser(self):
        """Start thread to parse decoder text output."""
        if not self._decoder_process:
            return

        process = self._decoder_process
        stop = self._stop_event

        def parse_loop():
            try:
                for line in process.stdout:
                    if stop.is_set():
                        break
                    line = line.strip()
                    if line:
                        self._parse_decoder_output(line)
            except Exception as e:
                self._add_log(
                    f"Parser error: {e}", 'error'
                )

        self._parser_thread = threading.Thread(
            target=parse_loop,
            daemon=True,
            name='p25-parser'
        )
        self._parser_thread.start()

    def _parse_decoder_output(self, line):
        """
        Parse a line of OP25 or DSD decoder output.

        OP25 outputs JSON on its HTTP interface.
        DSD outputs text descriptions.

        Args:
            line: Output line from decoder
        """
        frame = P25Frame()
        line_upper = line.upper()

        # Try JSON first (OP25 style)
        if line.startswith('{'):
            try:
                data = json.loads(line)
                frame.nac = int(
                    data.get('nac', 0), 16
                ) if isinstance(
                    data.get('nac'), str
                ) else data.get('nac', 0)
                frame.talkgroup = data.get(
                    'tgid', 0
                )
                frame.source_unit = data.get(
                    'srcaddr', 0
                )
                frame.duid_name = data.get(
                    'duid', ''
                )
                frame.is_voice = (
                    frame.duid_name in ('LDU1', 'LDU2')
                )
                frame.is_tsbk = (
                    frame.duid_name == 'TSBK'
                )
                frame.frequency = (
                    self._channel['frequency']
                )
                if frame.talkgroup or frame.nac:
                    self._process_frame(frame)
                return
            except (json.JSONDecodeError, ValueError):
                pass

        if self._decoder_name == 'dsd':
            self._parse_dsd_output(line)
            return

        # Parse other text output
        nac_m = re.search(
            r'NAC[:\s]([0-9A-Fa-f]+)', line
        )
        if nac_m:
            try:
                frame.nac = int(nac_m.group(1), 16)
            except ValueError:
                pass

        tg_m = re.search(r'TG[:\s](\d+)', line)
        if tg_m:
            frame.talkgroup = int(tg_m.group(1))

        src_m = re.search(r'SRC[:\s](\d+)', line)
        if src_m:
            frame.source_unit = int(src_m.group(1))

        frame.frequency = self._channel['frequency']

        ber_m = re.search(r'BER[:\s]([\d.]+)', line)
        if ber_m:
            frame.ber = float(ber_m.group(1))

        rssi_m = re.search(
            r'RSSI[:\s](-?\d+)', line
        )
        if rssi_m:
            frame.rssi = int(rssi_m.group(1))

        if 'LDU1' in line_upper:
            frame.duid = 0x5
            frame.duid_name = 'LDU1'
            frame.is_voice = True
        elif 'LDU2' in line_upper:
            frame.duid = 0xA
            frame.duid_name = 'LDU2'
            frame.is_voice = True
        elif 'TSBK' in line_upper:
            frame.duid = 0x7
            frame.duid_name = 'TSBK'
            frame.is_tsbk = True
        elif 'TDU' in line_upper:
            frame.duid = 0x3
            frame.duid_name = 'TDU'
        elif 'HDU' in line_upper:
            frame.duid = 0x0
            frame.duid_name = 'HDU'

        if 'ENCR' in line_upper or 'ENCRYPTED' in line_upper:
            frame.is_encrypted = True

        if frame.nac or frame.talkgroup or frame.is_voice:
            self._process_frame(frame)
        else:
            self._add_log(f"OP25: {line[:80]}")

    def _parse_dsd_output(self, line):
        """
        Parse a line of DSD output.

        Frames look like this, with 0 for unknown values:
            Sync:  +P25p1     mod: C4FM inlvl: 37% nac:  293
            src:  1234567 tg:   100  LDU1  e:

        Encryption details follow on a line of their own:
            mi: 0011... algid: $84 kid: $1234

        Args:
            line: Output line from DSD
        """
        algorithm = re.search(
            r'algid: \$([0-9a-f]+) kid: \$([0-9a-f]+)', line
        )
        if algorithm:
            # Unknown values are most likely reception errors
            value = int(algorithm.group(1), 16)
            if value in ENCRYPTION_ALGOS:
                self._call_algorithm = value
            return

        # "(LDU1)" in brackets is DSD's guess after it failed to
        # verify the frame header. The NAC is unreliable then.
        match = re.search(
            r'^Sync:.*?(?:nac: +([0-9A-F]+) )?src: +(\d+) '
            r'tg: +(\d+) +(\(?)(?:Ignoring )?'
            r'(HDU|LDU1|LDU2|TDULC|TDU|TSDU|PDU)\b',
            line
        )
        if not match:
            self._add_log(f"[P25] DSD: {line[:80]}")
            return

        nac, source, talkgroup, guessed, unit = match.groups()

        frame = P25Frame()
        frame.frequency = self._channel['frequency']
        if nac and not guessed:
            frame.nac = int(nac, 16)
        frame.source_unit = int(source)
        frame.talkgroup = int(talkgroup)

        # DSD calls trunking blocks TSDU, the plugin TSBK
        frame.duid_name = 'TSBK' if unit == 'TSDU' else unit
        frame.duid = {
            'HDU': 0x0, 'TDU': 0x3, 'LDU1': 0x5, 'TSBK': 0x7,
            'LDU2': 0xA, 'PDU': 0xC, 'TDULC': 0xF
        }[frame.duid_name]
        frame.is_voice = unit in ('LDU1', 'LDU2')
        frame.is_tsbk = unit == 'TSDU'
        frame.is_data = unit == 'PDU'

        if unit in ('HDU', 'TDU', 'TDULC'):
            self._call_algorithm = None
        elif frame.is_voice and \
                self._call_algorithm not in (None, 0x00, 0x80):
            # 0x80 (or 0x00) means unencrypted
            frame.encryption_algo = self._call_algorithm
            frame.is_encrypted = True

        self._process_frame(frame)

    def _process_frame(self, frame):
        """
        Process a decoded P25 frame.

        Updates statistics, system registry,
        active call, and triggers callbacks.

        Args:
            frame: Decoded P25Frame instance
        """
        self._stats['frames_decoded'] += 1

        if frame.is_voice:
            self._last_voice = time.monotonic()
            self._stats['voice_frames'] += 1
        if frame.is_tsbk:
            self._stats['tsbk_frames'] += 1
        if frame.is_data:
            self._stats['data_frames'] += 1

        if frame.rssi is not None:
            self._stats['last_rssi'] = frame.rssi

        if frame.ber is not None:
            cur = self._stats['ber_avg'] or 0.0
            self._stats['ber_avg'] = round(
                0.9 * cur + 0.1 * frame.ber, 3
            )

        if frame.talkgroup:
            self._stats['talkgroups_heard'].add(
                frame.talkgroup
            )

        if frame.source_unit:
            self._stats['units_heard'].add(
                frame.source_unit
            )

        # Update or create system record
        if frame.nac:
            with self._systems_lock:
                if frame.nac not in self._systems:
                    sys = P25System(
                        frame.nac, frame.frequency
                    )
                    self._systems[frame.nac] = sys
                    self._stats['systems_found'] = (
                        len(self._systems)
                    )
                    self._add_log(
                        f"New P25 system found: "
                        f"NAC=0x{frame.nac:03X} "
                        f"@ {frame.frequency:.4f} MHz"
                    )

                self._systems[frame.nac].update(frame)

        # Update active call
        with self._active_call_lock:
            if frame.is_voice and frame.talkgroup:
                self._active_call = frame.to_dict()
                self._scan_state = 'DECODING'
            elif frame.duid_name in ('TDU', 'TDULC'):
                self._active_call = None
                self._scan_state = (
                    'SCANNING' if self._running
                    else 'IDLE'
                )

        # Add to frame history
        with self._frames_lock:
            self._frames.appendleft(frame.to_dict())

    def _start_survey_scanner(self):
        """
        Start the frequency survey scanner thread.

        The receiver is already on the first frequency.
        """
        stop = self._stop_event

        def scan_loop():
            self._add_log(
                f"Survey scan started: "
                f"{len(self._survey_freqs)} frequencies, "
                f"{self.config.get('dwell_time_ms', 1000)}ms dwell"
            )
            failures = 0

            while not stop.is_set():
                if self._survey_dwell(stop):
                    failures = 0
                elif not stop.is_set():
                    failures += 1
                    reason = self._sdr_message or 'no response'
                    self._add_log(
                        f"Survey: could not receive on "
                        f"{self._channel['frequency']:.4f} MHz: "
                        f"{reason}", 'error'
                    )
                    if failures >= SURVEY_MAX_FAILURES:
                        self._add_log(
                            "Survey stopped: the SDR is not "
                            "working", 'error'
                        )
                        self._stop_run(stop)
                        return
                    stop.wait(1)

                self._survey_next(stop)

        self._survey_thread = threading.Thread(
            target=scan_loop,
            daemon=True,
            name='p25-survey-scan'
        )
        self._survey_thread.start()

    def _survey_dwell(self, stop):
        """
        Listen on the current survey frequency.

        The dwell time starts once the SDR is tuned. While voice
        is being received the stay is extended.

        Args:
            stop: Stop event of this run

        Returns:
            bool: False if the SDR or decoder is not working
        """
        def alive():
            sdr, decoder = self._sdr_process, self._decoder_process
            return bool(
                decoder and decoder.poll() is None
                and (sdr is None or sdr.poll() is None)
            )

        # OP25 drives the SDR itself and has no tuned message
        if self._sdr_process:
            deadline = time.monotonic() + SURVEY_TUNE_TIMEOUT
            while not self._sdr_ready.wait(0.05):
                if stop.is_set():
                    return True
                if not alive() or time.monotonic() > deadline:
                    return False

        start = time.monotonic()
        dwell = self.config.get('dwell_time_ms', 1000) / 1000.0

        while not stop.wait(0.05):
            if not alive():
                return False
            now = time.monotonic()
            if now - start < dwell:
                continue
            if (
                now - self._last_voice >= SURVEY_VOICE_HOLD
                or now - start >= max(dwell, SURVEY_MAX_HOLD)
            ):
                break

        return True

    def _survey_next(self, stop):
        """
        Retune to the next survey frequency.

        rtl_fm cannot be retuned while it runs, so it is restarted
        together with the decoder.

        Args:
            stop: Stop event of this run
        """
        with self._process_lock:
            if stop.is_set():
                return

            # The list can be edited while the survey runs
            freqs = self._survey_freqs
            if not freqs:
                return
            self._survey_index = (
                self._survey_index + 1
            ) % len(freqs)
            freq = freqs[self._survey_index]

            working = all(
                proc is None or proc.poll() is None
                for proc in (
                    self._sdr_process, self._decoder_process
                )
            ) and self._decoder_process
            if freq == self._channel['frequency'] and working:
                return

            self._stop_pipeline()

            # A call on the old frequency is over for us
            with self._active_call_lock:
                self._active_call = None
            self._call_algorithm = None
            self._last_voice = 0.0
            self._scan_state = 'SCANNING'

            self._channel['frequency'] = freq
            try:
                self._open_sdr()
            except Exception as e:
                self._sdr_message = str(e)

    def stop_receive(self):
        """Stop all receive processes."""
        self._stop_run(self._stop_event)

    def _stop_run(self, stop):
        """
        Stop a run, unless a newer one has replaced it.

        Args:
            stop: Stop event of the run
        """
        stop.set()

        with self._process_lock:
            if stop is not self._stop_event:
                return

            self._running = False
            self._scan_state = 'IDLE'
            self._stop_pipeline()
            get_device_manager().release('sdr', 'P25Survey')
            self._channel['frequency'] = self._center_frequency

            with self._active_call_lock:
                self._active_call = None

        self._add_log("[P25][ENGINE] P25 receive stopped")

    # ----------------------------------------------------------
    # Channel control
    # ----------------------------------------------------------
    def set_frequency(self, freq_mhz):
        """Set receive frequency."""
        try:
            self._center_frequency = float(freq_mhz)
        except (TypeError, ValueError):
            pass
        self._add_log(
            f"Frequency: {self._center_frequency:.4f} MHz"
        )
        if self._running:
            self.stop_receive()
            time.sleep(0.5)
            self.start_receive()
        else:
            self._channel['frequency'] = self._center_frequency

    def set_source(self, source):
        """
        Switch receive source.

        Returns:
            tuple: (success: bool, message: str)
        """
        if source not in ('sdr', 'radio'):
            return False, "Invalid source"
        was_running = self._running
        if was_running:
            self.stop_receive()
        self._source = source
        self._channel['source'] = source
        if was_running:
            return self.start_receive()
        return True, f"Source: {source}"

    def set_nac(self, nac):
        """Set NAC filter — always stores as int."""
        try:
            if isinstance(nac, str):
                clean = nac.strip().lstrip('0x')
                self._channel['nac'] = (
                    int(clean, 16) if clean else 0
                )
            else:
                self._channel['nac'] = int(nac or 0)
            self._add_log(
                f"NAC: 0x{self._channel['nac']:03X}"
            )
        except (ValueError, TypeError) as e:
            self._add_log(
                f"Invalid NAC '{nac}': {e}", 'warning'
            )
            self._channel['nac'] = 0

    def set_scan_mode(self, mode):
        """Set scan mode, restarting the receiver if needed."""
        changed = mode != self._channel.get('mode')
        self._channel['mode'] = mode
        self._add_log(f"Scan mode: {mode}")
        if changed and self._running:
            self.stop_receive()
            time.sleep(0.5)
            self.start_receive()

    def set_talkgroup(self, tg):
        """Set active talkgroup."""
        try:
            self._channel['talkgroup'] = int(tg or 0)
            self._add_log(
                f"Talkgroup: {self._channel['talkgroup']}"
            )
        except (TypeError, ValueError):
            self._channel['talkgroup'] = 0

    @staticmethod
    def _clean_frequencies(freq_list):
        """
        Convert to MHz values, dropping any no SDR could tune.

        Args:
            freq_list: Frequencies in MHz

        Returns:
            list: Usable frequencies
        """
        freqs = []
        for value in freq_list or []:
            try:
                freq = float(value)
            except (TypeError, ValueError):
                continue
            if 0 < freq < 2200:
                freqs.append(freq)
        return freqs

    def update_survey_frequencies(self, freq_list):
        """Update the survey frequency list."""
        self._survey_freqs = self._clean_frequencies(freq_list)
        self._add_log(
            f"Survey list: "
            f"{len(self._survey_freqs)} frequencies"
        )

    def clear_systems(self):
        """Clear discovered systems."""
        with self._systems_lock:
            self._systems.clear()
        self._stats['systems_found'] = 0
        self._add_log("[P25][ENGINE] Systems list cleared")

    # ----------------------------------------------------------
    # Status and data retrieval
    # ----------------------------------------------------------

    def get_status(self):
        """
        Get comprehensive engine status.

        Uses .get() with defaults throughout so missing
        keys in _channel never cause KeyError.

        Returns:
            dict: Current status information
        """
        with self._active_call_lock:
            active = (
                dict(self._active_call)
                if self._active_call else None
            )

        # Get talkgroup safely
        tg = self._channel.get('talkgroup', 0)
        tg_name = COMMON_TALKGROUPS.get(tg, '')

        # Get NAC safely and format as hex
        raw_nac = self._channel.get('nac', 0)
        try:
            if isinstance(raw_nac, str):
                clean = raw_nac.strip().lstrip('0x')
                nac_int = (
                    int(clean, 16) if clean else 0
                )
            else:
                nac_int = int(raw_nac or 0)
        except (TypeError, ValueError):
            nac_int = 0

        decoder_info = {
            'name': self._decoder_name or 'None',
            'path': self._decoder_path or '',
            'available': (
                self._decoder_name is not None
            ),
        }

        tgs = self._stats.get('talkgroups_heard', set())
        units = self._stats.get('units_heard', set())

        return {
            'running': self._running,
            'scan_state': self._scan_state,
            'source': self._source,
            'frequency': self._channel.get(
                'frequency', 851.0
            ),
            'nac': f'0x{nac_int:03X}',
            'nac_int': nac_int,
            'phase': self._channel.get('phase', 1),
            'scan_mode': self._channel.get(
                'mode', 'conventional'
            ),
            'talkgroup': tg,
            'talkgroup_name': tg_name,
            'active_call': active,
            'rssi': self._stats.get('last_rssi'),
            'ber_avg': self._stats.get('ber_avg', 0.0),
            'stats': {
                'frames_decoded': self._stats.get(
                    'frames_decoded', 0
                ),
                'voice_frames': self._stats.get(
                    'voice_frames', 0
                ),
                'tsbk_frames': self._stats.get(
                    'tsbk_frames', 0
                ),
                'data_frames': self._stats.get(
                    'data_frames', 0
                ),
                'systems_found': self._stats.get(
                    'systems_found', 0
                ),
                'talkgroups_heard': len(tgs),
                'units_heard': len(units),
                'ber_avg': self._stats.get(
                    'ber_avg', 0.0
                ),
                'active_since': self._stats.get(
                    'active_since'
                ),
            },
            'decoder': decoder_info,
            'survey_freq_count': len(
                self._survey_freqs
            ),
            'survey_index': self._survey_index,
            'last_update': datetime.utcnow().isoformat(),
        }
    
    def get_frames(self, limit=50, nac_filter=None):
        """Get recent decoded frames."""
        with self._frames_lock:
            frames = list(self._frames)

        if nac_filter is not None:
            frames = [
                f for f in frames
                if f.get('nac_int') == nac_filter
            ]

        return frames[:limit]

    def get_systems(self):
        """Get all discovered P25 systems."""
        with self._systems_lock:
            return [
                s.to_dict()
                for s in self._systems.values()
            ]

    def get_active_call(self):
        """Get current active call."""
        with self._active_call_lock:
            return (
                dict(self._active_call)
                if self._active_call else None
            )
