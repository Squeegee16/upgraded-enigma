<div align="left">
<code>
    ooooo   ooooo       .o.       ooo        ooooo    ooooooooo.         .o.       oooooooooo.
    `888'   `888'      .888.      `88.       .888'    `888   `Y88.      .888.      `888'   `Y8b
     888     888      .8"888.      888b     d'888      888   .d88'     .8"888.      888      888
     888ooooo888     .8' `888.     8 Y88. .P  888      888ooo88P'     .8' `888.     888      888
     888     888    .88ooo8888.    8  `888'   888      888`88b.      .88ooo8888.    888      888
     888     888   .8'     `888.   8    Y     888      888  `88b.   .8'     `888.   888     d88'
    o888o   o888o o88o     o8888o o8o        o888o    o888o  o888o o88o     o8888o o888bood8P'
</code>
<code>
    ··················································································
    : ooooooooo.   ooooo   .oooooo.              .oooooo.   ooooooooo.    .oooooo..o :
    : `888   `Y88. `888'  d8P'  `Y8b            d8P'  `Y8b  `888   `Y88. d8P'    `Y8 :
    :  888   .d88'  888  888                   888      888  888   .d88' Y88bo.      :
    :  888ooo88P'   888  888                   888      888  888ooo88P'   `"Y8888o.  :
    :  888`88b.     888  888     ooooo  88888  888      888  888              `"Y88b :
    :  888  `88b.   888  `88.    .88'          `88b    d88'  888         oo     .d8P :
    : o888o  o888o o888o  `Y8bood8P'            `Y8bood8P'  o888o        8""88888P'  :
    ··················································································
</code>
<h2>
    <p> A modular, web-based ham radio station control and logging application for Linux,
    renaming to Telchines</p>
</h2>
<img src="https://img.shields.io/badge/Python-3.9--3.12-blue?logo=python" alt="Python" class="my-2 rounded-lg max-w-full" loading="lazy">
<img src="https://img.shields.io/badge/Flask-3.0-green?logo=flask" alt="Flask" class="my-2 rounded-lg max-w-full" loading="lazy">
<img src="https://img.shields.io/badge/Docker-Supported-blue?logo=docker" alt="Docker" class="my-2 rounded-lg max-w-full" loading="lazy">
<img src="https://img.shields.io/badge/Platform-Linux-orange?logo=linux" alt="Platform" class="my-2 rounded-lg max-w-full" loading="lazy">
</div>

