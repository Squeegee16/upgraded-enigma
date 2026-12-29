# Ham Radio Operator Web Application - Dockerfile
# =============================================
# Multi-stage build for optimized image size and security.
#
# Stage 1 (builder): Installs all Python dependencies into a virtual environment.
# Stage 2 (runtime): Uses the venv, builds SDR/radio tools, and runs as non-root.
#
# Architecture support: linux/amd64, linux/arm64

# ============================================================
# Stage 1: Builder
# ============================================================
FROM python:3.11-slim-bookworm AS builder

LABEL stage="builder"
LABEL description="[BUILDER] Ham Rad App - Python Dependency Builder"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ============================================================
# FIX 1 - Added audio build headers to builder stage:
#   portaudio19-dev  - provides portaudio.h for pyaudio
#   libasound2-dev   - provides ALSA headers for pyaudio
#   libsndfile1-dev  - provides audio file headers
#   libsamplerate-dev - provides sample rate headers
# Without these, pyaudio compilation fails with:
#   fatal error: portaudio.h: No such file or directory
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    gcc \
    g++ \
    make \
    pkgconf \
    libffi-dev \
    libssl-dev \
    python3-dev \
    librtlsdr-dev \
    portaudio19-dev \
    libasound2-dev \
    libsndfile1-dev \
    libsamplerate-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt .

RUN set -eux; \
    echo "=== Creating Python venv ==="; \
    python -m venv /opt/venv; \
    echo "=== Upgrading pip ==="; \
    /opt/venv/bin/pip install --upgrade pip; \
    echo "=== Installing setuptools first ==="; \
    /opt/venv/bin/pip install \
        "setuptools>=68.0.0,<81" \
        "wheel>=0.41.0"; \
    echo "=== Installing requirements (non-audio) ==="; \
    # Install everything except pyaudio first
    grep -v "pyaudio" requirements.txt > /tmp/req_no_audio.txt; \
    /opt/venv/bin/pip install -r /tmp/req_no_audio.txt; \
    echo "=== Installing pyaudio separately ==="; \
    # Try pyaudio - non-fatal if it fails
    /opt/venv/bin/pip install "pyaudio>=0.2.13" \
        || { \
            echo "WARNING: pyaudio failed - trying sounddevice fallback"; \
            /opt/venv/bin/pip install sounddevice \
            || echo "WARNING: audio packages unavailable - continuing"; \
        }; \
    echo "=== Reinstalling setuptools after requirements ==="; \
    /opt/venv/bin/pip install \
        "setuptools>=68.0.0,<81" \
        "wheel>=0.41.0" \
        --force-reinstall; \
    echo "=== Installed packages ==="; \
    /opt/venv/bin/pip list; \
    echo "=== Verifying pkg_resources ==="; \
    /opt/venv/bin/python -c \
        "import pkg_resources; \
        print('pkg_resources OK - setuptools:', \
        pkg_resources.get_distribution('setuptools').version)"; \
    echo "=== Verifying flask ==="; \
    /opt/venv/bin/python -c \
        "import flask; print('flask OK:', flask.__version__)"; \
    echo "=== Verifying pyaudio ==="; \
    /opt/venv/bin/python -c \
        "import pyaudio; print('pyaudio OK:', pyaudio.__version__)" \
        || echo "WARNING: pyaudio not available - sounddevice will be used"; \
    echo "=== Builder stage complete ==="
# ============================================================
# Stage 2: Runtime
# ============================================================
FROM python:3.11-slim-bookworm

LABEL maintainer="Ham Rad App Team"
LABEL version="0.2.0"

ARG GO_VERSION=1.22.3
ARG TARGETARCH

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FLASK_APP=app.py \
    FLASK_ENV=production \
    PLUGIN_SKIP_PIP_INSTALL=true

# Ensure locally compiled binaries always take precedence
# over any system-installed versions
ENV PATH="/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin"

