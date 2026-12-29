"""
SatDump Process Manager
========================
Manages SatDump process lifecycle, configuration,
and coordinates between pipeline and data monitoring.

SatDump can run in two modes:
    1. GUI mode (satdump-ui): Full graphical interface
    2. CLI mode (satdump): Command-line pipeline execution

This manager handles both modes and provides:
    - Process start/stop/monitor
    - Pipeline execution management
    - Configuration file management
    - Product monitoring coordination
    - Status tracking

SatDump Configuration:
    ~/.config/satdump/settings.json  - Application settings
    ~/.config/satdump/pipelines/     - Custom pipelines

Reference:
    https://github.com/SatDump/SatDump
    https://docs.satdump.org/
"""

import os
import json
import re
import shlex
import shutil
import threading
import subprocess
import time
from datetime import datetime

from devices.device_manager import get_device_manager

from plugins.implementations.satdump.pipeline_manager import (
    PipelineManager
)
from plugins.implementations.satdump.data_monitor import (
    SatDumpDataMonitor
)


class SatDumpManager:
    """
    Manages SatDump operations and lifecycle.

    Coordinates processes, pipelines, data monitoring,
    and provides a unified interface for the plugin.
    """

    # How long to wait for a new pipeline to open the SDR. The
    # first run is slower because it downloads orbit data.
    START_CHECK_SECONDS = 20

    def __init__(self, config_dir, binary_path=None):
        """
        Initialize SatDump manager.

        Args:
            config_dir: Plugin data directory
            binary_path: Path to satdump binary
        """
        self.config_dir = config_dir
        self.binary_path = (
            binary_path or
            shutil.which('satdump') or
            '/usr/local/bin/satdump'
        )
        self.ui_binary_path = (
            shutil.which('satdump-ui') or
            '/usr/local/bin/satdump-ui'
        )

        # Default output directory
        self.output_dir = os.path.join(config_dir, 'output')
        os.makedirs(self.output_dir, exist_ok=True)

        # Gallery directory
        self.gallery_dir = os.path.join(config_dir, 'gallery')
        os.makedirs(self.gallery_dir, exist_ok=True)

        # Process management
        self._ui_process = None
        self._pipeline_processes = {}  # name -> subprocess
        self._stopping = set()  # processes asked to stop
        self._sdr_users = set()  # processes that hold the SDR
        self._process_lock = threading.Lock()

        # Managers
        self.pipeline_manager = PipelineManager(
            satdump_binary=self.binary_path
        )
        self._data_monitor = None

        # Log buffer
        self._logs = []
        self._log_lock = threading.Lock()
        self._max_logs = 1000

        # Status
        self._status = {
            'ui_running': False,
            'monitoring': False,
            'active_pipelines': [],
            'product_count': 0,
            'version': None,
            'pid': None,
            'error': None,
            'last_check': None
        }

        # Load configuration
        self.config = self._load_config()
        os.makedirs(config_dir, exist_ok=True)

    def _load_config(self):
        """
        Load plugin configuration.

        Returns:
            dict: Configuration with defaults
        """
        config_file = os.path.join(
            self.config_dir, 'satdump_config.json'
        )

        defaults = {
            # SDR settings
            'sdr_source': 'rtlsdr',
            'sdr_device_id': '0',
            'sdr_gain': 30,
            'sdr_ppm': 0,
            'spyserver_host': 'localhost',
            'spyserver_port': 5555,

            # Output settings
            'output_dir': self.output_dir,

            # Display
            'display': ':0',

            # Station info
            'callsign': '',
            'locator': '',

            # Plugin behavior
            'auto_listen': True,
            'log_products': True,
            'auto_start': False,
        }

        if os.path.exists(config_file):
            try:
                with open(config_file, 'r') as f:
                    loaded = json.load(f)
                    defaults.update(loaded)
                    # Update output dir from config
                    self.output_dir = defaults.get(
                        'output_dir', self.output_dir
                    )
            except Exception as e:
                print(f"[SatDump][Manager] Config load error: {e}")

        return defaults

    def save_config(self, config_data):
        """
        Save plugin configuration.

        Args:
            config_data: Configuration dictionary

        Returns:
            bool: True if saved
        """
        config_file = os.path.join(
            self.config_dir, 'satdump_config.json'
        )

        try:
            self.config.update(config_data)

            # Update output directory
            if 'output_dir' in config_data:
                self.output_dir = config_data['output_dir']
                os.makedirs(self.output_dir, exist_ok=True)

            with open(config_file, 'w') as f:
                json.dump(self.config, f, indent=2)

            print("[SatDump][init] ✓ Config saved")
            return True
        except Exception as e:
            print(f"[SatDump][init] Config save error: {e}")
            return False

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

    def start_monitoring(self):
        """
        Start data product monitoring.

        Initializes the data monitor to watch for new
        satellite images and products from SatDump.

        Returns:
            tuple: (success, message)
        """
        if self._data_monitor and self._data_monitor._running:
            return False, "Monitoring already active"

        try:
            output_dir = self.config.get(
                'output_dir', self.output_dir
            )
            os.makedirs(output_dir, exist_ok=True)

            self._data_monitor = SatDumpDataMonitor(
                output_dir=output_dir,
                gallery_dir=self.gallery_dir
            )

            if self._data_monitor.start():
                self._status['monitoring'] = True
                count = self._data_monitor.get_product_count()
                self._add_log(
                    f"[SatDump][init] Data monitoring started. "
                    f"{count} existing products found."
                )
                return True, "[SatDump][init] Data monitoring started"
            else:
                return False, "[SatDump][init] Failed to start monitoring"

        except Exception as e:
            error = str(e)
            self._add_log(f"[SatDump][init] Monitor error: {error}", 'error')
            return False, error

    def stop_monitoring(self):
        """
        Stop data monitoring.

        Returns:
            tuple: (success, message)
        """
        if not self._data_monitor:
            return False, "[SatDump][init] Not monitoring"

        try:
            self._data_monitor.stop()
            self._data_monitor = None
            self._status['monitoring'] = False
            self._add_log("Data monitoring stopped")
            return True, "[SatDump][init] Monitoring stopped"
        except Exception as e:
            return False, str(e)

    def _claim_sdr(self):
        """
        Claim the RTL-SDR, which only one process can use.

        The caller must hold the process lock.

        Returns:
            tuple: (success, message)
        """
        if self._sdr_users:
            return False, (
                "SatDump is already using the SDR. Stop the "
                "running pipeline or SatDump UI first"
            )
        return get_device_manager().claim(
            'sdr', 'SatDump', self._stop_sdr_users
        )

    def _free_sdr(self, proc=None):
        """
        Release the SDR once no process uses it.

        The caller must hold the process lock.

        Args:
            proc: Process that has ended
        """
        self._sdr_users.discard(proc)
        if not self._sdr_users:
            get_device_manager().release('sdr', 'SatDump')

    def _stop_sdr_users(self, timeout=10):
        """
        End the processes that use the SDR and release it.

        Args:
            timeout: Seconds to let them finish their images
        """
        for proc in list(self._sdr_users):
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            with self._process_lock:
                self._free_sdr(proc)

    def launch_ui(self):
        """
        Launch SatDump graphical interface.

        Starts satdump-ui for visual satellite reception
        and processing. Requires X display.

        Returns:
            tuple: (success, message)
        """
        with self._process_lock:
            if self._ui_process and \
                    self._ui_process.poll() is None:
                return False, "[SatDump][init] SatDump UI already running"

            ui_binary = self.ui_binary_path or \
                shutil.which('satdump-ui') or \
                self.binary_path

            if not ui_binary:
                return False, (
                    "[SatDump][init] SatDump binary not found. "
                    "Please install SatDump."
                )

            # The interface can open the SDR at any time
            uses_sdr = self.config.get(
                'sdr_source', 'rtlsdr'
            ) == 'rtlsdr'
            if uses_sdr:
                claimed, reason = self._claim_sdr()
                if not claimed:
                    self._add_log(reason, 'warning')
                    return False, reason

            try:
                env = os.environ.copy()
                env['DISPLAY'] = self.config.get(
                    'display', ':0'
                )

                self._add_log("[SatDump][init] Launching SatDump UI...")

                self._ui_process = subprocess.Popen(
                    [ui_binary],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env
                )

                if uses_sdr:
                    self._sdr_users.add(self._ui_process)

                self._status['ui_running'] = True
                self._status['pid'] = self._ui_process.pid
                self._add_log(
                    f"✓ SatDump UI launched "
                    f"(PID: {self._ui_process.pid})"
                )

                self._start_ui_monitor()

                return True, (
                    f"SatDump UI launched "
                    f"(PID: {self._ui_process.pid})"
                )

            except Exception as e:
                if uses_sdr:
                    self._free_sdr()
                error = str(e)
                self._status['error'] = error
                self._add_log(f"ERROR: {error}", 'error')
                return False, f"[SatDump][init] Launch failed: {error}"

    def stop_ui(self):
        """
        Stop SatDump UI process.

        Returns:
            tuple: (success, message)
        """
        with self._process_lock:
            if not self._ui_process:
                return False, "SatDump UI not running"

            try:
                if self._ui_process.poll() is None:
                    self._ui_process.terminate()
                    try:
                        self._ui_process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self._ui_process.kill()
                        self._ui_process.wait()

                self._free_sdr(self._ui_process)
                self._ui_process = None
                self._status['ui_running'] = False
                self._status['pid'] = None
                self._add_log("✓ SatDump UI stopped")
                return True, "SatDump stopped"

            except Exception as e:
                return False, f"[SatDump][init] Stop error: {str(e)}"

    def start_pipeline(self, pipeline_name,
                       frequency_override=None,
                       sdr_override=None,
                       output_subdir=None,
                       extra_args_str=None):
        """
        Start live reception with a SatDump pipeline.

        Waits a few seconds so that problems such as a missing
        or busy SDR are reported instead of a false success.

        Args:
            pipeline_name: Name of pipeline to run
            frequency_override: Frequency in MHz
            sdr_override: SDR source override
            output_subdir: Subdirectory for the output
            extra_args_str: Additional CLI arguments

        Returns:
            tuple: (success, message)
        """
        pipeline = self.pipeline_manager.get_pipeline(
            pipeline_name
        )
        if not pipeline:
            return False, f"Unknown pipeline: {pipeline_name}"

        try:
            extra_args = shlex.split(extra_args_str or '')
        except ValueError as e:
            return False, f"Invalid extra arguments: {e}"

        base_dir = os.path.realpath(
            self.config.get('output_dir', self.output_dir)
        )
        # The data monitor reads the pipeline from this name
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        output_dir = os.path.realpath(os.path.join(
            base_dir,
            (output_subdir or '').strip(),
            f"{timestamp}_{pipeline['id']}"
        ))
        if os.path.commonpath([base_dir, output_dir]) != base_dir:
            return False, (
                "Output subdirectory must be inside the "
                "output directory"
            )

        cmd = self.pipeline_manager.build_command(
            pipeline_name=pipeline_name,
            output_dir=output_dir,
            source_override=sdr_override,
            frequency_override=(
                frequency_override * 1e6
                if frequency_override else None
            ),
            extra_args=extra_args,
            config=self.config
        )
        if not cmd:
            return False, "Failed to build pipeline command"

        with self._process_lock:
            running = self._pipeline_processes.get(pipeline_name)
            if running and running.poll() is None:
                return False, (
                    f"Pipeline {pipeline_name} already running"
                )

            # The last source given wins, also in the extra
            # arguments. Other SDR types do not conflict.
            source = [
                value for option, value in zip(cmd, cmd[1:])
                if option == '--source'
            ][-1]
            uses_sdr = source == 'rtlsdr'
            if uses_sdr:
                claimed, reason = self._claim_sdr()
                if not claimed:
                    self._add_log(reason, 'warning')
                    return False, reason

            try:
                os.makedirs(output_dir, exist_ok=True)
                self._add_log(f"Command: {shlex.join(cmd)}")
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors='replace'
                )
            except OSError as e:
                if uses_sdr:
                    self._free_sdr()
                self._add_log(
                    f"Pipeline start error: {e}", 'error'
                )
                return False, str(e)

            if uses_sdr:
                self._sdr_users.add(proc)
            self._pipeline_processes[pipeline_name] = proc

        errors = []
        receiving = threading.Event()
        monitor = self._monitor_pipeline(
            pipeline_name, proc, errors, receiving,
            satellite=pipeline['satellite']
        )

        deadline = time.monotonic() + self.START_CHECK_SECONDS
        while proc.poll() is None:
            if receiving.wait(timeout=0.2):
                return True, (
                    f"{pipeline_name} (PID: {proc.pid})"
                )
            if time.monotonic() > deadline:
                return True, (
                    f"{pipeline_name} (PID: {proc.pid}), but it "
                    f"has not opened the SDR yet. Check the log"
                )

        if proc.returncode == 0:
            return True, f"{pipeline_name} (already finished)"

        monitor.join(timeout=2)
        reason = errors[-1] if errors else (
            f"SatDump exited with code {proc.returncode}, "
            f"see the log"
        )
        if 'Could not find a handler' in reason:
            reason = (
                "SDR not found. Check that it is connected and "
                "matches the SDR source in the settings"
            )
        return False, reason

    def stop_pipeline(self, pipeline_name):
        """
        Stop a running pipeline.

        SatDump finishes processing the images after it is
        asked to stop, which can take minutes, so this does not
        wait. A second call ends it immediately.

        Args:
            pipeline_name: Name of pipeline to stop

        Returns:
            tuple: (success, message)
        """
        proc = self._pipeline_processes.get(pipeline_name)
        if not proc or proc.poll() is not None:
            return False, f"Pipeline {pipeline_name} not running"

        if proc in self._stopping:
            proc.kill()
            message = f"{pipeline_name} ended without finishing"
        else:
            self._stopping.add(proc)
            proc.terminate()
            message = (
                f"{pipeline_name} is stopping and processing its "
                f"images. Stop again to end it now"
            )

        self._add_log(message)
        return True, message

    def stop_all_pipelines(self, timeout=10):
        """
        Stop all running pipelines and wait for them to exit.

        Args:
            timeout: Seconds to wait before ending them
        """
        procs = [
            p for p in list(self._pipeline_processes.values())
            if p.poll() is None
        ]
        for proc in procs:
            proc.terminate()

        deadline = time.monotonic() + timeout
        for proc in procs:
            try:
                proc.wait(
                    timeout=max(0, deadline - time.monotonic())
                )
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def _monitor_pipeline(self, name, proc, errors,
                          receiving, satellite):
        """
        Monitor pipeline process output.

        Reads stdout from pipeline process and adds to
        log buffer. Handles pass recording tracking.

        Args:
            name: Pipeline name
            proc: Subprocess instance
            errors: List that receives SatDump's error messages
            receiving: Event set once the SDR is streaming
            satellite: Satellite name for the pass history

        Returns:
            threading.Thread: The monitor thread
        """
        started = datetime.utcnow().isoformat()

        def monitor():
            try:
                for line in iter(proc.stdout.readline, ''):
                    if not line:
                        break
                    # Remove terminal colours
                    line = re.sub(
                        r'\x1b\[[0-9;]*m', '', line
                    ).strip()
                    if not line:
                        continue

                    # Logged once the SDR is open and streaming
                    if '(I) Module ' in line:
                        receiving.set()

                    # "[time] (E) message": E error, C critical
                    error = re.search(r'\((?:E|C)\) (.*)', line)
                    if error and 'Error loading /' not in line \
                            and 'updating TLE' not in line:
                        errors.append(error.group(1))
                    self._add_log(
                        f"[{name}] {line}",
                        'error' if error else 'info'
                    )

            except Exception as e:
                self._add_log(
                    f"[{name}] Log reader error: {e}", 'error'
                )

            # Pipeline ended
            code = proc.wait()
            with self._process_lock:
                self._free_sdr(proc)
            self._stopping.discard(proc)
            if self._pipeline_processes.get(name) is proc:
                del self._pipeline_processes[name]

            self._add_log(
                f"Pipeline ended: {name} (exit code {code})",
                'info' if code == 0 else 'error'
            )

            if receiving.is_set() and self._data_monitor:
                self._data_monitor.record_pass({
                    'satellite': satellite,
                    'start_time': started,
                    'end_time': datetime.utcnow().isoformat()
                })

        thread = threading.Thread(
            target=monitor,
            daemon=True,
            name=f'satdump-pipeline-{name}'
        )
        thread.start()
        return thread

    def _start_ui_monitor(self):
        """Monitor SatDump UI process output."""
        proc = self._ui_process

        def monitor():
            try:
                for line in iter(proc.stdout.readline, ''):
                    if not line:
                        break
                    line = line.strip()
                    if line:
                        self._add_log(line)
            except Exception:
                pass

            proc.wait()
            with self._process_lock:
                self._free_sdr(proc)

            self._status['ui_running'] = False
            self._status['pid'] = None
            self._add_log("SatDump UI exited", 'warning')

        thread = threading.Thread(
            target=monitor,
            daemon=True,
            name='satdump-ui-monitor'
        )
        thread.start()

    def get_status(self):
        """
        Get comprehensive status.

        Returns:
            dict: Current status
        """
        self._status['last_check'] = datetime.utcnow().isoformat()

        # Check UI process
        if self._ui_process:
            if self._ui_process.poll() is not None:
                self._status['ui_running'] = False
                self._status['pid'] = None

        # Check pipeline processes
        active = [
            name for name, proc in
            list(self._pipeline_processes.items())
            if proc.poll() is None
        ]
        self._status['active_pipelines'] = active

        # Update product count
        if self._data_monitor:
            self._status['product_count'] = (
                self._data_monitor.get_product_count()
            )
            self._status['monitoring'] = (
                self._data_monitor._running
            )

        return dict(self._status)

    def get_products(self, limit=50, offset=0,
                     satellite_filter=None):
        """Get satellite products."""
        if not self._data_monitor:
            return []
        return self._data_monitor.get_products(
            limit, offset, satellite_filter
        )

    def get_product_count(self, satellite_filter=None):
        """Get total product count."""
        if not self._data_monitor:
            return 0
        return self._data_monitor.get_product_count(
            satellite_filter
        )

    def get_passes(self, limit=20):
        """Get satellite pass history."""
        if not self._data_monitor:
            return []
        return self._data_monitor.get_passes(limit)

    def delete_product(self, product_id):
        """Delete a product."""
        if not self._data_monitor:
            return False
        return self._data_monitor.delete_product(product_id)

    def get_active_pipelines(self):
        """
        Get currently running pipelines with details.

        Returns:
            list: Active pipeline information
        """
        active = []
        for name, proc in list(self._pipeline_processes.items()):
            if proc.poll() is None:
                pipeline_info = (
                    self.pipeline_manager.get_pipeline(name)
                )
                active.append({
                    'name': name,
                    'pid': proc.pid,
                    'satellite': (
                        pipeline_info.get('satellite', '')
                        if pipeline_info else ''
                    ),
                    'frequency': (
                        pipeline_info.get('frequency', 0)
                        if pipeline_info else 0
                    ),
                })
        return active
