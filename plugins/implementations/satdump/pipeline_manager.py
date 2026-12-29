"""
SatDump Pipeline Manager
=========================
Manages SatDump processing pipelines for satellite data.

SatDump Pipelines:
    A pipeline defines the complete processing chain for
    a specific satellite and data type, from raw SDR
    samples to processed images and data products.

    Each pipeline specifies:
    - Input source (SDR device, file, network)
    - Satellite/signal type
    - Processing modules
    - Output products (images, data files)

Built-in Pipelines (examples):
    NOAA APT:
        noaa_apt - Full APT decoding pipeline
        Produces: APT images with map overlays
    NOAA HRPT:
        noaa_hrpt - HRPT/POES pipeline
        Produces: AVHRR channel images
    METEOR LRPT:
        meteor_m2_lrpt - METEOR-M2 LRPT
        Produces: MSU-MR channel images
    GOES LRIT:
        goes_lrit - GOES East/West
        Produces: Full-disk imagery
    Meteosat LRIT:
        meteosat_lrit - Meteosat MSG
        Produces: HRIT/LRIT products

SatDump CLI Usage:
    # Live SDR processing:
    satdump live <pipeline> <output_dir> --source rtlsdr
        --samplerate 2.048M --frequency 137.1M

    # File processing:
    satdump process <pipeline> <input_file> <output_dir>

Reference:
    https://docs.satdump.org/pipelines.html
    https://github.com/SatDump/SatDump/tree/master/pipelines
"""

import os
import json
import re
import subprocess
import shutil
from datetime import datetime