# ============================================================
# Package Group 1: Core utilities
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    wget curl git ca-certificates openssl procps \
    lsb-release gnupg apt-transport-https pkg-config \
    build-essential cmake autoconf automake libtool swig \
    libpq-dev librtlsdr0 librtlsdr-dev nano \
    libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
    libxcb-keysyms1 libxcb-render-util0 \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# Audio libraries
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    pulseaudio pulseaudio-utils alsa-utils libasound2-plugins \
    libpulse0 libpulse-dev portaudio19-dev \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# USB and device support
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    usbutils libusb-1.0-0-dev libusb-1.0-0 libudev-dev \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# X11 display support + VNC
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    xvfb x11-utils tigervnc-standalone-server tigervnc-common \
    libxft-dev libpng-dev libxinerama-dev libxfixes-dev \
    libxcursor-dev libfontconfig1-dev libxext-dev \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# GPS support
# NOTE: gpsd socket is disabled via app logic, not systemctl
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    gpsd gpsd-clients \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# USB support (needed for Hamlib build)
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    libusb-1.0-0-dev \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && \
    (apt-get install -y --no-install-recommends libasound2t64 \
    || apt-get install -y --no-install-recommends libasound2) && \
    apt-get install -y --no-install-recommends \
    libasound2-dev libasound2-plugins alsa-utils \
    libsamplerate-dev libsndfile1-dev \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# GNURadio + gnuradio-dev