## Table of Contents
- [Overview](#overview)
- [Features](#features)
- [Hardware](#hardware)
- [Quick Start](#quick-start)
- [Installation](#installation)
  - [Docker Installation](#docker-installation)
  - [Standard Installation](#standard-installation)
  - [WiFi Hotspot](#wifi-hotspot)
- [Using the Application](#using-the-application)
- [Configuration](#configuration)
  - [Radio](#radio)
  - [GPS](#gps)
  - [RTL-SDR](#rtl-sdr)
- [Plugins](#plugins)
- [Canadian Callsign Database](#canadian-callsign-database)
- [Troubleshooting](#troubleshooting)
- [Unit Testing](#unit-testing)
- [Project Structure](#project-structure)
- [Contributing](#contributing)
- [License](#license)

## Overview
Ham Radio App is a Linux-based, web-accessible station control application for amateur radio operators. It can run on a local WiFi hotspot, and any laptop or tablet on the network can use it. Plugins connect it to popular ham radio software, including FLdigi, WSJT-X, Winlink, QSSTV and SatDump.

<details>
<summary>Diagram</summary>

```text
┌──────────────────────────────────────────────────────────────┐
│                    WiFi Hotspot Network                      │
│--------------------------------------------------------------│
│   ┌──────────┐    ┌──────────┐    ┌───────────────────────┐  │
│   │ Laptop   │    │  Tablet  │    │   Ham Radio Server    │  │
│   │          │    │          │    │                       │  │
│   │ Browser  │◄──►│ Browser  │◄──►│  Flask Web App        │  │
│   └──────────┘    └──────────┘    │                       │  │
│                                   │  ┌─────────────────┐  │  │
│                                   │  │    Plugins      │  │  │
│                                   │  │ FLdigi  WSJTX   │  │  │
│                                   │  │ Winlink QSSTV   │  │  │
│                                   │  │ SatDump GrayWolf│  │  │
│                                   │  │ DMR P25 Morse   │  │  │
│                                   │  └─────────────────┘  │  │
│                                   │                       │  │
│                                   │  ┌────────────────┐   │  │
│                                   │  │    Devices     │   │  │
│                                   │  │ RTL-SDR  GPS   │   │  │
│                                   │  │ Radio (Hamlib) │   │  │
│                                   │  └────────────────┘   │  │
│                                   └───────────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```
</details>

## Features

### 🔐 User Management
- Registration and login, with bcrypt password hashing and password rules
- Callsign format checks, and optional checks against the Canadian ISED database

### 📊 Dashboard
- UTC clock, GPS location and Maidenhead grid square
- Status of the GPS, radio and RTL-SDR, and which plugin is using them
- Plugin overview and recent contacts
- Operator name and qualifications from the ISED database

### 📖 Central Logbook
- Contacts with callsign, mode, band, frequency, grid, signal reports and notes
- Filters by callsign, mode and band
- Export as ADIF, CSV and JSON
- Statistics by mode, band and unique callsign

### 🔌 Plugins
- Found and loaded when the app starts, each with its own page
- Share the logbook, GPS and radio
- Only one plugin can use the RTL-SDR at a time. The dashboard can release it

### 🛰️ Devices
- RTL-SDR, including direct sampling below 24 MHz for Morse on dongles such as the RTL-SDR Blog V3
- Serial GPS receivers (NMEA), or a GPS through gpsd
- Radios supported by Hamlib
- Simulated devices, for trying the app without hardware

### 🔒 Security
- HTTPS with a self-signed certificate that is created automatically
- CSRF protection on forms
- The app runs as an ordinary user in its Docker container. The container itself is privileged, so that it can reach your devices

### 🐳 Docker
- Persistent storage, with a daily database backup

## Hardware

| | To try it | Full station |
|---|---|---|
| Computer | 64-bit PC or ARM | Raspberry Pi 4 or better, or a PC with 4 cores |
| Memory | 1 GB | 2 GB or more for the app |
| Free storage with Docker | 20 GB | 32 GB or more, SSD preferred |
| Free storage without Docker | 4 GB | 16 GB or more |
| Network | Any | WiFi adapter that can be a hotspot |

The Docker image alone takes about 10 GB.

Optional devices:

| Device | Used for | Notes |
|---|---|---|
| RTL-SDR dongle | DMR, P25, Morse and satellites | Below 24 MHz it needs direct sampling, as on the RTL-SDR Blog V3, or a V4 |
| GPS receiver | Position and grid square | Any NMEA receiver, on USB or the Raspberry Pi's serial pins |
| Radio | Frequency and mode control | Any radio Hamlib supports, such as the Yaesu FT-891 |
| VHF/UHF antenna | 137 MHz weather satellites | V-dipole or QFH |
| L-band antenna | 1.7 GHz satellite images | Dish or patch antenna |

## Quick Start
This runs the app with Docker and simulated devices. [Install Docker](#docker-installation) first.

```bash
git clone https://github.com/Squeegee16/upgraded-enigma.git
cd upgraded-enigma
cp .env.example .env
sed -i 's/^FLASK_ENV=.*/FLASK_ENV=production/; s/^USE_MOCK_DEVICES=.*/USE_MOCK_DEVICES=true/' .env

# Don't require the devices listed in docker-compose.yaml
cat > docker-compose.override.yaml <<'EOF'
services:
  app:
    devices: !reset []
    depends_on: !reset []
EOF

docker compose build
docker compose up -d app backup
```

The first build downloads and compiles a lot, so it takes a long time, especially on a Raspberry Pi. The first start takes about a minute, or longer on a Raspberry Pi. It doesn't need the internet. Then open https://localhost:5000, accept the [certificate warning](#certificate-warning), and register with your callsign.

## Installation
Docker is recommended. It includes all the programs the plugins need. The standard installation has no decoder for DMR and P25 unless you install DSD yourself.

### Docker Installation

#### Step 1 — Install Docker
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
```
Log out and back in. This includes Docker Compose. You need version 2.24 or newer: `docker compose version`.

#### Step 2 — Download and Configure
```bash
git clone https://github.com/Squeegee16/upgraded-enigma.git
cd upgraded-enigma
cp .env.example .env
nano .env
```
Set `FLASK_ENV=production`. The example file has `development`, which shows debugging tools to everyone on your network. Then set your [devices](#configuration), or `USE_MOCK_DEVICES=true` to simulate them.

#### Step 3 — Choose the Devices
Docker refuses to start a container if a device listed in `docker-compose.yaml` is missing. The file lists `/dev/ttyAMA0`, `/dev/ttyUSB0`, `/dev/ttyUSB1`, a sound card and more. If you don't have all of them, create the `docker-compose.override.yaml` from the [Quick Start](#quick-start). The app can still use the devices that are connected when it starts, because its container is privileged.

The `rigctld` service shares a radio on `/dev/ttyUSB0` with other programs. The app doesn't need it. If you use it, set `RIGCTLD_MODEL` and its port in `docker-compose.yaml`.

#### Step 4 — Build and Start
```bash
docker compose build
docker compose up -d app backup    # add rigctld if you use it
docker compose logs -f app
```
Open https://localhost:5000 once the log shows the server's address.

#### Common Commands

| Task | Command |
|---|---|
| Stop | `docker compose down` |
| Restart | `docker compose restart app` |
| View the log | `docker compose logs -f app` |
| Open a shell | `docker compose exec app bash` |
| Update | `git pull && docker compose build && docker compose up -d app backup` |

**Don't use `docker compose down -v`** unless you want to delete your logbook and settings.

#### Your Data
The database, certificates and backups are in a Docker volume, not in the `data` folder. In the container it is `/data`. The database is backed up every day, and backups are kept for 7 days. To make a backup and copy it out of Docker:

```bash
docker compose exec app cp /data/db/ham_radio.db /data/backups/manual.db
docker compose cp app:/data/backups/manual.db .
```

#### Raspberry Pi
You need a 64-bit system: `uname -m` must show `aarch64`. The steps are the same as above.

The memory limits in `docker-compose.yaml` need an extra setting. Add this to the end of the single line in `/boot/firmware/cmdline.txt`, without starting a new line, and restart:

```text
cgroup_enable=memory cgroup_memory=1
```

### Standard Installation
The app needs **Python 3.9 to 3.12**. Check with `python3 --version`. Newer systems, such as Debian 13, have a newer Python that some of the required packages don't support. Use Docker there.

#### Step 1 — Install System Packages
Debian 12, Ubuntu 22.04 or 24.04, and Raspberry Pi OS based on Debian 12:

<!-- tests/run.sh install-debian runs the next block -->
```bash
sudo apt-get update
sudo apt-get install -y \
    python3 python3-pip python3-venv python3-dev \
    git openssl build-essential cmake portaudio19-dev \
    libhamlib-utils rtl-sdr gpsd gpsd-clients
```

Fedora (use `python3.12` instead of `python3` in step 3):

```bash
sudo dnf install -y \
    python3.12 python3.12-devel \
    git openssl gcc-c++ cmake portaudio-devel \
    hamlib rtl-sdr gpsd gpsd-clients
```

Arch Linux only has a newer Python, so use Docker there.

#### Step 2 — Download
```bash
git clone https://github.com/Squeegee16/upgraded-enigma.git
cd upgraded-enigma
```

#### Step 3 — Install the Python Packages
```bash
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
mkdir -p data/db data/certs data/backups data/callsigns data/logs
```

#### Step 4 — Configure
`.env.example` has Docker's paths. The second command turns those off, so the app uses its own `data` folder:

```bash
cp .env.example .env
sed -i -E 's/^(DATABASE_URL|SSL_CERT|SSL_KEY|CALLSIGN_FILE)=/#&/; s/^FLASK_ENV=.*/FLASK_ENV=production/' .env
nano .env
```
Set your [devices](#configuration), or `USE_MOCK_DEVICES=true` to simulate them.

#### Step 5 — Start
Outside Docker the app doesn't read `.env` by itself, so load it first:

```bash
source venv/bin/activate
set -a; . ./.env; set +a
python app.py
```
The first start takes a few minutes, because some plugins install their programs. It also creates the database, a secret key and a certificate. Open https://localhost:5000 when the server's address appears.

#### Step 6 — Start Automatically (Optional)
`ham-radio-app.service` expects the app and its `venv` in `/opt/ham_radio_app`, so do steps 2 to 4 there. It runs as a user called `hamradio`:

```bash
sudo useradd -r -m -G dialout,plugdev,audio hamradio
sudo chown -R hamradio: /opt/ham_radio_app
sudo cp ham-radio-app.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ham-radio-app
sudo systemctl status ham-radio-app
```

The service doesn't use `.env` unless you tell it to. Run `sudo systemctl edit ham-radio-app` and add:

```ini
[Service]
EnvironmentFile=/opt/ham_radio_app/.env
```

### WiFi Hotspot
To let other devices connect directly to the server, with NetworkManager:

```bash
sudo nmcli dev wifi hotspot ifname wlan0 ssid "HamRadioApp" password "yourpassword"
ip addr show wlan0    # shows the server's address
```
Connect the other device to the hotspot and open `https://<server address>:5000`.

The pages work without internet access. Some features need it, such as building the Docker image, downloading the callsign database, and Winlink over Telnet.

## Using the Application

### First Time Setup
1. Open https://localhost:5000, or `https://<server address>:5000` from another device.
2. Register with your callsign. The password needs at least 8 characters, with an uppercase letter, a lowercase letter, a digit and a special character.
3. Log in. The dashboard shows your callsign and your devices.
4. Open **Settings** on the page of each plugin you want to use.

### Certificate Warning
The app creates its own certificate, so your browser shows a warning the first time. That is expected on a local network.

- **Chrome and Edge:** Advanced → Proceed
- **Firefox:** Advanced → Accept the Risk and Continue
- **Safari:** Show Details → visit this website

## Configuration
These settings go in `.env`. Restart the app after changing them: `docker compose up -d app`.

| Setting | Default | Description |
|---|---|---|
| `FLASK_ENV` | `production` | `production` or `development`. `.env.example` has `development` |
| `FLASK_HOST`, `FLASK_PORT` | `0.0.0.0`, `5000` | Address and port. Fixed in Docker |
| `USE_SSL` | `true` | Use HTTPS |
| `SECRET_KEY` | Created automatically | Protects logins |
| `DATABASE_URL` | `data/db/ham_radio.db` | Database. Fixed in Docker |
| `USE_MOCK_DEVICES` | `true` | Simulate all devices. `.env.example` has `false` |
| `RADIO_MODEL` | `1036` | Hamlib [model number](#radio). 1036 is the Yaesu FT-891 |
| `RADIO_PORT`, `RADIO_BAUD_RATE` | `/dev/ttyUSB1`, `38400` | Radio's CAT port and speed |
| `GPS_SOURCE` | `uart` | `uart` for a serial port, `gpsd` or `mock` |
| `GPS_SERIAL_PORT`, `GPS_BAUD_RATE` | `/dev/ttyAMA0`, `9600` | GPS port and speed |
| `GPSD_HOST`, `GPSD_PORT` | `127.0.0.1`, `2947` | Where gpsd is |
| `SDR_DEVICE_INDEX` | `0` | Which RTL-SDR the app checks. Each plugin has its own setting |
| `VALIDATE_CALLSIGNS` | `false` | Check Canadian callsigns when registering |
| `TZ` | `UTC` | Time zone in Docker |

After setting up your devices, [test them](#testing-your-own-devices).

### Serial Ports
```bash
ls -l /dev/ttyUSB* /dev/ttyACM*    # connected devices
sudo dmesg | grep tty | tail       # which one was just connected
sudo usermod -aG dialout $USER     # permission. Log out and back in
```

### Radio
Set `RADIO_MODEL` to your radio's Hamlib number:

| Radio | Number |
|---|---|
| Yaesu FT-891 | 1036 |
| Yaesu FT-991 | 1035 |
| Yaesu FT-817 | 1020 |
| Yaesu FT-818 | 1041 |
| Icom IC-7300 | 3073 |
| Kenwood TS-590S | 2031 |
| Kenwood TS-590SG | 2037 |

For other radios, use `rigctl -l`. To check the connection, ask for the frequency with your model, port and speed:

```bash
rigctl -m 1036 -r /dev/ttyUSB1 -s 38400 f
```

### GPS
To see if the GPS sends data, stop the app and run:

```bash
stty -F /dev/ttyAMA0 9600 raw
cat /dev/ttyAMA0
```
You should see lines such as `$GPGGA,143200.00,...`. If they are unreadable, try another speed, such as 4800 or 38400.

**On the Raspberry Pi's serial pins,** run `sudo raspi-config` and choose Interface Options → Serial Port. Answer **No** to the login shell and **Yes** to the serial port hardware. For the pins to be `/dev/ttyAMA0`, add one line to `/boot/firmware/config.txt` and restart:

| Model | Line |
|---|---|
| Raspberry Pi 5 | `dtparam=uart0=on` |
| Raspberry Pi 4 | `dtoverlay=disable-bt` (turns Bluetooth off) |

### RTL-SDR
Linux may use the dongle as a TV receiver, which blocks it for the app. `rtl_test -t` shows if it can be used. If it can't, run the commands in these files on the host, then unplug the dongle and connect it again:

- `blacklist-rtl-HOST.conf` stops Linux from using it
- `UDev-Rules-host.txt` gives your user permission

## Plugins

| Plugin | What it does | Program it uses |
|---|---|---|
| DMR | Receives DMR voice, and shows and logs calls | DSD |
| FLdigi | Digital modes, such as PSK31, RTTY, Olivia and CW | FLdigi |
| GrayWolf | Winlink email over radio | GrayWolf |
| Morse | Decodes Morse from the RTL-SDR or your radio's audio, and has an on-screen key | None |
| P25Survey | Receives P25 Phase 1, and searches a list of frequencies for systems | DSD |
| QSSTV | Sends and receives slow scan TV | QSSTV |
| SatDump | Receives images from weather satellites | SatDump |
| Winlink | Email over radio or the internet | Pat |
| WSJTX | Weak signal modes, such as FT8, FT4 and WSPR | WSJT-X |

With Docker, all of these programs are in the image, so the app also starts without internet. Otherwise, the plugins try to install them at the first start. That needs the internet, and `sudo` for some of them. Several plugin pages also have an **Install** button.

### Plugin Notes
- **FLdigi:** the app controls it with XML-RPC on port 7362.
- **WSJT-X:** in File → Settings → Reporting, set the UDP server to `localhost` and the port to 2237, and turn on *Accept UDP requests*.
- **Winlink:** set your callsign in the plugin's settings. It supports Telnet, AX.25, VARA HF, VARA FM and ARDOP.
- **QSSTV:** needs a display. On a server without one, run `Xvfb :1 -screen 0 1024x768x24 &` and set the display to `:1` in the plugin's settings.
- **SatDump:** keeps using the SDR until it has finished processing the images.
- **DMR, P25Survey, Morse and SatDump:** start receiving when you press Start, unless you turn on automatic starting in their settings.

### Adding a Plugin
Copy its folder to `plugins/implementations/` and restart the app. With Docker, build the image again: `docker compose up -d --build app`.

OpenWebRX is an optional plugin that comes with the app. It needs OpenWebRX itself, which you can turn on by uncommenting its service in `docker-compose.yaml`. To add the plugin:

```bash
cp -r plugins/implementations/optional/openwebrx plugins/implementations/
```

## Canadian Callsign Database
The app can use the official amateur radio database of ISED (Innovation, Science and Economic Development Canada) to:

- Show your name and qualifications on the dashboard
- Look up any Canadian callsign
- Check Canadian callsigns (starting with VE, VA, VO or VY) when someone registers, with `VALIDATE_CALLSIGNS=true` in `.env`. Other callsigns only get a format check

To download it, click the database icon in the dashboard's Operator card, then **Download / Update Database**. The dashboard tells you when it is more than 90 days old.

## Troubleshooting

### The App Doesn't Start
| | Docker | Standard installation |
|---|---|---|
| See the messages | `docker compose logs app` | Run `python app.py` in a terminal |
| Is it running? | `docker compose ps` | `ps aux \| grep "app.py"` |

- **"error gathering device information":** a device in `docker-compose.yaml` isn't connected. See [Choose the Devices](#step-3--choose-the-devices).
- **A Python package can't be installed:** check that you have [Python 3.9 to 3.12](#standard-installation).

### The Browser Can't Connect
- The app takes a minute or more to start, and longer the first time without Docker. Wait until the log shows the server's address.
- Use `https://`, not `http://`.
- Check that the port is open: `ss -tln | grep 5000`.
- Check the firewall: `sudo ufw status`, and `sudo ufw allow 5000/tcp` to open the port.

### A Page Has No Styling
Reload it without the browser's saved copy: Ctrl+Shift+R, or Cmd+Shift+R on a Mac. With Docker, build the image again if you have just updated: `docker compose up -d --build app`.

### A Device Isn't Found
- Check that `USE_MOCK_DEVICES=false` is in `.env`.
- See if Linux finds it: `lsusb` and `ls -l /dev/ttyUSB*`.
- Check that your user is in the `dialout` group: `groups`.
- Restart the app if you connected the device after it started.
- [Test your devices](#testing-your-own-devices), and see [Radio](#radio), [GPS](#gps) and [RTL-SDR](#rtl-sdr).

### "The SDR Is in Use by the ... Plugin"
Only one plugin can use it at a time. Stop the other plugin, or release the SDR in the dashboard's device list.

### A Plugin Is Missing
Look for its name in the app's messages. In a standard installation, this also checks every plugin:

```bash
PYTHONPATH=. python tools/check_plugins.py
```

### New Certificate
```bash
# Docker
docker compose exec app sh -c 'rm /data/certs/*.pem'
docker compose restart app

# Standard installation: delete them, then start the app again
rm data/certs/*.pem
```

### Start With an Empty Database
**This deletes all users and contacts.** [Make a backup](#your-data) first.

```bash
# Docker
docker compose exec app rm /data/db/ham_radio.db
docker compose restart app

# Standard installation: stop the app first, then start it again
rm data/db/ham_radio.db
```

## Unit Testing
The tests check that the app still works after a change, and help find what is broken. They run in Docker containers on a copy of the code, so they don't touch your logbook or settings.

### Before You Start
- Install Docker and start the app once, as in the [Quick Start](#quick-start). The tests use the app's image.
- Stay connected to the internet. Except for `offline`, each run downloads pytest.
- After changing the `Dockerfile` or `requirements.txt`, run `docker compose up -d --build app` first, so the tests use the new image.

### Running the Tests
From the application folder:

| Command | What it tests | Time on a PC |
|---|---|---|
| `tests/run.sh` | The code, with simulated devices. Run this after every change | 2 minutes |
| `tests/run.sh browser` | The app in a real browser. Downloads 3.4 GB the first time | 2 minutes |
| `tests/run.sh offline` | The app's first start, without internet | 1 minute |
| `tests/run.sh install` | The plugins' real installers, in the app's image | 3 minutes |
| `tests/run.sh install-debian` | The same, on a clean Debian without the app's image | 15 minutes or more |
| `tests/run.sh hardware` | Your own radio, GPS receiver and RTL-SDR | 1 minute |

A Raspberry Pi takes longer.

To run only some of the tests, add a file or part of a test's name:

```bash
tests/run.sh tests/test_morse.py
tests/run.sh -k fading
tests/run.sh install -k winlink
```

### Reading the Results
The last lines give the result:

```text
289 passed, 1 skipped
```

- **passed**: it works.
- **skipped**: the test doesn't apply here. The reason is shown.
- **failed** or **error**: something is broken. The line starting with `FAILED` or `ERROR` names the test, and the lines starting with `E` above it show what went wrong.

Include that output if you report a bug.

### Testing Your Own Devices
The app uses the same devices, so stop it first and start it again afterwards:

```bash
docker compose stop
tests/run.sh hardware
docker compose up -d app backup
```

This tests the devices it finds, using the ports and radio model in `.env`. To test only some, name them: `tests/run.sh hardware radio sdr`. A device you name must be connected.

The tests never transmit. They tune the radio up 1 kHz and then back.

### What Is Tested
| Part | Tests |
|---|---|
| Pages, login, logbook and export | `test_web.py`, `browser/` |
| Radio, GPS and RTL-SDR | `test_devices.py` |
| Sharing the SDR between plugins | `test_radio_lock.py` |
| DMR and P25 decoding | `test_dmr.py`, `test_p25.py` |
| Morse decoding and tuning | `test_morse.py` |
| SatDump and QSSTV | `test_satdump.py`, `test_qsstv.py` |
| Grid squares, GPS sentences and the health check | `test_core.py` |
| Undefined names in the Python code | `test_code.py` |
| Programs in the Docker image, and plugin installers | `test_image.py`, `install/` |

Transmitting, sound cards and signals received off the air are not tested.

### Adding a Test
Add a function starting with `test_` to a file in `tests/`. When you fix a bug, add a test that fails without the fix. For example:

```python
def test_logbook_opens(client):
    assert client.get('/logbook/').status_code == 200


def test_dmr_uses_the_sdr(client, sdr, free_radio):
    client.post('/plugin/dmr/api/start_rx')
    assert free_radio.get_owner('sdr') == 'DMR'
    client.post('/plugin/dmr/api/stop_rx')
```

These ready-made parts come from `tests/conftest.py`:

| Name | What it gives the test |
|---|---|
| `client` | A logged-in browser session, without a real browser |
| `visitor` | The same, but not logged in |
| `app` | The whole app, with every plugin loaded |
| `sdr` | A simulated RTL-SDR. `sdr.send(446.0, samples)` sets what it receives on 446 MHz |
| `free_radio` | The device manager, which knows which plugin has the SDR |

More details are in [tests/README.md](tests/README.md).

## Project Structure
<details>
<summary>Files and folders</summary>

```text
upgraded-enigma/
├── app.py                    # Application entry point
├── config.py                 # Settings
├── secret_key_manager.py     # Creates the secret key
├── healthcheck.py            # Docker health check
├── requirements.txt          # Python packages
├── requirements-dev.txt      # Tools for running the tests
├── pytest.ini                # Test settings
├── .env.example              # Example settings
├── Dockerfile                # App image
├── Dockerfile.rigctld        # Radio sharing image
├── docker-compose.yaml       # Docker services
├── docker-entrypoint.sh      # Prepares the container
├── Makefile                  # Shortcuts for Docker commands
├── ham-radio-app.service     # systemd service
│
├── auth/                     # Registration and login
├── callsign_db/              # Canadian callsign database
├── dashboard/                # Dashboard and its API
├── logbook/                  # Logbook and export
├── models/                   # Database tables
│
├── devices/                  # Hardware
│   ├── base.py               # Base class and simulated devices
│   ├── device_manager.py     # Which plugin is using a device
│   ├── gps.py                # GPS (serial or gpsd)
│   ├── grid_square.py        # Maidenhead grid squares
│   ├── nmea_parser.py        # GPS sentences
│   ├── radio.py              # Radio (Hamlib)
│   └── sdr.py                # RTL-SDR
│
├── plugins/
│   ├── base.py               # BasePlugin class
│   ├── loader.py             # Finds and loads plugins
│   ├── routes.py             # Plugin list page
│   └── implementations/      # The plugins
│       ├── dmr/
│       ├── fldigi/
│       ├── graywolf/
│       ├── morse/
│       ├── p25survey/
│       ├── qsstv/
│       ├── satdump/
│       ├── winlink/
│       ├── wsjtx/
│       └── optional/         # Not loaded: openwebrx
│
├── templates/                # HTML pages
├── static/                   # CSS, JavaScript and images
│   └── vendor/               # Bootstrap, jQuery and Font Awesome
│
├── tests/                    # Tests (see Unit Testing)
│   ├── run.sh                # Runs the tests in Docker
│   ├── test_*.py             # Tests with simulated devices
│   ├── browser/              # Tests in a real browser
│   ├── install/              # Tests of the plugin installers
│   └── fakes/                # Simulated devices
│
├── tools/                    # Diagnostic scripts
│   └── check_plugins.py      # Checks that the plugins load
│
└── data/                     # Your data in a standard installation
```
</details>

## Updating Station

1. In the app folder, run `git switch main && git pull`.
2. Check that `.env` has `RADIO_MODEL=1036` for the FT-891.
3. Run `docker compose up -d --build app`. This build will take a long time, especially on a Pi.
4. Run `tests/run.sh offline` to confirm that it starts without internet.
5. With your equipment plugged in, run `tests/run.sh hardware`. The app hasn't been tested with a real radio, GPS or RTL-SDR yet, so this is the most useful check to do next.

## Contributing

### Reporting Bugs
Check the [issues](https://github.com/Squeegee16/upgraded-enigma/issues) first. In a new one, include:
- Your operating system, and whether you use Docker
- What you did, what you expected and what happened
- The app's messages, without passwords or keys

### Submitting Changes
1. Fork the repository and create a branch: `git switch -c feature/my-feature`
2. Make your changes, with clear commit messages
3. [Run the tests](#unit-testing): `tests/run.sh`
4. Open a pull request

### Writing a New Plugin
1. Copy a simple plugin, such as `morse/`, as a starting point.
2. Inherit from `BasePlugin` in `plugins/base.py`, and write these methods:
   - `initialize()` sets up the plugin
   - `shutdown()` cleans up when the app stops
   - `get_blueprint()` returns its Flask pages
3. If it needs other programs, add an `installer.py`.
4. Put its pages in `templates/<plugin name>/` in the plugin's folder.
5. If it uses the RTL-SDR, claim it with the device manager first. See `devices/device_manager.py`.

## Acknowledgements
This application builds on many excellent open-source projects: Flask, Hamlib, RTL-SDR, FLdigi, WSJT-X, Pat, GrayWolf, OpenWebRX, QSSTV, SatDump, DSD with mbelib, Bootstrap, jQuery and Font Awesome. Canadian callsign data comes from ISED Canada.

## License
This project is licensed under the GNU General Public License, version 3. See [LICENSE](LICENSE).

<div align="center">
73<br>
Ham Radio App Team
</div>