class PipelineManager:
    """
    Manages SatDump pipeline definitions and execution.

    Provides pipeline discovery, configuration, and
    execution management for the plugin UI.
    """

    # Built-in satellite pipeline definitions
    # Maps friendly name -> SatDump pipeline ID
    PIPELINES = {
        # NOAA Weather Satellites (APT)
        'NOAA APT (137 MHz)': {
            'id': 'noaa_apt',
            'frequency': 137.1e6,
            'samplerate': 1e6,
            'satellite': 'NOAA-15/18/19',
            'band': 'VHF',
            'description': 'NOAA APT weather images',
            'products': ['apt_image', 'map_overlay'],
            'source_type': 'rtlsdr',
        },
        'NOAA-15 APT': {
            'id': 'noaa_apt',
            'frequency': 137.62e6,
            'samplerate': 1e6,
            'satellite': 'NOAA-15',
            'extra_params': ['--satellite_number', '15'],
            'band': 'VHF',
            'description': 'NOAA-15 APT 137.620 MHz',
            'products': ['apt_image'],
            'source_type': 'rtlsdr',
        },
        'NOAA-18 APT': {
            'id': 'noaa_apt',
            'frequency': 137.9125e6,
            'samplerate': 1e6,
            'satellite': 'NOAA-18',
            'extra_params': ['--satellite_number', '18'],
            'band': 'VHF',
            'description': 'NOAA-18 APT 137.9125 MHz',
            'products': ['apt_image'],
            'source_type': 'rtlsdr',
        },
        'NOAA-19 APT': {
            'id': 'noaa_apt',
            'frequency': 137.1e6,
            'samplerate': 1e6,
            'satellite': 'NOAA-19',
            'extra_params': ['--satellite_number', '19'],
            'band': 'VHF',
            'description': 'NOAA-19 APT 137.100 MHz',
            'products': ['apt_image'],
            'source_type': 'rtlsdr',
        },
        # METEOR Weather Satellites
        'METEOR-M2 LRPT': {
            'id': 'meteor_m2_lrpt',
            'frequency': 137.9e6,
            'samplerate': 1e6,
            'satellite': 'METEOR-M2',
            'band': 'VHF',
            'description': 'Russian METEOR LRPT weather images',
            'products': ['msu_mr_image'],
            'source_type': 'rtlsdr',
        },
        'METEOR-M2-3 LRPT': {
            'id': 'meteor_m2-x_lrpt',
            'frequency': 137.9e6,
            'samplerate': 1e6,
            'satellite': 'METEOR-M2-3',
            'band': 'VHF',
            'description': 'METEOR-M2-3 LRPT weather images',
            'products': ['msu_mr_image'],
            'source_type': 'rtlsdr',
        },
        'METEOR-M2-4 LRPT': {
            'id': 'meteor_m2-x_lrpt',
            'frequency': 137.9e6,
            'samplerate': 1e6,
            'satellite': 'METEOR-M2-4',
            'band': 'VHF',
            'description': 'METEOR-M2-4 LRPT weather images',
            'products': ['msu_mr_image'],
            'source_type': 'rtlsdr',
        },
        # NOAA HRPT (L-Band)
        'NOAA HRPT': {
            'id': 'noaa_hrpt',
            'frequency': 1698e6,
            'samplerate': 3e6,
            'satellite': 'NOAA POES',
            'band': 'L-Band',
            'description': 'NOAA HRPT high-resolution images',
            'products': ['avhrr_image'],
            'source_type': 'rtlsdr',
        },
        # GOES Satellites
        'GOES-16 HRIT': {
            'id': 'goes_hrit',
            'frequency': 1694.1e6,
            'samplerate': 2.4e6,
            'satellite': 'GOES-16',
            'band': 'L-Band',
            'description': 'GOES-16 East full-disk imagery',
            'products': ['hrit_images'],
            'source_type': 'rtlsdr',
        },
        'GOES-18 HRIT': {
            'id': 'goes_hrit',
            'frequency': 1694.1e6,
            'samplerate': 2.4e6,
            'satellite': 'GOES-18',
            'band': 'L-Band',
            'description': 'GOES-18 West full-disk imagery',
            'products': ['hrit_images'],
            'source_type': 'rtlsdr',
        },
    }

    # SDR source types supported by SatDump
    # samplerates: rates the source accepts, lowest first. SatDump
    #   refuses any other. None: pass the pipeline's rate as is.
    # gain: (option name, maximum) for the configured gain
    SDR_SOURCES = {
        'rtlsdr': {
            'name': 'RTL-SDR',
            # Higher rates exist but drop samples
            'samplerates': [
                1024000, 1536000, 1792000, 1920000,
                2048000, 2160000, 2400000
            ],
            'gain': ('gain', 50),
        },
        'airspy': {
            # Airspy Mini rates. For an R2, override with
            # --samplerate 2500000 in the extra arguments.
            'name': 'Airspy',
            'samplerates': [3000000, 6000000, 10000000],
            'gain': ('general_gain', 21),
        },
        'airspyhf': {
            'name': 'Airspy HF+',
            'samplerates': [768000],
            'gain': None,
        },
        'hackrf': {
            'name': 'HackRF',
            'samplerates': [n * 1000000 for n in range(2, 21)],
            'gain': ('lna_gain', 40),
        },
        'sdrplay': {
            'name': 'SDRplay',
            'samplerates': [n * 1000000 for n in range(2, 11)],
            'gain': None,
        },
        'plutosdr': {
            'name': 'PlutoSDR',
            'samplerates': [
                n * 500000 for n in range(2, 41)
            ],
            'gain': ('gain', 60),
        },
        'limesdr': {
            'name': 'LimeSDR',
            'samplerates': [n * 1000000 for n in range(1, 41)],
            'gain': ('gain', 60),
        },
        'spyserver': {
            'name': 'SpyServer',
            'samplerates': None,
            'gain': ('gain', 60),
        },
        'file': {
            # Needs --file_path in the extra arguments
            'name': 'IQ File',
            'samplerates': None,
            'gain': None,
        },
    }

    def __init__(self, satdump_binary=None):
        """
        Initialize pipeline manager.

        Args:
            satdump_binary: Path to satdump executable
        """
        self.satdump_binary = (
            satdump_binary or shutil.which('satdump')
        )
        self._dynamic_pipelines = {}

        # Try to load additional pipelines from SatDump
        self._load_satdump_pipelines()

    def _load_satdump_pipelines(self):
        """
        Load pipeline definitions from SatDump installation.

        SatDump stores pipeline JSON files in its data
        directory. Try to parse these for complete list.
        """
        pipeline_dirs = [
            '/usr/share/satdump/pipelines',
            '/usr/local/share/satdump/pipelines',
            os.path.expanduser('~/.config/satdump/pipelines'),
            '/opt/satdump/pipelines',
        ]

        loaded_count = 0
        for pipeline_dir in pipeline_dirs:
            if os.path.exists(pipeline_dir):
                try:
                    for filename in os.listdir(pipeline_dir):
                        if filename.endswith('.json'):
                            filepath = os.path.join(
                                pipeline_dir, filename
                            )
                            count = self._parse_pipeline_file(
                                filepath
                            )
                            loaded_count += count
                    if loaded_count > 0:
                        print(
                            f"[SatDump][PIPE] Loaded {loaded_count} "
                            f"pipelines from {pipeline_dir}"
                        )
                        break
                except Exception as e:
                    print(
                        f"[SatDump][PIPE] Pipeline load error: {e}"
                    )

    @staticmethod
    def _load_pipeline_json(filepath):
        """
        Load a SatDump pipeline file.

        SatDump allows // and /* */ comments and trailing
        commas, which Python's json module rejects.

        Args:
            filepath: Path to pipeline JSON file

        Returns:
            dict: Pipeline ID -> definition
        """
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()

        # Match strings first so "//" inside them is kept
        content = re.sub(
            r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/',
            lambda m: m.group(1) or '',
            content,
            flags=re.S
        )
        content = re.sub(r',(\s*[}\]])', r'\1', content)

        return json.loads(content)

    def _parse_pipeline_file(self, filepath):
        """
        Add the live pipelines from a SatDump pipeline file.

        Only pipelines that support live reception and define
        both a frequency and a sample rate are added.

        Args:
            filepath: Path to pipeline JSON file

        Returns:
            int: Number of pipelines loaded
        """
        loaded = 0
        try:
            for pipeline_id, pipeline in \
                    self._load_pipeline_json(filepath).items():
                if not isinstance(pipeline, dict):
                    continue

                name = pipeline.get('name')
                frequencies = pipeline.get('frequencies')
                samplerate = (
                    pipeline.get('parameters', {})
                    .get('samplerate', {})
                    .get('value', pipeline.get('samplerate'))
                )

                if not (name and pipeline.get('live') and
                        frequencies and samplerate):
                    continue

                frequency = frequencies[0][1]
                self._dynamic_pipelines[name] = {
                    'id': pipeline_id,
                    'frequency': frequency,
                    'samplerate': samplerate,
                    'satellite': name,
                    'band': self._band_for(frequency),
                    'description': ', '.join(
                        f"{label} {freq / 1e6:g} MHz"
                        for label, freq in frequencies
                    ),
                    'products': [],
                    'source_type': 'rtlsdr',
                    'from_satdump': True
                }
                loaded += 1

        except Exception as e:
            print(
                f"[SatDump][PIPE] Could not read "
                f"{os.path.basename(filepath)}: {e}"
            )

        return loaded

    @staticmethod
    def _band_for(frequency):
        """Get the band name for a frequency in Hz."""
        for limit, band in (
            (300e6, 'VHF'), (1e9, 'UHF'), (2e9, 'L-Band'),
            (4e9, 'S-Band'), (8e9, 'C-Band'), (12e9, 'X-Band')
        ):
            if frequency < limit:
                return band
        return 'Other'

    def get_all_pipelines(self):
        """
        Get all available pipelines.

        Returns built-in pipelines plus any loaded from
        SatDump installation.

        Returns:
            dict: All pipeline definitions
        """
        all_pipelines = dict(self.PIPELINES)
        all_pipelines.update(self._dynamic_pipelines)
        return all_pipelines

    def get_pipeline(self, name):
        """
        Get a specific pipeline by name.

        Args:
            name: Pipeline friendly name

        Returns:
            dict: Pipeline definition or None
        """
        return self.get_all_pipelines().get(name)

    def get_pipelines_by_band(self, band):
        """
        Get pipelines filtered by frequency band.

        Args:
            band: Band name (VHF, L-Band, etc.)

        Returns:
            dict: Filtered pipelines
        """
        return {
            name: p for name, p in self.get_all_pipelines().items()
            if p.get('band', '').upper() == band.upper()
        }

    def build_command(self, pipeline_name, output_dir,
                      source_override=None,
                      frequency_override=None,
                      extra_args=None,
                      config=None):
        """
        Build a SatDump CLI command for live reception.

        Args:
            pipeline_name: Name of pipeline to run
            output_dir: Directory for output products
            source_override: SDR source to use
            frequency_override: Frequency override in Hz
            extra_args: Additional CLI arguments. SatDump uses
                the last value given, so these win.
            config: Plugin configuration with SDR settings

        Returns:
            list: Command and arguments, or None on error
        """
        pipeline = self.get_pipeline(pipeline_name)
        if not pipeline:
            print(f"[SatDump][PIPE] Pipeline not found: {pipeline_name}")
            return None

        if not self.satdump_binary:
            print("[SatDump][PIPE] satdump binary not found")
            return None

        config = config or {}
        configured = config.get('sdr_source', 'rtlsdr')
        source = source_override or configured
        if source not in self.SDR_SOURCES:
            print(f"[SatDump][PIPE] Unknown SDR source: {source}")
            return None

        frequency = frequency_override or pipeline['frequency']

        cmd = [
            self.satdump_binary,
            'live',
            pipeline['id'],
            output_dir,
            '--source', source,
            '--samplerate', str(self.select_samplerate(
                source, pipeline['samplerate']
            )),
            '--frequency', str(int(round(frequency))),
        ]

        # Without this, live mode only saves decoded data and
        # makes no images. APT is the exception: its images are
        # made live, and this step crashes SatDump 1.2.2 because
        # the NOAA satellites have left the public orbit data.
        if pipeline['id'] != 'noaa_apt':
            cmd += ['--finish_processing', 'true']

        cmd.extend(self._source_args(
            source, config, use_device_id=(source == configured)
        ))
        cmd.extend(pipeline.get('extra_params', []))

        if extra_args:
            cmd.extend(extra_args)

        return cmd

    def select_samplerate(self, source, wanted):
        """
        Get the lowest rate a source supports that is at least
        the wanted rate, or its highest rate if none is.

        Args:
            source: SDR source key
            wanted: Pipeline sample rate in Hz

        Returns:
            int: Sample rate in Hz
        """
        rates = self.SDR_SOURCES[source]['samplerates']
        if not rates:
            return int(wanted)
        return next((r for r in rates if r >= wanted), rates[-1])

    def _source_args(self, source, config, use_device_id):
        """
        Build the SDR options from the plugin settings.

        Args:
            source: SDR source key
            config: Plugin configuration
            use_device_id: Whether the configured device ID
                belongs to this source

        Returns:
            list: CLI arguments
        """
        args = []

        # SatDump matches this against the device serial. Leave
        # it out for the default '0' so it picks the device.
        device_id = str(config.get('sdr_device_id') or '').strip()
        if use_device_id and device_id not in ('', '0'):
            args += ['--source_id', device_id]

        gain_option = self.SDR_SOURCES[source]['gain']
        gain = config.get('sdr_gain')
        if gain_option and gain is not None:
            option, maximum = gain_option
            args += [f'--{option}', str(min(gain, maximum))]

        if source == 'rtlsdr' and config.get('sdr_ppm'):
            args += ['--ppm_correction', str(config['sdr_ppm'])]

        if source == 'spyserver':
            args += [
                '--ip_address',
                config.get('spyserver_host') or 'localhost',
                '--port',
                str(config.get('spyserver_port') or 5555)
            ]

        return args

    def build_offline_command(self, pipeline_name, input_file,
                               output_dir, extra_args=None):
        """
        Build a SatDump command for an IQ recording.

        Unless the file is a WAV that says so itself, extra_args
        must give --samplerate and --baseband_format.

        Args:
            pipeline_name: Pipeline to use
            input_file: Input IQ recording file
            output_dir: Output directory
            extra_args: Additional arguments

        Returns:
            list: Command arguments or None
        """
        pipeline = self.get_pipeline(pipeline_name)
        if not pipeline or not self.satdump_binary:
            return None

        return [
            self.satdump_binary,
            pipeline['id'],
            'baseband',             # Input level: raw IQ
            input_file,
            output_dir,
            *pipeline.get('extra_params', []),
            *(extra_args or []),
        ]

    def get_satellites_by_category(self):
        """
        Get pipelines organized by satellite category.

        Returns:
            dict: Category -> list of pipeline names
        """
        categories = {
            'VHF Weather (APT/LRPT)': [],
            'L-Band Weather': [],
            'Geostationary': [],
            'Amateur': [],
            'Other': []
        }

        for name, pipeline in self.get_all_pipelines().items():
            band = pipeline.get('band', 'Other')
            sat = pipeline.get('satellite', '').upper()

            if 'NOAA' in sat and band == 'VHF':
                categories['VHF Weather (APT/LRPT)'].append(name)
            elif 'METEOR' in sat or 'FENGYU' in sat:
                categories['VHF Weather (APT/LRPT)'].append(name)
            elif 'GOES' in sat or 'METEOSAT' in sat:
                categories['Geostationary'].append(name)
            elif band == 'L-Band':
                categories['L-Band Weather'].append(name)
            elif 'ISS' in sat or sat == 'AMATEUR':
                categories['Amateur'].append(name)
            else:
                categories['Other'].append(name)

        # Remove empty categories
        return {k: v for k, v in categories.items() if v}