# Both installed together with matching versions to ensure
# gnuradio-dev does not fail with a version mismatch.
# NOTE: gnuradio pulls in libhamlib4 as a dependency.
# Hamlib will be rebuilt from source AFTER all apt installs.
# ============================================================
RUN set -eux; \
    apt-get update; \
    GNURADIO_VER=$(apt-cache policy gnuradio 2>/dev/null | \
        grep Candidate | awk '{print $2}' || echo ""); \
    echo "[BUILDER] Available gnuradio version: ${GNURADIO_VER}"; \
    if [ -n "${GNURADIO_VER}" ] && \
       [ "${GNURADIO_VER}" != "(none)" ]; then \
        apt-get install -y --no-install-recommends \
            gnuradio="${GNURADIO_VER}" \
            gnuradio-dev="${GNURADIO_VER}" \
            libcppunit-dev \
        || { \
            echo "[BUILDER] WARNING: Pinned install failed, trying unpinned..."; \
            apt-get install -y --no-install-recommends \
                gnuradio \
                libcppunit-dev \
            || echo "[BUILDER] WARNING: gnuradio not available"; \
        }; \
    else \
        echo "[BUILDER] INFO: gnuradio not available in repos - skipping"; \
    fi; \
    rm -rf /var/lib/apt/lists/*; \
    echo "[BUILDER] === GNURadio setup complete ==="

# ============================================================
# Qt5 platform plugins
# ============================================================
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    libxcb1 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
    libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-shm0 \
    libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 \
    libxkbcommon-x11-0 libxkbcommon0 libgl1-mesa-glx libgl1 \
    libglib2.0-0 libdbus-1-3 libfontconfig1 libfreetype6 \
    libx11-6 libx11-xcb1 x11-utils xvfb \
    && rm -rf /var/lib/apt/lists/*

# ============================================================
# FLdigi
# ============================================================
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        libfltk1.3 libpulse0 libsamplerate0 libsndfile1 \
        portaudio19-dev; \
    (apt-get install -y --no-install-recommends libasound2t64 \
    || apt-get install -y --no-install-recommends libasound2); \
    apt-get install -y --no-install-recommends fldigi \
        || echo "[BUILDER] INFO: fldigi not in apt repos"; \
    apt-get install -y --no-install-recommends flrig \
        || echo "[BUILDER] INFO: flrig not available"; \
    rm -rf /var/lib/apt/lists/*; \
    echo "[BUILDER] === FLdigi setup complete ==="

# ============================================================
# SoapySDR from source
# ============================================================
RUN set -eux; \
    cd /tmp; \
    git clone --depth 1 https://github.com/pothosware/SoapySDR.git; \
    cd SoapySDR; \
    mkdir build; \
    cd build; \
    cmake -DCMAKE_BUILD_TYPE=Release ..; \
    make -j$(nproc); \
    make install; \
    ldconfig; \
    cd /; \
    rm -rf /tmp/SoapySDR; \
    echo "[BUILDER] === SoapySDR build complete ==="

# ============================================================
# RTL-SDR from source
# ============================================================
RUN set -eux; \
    cd /tmp; \
    git clone --depth 1 https://github.com/osmocom/rtl-sdr.git; \
    cd rtl-sdr; \
    mkdir build; \
    cd build; \
    cmake -DCMAKE_BUILD_TYPE=Release -DINSTALL_UDEV_RULES=ON ..; \
    make -j$(nproc); \
    make install; \
    ldconfig; \
    cd /; \
    rm -rf /tmp/rtl-sdr; \
    echo "[BUILDER] === RTL-SDR build complete ==="

# ============================================================
# Go installation
# ============================================================
RUN set -eux; \
    if [ -n "${TARGETARCH}" ]; then \
        case "${TARGETARCH}" in \
            amd64) GO_ARCH=amd64 ;; \
            arm64) GO_ARCH=arm64 ;; \
            *) echo "Unsupported: ${TARGETARCH}"; exit 1 ;; \
        esac; \
    else \
        GO_ARCH=amd64; \
    fi; \
    GO_URL="https://go.dev/dl/go${GO_VERSION}.linux-${GO_ARCH}.tar.gz"; \
    wget -q "${GO_URL}" -O /tmp/go.tar.gz; \
    tar -C /usr/local -xzf /tmp/go.tar.gz; \
    rm /tmp/go.tar.gz; \
    /usr/local/go/bin/go version; \
    echo "[BUILDER] === Go ${GO_VERSION} installed ==="

# ============================================================
# Rust installation
# ============================================================
RUN set -eux; \
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | \
    sh -s -- -y --no-modify-path --default-toolchain stable; \
    /root/.cargo/bin/rustup --version; \
    /root/.cargo/bin/cargo --version; \
    echo "[BUILDER] === Rust installed ==="

# ============================================================
# QSSTV
# ============================================================
RUN apt-get update && \
    apt-get install -y --no-install-recommends qsstv \
        || echo "[BUILDER] INFO: qsstv not available - skipping"; \
    rm -rf /var/lib/apt/lists/*

# ============================================================
# SatDump dependencies
# ============================================================
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libvolk2-dev \
        libnng-dev \
        zenity \
        libzstd-dev \
        libomp-dev \
        libarmadillo-dev \
        || echo "[BUILDER] INFO: Some SatDump deps not available"; \
    rm -rf /var/lib/apt/lists/*

# ============================================================
# Install SatDump from official .deb (v1.2.2)
# arm64: built for Debian bookworm, installs as is.
# amd64: only Ubuntu builds exist. The 22.04 one matches
# bookworm except that it wants libtiff.so.5; the functions it
# uses are unchanged in libtiff.so.6, so a link is enough.
# The ldd check fails the build if any library is missing.
# ============================================================
RUN set -eux; \
    ARCH=$(dpkg --print-architecture); \
    case "${ARCH}" in \
        arm64) DEB="satdump_1.2.2_arm64.deb" ;; \
        amd64) DEB="satdump_1.2.2_ubuntu_22.04_amd64.deb" ;; \
        *) echo "[BUILDER] WARNING: No SatDump for ${ARCH}"; exit 0 ;; \
    esac; \
    curl -fsSL --retry 3 -o /tmp/satdump.deb \
        "https://github.com/SatDump/SatDump/releases/download/1.2.2/${DEB}"; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        ocl-icd-libopencl1 libtiff6 libcurl4 libgomp1 \
        /tmp/satdump.deb; \
    if [ "${ARCH}" = "amd64" ]; then \
        ln -s libtiff.so.6 /usr/lib/x86_64-linux-gnu/libtiff.so.5; \
    fi; \
    ldconfig; \
    ldd -r /usr/bin/satdump > /tmp/satdump.ldd 2>&1; \
    if grep -E "not found|undefined symbol" /tmp/satdump.ldd; then exit 1; fi; \
    rm -rf /tmp/satdump.deb /tmp/satdump.ldd /var/lib/apt/lists/*; \
    echo "[BUILDER] === SatDump installed ==="

# ============================================================
# WSJTX
# NOTE: wsjtx pulls in libhamlib4 as a dependency.
# Hamlib will be rebuilt from source after all apt installs.
# ============================================================
RUN apt-get update && \
    apt-get install -y --no-install-recommends wsjtx \
        || echo "[BUILDER] INFO: wsjtx not available - skipping"; \
    rm -rf /var/lib/apt/lists/*

# ============================================================
# Pat (Winlink plugin) and GrayWolf, from their official releases
# In /usr/local/bin the plugins find them, so the first start
# doesn't need the internet. The checksums are SHA-256, from the
# release pages. Change them together with the version.
# ============================================================
ARG PAT_VERSION=1.1.0
ARG GRAYWOLF_VERSION=0.14.14
RUN set -eux; \
    ARCH=$(dpkg --print-architecture); \
    case "${ARCH}" in \
        amd64) \
            GW_ARCH=x86_64; \
            PAT_SUM=0154a384b251be7ea31ddcbaed13ccf1cd3732a29392e883970b7b3e4340755a; \
            GW_SUM=9d8c47cec2660da52b01fed5686cb1dd4f5d3bb12e63bf07e100c1d3f8821542 ;; \
        arm64) \
            GW_ARCH=arm64; \
            PAT_SUM=c41f4439cc54246fad161ff020ca110f9927c1e5448477d5dffe97a0d4016c9a; \
            GW_SUM=e4cf639bd0e9bbddef16ec6d5175416b3ccf74cb2d84a84d52499c9000da52c5 ;; \
        *) echo "[BUILDER] WARNING: No Pat or GrayWolf for ${ARCH}"; exit 0 ;; \
    esac; \
    mkdir /tmp/programs; \
    cd /tmp/programs; \
    curl -fsSL --retry 3 -o pat.tar.gz \
        "https://github.com/la5nta/pat/releases/download/v${PAT_VERSION}/pat_${PAT_VERSION}_linux_${ARCH}.tar.gz"; \
    curl -fsSL --retry 3 -o graywolf.tar.gz \
        "https://github.com/chrissnell/graywolf/releases/download/v${GRAYWOLF_VERSION}/graywolf_${GRAYWOLF_VERSION}_linux_${GW_ARCH}.tar.gz"; \
    echo "${PAT_SUM}  pat.tar.gz" | sha256sum -c -; \
    echo "${GW_SUM}  graywolf.tar.gz" | sha256sum -c -; \
    tar -xzf pat.tar.gz; \
    tar -xzf graywolf.tar.gz; \
    find . -type f \( -name pat -o -name graywolf -o -name graywolf-modem \) \
        -exec install -m 755 -t /usr/local/bin {} +; \
    cd /; \
    rm -rf /tmp/programs; \
    pat version; \
    command -v graywolf graywolf-modem; \
    echo "[BUILDER] === Pat and GrayWolf installed ==="

# ============================================================
# Op25 P25 decoder dependencies
# libcppunit-dev only - gnuradio-dev installed above
# ============================================================
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libcppunit-dev \
        || echo "[BUILDER] INFO: libcppunit-dev not available"; \
    rm -rf /var/lib/apt/lists/*

# ============================================================
# Op25 P25 decoder build
# ============================================================
RUN set -eux; \
    cd /tmp; \
    git clone https://github.com/boatbod/op25.git \
        || { echo "[BUILDER] WARNING: op25 clone failed"; exit 0; }; \
    cd op25; \
    sed -i 's/sudo //g' install.sh; \
    ./install.sh \
        || echo "[BUILDER] WARNING: op25 install had errors - continuing"; \
    ldconfig; \
    cd /; \
    rm -rf /tmp/op25; \
    echo "[BUILDER] === P25 decoder build complete ==="

# ============================================================
# DSD (Digital Speech Decoder) and mbelib from source
# Used by the DMR plugin. Not packaged in Debian.
# ============================================================
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        libitpp-dev libsndfile1-dev; \
    for SRC in \
        mbelib:9a04ed5c78176a9965f3d43f7aa1b1f5330e771f \
        dsd:59423fa46be8b41ef0bd2f3d2b45590600be29f0; \
    do \
        NAME="${SRC%%:*}"; \
        git clone "https://github.com/szechyjs/${NAME}.git" "/tmp/${NAME}"; \
        git -C "/tmp/${NAME}" checkout -q "${SRC#*:}"; \
        cmake -S "/tmp/${NAME}" -B "/tmp/${NAME}/build" \
            -DCMAKE_BUILD_TYPE=Release; \
        make -C "/tmp/${NAME}/build" -j$(nproc); \
        make -C "/tmp/${NAME}/build" install; \
        ldconfig; \
        rm -rf "/tmp/${NAME}"; \
    done; \
    dsd -h > /dev/null; \
    rm -rf /var/lib/apt/lists/*; \
    echo "[BUILDER] === DSD build complete ==="

# ============================================================
# ALL APT INSTALLS ARE NOW COMPLETE
# ============================================================
# Purge ALL system Hamlib binaries and libs installed by
# gnuradio, wsjtx, op25 or any other apt package above.
# We do this once here before rebuilding from source so
# nothing can overwrite our compiled version afterwards.
# ============================================================
RUN set -eux; \
    echo "=== Purging ALL system Hamlib before source rebuild ==="; \
    apt-get remove -y --purge \
        hamlib-utils \
        libhamlib4 \
        libhamlib-dev \
        libhamlib* \
        2>/dev/null || true; \
    apt-get autoremove -y 2>/dev/null || true; \
    # Remove any hamlib binaries from ALL common locations
    find /usr/bin /usr/local/bin /usr/sbin /usr/local/sbin \
        -name "rigctld" -o \
        -name "rigctl"  -o \
        -name "rigmem"  -o \
        -name "rigsmtr" -o \
        -name "rigswr"  -o \
        -name "rotctl"  -o \
        -name "rotctld" \
        2>/dev/null | xargs rm -f 2>/dev/null || true; \
    # Remove any hamlib libraries from ALL common locations
    find /usr/lib /usr/local/lib \
        -name "libhamlib*" \
        2>/dev/null | xargs rm -f 2>/dev/null || true; \
    ldconfig; \
    rm -rf /var/lib/apt/lists/*; \
    echo "=== All system Hamlib files removed ==="

# ============================================================
# Hamlib 4.7.0 from source
# Built LAST after all apt installs so nothing can
# overwrite our compiled binary or libraries.
# ============================================================
RUN set -eux; \
    cd /tmp; \
    wget -q \
        "https://sourceforge.net/projects/hamlib/files/hamlib/4.7.0/hamlib-4.7.0.tar.gz/download" \
        -O hamlib-4.7.0.tar.gz; \
    tar -xzf hamlib-4.7.0.tar.gz; \
    cd hamlib-4.7.0; \
    ./configure --prefix=/usr/local; \
    make -j$(nproc); \
    make install; \
    ldconfig; \
    cd /; \
    rm -rf /tmp/hamlib-4.7.0 /tmp/hamlib-4.7.0.tar.gz; \
    echo "[BUILDER] === Hamlib 4.7.0 build complete ==="

# ============================================================
# FINAL VERSION VERIFICATION
# Hard fail if wrong version - catches any future regressions
# ============================================================
RUN set -eux; \
    echo "=== Final Hamlib version verification ==="; \
    # Show exactly what is installed and where
    echo "Binary location:"; \
    ls -la /usr/local/bin/rigctld; \
    echo "Version output:"; \
    /usr/local/bin/rigctld --version; \
    echo "PATH resolution:"; \
    which rigctld; \
    # Check no system hamlib binaries snuck back in
    echo "Checking for stray system hamlib binaries..."; \
    find /usr/bin /usr/sbin \
        -name "rigctld" -o \
        -name "rigctl" \
        2>/dev/null && \
        echo "WARNING: stray binaries found" || \
        echo "OK: No stray binaries in /usr/bin or /usr/sbin"; \
    # Extract and validate version number
    INSTALLED_VER=$(/usr/local/bin/rigctld --version 2>&1 | \
        grep -oP 'Hamlib \K[\d.]+' | head -1); \
    echo "Installed version: ${INSTALLED_VER}"; \
    if [ "${INSTALLED_VER}" != "4.7.0" ]; then \
        echo "BUILD ERROR: Expected 4.7.0 but got ${INSTALLED_VER}"; \
        exit 1; \
    fi; \
    echo "=== Hamlib 4.7.0 verified OK ==="

# ============================================================
# Entrypoint and RTL-SDR blacklist
# ============================================================
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
COPY blacklist-rtl.conf /etc/modprobe.d/blacklist-rtl.conf

# ============================================================
# Create hamradio user
# ============================================================
RUN groupadd -r hamradio -g 1000 && \
    useradd -r -g hamradio -u 1000 \
        -m -s /bin/bash \
        -d /home/hamradio hamradio && \
    usermod -a -G plugdev hamradio 2>/dev/null || true && \
    usermod -a -G dialout hamradio 2>/dev/null || true && \
    usermod -a -G tty hamradio 2>/dev/null || true

# ============================================================
# Data directories
# ============================================================
RUN mkdir -p \
    /data/db \
    /data/certs \
    /data/backups \
    /data/callsigns \
    /data/logs \
    /data/plugins \
    /app && \
    chown -R hamradio:hamradio /data /app && \
    chmod -R 755 /data

# ============================================================
# X11 socket directory
# ============================================================
RUN mkdir -p /tmp/.X11-unix && \
    chmod 1777 /tmp/.X11-unix && \
    chown root:root /tmp/.X11-unix

# ============================================================
# Go workspace for hamradio user
# ============================================================
RUN mkdir -p \
    /home/hamradio/go/bin \
    /home/hamradio/go/pkg \
    /home/hamradio/go/src \
    /home/hamradio/.cache/go-build \
    /home/hamradio/.local/bin && \
    chown -R hamradio:hamradio /home/hamradio

# ============================================================
# Copy Rust installation to hamradio user
# ============================================================
RUN cp -r /root/.cargo /home/hamradio/.cargo 2>/dev/null || true && \
    cp -r /root/.rustup /home/hamradio/.rustup 2>/dev/null || true && \
    chown -R hamradio:hamradio \
        /home/hamradio/.cargo \
        /home/hamradio/.rustup 2>/dev/null || true

# ============================================================
# PulseAudio config
# ============================================================
RUN mkdir -p /home/hamradio/.config/pulse && \
    cat > /home/hamradio/.config/pulse/default.pa << 'PULSE_CONFIG'
.include /etc/pulse/default.pa
load-module module-null-sink sink_name=fldigi_null sink_properties=device.description="FLdigi_Virtual_Sink"
set-default-sink fldigi_null
load-module module-null-source source_name=fldigi_null_source source_properties=device.description="FLdigi_Virtual_Source"
set-default-source fldigi_null_source
PULSE_CONFIG

# ============================================================
# ALSA config
# ============================================================
RUN cat > /home/hamradio/.asoundrc << 'ALSA_CONFIG'
pcm.!default { type pulse; fallback "sysdefault"; hint { show on; description "Default ALSA via PulseAudio"; } }
ctl.!default { type pulse; fallback "sysdefault"; }
pcm.null { type null; }
pcm.pulse { type pulse; }
ALSA_CONFIG

RUN chown -R hamradio:hamradio \
    /home/hamradio/.config \
    /home/hamradio/.asoundrc 2>/dev/null || true

# ============================================================
# Copy venv from builder stage
# ============================================================
COPY --from=builder /opt/venv /opt/venv

# Fix permissions
RUN chmod -R a+rX /opt/venv

# Force reinstall setuptools after copy from builder
# The multi-stage copy can sometimes drop setuptools metadata
RUN set -eux; \
    echo "=== Reinstalling setuptools in runtime venv ==="; \
    /opt/venv/bin/pip install --upgrade \
        "setuptools>=68.0.0,<81" \
        "wheel>=0.41.0" \
        --force-reinstall; \
    /opt/venv/bin/python -c \
        "import pkg_resources; \
        print('pkg_resources OK:', \
        pkg_resources.get_distribution('setuptools').version)"; \
    echo "=== setuptools reinstall complete ==="

# Verify ALL critical packages
RUN set -eux; \
    echo "=== Verifying venv packages ==="; \
    /opt/venv/bin/python -c \
        "import flask; \
        print('  flask:', flask.__version__)"; \
    /opt/venv/bin/python -c \
        "import flask_sqlalchemy; \
        print('  flask_sqlalchemy: OK')"; \
    /opt/venv/bin/python -c \
        "import flask_login; \
        print('  flask_login: OK')"; \
    /opt/venv/bin/python -c \
        "import sqlalchemy; \
        print('  sqlalchemy:', sqlalchemy.__version__)"; \
    /opt/venv/bin/python -c \
        "import pkg_resources; \
        print('  pkg_resources:', \
        pkg_resources.get_distribution('setuptools').version)"; \
    /opt/venv/bin/python -c \
        "import rtlsdr; \
        print('  pyrtlsdr: OK')" \
        || echo "  pyrtlsdr: not available (non-fatal)"; \
    echo "=== All critical packages verified OK ==="

# ============================================================
# Runtime environment variables
# ============================================================
ENV GOROOT=/usr/local/go \
    GOPATH=/home/hamradio/go \
    GOCACHE=/home/hamradio/.cache/go-build \
    GOMODCACHE=/home/hamradio/go/pkg/mod \
    CARGO_HOME=/home/hamradio/.cargo \
    RUSTUP_HOME=/home/hamradio/.rustup \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:/usr/local/bin:/usr/local/go/bin:/home/hamradio/.cargo/bin:/home/hamradio/.local/bin:/home/hamradio/go/bin:/usr/bin:/bin"

# ============================================================
# Application files
# ============================================================
WORKDIR /app

COPY --chown=hamradio:hamradio requirements.txt .
COPY --chown=hamradio:hamradio config.py .
COPY --chown=hamradio:hamradio secret_key_manager.py .
COPY --chown=hamradio:hamradio app.py .
COPY --chown=hamradio:hamradio healthcheck.py .
COPY --chown=hamradio:hamradio models ./models/
COPY --chown=hamradio:hamradio auth ./auth/
COPY --chown=hamradio:hamradio dashboard ./dashboard/
COPY --chown=hamradio:hamradio logbook ./logbook/
COPY --chown=hamradio:hamradio plugins ./plugins/
COPY --chown=hamradio:hamradio devices ./devices/
COPY --chown=hamradio:hamradio callsign_db ./callsign_db/
COPY --chown=hamradio:hamradio templates ./templates/
COPY --chown=hamradio:hamradio static ./static/

RUN mkdir -p /app/plugins/implementations && \
    chown -R hamradio:hamradio /app/plugins

# ============================================================
# Switch to non-root user
# ============================================================
USER hamradio

EXPOSE 5000

HEALTHCHECK \
    --interval=30s \
    --timeout=10s \
    --start-period=300s \
    --retries=3 \
    CMD ["/opt/venv/bin/python", "/app/healthcheck.py"]

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
# Explicitly use venv python to avoid system python being used
CMD ["/opt/venv/bin/python", "app.py"]cal/bin/docker-entrypoint.sh"]
CMD ["/opt/venv/bin/python", "app.py"]
